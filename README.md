# fb2k-android-l10n

foobar2000 安卓版的汉化补丁与工具链。

**仓库里不含原版 APK，也不含任何官方二进制。** 你自己提供 APK，本地构建出带翻译的包。

当前进度：**简体中文，约 60 条已确认**（首次启动向导、工具页、设置页）。其余条目已扫描进
`po/zh_CN.po`，等待翻译。

---

## 为什么需要专门的工具

foobar2000 安卓版的界面文案**不在 `strings.xml` 里**，而是编译进了 native 库。散落在五个地方：

| 层 | 位置 | 数量级 | 改法 |
|---|---|---|---|
| `elf` | `lib/arm64-v8a/libfoobar2000.so` 的 `.rodata` 字面量 | ~3 400 条候选 | 注入新段 + 重定向 `adrp+add` / 重定位 |
| `arsc` | `res/values/strings.xml` | 15 条 | 生成 `values-zh-rCN/` |
| `layout` | `res/layout/*.xml` 里硬编码的 `android:text` | 数十条 | 直接改 XML |
| `smali` | `classes.dex` 的字符串常量（页面标题、分组） | ~276 条 | **TODO** |
| `skin` | `.fbskin` 皮肤里的字面量 | 2 条 | **TODO** |

细节见 [docs/how-it-works.md](docs/how-it-works.md)。

## 需要预先安装

| 工具 | 用途 | 检查 |
|---|---|---|
| Python 3.9+ | 跑脚本 | `python -V` |
| Java | apktool / apksigner 依赖 | `java -version` |
| [apktool](https://apktool.org/) | 反编译 / 回编 | `apktool --version` |
| Android build-tools | `zipalign`、`apksigner` | `zipalign`、`apksigner version` |
| adb（可选） | 装到设备上验证 | `adb devices` |

```bash
pip install -r requirements.txt
```

## 三步上手

```bash
# 0. 一次性：生成本项目的签名密钥（务必备份！丢了用户只能卸载重装）
python -m fb2kl10n key

# 1. 扫描你的 APK，更新 po/zh_CN.po
python -m fb2kl10n scan --apk foobar2000-mobile-v2.26.3-arm64.apk

# 2. 翻译。用 Poedit 打开 po/zh_CN.po，或看网页对照表：
python -m fb2kl10n preview      # → build/preview.html

# 3. 出包
python -m fb2kl10n build --apk foobar2000-mobile-v2.26.3-arm64.apk
# → build/foobar2000-mobile-v2.26.3-arm64-zh_CN.apk
```

Windows 上没有 `make`，用同目录的 `fb2k.cmd`：

```bat
fb2k key
fb2k scan --apk foobar2000-mobile-v2.26.3-arm64.apk
fb2k build --apk foobar2000-mobile-v2.26.3-arm64.apk
```

## 验证

```bash
python -m fb2kl10n verify build/xxx.apk   # apksigner + 译文宽度检查
adb connect 127.0.0.1:16384               # 模拟器；真机插 USB 即可
python -m fb2kl10n test build/xxx.apk     # 安装 + 启动 + 截图 + 查崩溃
```

## 目录

```
fb2kl10n/          代码（按层拆模块，见 docs/how-it-works.md）
po/
  zh_CN.po         ★ 唯一的翻译真源
  glossary.tsv     术语表，CI 用它检查一致性
  README.md        想加别的语言？看这里
docs/
  how-it-works.md  原理：为什么文案藏在五个地方
  upgrade.md       ★ 新版本来了，接手的人怎么做
```

`build/` 是产物目录，已 gitignore。

## 加一门语言

`po/` 下复制 `zh_CN.po` 改名（如 `ja.po`），`scan`/`build` 加 `--lang ja` 即可。
不需要改代码，也不需要改仓库名。

## 已知的坑

- **译文长度基本不用管**。早期版本里 `Console`→`控制台` 会显示成 `控制_`，原因是调用点把
  字符串**字节长度**当立即数一起传（`mov w2, #7`），不是控件宽度不够。现在 `build` 会自动
  改掉这个立即数，长译文也能完整显示。`verify` 里的宽度提示只是启发式，误报较多。
- **必须卸载原版再装**。签名不同，`adb install -r` 会失败。数据（播放列表、设置）会丢，
  先自己备份 `/sdcard/Android/data/com.foobar2000.foobar2000/`。
- **升级 APP 版本**时不要手改 PO，跑一遍 `scan` 让它自动对齐，见 [docs/upgrade.md](docs/upgrade.md)。
- **浏览页的分类名改不了**（`Album` / `Title` / `Composer` / `Genre` / `Style`）。
  这些不是字面量，是运行时由字段名生成的，`.so` 里只有小写 `album`、`title`，
  没有一个可以直接替换的 "Album" 字符串。要解决得改生成函数，属于 M3 之后的事。



## 许可与声明

- 代码：MIT
- 翻译数据（`po/`）：CC BY-SA 4.0
- 本项目与 foobar2000 作者无关。构建产物仅供个人学习研究，请支持正版。
