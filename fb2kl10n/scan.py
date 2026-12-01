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

SO_NAME = 'lib/arm64-v8a/libfoobar2000.so'

SKIP_ARSC = ('abc_', 'androidx_', 'action_bar', 'status_bar')
# things that are certainly not user-visible text: format strings, paths,
# C++ identifiers, java descriptors, hex blobs, template placeholders
UI_RE = re.compile(r'[%\n\r\t]|\\|://|::|NSt|0x[0-9a-fA-F]{4,}|\{\}|<[a-z]+>'
                   r'|^L[a-zA-Z0-9_/$]+;$|_')
TEXT_RE = re.compile(r'android:text="([^"@][^"]*)"')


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
            if len(val) < 3 or len(val) > 90:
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

    scanned = dedupe(scan_elf(so) + scan_arsc(tree) + scan_layout(tree))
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
