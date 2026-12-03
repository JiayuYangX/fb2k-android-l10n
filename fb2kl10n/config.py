"""项目配置：要汉化的版本号与启用的架构。

仓库内只放这一份声明，官方 APK 下载到 `src/`（已 gitignore），
换版本时改 `version` 再执行 `fetch` 即可。
"""

import json
import os

NAME = 'fb2k.json'
DEFAULT = {
    'version': '2.26.3',
    'abis': ['arm64'],
}

# 官方下载地址的 ABI 名称与 Android 目录名的对应关系
ABI_DIR = {
    'arm64': 'arm64-v8a',
    'arm32': 'armeabi-v7a',
    'x86_64': 'x86_64',
}


def path(root):
    return os.path.join(root, NAME)


def load(root):
    p = path(root)
    data = dict(DEFAULT)
    if os.path.exists(p):
        try:
            data.update(json.load(open(p, encoding='utf-8')))
        except (ValueError, OSError):
            pass
    data.setdefault('abis', ['arm64'])
    return data


def save(root, data):
    with open(path(root), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write('\n')


def apk_name(version, abi):
    return 'foobar2000-mobile-v%s-%s.apk' % (version, abi)


def url(version, abi):
    return 'https://www.foobar2000.org/downloads/' + apk_name(version, abi)


def local_path(root, version, abi):
    return os.path.join(root, 'src', apk_name(version, abi))
