# 版本升级流程

这份流程是给**接手的人**写的。原作者可能已经不维护了，但只要 `po/zh_CN.po` 在，
翻译成果就全部保留，新版本只需要补增量。

## 前提

- 已获取新版官方 APK（例如 `foobar2000-mobile-v2.27.0-arm64.apk`）
- 环境按 README 装好了

## 步骤

```bash
# 1. 扫描新 APK：旧译文按英文原文自动匹配
python -m fb2kl10n scan --apk foobar2000-mobile-v2.27.0-arm64.apk
```

输出示例：

```
scanned 3680 translatable strings: 3550 kept, 130 new, 42 dropped
118 of 3680 entries still need a translation
```

- **kept**：英文没变，译文原样保留（绝大多数）
- **new**：新出现的文案，`msgstr` 为空，需要翻译
- **dropped**：新版本里不存在了，直接从 PO 里移除（不影响别的）

```bash
# 2. 翻译新增条目
python -m fb2kl10n preview        # build/preview.html，按 todo 排序
# 或者用 Poedit 打开 po/zh_CN.po，筛 "未翻译"
```

```bash
# 3. 构建
python -m fb2kl10n build --apk foobar2000-mobile-v2.27.0-arm64.apk

# 4. 校验与设备测试
python -m fb2kl10n verify build/foobar2000-mobile-v2.27.0-arm64-zh_CN.apk
python -m fb2kl10n test   build/foobar2000-mobile-v2.27.0-arm64-zh_CN.apk
```

## 注意事项

### PO 中的地址注释

`#: elf:0x1efa4e` 这类注释是 `scan` 生成的，地址每次编译都变。手改没有意义，
下次 `scan` 会覆盖该注释。需要维护的是译文（`msgstr`）。

### 英文原文变更

如果官方把 `Media Library` 改成了 `Music Library`，`scan` 会把它当成**新条目**，
旧译文不会自动跟过来。这时候：

1. 在 `preview.html` 里找到它（状态是 `todo`）
2. 从 PO 里搜旧的英文原文，把译文复制过来
3. 旧的空条目可以删掉（或者留着，下次 `scan` 自动清理）

### 签名密钥

`keystore.p12` 不进仓库，但**必须一直用同一把**：

- 换了密钥 → 老用户不能覆盖升级，只能卸载重装（播放列表和设置会丢）
- 原作者停止维护后，继续使用原作者发布的 APK 需要原作者的密钥；
  可行的做法是使用自己的密钥另起一版，并在发布说明中注明需卸载旧版

密钥丢了 = 这条链断了。仓库 `docs/` 里可以放公钥指纹（`apksigner verify --print-certs`）
方便用户核对，但**不要放私钥**。

### 版本不匹配的风险

`.so` 里的字符串布局每个版本都不一样，所以：

- **不要**用旧版扫描结果去补丁新版 APK
- **必须**对新版重新 `scan`，哪怕只差一个小版本
