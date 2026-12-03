# 翻译数据

`<lang>.po` 是这个项目**唯一的翻译真源**。其他格式（`values-zh-rCN/*.xml`、`.so` 补丁参数）
都是构建时从 PO 现生成的，不要手改产物。

## 加一门新语言

```bash
cp po/zh_CN.po po/ja.po
# 清空 msgstr，或者用 Poedit 新建
python -m fb2kl10n scan  --apk xxx.apk --lang ja
python -m fb2kl10n build --apk xxx.apk --lang ja
```

不需要改代码，也不需要改仓库名。

## 字段说明

```po
#: elf:0x1efa4e        ← 生成的位置注释，不要手改
#. refs=3              ← 这条字符串被引用了多少次
msgctxt "elf"          ← 层名：elf / arsc / layout / smali / skin
msgid "Media Library"  ← 英文原文，跨版本匹配靠它
msgstr "媒体库"         ← 你翻译的内容
```

- **`msgctxt` 只有层名，没有地址**，所以翻译能在版本间保留；
- **`msgid` 变了就是新条目**，旧译文不会自动跟过来（见 `docs/upgrade.md`）；
- 同一个英文在不同层可以有不同的译法（`elf` 和 `smali` 分开算）。

## 工具

- [Poedit](https://poedit.net/)：桌面编辑器，支持筛选"未翻译"
- `python -m fb2kl10n preview`：生成 HTML 对照表，带宽度预警
- `python -m fb2kl10n verify <apk>`：检查签名 + 译文是否比原文宽

## 规则

1. 译文**不要比原文宽**（中文常宽于英文，会被界面截断）
2. 保留占位符：`%s`、`%d`、`%1$s` 必须原样保留
3. 保留首尾空格：有些字符串靠空格拼接
4. 术语统一看 `glossary.tsv`
5. **括号和冒号用半角**：`(...)` 不用 `（...）`，`: ` 不用 `：`（半角括号还更省字节，
   对零引用的原地覆盖有利）；**句末标点保留中文全角**：`。`、`？`、`！`
6. **半角括号前留一个空格**：`显示封面 (完整尺寸)`，不是 `显示封面(完整尺寸)`。
   这条只适用于括号；冒号紧跟前面的词，不空格（`下载: `）
7. **中文与英文/数字之间留一个空格**：`foobar2000 即将关闭`、`16-bit 抖动`。
   例外是单位紧跟数字（`0.00 dB`）和已习惯连写的专名（`Hi-Res`）

## 不要翻译的字符串（功能键）

有些字符串**同时是功能标识**：程序会拿它的*内容*去比较，决定走哪条代码路径。
把这类串翻掉，界面会静默地变成另一种功能——不报错，但行为错了。

目前已知：

| 字符串 | 翻了会怎样 |
|---|---|
| `Edit radio URL` | 电台书签的编辑页错用「重命名」布局（显示 `Rename:` / `To:`，而不是 `Editing item:`） |

判定方法（下次遇到"某功能突然变样"时照做）：

```bash
# 1. 先确认不是别的层
FB2K_SKIP=layout python -m fb2kl10n build --apk x.apk
FB2K_SKIP=smali  python -m fb2kl10n build --apk x.apk
FB2K_SKIP=elf    python -m fb2kl10n build --apk x.apk   # ← 这一步恢复正常就说明是 elf 层

# 2. 再逐条排除可疑字符串
FB2K_EXCLUDE='Edit radio URL' python -m fb2kl10n build --apk x.apk
```

定位到具体串之后，把它的 `msgstr` 留空，并在上面的表里记一笔。

> 实测：即使**原地等长替换**（不改指针、不改长度）也会破坏，说明是内容比较而不是地址比较。
