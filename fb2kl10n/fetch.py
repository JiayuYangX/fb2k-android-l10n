"""下载官方 APK 到 src/，已存在则跳过。"""

import os
import urllib.request

from . import config

UA = 'fb2kl10n (local localization tool)'


def fetch(root, abis=None, version=None, force=False):
    """按配置下载需要的架构，返回 [(abi, path, downloaded)]。"""
    cfg = config.load(root)
    version = version or cfg['version']
    wanted = abis or cfg.get('abis') or ['arm64']
    out = []
    for abi in wanted:
        if abi not in config.ABI_DIR:
            print('!! 未知架构 %s，可选：%s'
                  % (abi, ', '.join(sorted(config.ABI_DIR))))
            continue
        dest = config.local_path(root, version, abi)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.exists(dest) and os.path.getsize(dest) > 1 << 20 and not force:
            print('cached  %-7s %s (%.1f MB)'
                  % (abi, os.path.relpath(dest, root), os.path.getsize(dest) / 1048576))
            out.append((abi, dest, False))
            continue
        url = config.url(version, abi)
        print('get     %-7s %s' % (abi, url))
        req = urllib.request.Request(url, headers={'User-Agent': UA})
        with urllib.request.urlopen(req, timeout=120) as resp, open(dest, 'wb') as fh:
            while True:
                chunk = resp.read(1 << 20)
                if not chunk:
                    break
                fh.write(chunk)
        print('        %-7s %.1f MB -> %s'
              % (abi, os.path.getsize(dest) / 1048576,
                 os.path.relpath(dest, root)))
        out.append((abi, dest, True))
    return out
