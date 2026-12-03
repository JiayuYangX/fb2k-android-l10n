# fb2k-android-l10n

foobar2000 安卓版的汉化补丁与工具链。

**仓库里不含原版 APK，也不含任何官方二进制。** 你自己提供 APK，本地构建出带翻译的包。

当前进度：**简体中文，656 条已翻译**（向导、工具页、设置页、DSP、媒体库、
回放增益扫描器及其全部确认框、解码速度测试、下载页、配置导入导出、皮肤文字等）。
剩余的未解决项和原因见 [docs/pitfalls.md](docs/pitfalls.md)。

> 适用于 **foobar2000 mobile 2.26.3 arm64**。别的版本需要重新 `scan`，
> 流程见 [docs/upgrade.md](docs/upgrade.md)。

---

## 为什么需要专门的工具

foobar2000 安卓版的界面文案**不在 `strings.xml` 里**，而是编译进了 native 库。散落在六个地方：

| 层 | 位置 | 数量级 | 改法 |
|---|---|---|---|
| `elf` | `lib/arm64-v8a/libfoobar2000.so` 的 `.rodata` 字面量 | ~3 400 条候选 | 注入新段 + 重定向 `adrp+add` / 重定位 |
| `arsc` | `res/values/strings.xml` | 15 条 | 生成 `values-zh-rCN/` |
| `layout` | `res/layout/*.xml` 里的 `text`/`hint`/`title`/`summary` | 数十条 | 直接改 XML |
| `smali` | `classes.dex` 的字符串常量（页面标题、分组、按钮） | ~276 条 | 改 `const-string` 再回编 |
| `skin` | `res/raw/*.fbskin`（ZIP）里的 UTF-16 布局文本 | 2 条 | 解包改文本再打包（store 模式） |
| `display` | 运行时生成的界面文本（浏览树条目名、页面标题、按钮、菜单…） | 87 条 | 十五处 Java 挂载点，整串查表 + 子串替换 |

前五层是**静态**的（改数据，不跑代码）；`display` 是**运行时**的（在 Java 出口替换），
两者互补：静态改不了的（标识符大写化、拼接串）交给运行时。

细节见 [docs/how-it-works.md](docs/how-it-works.md)，坑和未解决项见
[docs/pitfalls.md](docs/pitfalls.md)。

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

## 从哪拿原版 APK

只支持 **arm64** 变体（`foobar2000-mobile-vX.Y.Z-arm64.apk`），因为补丁直接改
`lib/arm64-v8a/libfoobar2000.so`，别的架构字符串布局不同。

- 官网 <https://www.foobar2000.org/android> —— 最省事，各架构直链
- Google Play —— 需要自己从已安装的应用里提取
- 第三方镜像 —— 留个心眼，装之前核对签名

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

## 装到手机上

构建出的包用的是**你自己的密钥**，和官方签名不同，所以覆盖安装会失败
（`INSTALL_FAILED_UPDATE_INCOMPATIBLE` / 安装失败 -7）。必须：

1. 打开官方版，`工具 → 导出配置`，存一个 zip 到手机里（**先备份**）
2. 卸载官方版
3. 装构建出的包
4. `工具 → 导入配置`，选刚才那个 zip

不备份的话，播放列表、设置、媒体库配置都会丢。

## 验证

```bash
python -m fb2kl10n verify build/xxx.apk   # 签名 + 译文宽度 + 「有条目没译文」体检
adb connect 127.0.0.1:16384               # 模拟器；真机插 USB 即可
python -m fb2kl10n test build/xxx.apk     # 安装 + 启动 + 截图 + 查崩溃
```

## 改一条字符串之前

同一个英文串在二进制里常有多份拷贝，只差结尾几个字节（`x realtime` /
`x realtime\n` / `x realtime @ `），或者同一个方法里有两条分支常量
（`music` / `playlists`）。先枚举变体再动手：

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

带地址、字节数、原文和当前译文；`—` 表示还没翻。详见
[docs/pitfalls.md](docs/pitfalls.md) 的坑 20。

## 目录

```
fb2kl10n/          代码（按层拆模块，见 docs/how-it-works.md）
po/
  zh_CN.po         ★ 唯一的翻译真源
  glossary.tsv     术语表，CI 用它检查一致性
  README.md        想加别的语言？看这里
docs/
  how-it-works.md  原理：为什么文案藏在六个地方
  pitfalls.md      ★ 踩过的坑、四类翻不了的东西、未解决清单
  frida.md         ★ 静态分析查不到"这句从哪来"时，怎么用 Frida 定位
  upgrade.md       ★ 新版本来了，接手的人怎么做
```

`build/` 是产物目录，已 gitignore。

## 加一门语言

`po/` 下复制 `zh_CN.po` 改名（如 `ja.po`），`scan`/`build` 加 `--lang ja` 即可。
不需要改代码，也不需要改仓库名。

## 已知的坑

完整列表见 [docs/pitfalls.md](docs/pitfalls.md)，这里只放最常撞到的几条：

- **译文长度基本不用管**。早期版本里 `Console`→`控制台` 会显示成 `控制_`，原因是调用点把
  字符串**字节长度**当立即数一起传（`mov w2, #7`），不是控件宽度不够。现在 `build` 会自动
  改掉这个立即数，长译文也能完整显示。`verify` 里的宽度提示只是启发式，误报较多。
- **有些字符串没有任何引用**（`Scan`、`Remote only`…），只能"原地覆盖"，
  所以**译文必须 ≤ 原文字节数**；塞不下就只能保持英文。
- **`Edit radio URL` 必须保持英文**：它同时是功能标识，翻了会让电台书签编辑页用错布局。
  界面上要显示中文，就走 `display` 层在 `setText` 之前替换（原生比较时看到的仍是英文）。
- **给 `native` 方法改名 = 启动即崩**：JNI 按方法名绑定，改了就 `UnsatisfiedLinkError`。
  要 hook 原生方法只能改**调用点**，见 [docs/pitfalls.md](docs/pitfalls.md) 坑 16。
- **必须卸载原版再装**（签名不同），先按上面「装到手机上」导出一份配置。
- **升级 APP 版本**时不要手改 PO，跑一遍 `scan` 让它自动对齐，见 [docs/upgrade.md](docs/upgrade.md)。
- **浏览页的分类名**（`Album` / `Title` / `Composer` / `Shuffle All Tracks` /
  `Advanced Search` …）是运行时生成的，二进制里没有可直接替换的字面量。
  现在由 `display` 层在**显示前**替换，见 [docs/pitfalls.md](docs/pitfalls.md) 的 1.6。
- **"半中半英"说明是拼接串**：一行里已经有中文、剩下英文没翻，那它一定是运行时拼的，
  整串查表没用，得用子串替换（`l10nsub`）。
- **界面全大写 ≠ 源码全大写**。`BOOKMARKS` / `RESET` / `DON'T REMOVE` 在二进制里是
  title case（`Bookmarks` / `Reset` / `Don't remove`），控件用 `textAllCaps` 显示。
  按大写去搜必然搜不到，见坑 15。
- **同一个英文串可能有多份拷贝，服务不同界面**。比如 `FFmpeg version: ` 一份在
  `.so`（控制台用）、一份在 `dex`（关于页用）。改了没反应，多半是改错了那份；
  控制台这类诊断输出保持英文更合适。
- **`replace` 规则只对经过 Java 出口的文本有效**。原生绘制的列表行、播放页、
  控制台一概无效，这时要下沉到 `elf` 层（坑 6 的原地覆盖）。

## 许可与声明

- 代码：MIT
- 翻译数据（`po/`）：CC BY-SA 4.0
- 本项目与 foobar2000 作者无关。构建产物仅供个人学习研究，请支持正版。
