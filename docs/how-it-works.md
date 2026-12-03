# 文本分布与处理原理

本项目适用的说明：界面文案不在 `strings.xml` 中，修改方式与常规 APK 不同。

## 1. 存放位置

```
lib/arm64-v8a/libfoobar2000.so   ← 主界面 90% 的文案
resources.arsc                   ← 只有 43 条 string，其中 15 条是 app 自己的
res/layout/*.xml                 ← 向导等少数界面的硬编码 android:text
classes.dex                      ← 页面标题、列表分组标题
res/*.fbskin                     ← 皮肤里的 "Not Playing" / "Next:"
```

这五个位置之外，还有一类文本**根本不在文件里**：运行时才算出来的（浏览树的条目名、
DSP 页的按钮、长按菜单项…）。它们由原生代码在内存里拼出，只能靠第六层 `display`
在**显示前**替换，做法见 [pitfalls.md](pitfalls.md) 的 1.6、
定位方法见 [frida.md](frida.md)。

### 皮肤层的作用范围

`skin` 层改的是 APK 内置的两个皮肤文件 `res/raw/black.fbskin` 与 `white.fbskin`，
即界面文字中的 `Next: `、`Not Playing` 这类由皮肤布局直接绘制的部分。

用户导入并切换到第三方皮肤后，这些文字由那份皮肤文件提供，与内置皮肤无关：第三方皮肤
若未做中文化，其标签仍是英文；若已做中文化（例如自带 `-zh` 构建），则是中文。两种情况
都不影响其余五层的译文，因为它们改的是 `.so`、`dex`、资源表，与皮肤文件无关。

## 2. `.so` 字面量的定位与修改

`.rodata` 里是以 NUL 结尾的 ASCII 字符串，但它们**没有索引表**，代码是这样取地址的：

```asm
adrp x0, page          ; 页基址
add  x0, x0, #lo12     ; + 页内偏移 = 字符串地址
```

或者更常见的是：结构体初始化时放一个 8 字节指针，由 `R_AARCH64_RELATIVE`
重定位在加载时填好（`r_addend` 就是字符串地址）。

所以改法分三步（`fb2kl10n/elf.py`）：

1. **把中文塞进一个新的 PT_LOAD 段**，追加在文件末尾，长度不限；
2. **改写所有 `adrp+add` 指令对**，让它们指向新地址；
3. **改写 `.rela.dyn` 里对应的 `r_addend`**。

这样就不受"译文不能比原文长"的限制——这是和网上旧教程最不一样的地方。

### 程序头表与 PT_NOTE 复用

第一版把程序头表挪到文件末尾、改 `e_phoff`，在真机/模拟器上报过：

```
patch_houdini_phdr_fix: base+e_phoff invalid, use phdr at base+0x40
```

有的加载器要求 `e_phoff` 落在已映射的镜像里。现在改成**原地把 `PT_NOTE` 那一项
改写成新的 `PT_LOAD`**，`e_phoff` / `e_phnum` 都不动，布局完全标准。

### 长度限制：调用点内的字节数常量

一开始以为是控件宽度不够。实测发现不是——把 `Choose Skin` 换成 8 个汉字、
`Network Passwords` 换成 10 个汉字，都能完整显示。真正的原因在调用点：

```asm
adrp x1, page
add  x1, x1, #0x4f8     ; "Console"
mov  w2, #7             ; ← strlen("Console"),编译器把长度当立即数传进去
br   x3                 ; call(this, ptr, len)
```

有些调用点把**字符串长度也一起传**（`std::string_view` 风格），长度是编译期常量。
我们换上 9 字节的「控制台」，对方只取 7 字节 → `控制` + 半个「台」→ 显示成 `控制_`。

`fb2kl10n` 现在会顺带改掉这个立即数（`elf._fix_length_immediate`）：定位 `add` 之后的
`movz wN, #旧长度`，把立即数换成新字符串的字节长度。

所以：

- 传长度的调用点：以前会被截，现在自动修正；
- 不传长度的调用点（`const char*`，内部 `strlen`）：本来就不限制长度；
- 只有极少数行是控件真的窄（目前没遇到）。


## 3. `resources.arsc`

`res/values*/` 在 APK 里已经被编译进 `resources.arsc`，看不到 XML；apktool 解码时会还原成
`res/values/strings.xml`。我们的做法是不动原文件，额外生成
`res/values-zh-rCN/fb2k.xml`，apktool 会把它一起编进去。

注意：`values-zh-rCN/strings.xml` 里已经有 28 条 androidx 自带的中文，那是库的，不用管。

## 4. `layout` 里的硬编码

向导页面的标题是直接写死在 `res/layout/first_run_*.xml` 的 `android:text` 里的，既不在
`strings.xml` 也不在 `.so`。改法是纯文本替换，`build.apply_layouts()` 负责。

## 5. `smali`（Java 层）

**页面标题、对话框按钮、toast** 在 `classes.dex` 里，apktool 会反编译成
`smali*/com/foobar2000/foobar2000/*.smali`，形如：

```smali
const-string v1, "About foobar2000"
```

`build.py` 在回编前按 `const-string` 做文本替换（`apply_smali`，会正确处理转义）。
扫描时只取 app 自己的包（`com/foobar2000/foobar2000/**`），避免动到 androidx 的字符串。

注意：分组标题（`SETTINGS` / `UTILITIES` / `HELP` / `PLAYBACK` / `AUDIO`）**不在这里**，
它们是 `.so` 里的 title-case 字面量（`Settings`、`Utilities`…），界面渲染时转成大写。
所以翻那几个词要改 elf 层。


## 6. 构建链路

```
apktool d          → build/apktool/（每次重新解码，保证可复现）
  改 .so / values / layouts
apktool b          → build/rebuilt.apk
zipalign -P 16 -f 4 → .so 不压缩 + 16 KiB 页对齐
apksigner sign     → v1 关、v2/v3 开
apksigner verify   → 门禁
```

`zipalign -P 16` 是必须的：`extractNativeLibs=false` 时系统直接 mmap APK 里的 `.so`，
偏移必须按页对齐。16 KiB 对齐同时满足 4 KiB 页的老设备。

## 7. 不通过 apktool 修改 `.so` 的原因

apktool 会把 `lib/` 原样复制进解码目录、回编时原样打回去——它不理解 `.so` 内部结构。
所以我们先把原始 `.so` 从 APK 里抽出来打补丁，再放进解码目录让 apktool 打包。
