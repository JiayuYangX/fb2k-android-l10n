"""`.fbskin` 皮肤层：改 ZIP 内 UTF-16 布局文本里的字面量。

皮肤是 ZIP，入口 `skindef.txt`，其余是 `landscape*.txt` / `portrait*.txt` 之类
的布局文本（UTF-16）+ PNG。布局里的文字（`Next: `、`Not Playing`）是硬编码的，
和 `.so` 无关，所以单独成层。
"""

import io
import os
import zipfile

BOM_LE = b'\xff\xfe'
BOM_BE = b'\xfe\xff'


def _decode(data):
    if data.startswith(BOM_LE):
        return data[2:].decode('utf-16-le'), 'le-bom'
    if data.startswith(BOM_BE):
        return data[2:].decode('utf-16-be'), 'be-bom'
    return data.decode('utf-16-le'), 'le'


def _encode(text, how):
    if how == 'le-bom':
        return BOM_LE + text.encode('utf-16-le')
    if how == 'be-bom':
        return BOM_BE + text.encode('utf-16-be')
    return text.encode('utf-16-le')


def apply_skins(tree, translations):
    """translations: {english: chinese}，按子串替换进每个 .txt。"""
    if not translations:
        return 0, 0
    res = os.path.join(tree, 'res')
    if not os.path.isdir(res):
        return 0, 0
    files = hits = 0
    candidates = []
    for root, _dirs, names in os.walk(res):
        for name in names:
            if name.endswith('.fbskin'):
                candidates.append(os.path.join(root, name))
    for path in sorted(candidates):
        with open(path, 'rb') as fh:
            data = fh.read()
        zin = zipfile.ZipFile(io.BytesIO(data))
        buf = io.BytesIO()
        zout = zipfile.ZipFile(buf, 'w')
        changed = False
        for item in zin.infolist():
            content = zin.read(item.filename)
            if item.filename.endswith('.txt'):
                try:
                    text, how = _decode(content)
                except UnicodeDecodeError:
                    text = None
                if text is not None:
                    for en, zh in translations.items():
                        if en in text:
                            text = text.replace(en, zh)
                            hits += 1
                            changed = True
                    content = _encode(text, how)
            info = zipfile.ZipInfo(item.filename, item.date_time)
            info.compress_type = zipfile.ZIP_STORED   # 官方建议 store 模式
            zout.writestr(info, content)
        zout.close()
        if changed:
            with open(path, 'wb') as fh:
                fh.write(buf.getvalue())
            files += 1
    return files, hits
