# 文本来源、翻译方法与无法翻译的情形

这份文档记录两件事：

1. **提取与翻译的机制**——每条字符串是怎么被找到、被替换的；
2. **问题记录和翻不了的东西**——以及为什么翻不了。

对着 2.26.3（versionCode 1185，arm64）实测写成。后来接手的人照着这份能少走弯路。

---

## 一、字符串藏在哪：五层

foobar2000 安卓版**没有** `values-zh-rCN/strings.xml`，文案分散在五个地方：

| 层 | 位置 | 量级（2.26.3） | 提取方式 | 替换方式 |
|---|---|---|---|---|
| `elf` | `lib/arm64-v8a/libfoobar2000.so` 的 `.rodata` | 52 343 个候选，17 428 个被引用 | 扫 NUL 结尾的 ASCII 串 + 找引用 | 注入新段 + 重定向引用 |
| `arsc` | `res/values/strings.xml` | 15 条 | 读 XML | 生成 `values-zh-rCN/fb2k.xml` |
| `layout` | `res/layout/*.xml` 的属性值 | 数十条 | 正则抓属性 | 直接改 XML |
| `smali` | `classes.dex` 的 `const-string` | ~276 条 | 正则抓 `const-string` | 改 smali 再回编 |
| `display` | 运行时生成的界面文本 | 27 条 | PO 里的 `msgctxt "display"` | 在 Java getter 里加一层字典查表 |
| `skin` | `res/*.fbskin`（其实是 ZIP） | 少数 | 解包读 `skindef.txt` 等 | **未实现** |

### 1.1 `elf`：为什么要"重定向"而不是直接改字节

`.rodata` 里的字符串是定长的，中文通常比英文长，直接覆盖会撞到下一个串。所以做法是：

1. 在文件末尾追加一个新的 `PT_LOAD` 段，把所有译文按 UTF-8 放进去；
2. 找到所有指向旧串的地方，改成指向新串：
   - **内联引用**：`adrp xN, page` + `add xN, xN, #lo12` 这对指令（改 `add` 的立即数）；
   - **重定位引用**：`.rela.dyn` 里 `R_AARCH64_RELATIVE` 的 `r_addend`（8 字节指针）。
3. 程序头不能改 `e_phoff`/`e_phnum`——houdini（x86 模拟器上的 arm 翻译层）会报
   `base+e_phoff invalid`，所以**复用 PT_NOTE 那一项**原地改成新的 PT_LOAD。

### 1.2 `arsc`：为什么只写 `fb2k.xml`

原版 `res/values/strings.xml` 只有十几条（首次启动向导用）。直接在 `values-zh-rCN/` 下
新建一个 `fb2k.xml` 放译文，aapt2 会合并。

**注意**：`values-zh-rCN/strings.xml` 里已经有库自带的中文（`search_menu_title` 等），
重复定义会 `error: resource 'string/xxx' has a conflicting value`，所以写之前要跳过已存在的 key。

### 1.3 `layout`：不止 `android:text`

一开始只扫 `android:text`，漏掉了两个典型：

- 设置页搜索框的 `android:hint="search settings"`
- 电台搜索框的 `android:hint="search for station, country, language"`

现在覆盖 `text` / `hint` / `title` / `summary` / `contentDescription`。

此外，长度小于 3 的字符串会被跳过，导致 `android:text="OK"` 一直没进 PO。
现在阈值是 2。

### 1.4 `smali`：只动 app 自己的包

`const-string` 遍布整个 dex，但只处理 `smali*/com/foobar2000/foobar2000/**`，
避免动到 androidx 的文案。替换要处理转义（`\"` `\n` `\uXXXX`）。

### 1.5 `skin`：`.fbskin` 是改了后缀的 ZIP

里面是 `skindef.txt`（总描述）+ 各分辨率的布局 `.txt`（**都是 UTF-16**）+ PNG。

因为都是 UTF-16，用 grep 搜 ASCII 是搜不到的，必须先解码——这一点在排查"找不到字面量"时
很容易被忽略。

APK 里位置是 `res/raw/black.fbskin` 和 `res/raw/white.fbskin`（**在 `res/raw/` 下，
不在 `res/` 根目录**，第一次做这层时搜错目录，构建报 `skin: 0 files`）。

改法（`fb2kl10n/skin.py`）：

```
遍历 res/**/*.fbskin
  → 读 ZIP，每个 .txt 按 UTF-16LE/BE 解码（保留 BOM 形态）
  → 按 PO 的 skin 条目做子串替换
  → 重新打包（ZIP_STORED，官方文档建议 store 模式）
```

布局里的文本是这样（`Next: ` 是硬编码）：

```
[label]
300,3400,2150,100
left
Next: [font-artist][nextartist] - [font-album][nextalbum]
```

皮肤层没有长度限制——它是纯文本文件，改多长都行。所以 `Next: ` → `下一首: `、
`Not Playing` → `未播放` 都是直接替换。

`res/vO.fbskin` 里还带着一整套浏览树图标：`Folder-Album.png`、`Folder-Artist.png`、
`Folder-All.png`…（见 4.4）。

### 1.6 `display`：只在"显示前"替换

有些文本是运行时算出来的（浏览树的条目名就是），任何字面量替换都碰不到它们。
但它们**最终都要经过 Java 才显示**，所以可以在那一层做替换。

先把字符串分成三种形态，每种对应一个钩子函数：

| 形态 | 特征 | 钩子 | 例子 |
|---|---|---|---|
| **整串** | 原生返回一个完整的英文串 | `l10ntr()` 整串查表 | `Volume`、`Edit Radio URL`、`RESET` |
| **拼接** | 数值/前后缀由原生拼上去，常见"半中半英" | `l10nsub()` 子串替换 | `图片缓存: 336 files`、`0 tracks`、`Status: idle` |
| **数组** | 一次性返回一组标签 | `l10narr()` 逐个映射 | 页面头部按钮 |

> **识别技巧**：一行里已经有中文、剩下英文没翻 → 一定是拼接的。
> 字面量替换只能整句生效，不可能"翻一半"。

#### 目前的九处挂载点

| # | 挂载点 | 形态 | 覆盖 |
|---|---|---|---|
| 1 | `BrowseItem.getTitle()` | 整串 | 浏览树、工具页各行（`Volume`、`White`/`Black`） |
| 2 | `BrowseItem.getSubTitle()` | 拼接 | `0 tracks` → `0 音轨` |
| 3 | `PrefsLibraryNSI.getStatusText()` | 拼接 | 媒体库状态栏（`状态: 空闲`、`240 音轨, 78 专辑`） |
| 4 | `BrowseNSI.headerButtonNames()` 调用点 | 数组 | 页面头部按钮 |
| 5 | 默认包适配器 `ga.a` | 整串 | `RESET` |
| 6 | 默认包适配器 `ha.a` | 整串 | `Edit Radio URL` 等页面标题 |
| 7 | `Fb2kViewPager.onCreateContextMenu()` | 整串 | 长按快捷菜单 |
| 8 | `PrefsReplayGainData.getRowTitle/getRowSubTitle()` | 整串 + 拼接 | 回放增益扫描器（`扫描`/`清除`） |
| 9 | `PrefsAdvanced.makeButtonRow()` 的 `setText` 参数 | 拼接 | `图片缓存: 336 files` |
| 10 | `Ldg;->a()` 里的 `setSingleChoiceItems` 数组 | 整串 | 单选对话框选项（Speex 音质、重采样质量…） |
| 11 | `PrefsAdvanced.setTextVal()` 的 String 参数 | 整串 | 设置行的"当前值"（`较好音质, 94dB 信噪比…`） |

> **同一条文字可能被渲染三遍**：Speex 的音质选项在「弹出框选项」（钩 10）、
> 「页面上当前值」（钩 11）和「行标题」（静态字面量）三个地方各走一条路径。
> 所以遇到"这里翻了那里没翻"，先别怀疑字典，先找**第二条渲染路径**。

#### 插入方式（三种）

**A. getter 返回值**（1、2、3、8）

```smali
invoke-direct {p0, v0, v1}, ...->getTitleN(J)Ljava/lang/String;
move-result-object p0
invoke-static {p0}, ...->l10ntr(Ljava/lang/String;)Ljava/lang/String;   ← 插入
move-result-object p0
return-object p0
```

**B. 调用点返回值**（4、5、6、7、8）——钩 `invoke` 之后的 `move-result-object`：

```smali
invoke-direct {p0}, ...->headerButtonNames()[Ljava/lang/String;
move-result-object v0
invoke-static {v0}, ...->l10narr(...)     ← 插入
move-result-object v0
```

**C. `setText` 的参数**（9）——直接改传进去的寄存器：

```smali
invoke-static {v2}, ...->l10nsub(...)     ← 插入
move-result-object v2
invoke-virtual {v1, v2}, Landroid/widget/TextView;->setText(...)
```

`l10ntr/l10nsub/l10narr` 都由构建脚本生成，内容来自 PO 的
`msgctxt "display"`（整串）和 `msgctxt "replace"`（拼接）两类条目。
原生代码里的英文标识符**一个字都没动**，所以：

- 字段名、皮肤 id、命令名、菜单 id 照常参与比较和查表；
- 只有渲染出来的字符串变了。

> smali 书写注意：这版 apktool 只识别 `.end method`（中间有空格），
> 写成 `.endmethod` 会报 `Error for input '.endmethod': Invalid directive`，
> 而且报错行号指向方法末尾，很容易误判成语法/标签/编码问题。

> **定位方法**：静态分析查不到"文本从哪来"时，用 Frida 钩 `TextView.setText`
> 打印调用栈，一次就能看到确切的类和方法。见 [`frida.md`](frida.md)。

### 1.7 DSP 配置页：界面上没有字面量，字面量在"描述串"里

每个 DSP 的配置页（滑块、开关、两端标签）不是用布局画的，而是由一条**描述 DSL**
在运行时生成。`.so` 里是这样一串东西：

```
slider key=strength unit=" / 10" lo=1 hi=10 label-lo=less label-hi=more
slider key=fade label="fade duration" unit=" ms" lo=200 hi=20000 increment=100 label-lo=short label-hi=long
slider-percent key=volume% label=volume label-lo=quiet label-hi=loud
toggle key=leave-initial label="leave the initial silence period"
```

**为什么之前在 `.so` 里搜 `strength` / `less` / `more` 找到了却没用**：
搜到的 `strength` 是独立的旧字面量（别处用的），页面显示的是 DSL 里的 **`key`**——
因为这条 DSL **没有 `label=`**，解析器就退回显示键名。

#### 翻译规则（重要：`key` 绝对不能动）

| 属性 | 是否可改 | 说明 |
|---|---|---|
| `key=xxx` | ❌ **绝对不能** | 是配置存储的键名，改了设置存不进去 |
| `key-display=xxx` | ❌ 不能 | 指向另一个显示键 |
| `label="..."` | ✅ | 控件标签 |
| `label=xxx`（不带引号） | ✅ | 同上，注意原格式 |
| `label-lo=` / `label-hi=` | ✅ | 滑块两端文字 |
| `unit=" ms"` | ✅ | 数值后缀（`ms`/`dB` 这类保留英文亦可） |

**没有 `label=` 的，自己补一个**：

```
原：  slider key=strength unit=" / 10" lo=1 hi=10 label-lo=less label-hi=more
改：  slider key=strength unit=" / 10" lo=1 hi=10 label-lo=少 label-hi=多 label="强度"
```

`key` 原样保留，只是告诉解析器"别用键名，用这个标签"。

#### 目前覆盖的全部 DSP 描述串（9 条）

| DSP 页 | 关键词 |
|---|---|
| 交叉渐变器 | `fade`、`short`/`long` |
| Meier 交叉反馈 | `strength`、`less`/`more` |
| 静音裁剪 | `minimum silence duration`、`leave the initial silence period`、`silence detection threshold` |
| 播放速率调整 | `tempo` |
| 混响 | `dry time`、`wet time`、`dampness`、`room width`、`room size` |
| 回声 | `delay`、`feedback`、`volume`、`quiet`/`loud` |
| 变调 / 变速 | `Pitch`、`Tempo`、`Playback rate` |

全部走 `elf` 层（描述串比原文长，用重定向，不受长度限制）。

---

## 二、问题记录（按发现顺序）

### 问题 1：`apktool.bat` 失败了也返回 0

`apktool b` 因 aapt2 报错退出时，`.bat` 末尾的 `pause` 让退出码变成 0。构建"成功"，
但产物是**上一次的旧 APK**——于是出现"改了却没生效"的假象。

**修法**：回编后强制检查输出文件是否存在，不存在就抛错。见 `build.py`。

### 问题 2：aapt2 资源冲突

`write_values` 原来用"英文值反查资源名"，`Search` 撞上了库的
`abc_searchview_description_search`，在 `values-zh-rCN` 里重复定义 → aapt2 直接失败。

**修法**：优先用扫描时记录的 `arsc:<key>` 引用；缺失时才回退到文本反查；并且跳过
`values-zh-rCN` 已定义的 key。

### 问题 3：译文被截断成 `控制_`

不是控件宽度不够，是调用点把**字节长度**当立即数传：

```asm
adrp x1, page ; add x1, x1, #lo   ; mov w2, #7 ; br x3
                                     ^^^^^^^^ strlen("Console")
```

**修法**：改掉这个 `movz` 的立即数（`_fix_length_immediate`）。

### 问题 4：长度立即数可能被编译器"提前"

`Image cache: ` 的调用点里，`mov w2, #0xd` 出现在 `adrp` **之前**：

```asm
0x6e1354  mov   w2, #0xd          ← 提前了
0x6e1368  adrp  x1, #0x211000
0x6e136c  add   x1, x1, #0x2e7
```

只往后扫就永远找不到。**修法**：先往后扫 0x20 字节，找不到再往前扫 0x30 字节取最后一个匹配。

### 问题 5：字符串被"内联展开"，指针替换无效

`Status: indexing...` 不是"传指针"，而是被编译器展开成一串指令：

```asm
mov  w9, #0x13            ; 长度 19
adrp x10, ...; add x10,...; ldr q0, [x10]   ; 前 16 字节
mov  w9, #0x2e67          ; "g."   ← 尾部是立即数
movk w9, #0x2e2e, lsl #16 ; ".."
stur w9, [x8, #0xf]       ; 写到偏移 15
str  q0, [x8]             ; 写到偏移 0
```

即 **= 16 字节字面量 + 4 字节立即数**。所以：

- 只能改前 16 字节；
- 尾部永远是 `g...`（`0x2e2e2e67` 小端 = `g . . .`，那个 `g` 是 `indexing` 的最后一个字母，
  编译器为了一次写 4 字节把它重复进来了）；
- 长度 19 也是写死的。

### 问题 6：零引用字符串只能"原地覆盖"

有些串**没有任何 `adrp+add`、也没有重定位**（`Scan`、`Clear`、`Reload from tags`、
`Remote and local` …）。它们是被表/枚举间接使用的。

**修法**：兜底逻辑——若某译文找不到任何引用，且 **不超过原文字节数**，就直接覆盖原字节
（写 `译文 + \0`）。否则放弃。

这条限制很硬：`Scan`（4 字节）放不下 `扫描`（6 字节），所以它只能是英文。

### 问题 7：`.rodata` 扫描把换行当不可打印

库空提示是一条带换行的整串：

```
"Nowhere to search, library is empty.\nPlease add some music first."
```

扫描器遇到 `0x0A` 就截断，得到 `"Nowhere to search, library is empty."`（带句号），
和 PO 里的 key（没句号）永远对不上，**静默不生效**。

**修法**：`rodata_strings` 允许 `\t` 和 `\n`。

### 问题 8：同一个 msgid 出现多次

`Default` 在 `.rodata` 里有 3 个不同地址，scan 生成 3 条同 `msgid` 的条目，
翻译只写进其中一条，另外两条覆盖回去。**修法**：`scan.dedupe()` 按 `(层, msgid)` 合并。

### 问题 9：PO 读了两遍

批处理脚本里 `po.load()` 调了两次：改的是第一批对象，存的是第二批 → **104 条更新全丢**。
（这类 bug 不会报错，只能靠对比译文数量发现。）

### 问题 10：`Edit radio URL` 是"功能键"

把它翻成中文后，**电台书签的编辑页错用了重命名布局**（显示 `Rename:` / `To:` 而不是
`Editing item:`）。二分定位：

```
FB2K_SKIP=layout -> 仍错
FB2K_SKIP=smali  -> 仍错
FB2K_SKIP=elf    -> 正常
FB2K_EXCLUDE='Edit radio URL' -> 正常
```

再试**原地等长替换**（不改指针、不改长度）→ **仍然错**，说明是**内容比较**：
原生代码拿这个串的内容决定走哪个分支。

**结论**：这条必须保持英文。

### 问题 11：原地覆盖只改了第一份副本

兜底逻辑里对每个字符串 `break` 了，只改第一个地址。改成改**全部副本**。

### 问题 12：`(empty)` → `（空）` 用了全角括号

按要求改成英文括号 `(空)`。

### 问题 13："`.so` 里没有" ≠ "不存在"（最重要的教训）

一开始只在 `libfoobar2000.so` 里搜，搜不到就断言"是运行时拼的"。实际上这些串**在 Java 里**：

```
AddURLDialog.smali   "Adding folder:\n" / "Folder added." /
                     "Incorrect user name / password" /
                     "Network share requires user name & password"
```

而 TuneFUSION 那一批（`Searching for TuneFUSION sources`、`USE PASSCODE >>`、`PAIR`、
`Enter TuneFUSION passcode:`）在**布局**里，而且是三个很容易漏掉的文件：

```
tunefusion_discovery.xml       Searching for TuneFUSION sources
                               Use Passcode > >
tunefusion_passcode.xml        Enter TuneFUSION passcode: / Pair
tunefusion_pairing_status.xml  Pairing with / status
```

**正确的搜索顺序**（缺一不可）：

```
.so → 全部 smali（整个 app 包）→ 全部 res/layout*/*.xml → res/values*/ → .fbskin → 才叫不存在
```

另外：**布局文件数量比想象的多**。TuneFUSION 有 7 个布局文件，只 dump 4 个就漏了 3 个页面的文案。
不要凭印象挑几个文件看，要遍历。

### 问题 14：布局里的文本可能在运行时被覆盖

`add_url_dialog.xml` 里按钮写的是 `android:text="Apply"`，但界面显示的是「添加」——
因为 Java 在初始化时把按钮文字换成了自己的 `"Add"`（`const-string "Add"`）。

判断方法：布局里找到候选后，再去 `.so`/`smali` 搜"同一位置的另一个字符串"，两者都在时
**以运行时设置的为准**，布局里的那个翻了也看不到。

### 问题 15：`textAllCaps` —— 源码是 title-case，界面是全大写

这类按钮的**真实字面量是小写形态**，翻译要改小写那个：

| 界面显示 | 源码里的字面量 |
|---|---|
| `START` | `Start`（`benchmark_line_footer.xml`） |
| `USE PASSCODE >>` | `Use Passcode > >` |
| `PAIR` | `Pair` |
| `TEST` | `Test` |
| `END EDITING` | `End editing` |
| `OK` | `OK` / 布局 `OK`（两处都有） |
| `ADD TO PLAYLIST` | `Add to playlist` |

如果按全大写去搜，经常搜不到——这也是"找不到字面量"的常见原因。

**分组标题也一样**（列表里的灰色小标题）：

| 界面显示 | 源码里的字面量 | 在哪 |
|---|---|---|
| `BOOKMARKS` | `Bookmarks` | `elf`（`.so`） |
| `LOCAL NETWORK` | `Local network` | `elf` |
| `MEDIA FOLDERS` | `MEDIA FOLDERS` | `smali`（这个真是全大写） |

`BOOKMARKS` 这条特别容易绕远：我先按全大写搜 `.so` 和 smali 都没有，就以为是运行时生成、
往 `display` 字典里加条目——当然不生效。真正的线索是**隔壁那条已经翻好的**
`Local network`：它在 `elf` 层，说明同一页的分组标题都来自 `.so` 的 title-case 字面量，
于是搜 `Bookmarks` 立刻命中（译文还空着）。

**排查顺序**（省时间的那个）：

```
1. 界面上看到全大写 → 先按 title-case 搜（Bookmarks / Reset / Start）
2. 还是没有 → 看同一页**已经翻好的**相邻条目挂在哪个层，照着搜
3. 全都没有 → 才是运行时（display）
```

### 问题 16：给 native 方法改名 = 启动就崩

想 hook 一个 `native` 方法时，很自然会把原方法改名、再写个同名 Java 包装：

```smali
.method private native headerButtonNamesN()[Ljava/lang/String;   ← 改名
.method private headerButtonNames()[Ljava/lang/String;           ← 包装
```

**结果：App 一打开就崩。**

原因：**JNI 是按方法名绑定的**。`.so` 里导出的符号是

```
Java_com_foobar2000_foobar2000_BrowseNSI_headerButtonNames
```

方法改名后，这个名字对不上任何导出符号 → `UnsatisfiedLinkError`。

**正确做法**：保持 `native` 方法名不动，只改**调用点**：

```smali
invoke-direct {p0}, ...->headerButtonNames()[Ljava/lang/String;   ← 原名
move-result-object v0
invoke-static {v0}, ...->l10narr(...)                            ← 插入
move-result-object v0
```

> 这条比问题 9（`.endmethod`）危险得多：那个是编译失败，这个是**运行时崩**，
> 而且只有真机跑起来才暴露。

### 问题 17：钩错 `move-result-object` 也会崩

给 getter 挂钩子时，如果用"找第一个 `move-result-object`"的正则，会踩这个：

```smali
invoke-direct {p0}, ...->getStatusLines()[Ljava/lang/String;
move-result-object p0        ← 第一个：这是 String[]！
...
invoke-virtual {p1, p2}, ...->join(...)
move-result-object p0        ← 第二个：这才是要处理的 String
return-object p0
```

把 `String[]` 传给只接受 `String` 的方法 → 校验失败 → 崩溃。

**正确做法**：先找 `return-object`，再往回找**同一寄存器**最近的
`move-result-object`：

```python
returns = list(re.finditer(r'return-object (p\d+|v\d+)', body))
ret = returns[-1]
pat = r'\n\s*move-result-object (%s)\b' % ret.group(1)
m = [x for x in re.finditer(pat, body) if x.start() < ret.start()][-1]
```

（实现见 `fb2kl10n/display.py` 的 `_return_value_match`。）

### 问题 18：字面量前面可能粘着二进制垃圾

有些 UI 文案在 `.rodata` 里**前面紧挨着非打印字节、没有 NUL 分界**：

```
No êñ \t þ ... g Â > Ñ D ^ This playlist will be deleted.\nThis removes only...
                     └─┬─┘ └──────────── 真正的文本 ────────────┘
                      垃圾（非打印字节）
```

扫描器只认"从 NUL 开始、到 NUL 结束"的串，于是它看到的是
`'D^This playlist will be deleted...'`，字典里写的是干净版本，**永远对不上**，
工具报 `not found` 就静默跳过了。

这也是"PO 里有译文但界面没变"最常见的原因——不是没翻译，是**没匹配上**。

**解法：后缀匹配兜底**

```python
# 精确匹配失败 → 找"以该文本结尾"的字面量 → 只覆盖它的尾部
for s, vas in by_text.items():
    if len(s) > len(en) and s.endswith(en):
        ...
```

**必须带守卫**，否则会把标识符改坏：

```python
head = s[:len(s) - len(en)]
if head and (head[-1].isalnum() or head[-1] in '_$/'):
    continue          # 'Address' in 'deviceIPAddress' → 拒绝
```

实测这一层只多命中 1 条真正需要的（删除播放列表对话框），却拦下 2 条会改坏
`deviceIPAddress` / `refreshStatus` 的误命中。

### 问题 19：多行文本是"一条长字面量"，不是几句短句

对话框正文常常是**一整条带 `\n` 的字面量**：

```
'This playlist will be deleted.\nThis removes only the playlist, not the songs
 present in the playlist.\n\nContinue?'
```

所以按单句去搜（`'Continue?'`、`'This playlist will be deleted.'`）永远搜不到。
同理，页面的拼接文案也是分开的几条：

```
'Rename playlist:\n'  +  <名字>  +  '\nto:'
```

**排查方法**：拿界面上最独特的一个短片段（`to:`、`Continue?`）去 `.so` 里搜，
再往前/往后找到 NUL，就能拿到完整字面量，然后整条翻译。

### 问题 20：同一句话有多个"变体"，只改一条会剩半句英文

这是出现频率最高的一类问题，共四种形态：

| 变体类型 | 例子 | 处理 |
|---|---|---|
| 尾部字符不同 | `x realtime` / `x realtime\n` / `x realtime @ ` | 逐条翻 |
| 标点不同 | `Download complete` / `Download complete.` | 逐条翻 |
| 大小写不同 | `Import profile`（菜单）/ `Import Profile`（对话框标题） | 逐条翻 |
| **分支常量不同** | `music` / `playlists`（同一个方法的两条分支） | 一起翻 |

典型现场：

```
回放增益结果框：
  149.006x 实时            ← 用了 'x realtime'
  FLAC: 149.006x realtime  ← 用了 'x realtime\n'，没翻
```

**排查方法**：改一条之前，先用片段枚举把所有变体列出来。

```bash
python -m fb2kl10n scan --apk <APK> --like realtime
```

输出带地址、字节数、原文和当前译文，一眼能看出哪条还没翻：

```
4 literals contain 'realtime'
  0x00212057 19  'start_time_realtime'   —
  0x001e037f 10  'x realtime'            x 实时
  0x001fb5f8 11  'x realtime\n'          x 实时
  0x00209cae 13  'x realtime @ '         x 实时 @
```

**分支常量**要另外看一眼源码：`PrefsLibraryAdapter` 里拼"从音乐库移除"那条消息时，
同一个 `StringBuilder` 上半段有 `const-string v0, "music"`、下半段有
`const-string v0, "playlists"`，两个都要翻，否则从播放列表文件夹进入时还是英文。

### 问题 21：拼接文本的空格不能照搬英文

中文词间不需要空格，英文明明需要：

```
英文： look for music in this location.
拼接： '…将不再在此位置查找 '  +  '音乐'  +  '。'
                            ↑ 这里的空格是多余的
```

判断规则：

| 片段后面接什么 | 留空格？ |
|---|---|
| 中文字 / 中文标点 | ✗ 不留 |
| 英文 / 数字 / URL | ✓ 留一个（`下载: `、`来自: `） |

smali 层和 skin 层都没有长度限制，所以拼接片段的空格可以随时调；只有 `elf` 层的
槽位是硬的（见问题 3、问题 6）。

### 问题 22：字符串同时是数据又是键

有些串既用于显示，又被当作查表键传给别的代码。翻了之后显示正常，但查表失败，
表现为**某个功能项凭空消失**，没有任何报错。

实例：播放页长按封面菜单的第一项「显示 xx 完整尺寸」，由
`PlaybackMenu.setupAA` 拼出：

```java
if (Utility.canShowCurrentCover(typeName))        // native，用英文名查自己的表
    menu.add("Show " + typeName.toLowerCase() + " full-size");
```

`Front Cover` / `Back Cover` / `Artist` / `Disc` / `Icon` 这五个名字翻成中文后，
`canShowCurrentCover` 查不到，返回 false，那一项就不再添加。

处理方式：**名字保持英文，改在拼好之后翻译整句**，用运行时字典（`display`）覆盖
`Show front cover full-size` 等五条。

判定方法：某个菜单项 / 选项突然消失，且它对应的文字刚被翻译过，就怀疑这条。

### 问题 23：菜单项在同一个方法里分批填充，钩子可能漏

封面菜单的所有项都在 `PlaybackMenu.setupAA` 里加（先加「显示…」，再循环加类型单选），
但 `l10nmenu` 原本挂在 `Fb2kViewPager.onCreateContextMenu` 的 `return-void` 前——
那个方法有多个分支，封面菜单并不经过挂了钩子的那条，于是整张菜单没人处理。

处理方式：把 `l10nmenu` 也插到 `setupAA` 自己的 `return-void` 前，让「谁构建谁负责翻译」。

教训：钩子挂在"外层回调"上时，要确认目标菜单确实走那条分支；否则挂到**构建菜单的那个方法**里更保险。

### 问题 24：给方法插指令时，`move-result-object` 必须紧跟调用

往 smali 里插 `invoke-static` 时，如果插在 `toString()` 与 `move-result-object` 之间：

```smali
invoke-virtual {v0}, StringBuilder->toString()
invoke-static {v0}, BrowseItem->l10ntr(...)   ← 插在这里
move-result-object v0                          ← 拿不到结果
```

校验器会拒绝，表现为**一打开那个菜单就闪退**（`屡次停止运行`）。正确顺序是
`invoke → move-result-object → 自己的调用 → move-result-object`。

---

---

## 三、无法直接翻译的类别

判断一个串能不能翻，本质上问一句：**它在二进制里是不是一个独立的、可替换的字面量？**

| 类别 | 特征 | 例子 | 能不能翻 |
|---|---|---|---|
| A. 独立字面量 | `.rodata` 里能找到，有引用 | `Media Library`、`Settings` | ✅ 直接翻 |
| B. 零引用字面量 | 找得到，但无引用 | `Scan`、`Remote only` | ⚠️ 只能原地改，**译文 ≤ 原文字节数** |
| C. 内联立即数 | 尾部/长度写在指令里 | `Status: indexing...` | ❌ 只能改前半段，后半段是机器码 |
| D. 不存在 | 任何层都搜不到 | `Shuffle All Tracks`、`Volume` | ❌ 运行时生成或标识符 |

D 类再细分三种成因：

1. **标签字段名被 capitalize**：`album` → `Album`。字段名是媒体库的查询键，不能翻；
2. **标识符大写化**：`volume` → `Volume`、`white` → `White`。值是 id，翻了会破坏功能；
3. **运行时拼接**：`Album Artist / Album` = `capitalize(album artist) + " / " + capitalize(album)`。

### 问题 25：搜索页分类标题里的字段名

搜索页的分组标题形如：

```
最佳匹配: ALBUM
所有匹配: TITLE
```

前缀 `Top matches for: ` / `All matches for: ` 是 `.so` 里的字面量，可以直接翻（现译
`最佳匹配: ` / `所有匹配: `）。**后面的字段名改不动**，保留了英文。

搜索支持的字段（实测，共九项）：

```
title  artist  album  album artist  composer  conductor  soloists  orchestra  chorus
```

排查过程与本项目其它 D 类问题不同的地方在于：两条最直觉的路都不通。

| 尝试 | 做法 | 结果 |
|---|---|---|
| 翻全大写字面量 | `.so` 里有 `ALBUM`、`TITLE`、`ARTIST`、`ALBUM ARTIST`、`COMPOSER`，逐个改成中文 | 界面无变化 |
| 翻首字母大写字面量 | `Album`、`Title`、`Artist`、`Album Artist`、`Composer`、`Conductor`、`Chorus` | 界面无变化，且这些串在属性页等处另有用途，已撤回 |
| Frida 钩 `TextView.setText` | 见 [frida.md](frida.md) | 零命中，说明是原生绘制 |
| 反汇编 `Top matches for: ` 的引用点 | 前缀由 16 字节 `ldr q0` 内联拷贝 + 一个空格拼成，长度固定写成 17；字段名来自另一处计算 | 确认字段名不是字面量 |

反汇编片段（前缀部分）：

```asm
adrp x9, #0x211000
add  x9, x9, #0x239        ; x9 = "Top matches for: "
ldr  q0, [x9]              ; 拷 16 字节
strh w9, [x8, #0x10]       ; 末尾补空格与 NUL
mov  w9, #0x11             ; 长度 17
str  q0, [x8]
```

结论：字段名由原生代码按**字段 ID** 生成，二进制里没有对应字面量，也没有经过 Java 文本接口。
要翻只能定位原生的「字段 ID → 名称」映射表，属于 Ghidra 级工作，暂不处理。

`Soloists` 与 `Orchestra` 连字面量都不存在（只有 `(Unknown Soloists)` 这类占位串），
进一步说明名称来自原生内部表。

### 问题 26：同一字面量服务两个界面，渲染路径不同
设置页有一行状态：`Image cache: 178 files, 73.3 MB`，控制台也会打一行
`Image cache: 68 files, 4.28 MB`。两处的文本来自**同一个字面量** `'Image cache: '`
（`0x2112e7`，2 个引用），并不存在"控制台专用副本"。

差别在渲染路径：

| 界面 | 路径 | 能否运行时替换 |
|---|---|---|
| 设置页那一行 | 原生拼好字符串后交给 Java `TextView.setText` | ✅ 走 `replace` 规则 |
| 控制台 | 原生直接输出日志，不经过 Java | ❌ |

所以：

- 改 `.so` 里的 `'Image cache: '` → **两处同时变中文**（控制台也跟着变）；
- 删掉这条译文 → 两处同时变回英文；
- 用 `replace` 规则 `'Image cache: ' → '图片缓存: '` → 只有设置页变中文，控制台保持英文。

**这就是问题 1.6 的另一种形态**：同一个串被两条不同路径消费，静态层和运行时层能覆盖的范围不同。
判断"某处翻了/没翻"之前，先确认这两处是不是同一个字面量，否则很容易修好一个、弄坏另一个。

### 问题 27：单个单词可能是命令标识符——`Browse`

症状：媒体服务器（以及任何 UPnP/SMB 来源）点进去永远是「空文件夹」，而官方版正常。
构建时跳过 `elf` 层就恢复正常。

用二分法逐条排除，最终定位到一条：

```
elf  'Browse'  ->  '浏览'      ← 就是它
```

单独只翻这一条 → 复现；其余全翻、独留这一条 → 正常。

原因：`Browse` 除了是界面标题，还是**浏览动作的标识符**。UPnP 客户端内部按这个名字
vtable 分派"浏览容器"的动作，翻掉之后分派落空，于是返回空列表——不报错，只是没有内容。

处理方式：`.so` 里保持英文，改用 `display` 层（界面标题照样显示「浏览」）：

```
elf      'Browse'  ->  ''        （不动二进制）
display  'Browse'  ->  '浏览'    （显示时替换）
```

判据与问题 22 相同，但更隐蔽：**界面显示正常，只是某个功能静默失效**。这类问题靠翻界面
是发现不了的，只能靠"对照官方版的行为差异"来发现。

单个英文词的高风险候选（都在 `elf` 层翻译过，暂未发现问题）：`Play`、`Stop`、`Next`、
`Previous`、`Random`、`Repeat`、`Library`、`Playlists`、`Album`、`Track`。若哪天某个
功能突然"没内容"或"点不动"，优先怀疑它们，用同样办法逐条排除。

### 问题 28：字符串被当成立即数逐字节搬进缓冲

有些提示不是"传指针"，而是把字面量的字节**直接内联成指令**，再拷进固定大小的栈缓冲：

```asm
adrp x10, #0x211000
add  x10, x10, #0x22c
ldr  x10, [x10]        ; 取前 8 字节当数据
mov  w9, #0x6465       ; 'e','d'
movk w9, #0xa3a, lsl16 ; ':' '\n'
strb wzr, [x8, #0xc]   ; 缓冲[12] = 0
str  x10, [x8]         ; 缓冲[0..8) = 前 8 字节
```

这是 `Bookmarked:\n` 的生成代码。特点是：

- 指针被重定向到新译文后，`ldr` 取到的是**译文的前 8 字节**；
- 后 4 字节仍由 `mov/movk` 的立即数决定，还是原来的 `ed:`。

结果就是半中半英：

```
已添__ed:      ← 前 8 字节是「已添加」，后 4 字节还是老数据
```

**2026-12 实验（最终结论：可以翻，但译文必须正好 12 字节）**：

| 步 | 做法 | 结果 |
|---|---|---|
| 1 | 只重定向指针，译文用「已加入书签」 | `已添__ed:` 半中半英 |
| 2 | 加 `INLINE_TAIL` 改写 `mov/movk`，译文用「书签」 | 只剩「书签」，冒号换行被截 |
| 3 | 译文取正好 12 字节、无 NUL：`已添加: \n` | 正常显示，换行也保留 |

第 2 步失败的原因：译文只有 6 字节，`ldr` 取的 8 字节里有两个 NUL，提前终止了
C 字符串。第 3 步的 12 字节整段是连续字节流，第 8 字节切在「加」的中间也没关系，
后 4 字节由立即数补齐即可：

```
已添加: \n          = 12 字节
[0..8)            [8..12)
前 8 字节走指针     后 4 字节走 mov/movk
```

`INLINE_TAIL` 只记原文的尾部 4 字节，新尾部由译文 `[8:12]` 自动算出；译文长度
不等于 12 就跳过并打印警告，不会静默错位。

判据：**改动后出现"半中半英、后半截是原文字符"**，就是撞上了这类内联搬运。
处理方式：译文压到正好 12 字节（`已添加: \n` 里那个空格是补位用的，放在换行前，
第二行不会有前导空格）。


### 问题 29：上游重新混淆，按名字挂钩子会静默失效

2.26.4 构建时日志里有两行不对：

```
dialog:  0 hook      （2.26.3 是 1）
slider2: 0 hook      （2.26.3 是 1）
```

原因是 R8 每次发版都会重命名默认包里的混淆类：

| 2.26.3 | 2.26.4 | 作用 |
|---|---|---|
| `dg.smali` | `eg.smali` | 单选对话框的选项文字（`check-cast p1, [Ljava/lang/CharSequence;` 之后交 `setSingleChoiceItems`）|
| `ag.smali` | `bg.smali` | 滑块对话框的数值文字（`SeekBar$OnSeekBarChangeListener` + 合成的 `SeekBar`/`TextView` 字段）|

按文件名找类，找不到就直接 `return 0`——**构建成功、签名正常，只是那两个钩子没挂上**。

**修法**：不再写死文件名，改成按被挂钩的方法里的固定特征定位
（`display._find_smali_by` + 类描述符从 `.class` 行取），插入代码里的 `Leg;`/`Lbg;`
也跟着检测结果走。2.26.3 与 2.26.4 都回归验证过钩子数恢复为 1。

**教训**：升级上游版本后，先对比两版构建日志里的钩子数量；某个 `0 hook` 往往不是
不需要，而是找不到目标类了。名字会变，代码形状（调用的方法、字段类型）不变。

### 问题 30：设置行的文字会被“重画”，钩在创建方法上不够

设置页「图像缓存: 406 文件, 143 MB」这一行，初次由 `PrefsAdvanced.makeButtonRow` 创建并
`setText`——那条调用套了 `l10nsub`，所以显示是「406 文件」。点「清除」之后变成：

```
图像缓存: 0 files, 0 B
```

原因：点击回调 `lambda$makeButtonRow$8` 又调了一次 `buttonStatus()`，把新串 `setText` 回同一个
TextView，而这条路不经过 `makeButtonRow`。前缀「图像缓存: 」是 `.so` 里静态翻好的所以仍是中文；
`" files"` 只靠显示层的 `replace` 规则，没挂钩子就露出英文。

同类的「动作后刷新」方法还有 `buttonAction`、`toggleItem`、`makeFilePickerRow`、
`lambda$makeFilePickerRow$10`，它们的 `setText` 参数都是 String（`buttonStatus` / `buttonDetail` /
`Long.toString` / `stringGet` 的结果）。

修法：`display.apply_status_text_hooks` 把这些方法里的每一个 `TextView.setText` 参数都套上
`l10nsub`（2.26.5 上共 9 处），日志里多一行 `status: 9 hook`。

**教训**：带按钮 / 开关的设置行，除了创建时的文本，还要看**操作之后重画文本的那条路径**；
只钩创建方法，静态文本正确，刷新后却又回到英文。

---

## 六、发布流程里的坑

### 发布 1：草稿转正时 tag 可能没绑上

如果 Release 对象是在**没有 tag 的状态下创建**的（比如先建草稿、后来才补 tag，中间还删过重建），
转正时 GitHub 会给它一个 `untagged-…` 身份：

```
https://github.com/<owner>/<repo>/releases/tag/untagged-044d0cc216ba3cc67b3d
```

后果很隐蔽：

| 视角 | 现象 |
|---|---|
| 仓库所有者（已登录）| Release 正常显示，还能看到下载数 |
| 未登录 / InPrivate | **这个 Release 根本不出现** |

而且列表顺序也会乱——所有者的视图里它可能压在更新的版本上面。

**判据**：`gh release edit` 的返回链接里出现 `untagged-` 就是它。

**修法**：转回草稿再转正一次，让它重新绑定 tag：

```bash
gh release edit v2.26.3-r2 --draft=true
gh release edit v2.26.3-r2 --draft=false
```

转正后链接会变成正常的 `/releases/tag/v2.26.3-r2`，下载计数保留。

**预防**：先把 tag 推到远端，再触发构建。这样 Release 一出生就带着 tag，不会出现
untagged 状态。

---

## 四、未解决的问题清单

按"卡住的原因"分组，便于以后逐个攻。

### 4.1 标识符大写化（D-2）——已用 `display` 层解决

| 界面 | 显示 | 实际来源 | 为什么不动 |
|---|---|---|---|
| 工具 → 播放控制 | `Volume` | 播放控制类型名（`volume`） | 是 id，翻了对不上控件 |
| 选择皮肤 | `White` / `Black` | 皮肤 id（`white`/`black`，见 `Utility.smali`） | 翻了破坏皮肤加载 |

**2026-12 实验（结论：静态确实做不到）**：把 `Volume` / `Album` / `Title` / `Composer`
从 `display` 字典里摘掉、改成 `elf` 静态翻译，重新构建后：

- 浏览页的 `Composer` **退回英文**；
- 工具页的 `Volume` **退回英文**；
- 其余条目（`流派`/`风格`/`停止`/`播放`…）不受影响。

说明界面上这几个字**不是从 `.so` 里那些同名子面量来的**，而是运行时把 ID
（`composer` / `volume`）大写化得到的；`.so` 里的同名子面量另有用途（标签查询键等），
改了字节界面也不会变，反而可能破坏查询。

所以这几个**只能**在显示层替换——那不是"没找到"，是"根本不是那个字符串"。

**结论**：这两类是**标识符**，原生侧必须保持英文；界面上的中文由
`BrowseItem.getTitle()` 的字典给出（`Volume`→`音量`、`White`→`白色`、`Black`→`黑色`），
功能完全正常。下面是当初排除法留下的记录，保留备查。

`Volume` 的排查范围（已全部排除）：`.so`（5 份副本，引用 + 原地覆盖都试过）、
smali（不区分大小写搜 `volume`，只命中 androidx 的 `ParcelableVolumeInfo`）、
`res/layout*/`、皮肤布局 txt（33 个控件节，没有 volume）、`config.sqlite`、`pm clear` 后重测。

实测证据：

- 工具页其他播放控制项（`Stop`/`Pause`/`Play`…）都能翻，只有 `Volume` 不行；
- `.rodata` 里 `Volume` 有 5 份，只有 1 份有引用；改引用 + 原地覆盖全部 4 份无引用副本，
  **界面无变化**；
- `config.sqlite` 里没有 `Volume` 字样（排除"存进配置"）；
- `pm clear` 后依旧（排除缓存）；
- 皮肤名：把 `skindef.txt` 的 `name: White Skin` 改成 `CESHI PIFU`，选择页仍显示 `White`
  → **不是从 skindef 读的**。

### 4.2 内联立即数（C）——已绕开

| 界面 | 显示 | 曾经的卡点 |
|---|---|---|
| 媒体库 → 状态 | `Status: idle` | `idle` 是立即数；前 8 字节可替换，后 4 字节 `idle` 写死 |
| 媒体库 → 状态 | `Status: indexing...` | 前 16 字节可替换，尾部 `g...` 写死；长度 19 写死 |

**现在的做法**：不再碰机器码，改成在 `PrefsLibraryNSI.getStatusText()` 上做子串替换：

```
Status:  → 状态:
idle     → 空闲
indexing → 索引中
```

一次性解决全部状态形态（`idle` / `indexing` / 未来新增的），也不需要动长度立即数。

### 4.3 零引用 + 长度不够（B）——已绕开

| 界面 | 原文 | 字节 | 译文 | 原地覆盖 | 现在 |
|---|---|---|---|---|---|
| 回放增益扫描 | `Scan` | 4 | `扫描`(6) | ❌ 塞不下 | ✅ `getRowTitle` 钩子 |
| 回放增益扫描 | `Clear` | 5 | `清除`(6) | ❌ 塞不下 | ✅ 同上 |
| 回放增益扫描 | `Save to tags` | 12 | `保存标签`(12) | ✅ | ✅ |
| 回放增益扫描 | `Reload from tags` | 16 | `从标签重载`(15) | ✅ | ✅ |
| 更多设置 → 图片缓存 | `None` | 4 | `无`(3) | ✅ | ✅（**这种就该用原地覆盖**） |
| 重采样 (Speex) → 音质 | `Best quality, 129dB SNR, 97% BW.` | 32 | 缩写后 23 | ✅ | ✅ **缩短译文就能塞下** |

> **零引用 ≠ 不显示**。Speex 的音质选项在文件里找不到任何静态引用
> （`adrp+add` 0、`R_AARCH64_RELATIVE` 0、绝对地址 0），但界面确实用的是这些字面量——
> 所以它们是**靠原地覆盖**改的，前提是**译文必须 ≤ 原文字节数**。
>
> 做法：先把译文压到预算内，再靠缩写对齐 PC 版的措辞：
>
> ```
> 'Best quality, 129dB SNR, 97% BW.'   32 字节
> '最佳,129dB,97% 带宽'                 23 字节   ✅
> '101dB SNR, 92% BW.'                 18 字节
> '101dB,92% 带宽'                     16 字节   ✅
> ```
>
> 教训：**先算字节预算，再想措辞**。第一版译文写全（`最佳音质,129dB 信噪比,97% 带宽`）
> 超长，静态层会静默跳过，界面毫无变化，很容易误判成"零引用不可达"。

> 判断标准：**能塞下就走原地覆盖（零成本），塞不下就上钩子**。
> `None` 是塞得下的典型，直接改字节即可，不必引入运行时逻辑。

还差的：

- ~~`78 albums need scanning.`~~ **已解决**（静态）。它是「数字 + 片段」拼的，片段本身是字面量：

  ```
  ' albums need scanning.\n'                              23 字节
  ' single tracks need scanning.\n'                       30 字节
  '1 album already has ReplayGain information.\n'         44 字节
  '1 single track already has ReplayGain information.\n'   51 字节
  ```

  译文只要 ≤ 原长度（`' 专辑需要扫描。\n'` 正好 23），静态原地覆盖即可。
  之前用运行时 replace 规则没生效，是因为**那条路径不经过任何 Java 钩子**——
  页面文本由原生直接绘制；而片段本身是字面量，静态反而更直接。

### 4.4 运行时拼接（D-3）——已用 `display` 层解决

| 界面 | 显示 | 说明 |
|---|---|---|
| 浏览页 | `Album Artist / Album`、`Album`、`Title`、`Composer`、`Genre`、`Style` | 字段名 capitalize |
| 浏览页 | `Shuffle All Tracks` / `Shuffle All Albums` | 老版本是字面量（见下），新版没有 |
| 浏览页 | `Advanced Search` | 任何层都搜不到 |
| Advanced Search 内 | `Artist / Album`、`Album by Release`、`Compilation`、`Bits`、`Conductor`、`Chorus`、`Orchestra`、`Soloists`、`Instrument`、`Period`、`Type`、`Year` … | 同上 |

**解决办法**：不动原生字符串，改在 `BrowseItem.getTitle()` 显示前查表替换（见 1.6）。
PO 里对应条目的 `msgctxt` 是 `display`，构建时自动生成字典方法并挂钩。

实测效果：整屏变中文，分组行为、tag 查询、Advanced Search 全部正常。

证据：

- 2.26.3 与 2.25.6 汉化版的 `.so` 里**都没有** `Shuffle All Tracks` / `Advanced Search`；
- 2.25.6 汉化版的 `.so` 有 221 条中文，**没有一条**是浏览页的；
- 小写字段名（`album`/`artist`/`genre`/`style`/`bits`/`orchestra`…）都在，且被大量引用
  （查标签用），不能翻。

**新线索（留给 Ghidra）**：`.so` 里有 C++ 类名 `browseTreeItem_folder`、`itemFolder`、
`browseTreeItem_*`，以及一整套**图标名**：

```
Folder-Album  Folder-Albums  Folder-Artist  Folder-Bits  Folder-Chorus
Folder-Compilation  Folder-Composer  Folder-Genre  Folder-Instrument
Folder-Network  Folder-Orchestra  Folder-Period  Folder-Playlist
Folder-Rating  Folder-Shuffle  Folder-Style  Folder-Title  Folder-Type
Folder-UPnP  Folder-Year  Folder-All
```

**已经定位到那段代码**（2.26.3，文件偏移 0x62da00–0x62df00 附近）：是一个**按索引分派的
switch**，每个分支把该条目的图标名装进 `x1` 然后跳到公共块：

```asm
0x62de18  adrp x1, #0x1e4000
0x62de1c  add  x1, x1, #0x33        ; "Folder-Shuffle"
0x62de20  b    #0x62dd7c
0x62de24  adrp x1, #0x1e1000
0x62de28  add  x1, x1, #0xa9e       ; "Folder-All"
0x62de2c  b    #0x62dd7c
...
0x62de30  mov  w10, #3
0x62de34  b    #0x62da1c
```

也就是说：**浏览树是一个"索引 → 字段/图标"的枚举**，图标是字面量（`Folder-<Id>`），
**显示名由同一个 id 算出来**（大写化或拼接）。找到那一处"取名字"的分支，就能确定
`Shuffle All Tracks` 到底是拼出来的还是查表来的。

老版本（1.x 时代）的截图里 `随机播放所有曲目` 是中文的——说明**那个版本**里它是字面量，
新版重构掉了。

### 4.5 完全找不到字面量

| 界面 | 文本 | 查过的位置 | 现状 |
|---|---|---|---|
| 添加网络位置 | `Unauthorized (401)` | `.so` | ❌ 服务器返回的 HTTP 状态文本，不是字面量 |

**`RESET` 已解决**（曾经查遍 `.so`/`.data`/smali/布局/values/皮肤都没找到）：
它来自原生数组 `BrowseNSI.headerButtonNames()`，**根本不在字符串表里**。
用 Frida 钩 `setText` 拿到调用栈：

```
TextView.setText
  at ga.a(...)                        ← 按钮适配器
  at c1.getView(...)
  at FixedListView.onAttachedToWindow(...)
```

`ga.a` 从字段 `Lga;->b:Ljava/lang/String` 取标签直接 `setText`，
所以在取字段之后插一层字典就能翻（见 1.6 的挂载点 5、6）。
顺带发现**实际字符串是 `Reset`（title-case）**，界面上的 `RESET` 是按钮
`textAllCaps` 渲染的——只往字典里加 `RESET` 是没用的。

**已经解决的**（记录一下当时的误判）：

| 曾经以为"找不到" | 实际位置 |
|---|---|
| `Adding folder:\n` / `Folder added.` / `Incorrect user name / password` / `Network share requires user name & password` | `AddURLDialog.smali` |
| `Searching for TuneFUSION sources` / `Use Passcode > >` | `tunefusion_discovery.xml` |
| `Enter TuneFUSION passcode:` / `Pair` | `tunefusion_passcode.xml` |
| `Pairing with` / `status` | `tunefusion_pairing_status.xml` |

DSP 的 `RESET`：均衡器那个能翻，是因为它走 Java 的 `Reset`；其他 DSP 页是原生的。
小写 `reset` 在 `.so` 里存在（1 个引用）且已改成「重置」，但 DSP 页没变——说明不是它。

### 4.6 其它

| 问题 | 现状 |
|---|---|
| 更多设置里各弹窗的单选框选项 + `OK` | `OK` 有三处来源：布局 `android:text="OK"`（已翻）、smali `const-string "OK"`（已翻）、`android.R.string.ok`（**系统字符串**，跟设备语言走，简中系统上本来就是「确定」）。单选项文字部分还没系统排查 |
| `Edit radio URL` 标题 | 见问题 10，必须保持英文。注意有两个变体：菜单项 `Edit radio URL`（小写 r）和页面标题 `Edit Radio URL`（大写 R），后者是命令名渲染的 |
| 控制台日志 | `Monitoring: …`、`Media library: scan beginning` 等是日志格式串，属诊断信息，一般保留英文 |
| 搜索页分类标题的字段名 | 前缀已翻（`最佳匹配: ` / `所有匹配: `），字段名 `ALBUM` / `TITLE` / … 由原生按字段 ID 生成，两条字面量路线都不通，详见问题 25 |

---

## 五、判断流程

```
1. 在 .so 里能搜到整条字面量吗？
   ├─ 能 → 它进 PO 了吗？译文非空吗？
   │        ├─ 是 → 有引用吗？
   │        │        ├─ 有 → 应该已生效；检查长度立即数、是否被别处覆盖
   │        │        └─ 无 → 只能原地改：译文必须 ≤ 原文字节数
   │        └─ 否 → 补进 PO 再构建
   └─ 不能 → 继续往下找，**不要就此下结论**：
             smali（整个 app 包）→ 所有 res/layout*/*.xml → res/values*/
             → .fbskin 里的 txt
             ├─ 在布局里 → 注意 textAllCaps（搜 title-case 而不是全大写）、
             │              注意运行时可能被 Java 覆盖（问题 14）
             ├─ 在 smali 里 → 加 smali 条目即可（dex 不受长度限制）
             └─ 都没有 → 字段名 / 标识符 / 拼接（见第三节 D 类）
                        不过别急着写"无解"：如果它最终要经过某个 Java getter
                        才显示，可以挂到 `display` 层（见 1.6）在显示前替换

2. 还是找不到？——上运行时（见 frida.md）
   ├─ 钩 TextView.setText，按关键词（"Reset" / " files"）过滤
   ├─ 拿到调用栈 → 第一层非 android.* 的帧就是设置文字的代码
   ├─ 整串 → l10ntr；带数字/半中半英 → l10nsub；数组 → l10narr
   └─ 改**调用点**，永远不要给 native 方法改名（问题 16）
```

> 三个高频误判，先自查：
> 1. **大小写**：界面 `RESET`，源码是 `Reset`（`textAllCaps`，问题 15）；
> 2. **半中半英**：说明是拼接串，整串查表永远匹配不到；
> 3. **"翻译没生效" vs "规则没挂上"**：`replace` 规则加了但没挂载点，等于没加——
>    每次加规则都要能说出它经由哪个钩子生效。

### 覆盖率报告：一次列出所有"漏掉的界面文本"

```bash
python -m fb2kl10n verify build/xxx.apk
```

除了签名和译文宽度，它现在还会列出**「PO 里有条目、译文为空、但资源里确实会出现」**
的字符串——这正是"界面明明是英文，PO 里却有条目"的那一类：

```
13 entries exist in the resources but have no translation:
  layout   'Tap to choose a foobar2000 button'
  layout   'Tap to choose a foobar2000 widget'
```

只查 `layout` 和 `skin` 两层，并自动滤掉设计期占位文本（`Label`、`Item`、
`00:00`、`<Old name>`、`N tracks, XX:XX`）。

> `elf` 和 `smali` 故意不查：`.so` 里 3400 条候选绝大多数是 ffmpeg 内部、SQL、
> C++ 符号名，smali 里混着日志和配置键，一列就是几千条噪声。这两层用
> `scan` 收进 PO 时人工过一遍更有效。

`work-l10n/missing_ui.py`（旧脚本）也能做类似的事，但已经被 `verify` 取代。

已知的结构规律：

| 类型 | 在哪 | 例子 |
|---|---|---|
| 点按钮弹出的提示、对话框标题 | **smali**（Java） | `Folder added.`、`Station Details` |
| 页面上的固定文字、按钮 | **res/layout** | `USE PASSCODE >>`、`Enter TuneFUSION passcode:` |
| 原生层提示 | `.so` | `Folder inaccessible: `、`Testing: ` |
| 日志/调试（**可不翻**） | smali 的 `MainActivity`/`MainService`/`Utility` | `audio focus event: `、`Could not acquire wake lock` |

`.so` 那部分的候选有 7000+ 条（大量是 SQL、编解码器、路径），噪声很大，主要看 smali 和布局两份。

### 调试方法（曾经用的开关已移除）

排查过程中临时加过一组环境变量开关（`FB2K_SKIP` / `FB2K_EXCLUDE` /
`FB2K_FORCE_INPLACE` / `FB2K_NO_INPLACE` / `FB2K_NO_LENFIX`），用来逐层二分定位
"改了没生效"的字符串。问题定位完之后这些开关已经从代码里删掉了，需要时按下面的思路复现：

```python
# 二分：先整层跳过，看现象是否消失
#   elf     -> 注释掉 build() 里的 repack_elf(...)
#   layout  -> 注释掉 apply_layouts(...)
#   smali   -> 注释掉 apply_smali(...)
#   display -> 注释掉 display.apply_display(...)
# 再在层内逐条排除：把可疑 msgid 的 msgstr 清空后重建
```

典型用法（怀疑某条字符串改坏了功能）：

1. 跳过 `elf` 层 → 现象消失，说明问题在 elf；
2. 清空那条的译文 → 现象消失，就锁定到具体字符串；
3. 记进 `po/README.md` 的"功能键"表，保持英文。

---

## 六、以后可以继续的方向

1. **Ghidra 找浏览树构造函数**——一次可能解决 `Shuffle All Tracks` / `Shuffle All Albums` /
   `Advanced Search` 三个。已知线索：`.so` 里有 `browseTreeItem_folder`、
   `browseTreeItem_*` 这类 C++ 类名，以及 `Folder-Album`、`Folder-Artist`、`Folder-Shuffle`
   这套**图标名**（说明树条目是"名字 + 图标名"成对定义的，名字那半是运行时算的）；
2. **Ghidra 找 DSP 页的 RESET 按钮**——所有静态位置已排除（`.so` / `.data` / smali / 布局 /
   values / 皮肤布局），只能从页面构造代码入手；
3. **`%d album(s)` 复数模板**——回放增益扫描器顶部那两行统计还没定位；
4. **`skin` 层**：`.fbskin` 里 `skindef.txt` 是 UTF-16，如果要支持改皮肤名，得在构建时
   解包—改—重打包（注意：选择页显示的**不是** skindef 里的名字，是皮肤 id 大写化，
   所以改了也没用，见 4.1）；
5. **把 `missing_ui.py` 收进仓库**，做成 `python -m fb2kl10n report`，升级版本后先跑一遍
   看新增了哪些未翻译的界面文本。
