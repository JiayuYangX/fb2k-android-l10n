"""Assemble a localized APK: patch .so, write res/values-<lang>, rebuild, sign."""
import os
import re
import shutil
import subprocess
import zipfile

from . import elf, po, scan, width

SO_NAME = scan.SO_NAME
TEXT_RE = scan.TEXT_RE


def find_tools():
    z = shutil.which('zipalign') or shutil.which('zipalign.exe')
    a = shutil.which('apksigner') or shutil.which('apksigner.bat')
    if z and a:
        return z, a
    raise RuntimeError('zipalign/apksigner not on PATH (install Android build-tools)')


def run(cmd, what):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError('%s failed:\n%s\n%s' % (what, r.stdout, r.stderr))
    return r.stdout


def repack_elf(apk, tree, translations):
    """Patch a *pristine* copy of libfoobar2000.so and drop it into the tree."""
    with zipfile.ZipFile(apk) as z:
        orig = z.read(SO_NAME)
    e = elf.Elf(orig)
    patched, report = elf.apply(orig, e, translations)
    dest = os.path.join(tree, *SO_NAME.split('/'))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    open(dest, 'wb').write(patched)
    return report


def write_values(tree, lang, translations):
    if not translations:
        return 0
    d = os.path.join(tree, 'res', 'values-%s' % lang.replace('_', '-r'))
    os.makedirs(d, exist_ok=True)
    lines = ['<?xml version="1.0" encoding="utf-8"?>', '<resources>']
    for en, zh in sorted(translations.items()):
        key = _arsc_key(tree, en)
        if not key:
            continue
        lines.append('    <string name="%s">%s</string>' % (key, _xml_escape(zh)))
    lines.append('</resources>')
    open(os.path.join(d, 'fb2k.xml'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    return len(lines) - 3


def _arsc_key(tree, english):
    path = os.path.join(tree, 'res', 'values', 'strings.xml')
    if not os.path.exists(path):
        return None
    for m in re.finditer(r'<string name="([^"]+)">%s</string>' % re.escape(english),
                         open(path, encoding='utf-8').read()):
        return m.group(1)
    return None


def _xml_escape(s):
    return (s.replace('&', '&amp;').replace('<', '&lt;')
             .replace('>', '&gt;').replace('"', '&quot;'))


def apply_layouts(tree, translations):
    if not translations:
        return 0
    n = 0
    layout_dir = os.path.join(tree, 'res', 'layout')
    if not os.path.isdir(layout_dir):
        return 0
    for name in os.listdir(layout_dir):
        if not name.endswith('.xml'):
            continue
        path = os.path.join(layout_dir, name)
        txt = open(path, encoding='utf-8').read()
        out = txt
        for en, zh in translations.items():
            out = out.replace('android:text="%s"' % en,
                              'android:text="%s"' % _xml_escape(zh))
        if out != txt:
            open(path, 'w', encoding='utf-8').write(out)
            n += 1
    return n


def build(apk, lang='zh_CN', repo_root='.', out=None, keep_tree=False):
    po_path = os.path.join(repo_root, 'po', '%s.po' % lang)
    entries = po.load(po_path)
    if not entries:
        raise RuntimeError('no translations in %s - run `make scan` first' % po_path)
    tr = po.as_map(entries)

    tree = scan.decode(apk, os.path.join(repo_root, 'build', 'apktool'))
    report = repack_elf(apk, tree, tr.get('elf', {}))
    n_vals = write_values(tree, lang, tr.get('arsc', {}))
    n_layout = apply_layouts(tree, tr.get('layout', {}))

    unsigned = os.path.join(repo_root, 'build', 'rebuilt.apk')
    run([shutil.which('apktool'), 'b', tree, '-o', unsigned], 'apktool b')

    zipalign, apksigner = find_tools()
    aligned = os.path.join(repo_root, 'build', 'aligned.apk')
    run([zipalign, '-P', '16', '-f', '4', unsigned, aligned], 'zipalign')

    ks = os.path.join(repo_root, 'keystore.p12')
    if not os.path.exists(ks):
        raise RuntimeError('keystore.p12 missing - run `make key` once')
    if out is None:
        base = os.path.basename(apk).replace('.apk', '')
        out = os.path.join(repo_root, 'build', '%s-%s.apk' % (base, lang))
    run([apksigner, 'sign', '--ks', ks, '--ks-type', 'PKCS12',
         '--ks-pass', 'pass:android', '--ks-key-alias', 'fb2k',
         '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true',
         '--v3-signing-enabled', 'true', '--v4-signing-enabled', 'false',
         '--out', out, aligned], 'apksigner sign')
    verify(out)

    print('elf:     %d strings, %d inline refs, %d relocations (%s)'
          % (report['applied'], report['adds'], report['relocs'], report['phdr']))
    print('arsc:    %d strings' % n_vals)
    print('layout:  %d files touched' % n_layout)
    print('built', out)
    if not keep_tree:
        shutil.rmtree(tree, ignore_errors=True)
    return out


def verify(apk):
    _, apksigner = find_tools()
    out = run([apksigner, 'verify', '--verbose', apk], 'apksigner verify')
    if 'DOES NOT VERIFY' in out:
        raise RuntimeError('apksigner: DOES NOT VERIFY\n' + out)
    for line in out.splitlines():
        if line.startswith(('Verifies', 'Verified using v2', 'Verified using v3',
                            'Number of signers')):
            print(' ', line)
    return True
