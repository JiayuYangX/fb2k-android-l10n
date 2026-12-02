# 字符串从哪来、怎么翻、哪里翻不了

这份文档记录两件事：

1. **提取与翻译的机制**——每条字符串是怎么被找到、被替换的；
2. **踩过的坑和翻不了的东西**——以及为什么翻不了。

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

还有一个坑：**长度 < 3 的字符串被跳过**，导致 `android:text="OK"` 一直没进 PO。
现在阈值是 2。

### 1.4 `smali`：只动 app 自己的包

`const-string` 遍布整个 dex，但只处理 `smali*/com/foobar2000/foobar2000/**`，
避免动到 androidx 的文案。替换要处理转义（`\"` `\n` `\uXXXX`）。

### 1.5 `skin`：还没做`.fbskin` 是改了后缀的 ZIP，里面是 `skindef.txt`（**UTF-16**）+ 各分辨率的布局 `.txt`
（**也是 UTF-16**）+ PNG。目前没做替换（见"未解决"里的皮肤名）。

因为都是 UTF-16，用 grep 搜 ASCII 是搜不到的，必须先解码——这一点在排查"找不到字面量"时
很容易被忽略。

皮肤布局里长这样（节选）：

```
[rectangle] background
[albumart] ...
[label] [font-info]Not Playing      ← 皮肤里也有硬编码文本
[position] / [currentposition] / [length]
[button] ...
```

`res/vO.fbskin` 里还带着一整套浏览树图标：`Folder-Album.png`、`Folder-Artist.png`、
`Folder-All.png`…（见 4.4）。

### 1.6 `display`：只在"显示前"替换

有些文本是运行时算出来的（浏览树的条目名就是），任何字面量替换都碰不到它们。
但它们**最终都要经过 Java 的 getter 才显示**，所以可以在那一层做替换：

```smali
.method public getTitle()Ljava/lang/String;
    iget-wide v0, p0, ...->mNativeObj:J
    invoke-direct {p0, v0, v1}, ...->getTitleN(J)Ljava/lang/String;
    move-result-object p0
    invoke-static {p0}, ...->l10ntr(Ljava/lang/String;)Ljava/lang/String;   ← 插入
    move-result-object p0
    return-object p0
.end method
```

`l10ntr()` 由构建脚本生成（一串 `equals` → 返回译文），内容来自 PO 里
`msgctxt "display"` 的条目。原生代码里的英文标识符**一个字都没动**，所以：

- 字段名、皮肤 id、命令名照常参与比较和查表；
- 只有渲染出来的字符串变了。

目前挂在 `BrowseItem.getTitle()` 上，解决的就是浏览树那一屏（含 Advanced Search 的 12 项）。

> **写 smali 的坑**：这版 apktool 只认 `.end method`（中间有空格），
> 写成 `.endmethod` 会报 `Error for input '.endmethod': Invalid directive`，
> 而且报错行号指向方法末尾，很容易误判成语法/标签/编码问题。

---

## 二、踩过的坑（按发现顺序）

### 坑 1：`apktool.bat` 失败了也返回 0

`apktool b` 因 aapt2 报错退出时，`.bat` 末尾的 `pause` 让退出码变成 0。构建"成功"，
但产物是**上一次的旧 APK**——于是出现"改了却没生效"的假象。

**修法**：回编后强制检查输出文件是否存在，不存在就抛错。见 `build.py`。

### 坑 2：aapt2 资源冲突

`write_values` 原来用"英文值反查资源名"，`Search` 撞上了库的
`abc_searchview_description_search`，在 `values-zh-rCN` 里重复定义 → aapt2 直接失败。

**修法**：优先用扫描时记录的 `arsc:<key>` 引用；缺失时才回退到文本反查；并且跳过
`values-zh-rCN` 已定义的 key。

### 坑 3：译文被截断成 `控制_`

不是控件宽度不够，是调用点把**字节长度**当立即数传：

```asm
adrp x1, page ; add x1, x1, #lo   ; mov w2, #7 ; br x3
                                     ^^^^^^^^ strlen("Console")
```

**修法**：改掉这个 `movz` 的立即数（`_fix_length_immediate`）。

### 坑 4：长度立即数可能被编译器"提前"

`Image cache: ` 的调用点里，`mov w2, #0xd` 出现在 `adrp` **之前**：

```asm
0x6e1354  mov   w2, #0xd          ← 提前了
0x6e1368  adrp  x1, #0x211000
0x6e136c  add   x1, x1, #0x2e7
```

只往后扫就永远找不到。**修法**：先往后扫 0x20 字节，找不到再往前扫 0x30 字节取最后一个匹配。

### 坑 5：字符串被"内联展开"，指针替换无效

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

### 坑 6：零引用字符串只能"原地覆盖"

有些串**没有任何 `adrp+add`、也没有重定位**（`Scan`、`Clear`、`Reload from tags`、
`Remote and local` …）。它们是被表/枚举间接使用的。

**修法**：兜底逻辑——若某译文找不到任何引用，且 **不超过原文字节数**，就直接覆盖原字节
（写 `译文 + \0`）。否则放弃。

这条限制很硬：`Scan`（4 字节）放不下 `扫描`（6 字节），所以它只能是英文。

### 坑 7：`.rodata` 扫描把换行当不可打印

库空提示是一条带换行的整串：

```
"Nowhere to search, library is empty.\nPlease add some music first."
```

扫描器遇到 `0x0A` 就截断，得到 `"Nowhere to search, library is empty."`（带句号），
和 PO 里的 key（没句号）永远对不上，**静默不生效**。

**修法**：`rodata_strings` 允许 `\t` 和 `\n`。

### 坑 8：同一个 msgid 出现多次

`Default` 在 `.rodata` 里有 3 个不同地址，scan 生成 3 条同 `msgid` 的条目，
翻译只写进其中一条，另外两条覆盖回去。**修法**：`scan.dedupe()` 按 `(层, msgid)` 合并。

### 坑 9：PO 读了两遍

批处理脚本里 `po.load()` 调了两次：改的是第一批对象，存的是第二批 → **104 条更新全丢**。
（这类 bug 不会报错，只能靠对比译文数量发现。）

### 坑 10：`Edit radio URL` 是"功能键"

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

### 坑 11：原地覆盖只改了第一份副本

兜底逻辑里对每个字符串 `break` 了，只改第一个地址。改成改**全部副本**。

### 坑 12：`(empty)` → `（空）` 用了全角括号

按要求改成英文括号 `(空)`。

### 坑 13："`.so` 里没有" ≠ "不存在"（最重要的教训）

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

### 坑 14：布局里的文本可能在运行时被覆盖

`add_url_dialog.xml` 里按钮写的是 `android:text="Apply"`，但界面显示的是「添加」——
因为 Java 在初始化时把按钮文字换成了自己的 `"Add"`（`const-string "Add"`）。

判断方法：布局里找到候选后，再去 `.so`/`smali` 搜"同一位置的另一个字符串"，两者都在时
**以运行时设置的为准**，布局里的那个翻了也看不到。

### 坑 15：`textAllCaps` —— 源码是 title-case，界面是全大写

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

---

## 三、四类"翻不了"的东西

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

---

## 四、未解决的问题清单

按"卡住的原因"分组，便于以后逐个攻。

### 4.1 标识符大写化（D-2）

| 界面 | 显示 | 实际来源 | 为什么不动 |
|---|---|---|---|
| 工具 → 播放控制 | `Volume` | 播放控制类型名（`volume`） | 是 id，翻了对不上控件 |
| 选择皮肤 | `White` / `Black` | 皮肤 id（`white`/`black`，见 `Utility.smali`） | 翻了破坏皮肤加载 |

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

### 4.2 内联立即数（C）

| 界面 | 显示 | 卡点 |
|---|---|---|
| 媒体库 → 状态 | `状态: idle` | `idle` 是立即数；`Status: idle` 前 8 字节可替换，后 4 字节 `idle` 写死 |
| 媒体库 → 状态 | `Status: indexing...` | 前 16 字节可替换，尾部 `g...` 写死；长度 19 写死 |

`Status: idle` 之所以能显示成 `状态: idle`，是因为把译文正好做成 **8 字节**（`状态: `），
和前 8 字节的拷贝长度对齐。

### 4.3 零引用 + 长度不够（B）

| 界面 | 原文 | 字节 | 译文 | 结论 |
|---|---|---|---|---|
| 回放增益扫描 | `Scan` | 4 | `扫描`(6) | ❌ 塞不下 |
| 回放增益扫描 | `Clear` | 5 | `清除`(6) | ❌ 塞不下 |
| 回放增益扫描 | `Save to tags` | 12 | `保存标签`(12) | ✅ 靠缩写做到等长 |
| 回放增益扫描 | `Reload from tags` | 16 | `从标签重载`(15) | ✅ |

同页的**说明文字**都已经翻好（`扫描音乐库，补全缺失的播放增益信息。` 等），
因为它们够长、缩一缩就能塞下句号。

还差的：

- `1 album already has ReplayGain information.` / `4 albums need scanning.`
  （**复数模板**，`%d album(s) …` 之类，还没定位）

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
| DSP 页右上角 | `RESET` | `.so`（只有 `SMB2_STATUS_CONNECTION_RESET` 这类误报）/ `.data` / `.data.rel.ro` / smali / 布局 / values / 皮肤布局 txt | ❌ 仍未定位 |
| 添加网络位置 | `Unauthorized (401)` | `.so` | ❌ 服务器返回的 HTTP 状态文本，不是字面量 |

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
| `Edit radio URL` 标题 | 见坑 10，必须保持英文。注意有两个变体：菜单项 `Edit radio URL`（小写 r）和页面标题 `Edit Radio URL`（大写 R），后者是命令名渲染的 |
| 控制台日志 | `Monitoring: …`、`Media library: scan beginning` 等是日志格式串，属诊断信息，一般保留英文 |

---

## 五、判断流程（遇到"这句没翻"时）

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
             │              注意运行时可能被 Java 覆盖（坑 14）
             ├─ 在 smali 里 → 加 smali 条目即可（dex 不受长度限制）
             └─ 都没有 → 字段名 / 标识符 / 拼接（见第三节 D 类）
                        不过别急着写"无解"：如果它最终要经过某个 Java getter
                        才显示，可以挂到 `display` 层（见 1.6）在显示前替换
```

### 覆盖率报告：一次列出所有"漏掉的界面文本"

`work-l10n/missing_ui.py` 会把三层里"像界面文本、但 PO 里没有译文"的条目全列出来，
这是发现"我自己没触发过的提示"最有效的手段：

```bash
py -3 missing_ui.py            # → .so 候选 / smali 候选 / 布局候选
```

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
