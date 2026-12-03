"""构建期体检：找出「PO 里有条目、但译名为空」且确实出现在界面资源里的字符串。

`scan` 只负责把新字符串收进 PO；这个模块反过来查——
**已经收了但还没翻、而且真的会在界面上出现的**条目。
布局 / smali / 皮肤三层都能查（`elf` 需要 .so，交给 `scan`）。
"""

import os
import re

TEXT_ATTRS = ('text', 'hint', 'title', 'summary', 'contentDescription')
XML_TEXT = re.compile(r'android:(?:%s)="([^"]+)"' % '|'.join(TEXT_ATTRS))
SMALI_CONST = re.compile(r'const-string [pv]\d+, "((?:[^"\\]|\\.)*)"')


def _walk(root, suffixes):
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if name.endswith(suffixes):
                yield os.path.join(dirpath, name)


def _layout_texts(tree):
    out = set()
    res = os.path.join(tree, 'res')
    for path in _walk(res, ('.xml',)):
        if 'layout' not in os.path.basename(os.path.dirname(path)):
            continue
        try:
            data = open(path, encoding='utf-8').read()
        except UnicodeDecodeError:
            continue
        out.update(XML_TEXT.findall(data))
    return out


def _smali_strings(tree):
    out = set()
    for path in _walk(tree, ('.smali',)):
        try:
            data = open(path, encoding='utf-8').read()
        except UnicodeDecodeError:
            continue
        for raw in SMALI_CONST.findall(data):
            out.add(raw.replace('\\"', '"').replace('\\n', '\n'))
    return out


def _skin_strings(tree):
    import io
    import zipfile
    out = set()
    res = os.path.join(tree, 'res')
    for path in _walk(res, ('.fbskin',)):
        try:
            zin = zipfile.ZipFile(path)
        except Exception:
            continue
        for item in zin.infolist():
            if not item.filename.endswith('.txt'):
                continue
            data = zin.read(item.filename)
            if data.startswith(b'\xff\xfe'):
                data = data[2:]
            try:
                text = data.decode('utf-16-le')
            except UnicodeDecodeError:
                continue
            out.update(line.strip() for line in text.splitlines())
    return out


PLACEHOLDERS = {
    '...', 'Ok', 'OK', 'item', 'Item', 'label', 'Label',
    '00:00', '1:00', '--:--', '0:00',
    'Small Text', 'Medium Text', 'Large Text', 'New Text',
    'now playing',
}


def _looks_like_placeholder(s):
    s = s.strip()
    if not s or s in PLACEHOLDERS:
        return True
    if re.fullmatch(r'[0-9:.\- ]+', s):          # 时间/数字占位
        return True
    if 'XX' in s or 'xx' in s:                    # "N tracks, XX:XX"
        return True
    if s.startswith('&lt;') or s.startswith('<'):  # "<Old name>"
        return True
    if len(s) <= 2:
        return True
    return False


def so_strings(apk_path, name='lib/arm64-v8a/libfoobar2000.so'):
    """从 APK 里读 .so 的 rodata 字符串集合（用于 elf 层体检）。"""
    import zipfile

    from . import elf
    try:
        data = zipfile.ZipFile(apk_path).read(name)
    except KeyError:
        return set()
    e = elf.Elf(data)
    return set(elf.rodata_strings(data, e).values())


def untranslated_in_resources(tree, entries, elf_corpus=None):
    """返回 [(ctxt, msgid)]：有条目、译文为空、且资源里确实出现。"""
    # 只查「纯界面资源」：布局属性值和皮肤文本。
    # smali 里混着大量日志/配置键（'Loading foobar2000 native code'、
    # 'Default:White'、'UI.skinPath'…），误报太多，留给 scan 人工看。
    corpora = {
        'layout': _layout_texts(tree),
        'skin': _skin_strings(tree),
    }
    if elf_corpus:
        corpora['elf'] = elf_corpus
    found = []
    for e in entries:
        if e.msgstr or e.ctxt not in corpora:
            continue
        if _looks_like_placeholder(e.msgid):
            continue
        if e.msgid in corpora[e.ctxt]:
            found.append((e.ctxt, e.msgid))
    return found
