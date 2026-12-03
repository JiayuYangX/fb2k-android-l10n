# fb2k-android-l10n

foobar2000 安卓版（Android / mobile）的简体中文汉化：译文数据、构建工具链，以及已经
汉化好的 APK 安装包。

给不想折腾构建的人：**直接在 [Releases](/releases) 下载汉化好的安装包（中文化后的 APK），
装到安卓手机上即可**，不需要 Root，也不需要额外框架。
给想自己动手的人：仓库里的脚本会自动拉取官方 APK、注入译文、重新签名，产出一个可安装的
中文版安装包。

支持版本：foobar2000 mobile（foobar2000 移动版）2.26.3。

**完整支持仅限 arm64**，Releases 里的安装包也只提供 arm64。arm32 与 x86_64 的构建通道
已实现并可用，但译文覆盖不完整（约 80%），原因见下文「架构」。其他上游版本需要重新扫描，
流程见 [docs/upgrade.md](docs/upgrade.md)。

仓库不包含官方 APK，也不包含任何官方二进制文件。构建时由脚本从官方站点下载原版 APK，
在本地生成带译文的安装包。

当前译文 656 条（共 4015 条可译字符串），覆盖安装向导、工具页、设置页、DSP 管理器、
媒体库、回放增益扫描器及其确认框、解码速度测试、下载页、配置导入导出、皮肤文本。
尚未解决的条目及原因见 [docs/pitfalls.md](docs/pitfalls.md)。

## 直接下载安装包

适合只要一个中文版 foobar2000 的安卓用户：

1. 打开 [Releases](/releases)，下载最新版本的
   `foobar2000-mobile-v{版本}-arm64-zh_CN-r{修订号}.apk`
2. 卸载手机上已安装的官方 foobar2000（签名不同，无法覆盖安装）。
   **卸载前**先在官方版执行`工具 → 导出配置`，把配置存到设备上
3. 安装下载的 APK
4. 打开后执行`工具 → 导入配置`，选择第 2 步的配置压缩包

不做第 2 步的备份，播放列表、设置和媒体库配置都会丢失。

## 界面预览

| 浏览 | 工具 |
|---|---|
| ![浏览](docs/screenshots/browse.png) | ![工具](docs/screenshots/tools.png) |

## 配套皮肤

[Eclipse](https://github.com/JiayuYangX/fb2km-skin.Eclipse) 是为 foobar2000 mobile 制作的
皮肤，提供明暗两套配色，并附带中文界面版本（文件名带 `-zh`）。

配合本项目时建议选 `-zh` 版本：皮肤的布局文本（`下一首:`、`未播放` 等）已经中文化，与本
汉化包的界面文字一致；用非 `-zh` 版本时，播放页这几行仍是英文。

安装：

1. 到 [Eclipse Releases](https://github.com/JiayuYangX/fb2km-skin.Eclipse/releases/latest)
   下载 `Eclipse-Dark-zh.fbskin` 或 `Eclipse-Light-zh.fbskin`
2. foobar2000 mobile 中执行`工具 → 选择皮肤 → 浏览皮肤文件…`，选中下载的文件
3. 再执行`工具 → 选择皮肤 → Eclipse Dark` 或 `Eclipse Light`

## 文本分布

界面文案不经过 `strings.xml`，而是分散在六处，需要分别处理：

| 层 | 位置 | 规模 | 处理方式 |
|---|---|---|---|
| `elf` | `lib/<abi>/libfoobar2000.so` 的 `.rodata` 字面量 | 约 3400 条候选 | 追加段并重定向 `adrp+add` 与重定位条目 |
| `arsc` | `res/values/strings.xml` | 15 条 | 生成 `values-zh-rCN/` |
| `layout` | `res/layout/*.xml` 的 `text` / `hint` / `title` / `summary` | 67 条 | 直接修改 XML |
| `smali` | `classes.dex` 字符串常量 | 约 280 条 | 修改 `const-string` 后回编 |
| `skin` | `res/raw/*.fbskin`（ZIP）内的 UTF-16 布局文本 | 2 条 | 解包、替换、以 store 模式重新打包 |
| `display` | 运行时生成的界面文本 | 87 条 | 十五处 Java 挂载点，整串查表与子串替换 |

前五层为静态处理，只改数据；`display` 层为运行时处理，在 Java 出口替换。
静态层无法覆盖的部分（标识符大写化、运行时拼接的文本）由运行时层处理。

实现细节见 [docs/how-it-works.md](docs/how-it-works.md)。

## 架构

foobar2000 官方按 ABI 分别发布安装包，三个包的内容**除 native 库外完全相同**：
618 个 ZIP 条目中有 617 个哈希一致，唯一的差异是 `lib/<abi>/libfoobar2000.so`。

| ABI | ELF 类别 | ELF machine | native 库大小 | 我们译过的 323 条字面量 | elf 层处理方式 | 译文覆盖 |
|---|---|---|---|---|---|---|
| arm64 | ELF64 | AArch64（`0xB7`）| 17.4 MB | 323 条全部存在 | 重定向 + 原地覆盖 | 100% |
| arm32 | ELF32 | ARM（`0x28`）| 12.6 MB | 323 条全部存在 | 仅原地覆盖 | 约 82% |
| x86_64 | ELF64 | x86-64（`0x3E`）| 18.5 MB | 315 条存在 | 仅原地覆盖 | 约 80% |

### 五层通用性

`arsc`、`layout`、`smali`、`skin`、`display` 五层作用于 `resources.arsc`、`res/` 与
`classes.dex`，这三个文件在三个 ABI 的包里完全一致，因此译文无需区分架构。

### elf 层的架构限制

`elf` 层要做两件事，第二件与指令集绑定：

1. **改数据**：把 `.rodata` 里的英文字面量换成中文；
2. **改引用**：让访问该字面量的代码指向新位置（译文比原文长时必需）。

第 2 步必须识别并重写引用指令，而三种架构的寻址方式完全不同：

| ABI | 字面量引用的形式 |
|---|---|
| arm64 | `adrp` + `add` 两条指令，页基址加页内偏移；重定位类型 `R_AARCH64_RELATIVE` |
| arm32 | 字面量池 + `movw` / `movt` 拼接地址；重定位类型 `R_ARM_RELATIVE` |
| x86_64 | `lea reg, [rip + disp32]` 相对寻址；重定位类型 `R_X86_64_RELATIVE` |

当前实现只覆盖第一行。另外 arm32 是 **ELF32**，现有 ELF 解析器只接受 64 位文件。

### 非 arm64 的现状

对 arm32 与 x86_64，`elf` 层退化为**纯字节替换**：在文件里查找 `英文\0` 并改写为
`中文\0`（余下补 NUL），不解析 ELF、不碰任何指令。

代价是译文必须不长于原文，因此只有约 64% 的 `.so` 译文能落位：

| ABI | elf 层落地条数 | 加上其余五层后的总覆盖 |
|---|---|---|
| arm64 | 318 / 323 | 656 / 656 = 100% |
| arm32 | 202 / 323 | 535 / 656 ≈ 82% |
| x86_64 | 195 / 323 | 528 / 656 ≈ 80% |

未能落位的都是译文长于原文的条目，例如 `Playlists`（9 字节）译作「播放列表」（12 字节）。
要补齐，需要为这两种架构各自实现引用定位与指令重编码。

### 切换构建架构

架构列表写在 `fb2k.json` 的 `abis`，默认只有 arm64：

```json
{ "version": "2.26.3", "abis": ["arm64"] }
```

改成 `["arm64", "arm32", "x86_64"]` 后，`fetch` 会下载三个包，`build --all` 会产出三个
安装包；单次构建也可用 `--abi arm32` 指定。

## 依赖

| 工具 | 用途 |
|---|---|
| Python 3.9 及以上 | 运行脚本 |
| Java | apktool 与 apksigner 的运行时依赖 |
| [apktool](https://apktool.org/) | 反编译与回编 |
| Android build-tools | `zipalign`、`apksigner` |
| adb（可选） | 设备安装与验证 |

```bash
pip install -r requirements.txt
```

## 获取原版 APK

版本号写在仓库根目录的 `fb2k.json`：

```json
{
  "version": "2.26.3",
  "abis": ["arm64"]
}
```

`fetch` 按此把官方 APK 下载到 `src/`（已 gitignore）。已存在的文件不会重复下载：

```bash
python -m fb2kl10n fetch                 # 按 fb2k.json 的 abis
python -m fb2kl10n fetch --abi x86_64    # 临时取其他架构
python -m fb2kl10n fetch --force         # 强制重新下载
```

地址格式为
`https://www.foobar2000.org/downloads/foobar2000-mobile-v{version}-{abi}.apk`，
可用 `--version` 覆盖配置里的版本号。也可以把已下载的 APK 直接放进 `src/`，
文件名与上述格式一致即可。

来源说明：

- 官网：<https://www.foobar2000.org/android>
- Google Play：需从已安装应用中提取
- 第三方镜像：放入 `src/` 前先核对签名

## 构建

```bash
# 1. 生成本项目使用的签名密钥（只需一次，务必备份）
python -m fb2kl10n key

# 2. 下载原版 APK 到 src/（按 fb2k.json 的版本与架构）
python -m fb2kl10n fetch

# 3. 扫描，更新 po/zh_CN.po
python -m fb2kl10n scan --apk src/foobar2000-mobile-v2.26.3-arm64.apk

# 4. 翻译：用 Poedit 打开 po/zh_CN.po，或生成网页对照表
python -m fb2kl10n preview      # 输出 build/preview.html

# 5. 生成安装包（省略 --apk 时按 fb2k.json 从 src/ 取）
python -m fb2kl10n build --release 1
# 输出 build/foobar2000-mobile-v2.26.3-arm64-zh_CN-r1.apk
```

`build` 不带 `--apk` 时，默认只构建 `fb2k.json` 中 `abis` 的第一项；`--abi` 可指定
单个架构，`--all` 构建全部列出的架构。

Windows 下无法使用 `make`，等价命令由 `fb2k.cmd` 提供：

```bat
fb2k key
fb2k fetch
fb2k scan --apk src\foobar2000-mobile-v2.26.3-arm64.apk
fb2k build --release 1
```

构建产物与中间文件位于 `build/`，官方 APK 位于 `src/`，两者均已在 `.gitignore` 中排除。

## 版本号与发布

同一上游版本可能发布多次修订，构建时用 `--release` 指定修订号：

```bash
python -m fb2kl10n build --release 1
```

该参数同时改写两个字段，并调整产物文件名：

| 项 | 值 |
|---|---|
| `versionName` | `2.26.3-r1` |
| `versionCode` | `118501`（上游 1185 × 100 + 1） |
| 产物 | `foobar2000-mobile-v2.26.3-arm64-zh_CN-r1.apk` |

`versionCode` 逐次递增，保证从 r1 覆盖安装 r2 时不被系统拒绝。
Git 标签与 Release 标题采用相同格式：`v2.26.3-r1`。

## 安装

构建产物与 Release 里的安装包都使用项目自身的密钥签名，与官方版本不一致，无法覆盖安装，
会返回 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`（部分 ROM 显示为安装失败 -7）。
安装顺序见上文「直接下载安装包」。

## 验证

```bash
python -m fb2kl10n verify build/xxx.apk   # 签名、译文宽度、未翻译条目
adb connect 127.0.0.1:16384               # 模拟器；真机直接连接 USB
python -m fb2kl10n test build/xxx.apk     # 安装、启动、截图、检查崩溃
```

`verify` 会列出资源中存在但 `msgstr` 为空的条目，用于发现遗漏。

## 字符串变体

同一个英文串在二进制中常有多个副本，差异仅在结尾若干字节，例如
`x realtime`、`x realtime\n`、`x realtime @ `。修改前先列出全部变体：

```bash
python -m fb2kl10n scan --apk xxx.apk --like realtime
```

```
4 literals contain 'realtime'
  0x00212057 19  'start_time_realtime'   —
  0x001e037f 10  'x realtime'            x 实时
  0x001fb5f8 11  'x realtime\n'          x 实时
  0x00209cae 13  'x realtime @ '         x 实时 @
```

输出包含地址、字节数、原文与当前译文，`—` 表示尚未翻译。

## 目录结构

```
fb2kl10n/          代码，按层拆分模块
po/
  zh_CN.po         翻译数据源
  glossary.tsv     术语表
  README.md        新增语言说明
docs/
  how-it-works.md  各层的实现原理
  pitfalls.md      问题记录、无法直接翻译的类别、未解决清单
  frida.md        静态分析无法定位来源时的运行时定位方法
  upgrade.md      适配新版本的流程
```

## 其他语言

在 `po/` 下复制 `zh_CN.po` 并改名（例如 `ja.po`），`scan` 与 `build` 加 `--lang ja`
即可。无需修改代码。

## 开发方式

代码、构建流程与文档由大语言模型驱动的编码智能体起草，维护者负责设计决策、
测试验证与逐条审核译文。文档中的结论均对应仓库内的脚本与提交记录，可复现核对。

## 许可

- 代码：MIT
- 翻译数据（`po/`）：CC BY-SA 4.0
- 本项目与 foobar2000 作者无关。构建产物仅供个人学习研究，请支持正版。
