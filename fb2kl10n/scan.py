"""Scan an APK and refresh po/<lang>.po.

Layers handled: elf (.so literals), arsc (res/values/strings.xml),
layout (hard-coded android:text).  smali/skin are TODO.
"""
import os
import re
import shutil
import subprocess
import zipfile

from . import elf, po

SO_NAME = 'lib/arm64-v8a/libfoobar2000.so'   # 默认值，实际按 APK 内的目录判断
SO_SUFFIX = '/libfoobar2000.so'

# elf 层的补丁按 AArch64 指令编码实现，其他架构只做静态之外的四层
SUPPORTED_ABI = 'arm64-v8a'


def so_name(apk):
    """返回 APK 内 lib/*/libfoobar2000.so 的实际条目名。"""
    with zipfile.ZipFile(apk) as z:
        for name in z.namelist():
            if name.startswith('lib/') and name.endswith(SO_SUFFIX):
                return name
    raise RuntimeError('libfoobar2000.so not found in %s' % apk)


def so_abi(name):
    return name.split('/')[1]

SKIP_ARSC = ('abc_', 'androidx_', 'action_bar', 'status_bar')
# things that are certainly not user-visible text: format strings, paths,
# C++ identifiers, java descriptors, hex blobs, template placeholders
UI_RE = re.compile(r'[%\n\r\t]|\\|://|::|NSt|0x[0-9a-fA-F]{4,}|\{\}|<[a-z]+>'
                   r'|^L[a-zA-Z0-9_/$]+;$|_')
TEXT_RE = re.compile(r'android:(?:text|hint|title|summary|contentDescription)="([^"@][^"]*)"')


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('%s failed:\n%s\n%s' % (what, r.stdout, r.stderr))
    return r.stdout


def decode(apk, tree):
    """apktool d -f into `tree` (always fresh, keeps builds reproducible)."""
    if os.path.isdir(tree):
        shutil.rmtree(tree)
    apktool = shutil.which('apktool')
    if not apktool:
        raise RuntimeError('apktool not found on PATH')
    run([apktool, 'd', '-f', '-o', tree, apk], 'apktool d')
    return tree


def is_ui_text(s):
    if not (3 <= len(s) <= 70):
        return False
    if UI_RE.search(s):
        return False
    if not re.match(r'^[A-Z0-9(]', s):
        return False
    if re.match(r'^[A-Z0-9]{2,}$', s):
        return False
    if not re.search(r'[a-z]', s):
        return False
    return True


def scan_elf(so_path):
    b = open(so_path, 'rb').read()
    e = elf.Elf(b)
    strs = elf.rodata_strings(b, e)
    pairs, relocs = elf.find_refs(b, e, set(strs))
    refs = {}
    for p in pairs:
        refs[p['tgt']] = refs.get(p['tgt'], 0) + 1
    for r in relocs:
        refs[r['addend']] = refs.get(r['addend'], 0) + 1
    out = []
    for va, n in sorted(refs.items()):
        s = strs[va]
        if is_ui_text(s):
            out.append(po.Entry(ctxt='elf', msgid=s,
                                refs=['elf:%#x' % va], note='refs=%d' % n))
    return out


def like(apk, needle, lang, root):
    """列出 .so 的 rodata 里「包含 needle」的全部字面量。

    同一个英文串往往在二进制里有多份拷贝，只差结尾几个字符
    （`x realtime` / `x realtime\\n` / `x realtime @ `）。改一条之前先用这个
    把它们全列出来，免得改完发现界面上还剩一半。
    """
    import zipfile

    from . import po as po_mod

    try:
        path = so_name(apk)
        data = zipfile.ZipFile(apk).read(path)
    except KeyError:
        print('no %s in the APK' % path)
        return
    e = elf.Elf(data)
    strs = elf.rodata_strings(data, e)

    known = {}
    po_path = os.path.join(root, 'po', '%s.po' % lang)
    if os.path.exists(po_path):
        for x in po_mod.load(po_path):
            if x.ctxt == 'elf':
                known[x.msgid] = x.msgstr

    hits = sorted((s, va) for va, s in strs.items() if needle in s)
    print('%d literals contain %r' % (len(hits), needle))
    for s, va in hits:
        done = known.get(s)
        mark = done if done else ('—' if s not in known else '')
        print('  %#010x %2d  %-44r %s' % (va, len(s.encode()), s, mark))


CONST_RE = re.compile(r'const-string(?:/jumbo)?\s+[vp]\d+\s*,\s*"((?:[^"\\]|\\.)*)"')
APP_SMALI = os.path.join('com', 'foobar2000', 'foobar2000')
# all-caps group titles (PLAYBACK, UTILITIES, ...), 3..18 chars, no punctuation
HEADER_RE = re.compile(r'^[A-Z][A-Z ]{2,17}$')
KEYLIKE = re.compile(r'^(Android|core|ui|display|library|playback)\.')


def smali_unescape(s):
    out, i = [], 0
    while i < len(s):
        c = s[i]
        if c == '\\' and i + 1 < len(s):
            n = s[i + 1]
            if n == 'u' and i + 5 < len(s):
                out.append(chr(int(s[i + 2:i + 6], 16)))
                i += 6
                continue
            out.append({'n': '\n', 't': '\t', 'r': '\r', '"': '"', "'": "'",
                        '\\': '\\'}.get(n, n))
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def smali_escape(s):
    return (s.replace('\\', '\\\\').replace('"', '\\"')
             .replace('\n', '\\n').replace('\t', '\\t').replace('\r', '\\r'))


def smali_files(tree, include_default_package=False):
    for name in sorted(os.listdir(tree)):
        if not name.startswith('smali'):
            continue
        base = os.path.join(tree, name)
        root = os.path.join(base, APP_SMALI)
        if os.path.isdir(root):
            for dirpath, _dirs, files in os.walk(root):
                for f in files:
                    if f.endswith('.smali'):
                        yield os.path.join(dirpath, f)
        if include_default_package:
            # Obfuscated helpers live in the default package (dg.smali, ga.smali,
            # ha.smali ...), outside APP_SMALI - they hold real UI strings too.
            for f in sorted(os.listdir(base)):
                path = os.path.join(base, f)
                if f.endswith('.smali') and os.path.isfile(path):
                    yield path


def is_smali_ui(s):
    if not (2 <= len(s) <= 90):
        return False
    if any(c in s for c in '%\n\r\t\\{}<>'):
        return False
    if KEYLIKE.match(s) or s.startswith('http'):
        return False
    if HEADER_RE.match(s):
        return True
    if is_ui_text(s):
        return True
    # short button labels that the elf filter would reject (Add, Cancel, ...)
    return bool(re.match(r'^[A-Z][a-z]{1,14}$', s))


def scan_smali(tree):
    out = []
    for path in smali_files(tree):
        try:
            text = open(path, encoding='utf-8', errors='replace').read()
        except OSError:
            continue
        cls = os.path.basename(path)[:-6]
        for m in CONST_RE.finditer(text):
            val = smali_unescape(m.group(1))
            if is_smali_ui(val):
                out.append(po.Entry(ctxt='smali', msgid=val,
                                    refs=['smali:%s' % cls]))
    return out


def scan_arsc(tree):
    path = os.path.join(tree, 'res', 'values', 'strings.xml')
    if not os.path.exists(path):
        return []
    out = []
    for m in re.finditer(r'<string name="([^"]+)">(.*?)</string>',
                         open(path, encoding='utf-8').read(), re.S):
        key, val = m.group(1), m.group(2)
        if any(key.startswith(p) for p in SKIP_ARSC):
            continue
        if not val or val.startswith('@') or len(val) > 80:
            continue
        out.append(po.Entry(ctxt='arsc', msgid=val, refs=['arsc:' + key]))
    return out


def scan_layout(tree):
    out = []
    layout_dir = os.path.join(tree, 'res', 'layout')
    if not os.path.isdir(layout_dir):
        return out
    for name in sorted(os.listdir(layout_dir)):
        if not name.endswith('.xml'):
            continue
        path = os.path.join(layout_dir, name)
        txt = open(path, encoding='utf-8').read()
        for m in TEXT_RE.finditer(txt):
            val = m.group(1)
            if len(val) < 2 or len(val) > 90:
                continue
            out.append(po.Entry(ctxt='layout', msgid=val,
                                refs=['layout:%s' % name]))
    # de-duplicate, keeping the first reference
    seen, uniq = set(), []
    for e in out:
        if e.msgid in seen:
            continue
        seen.add(e.msgid)
        uniq.append(e)
    return uniq


def dedupe(entries):
    """One entry per (layer, english); merge the reference comments.

    The same text can live at several addresses (three `Default` strings, for
    example).  A PO file must not contain the same (msgctxt, msgid) twice, so
    they collapse into one entry here.
    """
    out = {}
    for e in entries:
        k = e.key
        if k in out:
            for r in e.refs:
                if r not in out[k].refs:
                    out[k].refs.append(r)
        else:
            out[k] = e
    return list(out.values())


def scan(apk, lang='zh_CN', repo_root='.'):
    tree = os.path.join(repo_root, 'build', 'apktool')
    decode(apk, tree)
    so = os.path.join(tree, *SO_NAME.split('/'))
    if not os.path.exists(so):
        raise RuntimeError('%s not found in the APK' % SO_NAME)

    scanned = dedupe(scan_elf(so) + scan_arsc(tree) + scan_layout(tree)
                     + scan_smali(tree))
    po_path = os.path.join(repo_root, 'po', '%s.po' % lang)
    old = po.load(po_path)
    merged, stats = po.merge(old, scanned)
    po.save(po_path, merged)
    print('scanned %d translatable strings: %d kept, %d new, %d dropped'
          % (len(scanned), stats['kept'], stats['new'], stats['dropped']))
    print('wrote', po_path)
    todo = sum(1 for e in merged if not e.msgstr)
    print('%d of %d entries still need a translation' % (todo, len(merged)))
    return merged
