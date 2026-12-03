# 用 Frida 定位"文本从哪来"

静态分析能回答"这个字符串在不在文件里"，但回答不了"这个**运行时才算出来**的文本是谁拼的"。
Frida 就是干这个的：把 JS 引擎塞进 App 进程，钩住 `TextView.setText`，把调用栈打出来。

> Frida 只是**诊断工具**。修复永远是改 smali 打进 APK，发布包里不含任何 Frida 组件。

---

## 一、安装（一次性）

### 版本必须匹配

客户端和服务端**必须同版本**。本项目验证过的是 **16.7.14**。

> ⚠️ **别用 17.x**：Frida 17 把 Java bridge 拆成了独立模块，
> 原来的脚本第一行就报 `ReferenceError: 'Java' is not defined`。

```powershell
py -3 -m pip install "frida==16.7.14"
py -3 -c "import frida; print(frida.__version__)"     # → 16.7.14
```

### 服务端

从 [frida/releases](https://github.com/frida/frida/releases) 下载与**设备架构**匹配的
`frida-server-16.7.14-android-<arch>.xz`（模拟器一般是 `x86_64`，真机 `arm64`），
解压后推到设备：

```powershell
adb root                                              # 必须！否则 attach 报 PermissionDenied
adb push frida-server /data/local/tmp/frida-server
adb shell "chmod 755 /data/local/tmp/frida-server; nohup /data/local/tmp/frida-server >/dev/null 2>&1 &"
adb forward tcp:27042 tcp:27042
```

确认在跑：

```powershell
adb shell "ps -A | grep frida"     # 应该看到 frida-server，且用户是 root
adb shell id                       # 必须是 uid=0(root)
```

`adb shell id` 是 `uid=2000(shell)` 时 attach 会失败：

```
PermissionDeniedError: unable to access process with pid 12345
```

---

## 二、钩子脚本

`hook_text.js`：

```js
Java.perform(function () {
    var TextView = Java.use("android.widget.TextView");
    var Log = Java.use("android.util.Log");
    var Throwable = Java.use("java.lang.Throwable");
    var KEYS = [' files', ' MB'];        // 想追的关键词

    TextView.setText.overload('java.lang.CharSequence').implementation = function (s) {
        try {
            if (s !== null) {
                var str = s.toString();
                for (var i = 0; i < KEYS.length; i++) {
                    if (str.indexOf(KEYS[i]) >= 0) {
                        send({ kind: 'hit', text: str,
                               stack: Log.getStackTraceString(Throwable.$new()) });
                        break;
                    }
                }
            }
        } catch (e) {
        }
        return this.setText(s);
    };
    send({ kind: 'ready' });
});
```

> 用 `send()` 而不是 `console.log()`：`console.log` 走的是进程 stdout，
> 后台运行时拿不到；`send` 会作为消息回传给 Python 客户端。

驱动脚本 `frida_attach.py`：

```python
import time, frida

device = frida.get_device_manager().add_remote_device('127.0.0.1:27042')
session = device.attach('foobar2000')          # ← 进程名，不是包名！
log = open('frida.log', 'w', encoding='utf-8')

script = session.create_script(open('hook_text.js', encoding='utf-8').read())
script.on('message', lambda m, d: (log.write(str(m) + '\n'), log.flush()))
script.load()
print('attached')
time.sleep(240)
```

### 两个关键细节

| 细节 | 说明 |
|---|---|
| **进程名 ≠ 包名** | 这个 App 的进程是 `foobar2000`，用 `com.foobar2000.foobar2000` 会报 `ProcessNotFoundError` |
| **attach 时机** | 先启动 App，再 attach；`force-stop` 会让已 attach 的会话失效 |

用 `device.enumerate_processes()` 找进程名：

```python
for p in device.enumerate_processes():
    if 'foobar' in p.name.lower():
        print(p.pid, p.name)
```

---

## 三、实际战果

每一次都是"静态查遍所有文件都没有 → Frida 一次定位"。

### 3.1 DSP 页的 `RESET`

```
TextView.setText
  at ga.a(...)                        ← 按钮适配器，从字段 Lga;->b 取标签
  at c1.getView(...)
  at FixedListView.onAttachedToWindow(...)
```

→ 结论：来自原生数组，不在字符串表里；实际字符串是 `Reset`（title-case），
界面全大写是 `textAllCaps` 渲染的。

### 3.2 页面标题 `Edit Radio URL`

```
TextView.setText
  at ha.a(...)                        ← 与 ga 同构的另一个适配器，寄存器是 p0
  at c1.getView(...)
  at FixedListView.onAttachedToWindow(...)
```

→ 结论：和 `RESET` 同一家族，两个混淆类都要钩（见 `display.py` 的通用扫描）。

### 3.3 长按菜单项

```
TextView.setText
  at ListMenuItemView.setTitle(...)
  at MenuAdapter.getView(...)
  at StandardMenuPopup.tryShow(...)
  at ContextMenuBuilder.showPopup(...)
  at AbsListView.performLongPress(...)
```

→ 结论：是系统 `ContextMenu`，文字来自 `MenuItem` 的 title，
所以要在 `Fb2kViewPager.onCreateContextMenu()` 里遍历菜单项替换。

### 3.4 `图片缓存: 336 files, 82.5 MB`

```
TextView.setText
  at PrefsAdvanced.makeButtonRow(...)
  at PrefsAdvanced.getRowView(...)
  at PrefsAdvanced.list_getView(...)
```

→ 结论：设置页的"文字 + 按钮"行，整串是原生拼的（前缀已由 elf 层翻成中文，
计数是后加的"半中半英"），所以在 `setText` 的参数上接一层子串替换。

---

## 四、读栈的技巧

1. **先看第一层非 `android.*` 的帧**——那通常就是设置文字的地方；
2. **混淆类名（`ga`/`ha`/`c1`）也能用**：直接去 `smali/ga.smali` 找那个方法即可；
3. **注意 title-case**：栈里看到 `Reset`，说明字典要加 `Reset` 而不是 `RESET`；
4. **注意完整字符串**：看到 `图片缓存: 336 files` 就知道整串匹配没戏，必须用子串替换。

---

## 五、清理

诊断完可以停掉服务端（不影响已装的 App）：

```powershell
adb shell "pkill -f frida-server"
adb forward --remove-all
```

`frida-server`（~110 MB）和下载的 `.xz` 建议放在仓库外的临时目录（本项目用 `work-l10n/`），
不要提交进 git。
