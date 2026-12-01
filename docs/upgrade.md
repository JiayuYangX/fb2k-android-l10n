# 官方发布新版本了，怎么继续

这份流程是给**接手的人**写的。原作者可能已经不维护了，但只要 `po/zh_CN.po` 在，
翻译成果就全部保留，新版本只需要补增量。

## 前提

- 你手上有新版官方 APK（比如 `foobar2000-mobile-v2.27.0-arm64.apk`）
- 环境按 README 装好了

## 四步

```bash
# 1. 扫描新 APK。旧的译文会按英文原文自动匹配回来
python -m fb2kl10n scan --apk foobar2000-mobile-v2.27.0-arm64.apk
```

输出会告诉你：

```
scanned 3680 translatable strings: 3550 kept, 130 new, 42 dropped
118 of 3680 entries still need a translation
```

- **kept**：英文没变，译文原样保留（绝大多数）
- **new**：新出现的文案，`msgstr` 为空，需要翻译
- **dropped**：新版本里不存在了，直接从 PO 里移除（不影响别的）

```bash
# 2. 只翻新增的那几十条
python -m fb2kl10n preview        # build/preview.html，按 todo 排序
# 或者用 Poedit 打开 po/zh_CN.po，筛 "未翻译"
```

```bash
# 3. 出包
python -m fb2kl10n build --apk foobar2000-mobile-v2.27.0-arm64.apk

# 4. 校验 + 真机
python -m fb2kl10n verify build/foobar2000-mobile-v2.27.0-arm64-zh_CN.apk
python -m fb2kl10n test   build/foobar2000-mobile-v2.27.0-arm64-zh_CN.apk
```

## 注意事项

### 别手改 PO 里的地址注释

`#: elf:0x1efa4e` 这类注释是 `scan` 生成的，地址每次编译都变。手改没有意义，
下次 `scan` 会被覆盖。**译文（`msgstr`）才是你要维护的东西。**

### 英文原文变了怎么办

如果官方把 `Media Library` 改成了 `Music Library`，`scan` 会把它当成**新条目**，
旧译文不会自动跟过来。这时候：

1. 在 `preview.html` 里找到它（状态是 `todo`）
2. 从 PO 里搜旧的英文原文，把译文复制过来
3. 旧的空条目可以删掉（或者留着，下次 `scan` 自动清理）

### 签名密钥

`keystore.p12` 不进仓库，但**必须一直用同一把**：

- 换了密钥 → 老用户不能覆盖升级，只能卸载重装（播放列表和设置会丢）
- 原作者不维护了 → 你可以继续用原作者的 Release APK，但那需要**原作者的密钥**；
  更现实的做法是：用你自己的密钥另起一版，在 Release 说明里写清楚"需卸载旧版"

密钥丢了 = 这条链断了。仓库 `docs/` 里可以放公钥指纹（`apksigner verify --print-certs`）
方便用户核对，但**不要放私钥**。

### 版本对不上的风险

`.so` 里的字符串布局每个版本都不一样，所以：

- **不要**用旧版扫描结果去补丁新版 APK
- **必须**对新版重新 `scan`，哪怕只差一个小版本
