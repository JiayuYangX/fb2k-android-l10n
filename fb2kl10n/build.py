"""Assemble a localized APK: patch .so, write res/values-<lang>, rebuild, sign."""
import os
import re
import shutil
import subprocess
import zipfile

from . import elf, po, scan, width, display, skin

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
    name = scan.so_name(apk)
    abi = scan.so_abi(name)
    with zipfile.ZipFile(apk) as z:
        orig = z.read(name)
    if abi != scan.SUPPORTED_ABI:
        # 非 AArch64 无法复用重定向逻辑，退化为字节级原地覆盖
        patched, report = elf.apply_bytes(orig, translations)
    else:
        e = elf.Elf(orig)
        patched, report = elf.apply(orig, e, translations)
    dest = os.path.join(tree, *name.split('/'))
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    open(dest, 'wb').write(patched)
    return report


def write_values(tree, lang, entries):
    """Generate res/values-<lang>/fb2k.xml from the arsc entries.

    The resource key comes from the entry's `arsc:<key>` reference; falling back
    to a text lookup is ambiguous (several keys can share the same English
    value, and picking the wrong one collides with the library's own zh-rCN).
    """
    if not entries:
        return 0
    d = os.path.join(tree, 'res', 'values-%s' % lang.replace('_', '-r'))
    os.makedirs(d, exist_ok=True)
    lines = ['<?xml version="1.0" encoding="utf-8"?>', '<resources>']
    n = 0
    existing = _existing_keys(d)
    for e in entries:
        key = _key_from_refs(e) or _arsc_key(tree, e.msgid)
        if not key or key.startswith(('abc_', 'androidx_')):
            continue
        if key in existing:
            # the library's values-zh-rCN already defines it; a second
            # definition makes aapt2 abort with "conflicting value"
            continue
        lines.append('    <string name="%s">%s</string>' % (key, _xml_escape(e.msgstr)))
        n += 1
    lines.append('</resources>')
    open(os.path.join(d, 'fb2k.xml'), 'w', encoding='utf-8').write('\n'.join(lines) + '\n')
    return n


def _existing_keys(values_dir):
    path = os.path.join(values_dir, 'strings.xml')
    if not os.path.exists(path):
        return set()
    return set(re.findall(r'<string name="([^"]+)"', open(path, encoding='utf-8').read()))


def _key_from_refs(entry):
    for r in entry.refs or ():
        if r.startswith('arsc:'):
            return r[5:]
    return None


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
    res_dir = os.path.join(tree, 'res')
    if not os.path.isdir(res_dir):
        return 0
    # 除 res/layout 外，还有 layout-land / layout-large / layout-large-land /
    # layout-television / layout-watch 等限定符目录，横屏向导就放在 layout-land。
    dirs = [os.path.join(res_dir, d) for d in os.listdir(res_dir)
            if d.startswith('layout') and os.path.isdir(os.path.join(res_dir, d))]
    attrs = ('text', 'hint', 'title', 'summary', 'contentDescription')
    paths = []
    for d in dirs:
        for name in os.listdir(d):
            if name.endswith('.xml'):
                paths.append(os.path.join(d, name))
    for path in paths:
        name = os.path.basename(path)
        txt = open(path, encoding='utf-8').read()
        out = txt
        for en, zh in translations.items():
            for a in attrs:
                out = out.replace('android:%s="%s"' % (a, en),
                                  'android:%s="%s"' % (a, _xml_escape(zh)))
        if out != txt:
            open(path, 'w', encoding='utf-8').write(out)
            n += 1
    return n


SMALI_CONST = re.compile(r'(const-string(?:/jumbo)?\s+[vp]\d+\s*,\s*)"((?:[^"\\]|\\.)*)"')


def apply_smali(tree, translations):
    """Rewrite `const-string` values inside the app package's smali files."""
    if not translations:
        return 0, 0
    files = hits = 0
    for path in scan.smali_files(tree, include_default_package=True):
        text = open(path, encoding='utf-8').read()

        def repl(m):
            nonlocal hits
            if scan.smali_unescape(m.group(2)) in translations:
                hits += 1
                zh = translations[scan.smali_unescape(m.group(2))]
                return m.group(1) + '"' + scan.smali_escape(zh) + '"'
            return m.group(0)

        new = SMALI_CONST.sub(repl, text)
        if new != text:
            open(path, 'w', encoding='utf-8', newline='\n').write(new)
            files += 1
    return files, hits



def stamp_version(tree, release):
    """把 versionName 写成 `<上游>-rN`，versionCode 写成 `<上游>*100+N`。

    同一个上游版本可以发布多次修订，versionCode 必须逐次递增，
    否则设备上从 r1 覆盖安装 r2 时可能被拒绝。
    """
    path = os.path.join(tree, 'apktool.yml')
    if not os.path.exists(path):
        print('!! apktool.yml not found, version left unchanged')
        return
    text = open(path, encoding='utf-8').read()
    name = re.search(r'versionName:\s*(\S+)', text)
    code = re.search(r'versionCode:\s*(\d+)', text)
    if not (name and code):
        print('!! version fields missing, version left unchanged')
        return
    new_name = '%s-r%s' % (name.group(1), release)
    new_code = int(code.group(1)) * 100 + int(release)
    text = text.replace(name.group(0), 'versionName: %s' % new_name)
    text = text.replace(code.group(0), 'versionCode: %d' % new_code)
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    print('version: %s (%d)' % (new_name, new_code))


def build(apk, lang='zh_CN', repo_root='.', out=None, keep_tree=False,
          release=None, skip=None):
    # skip: 逗号分隔的层名，用于排查问题时逐层关闭
    # 可选 elf / arsc / layout / skin / smali / display
    off = set(x.strip() for x in (skip or '').split(',') if x.strip())
    po_path = os.path.join(repo_root, 'po', '%s.po' % lang)
    entries = po.load(po_path)
    if not entries:
        raise RuntimeError('no translations in %s - run `make scan` first' % po_path)
    tr = po.as_map(entries)

    tree = scan.decode(apk, os.path.join(repo_root, 'build', 'apktool'))
    if release:
        stamp_version(tree, release)
    report = ({} if 'elf' in off
              else repack_elf(apk, tree, tr.get('elf', {})))
    n_vals = (0 if 'arsc' in off else
              write_values(tree, lang, [e for e in entries
                                        if e.ctxt == 'arsc' and e.msgstr]))
    n_layout = (0 if 'layout' in off
                else apply_layouts(tree, tr.get('layout', {})))
    n_skin, n_skin_txt = ((0, 0) if 'skin' in off
                          else skin.apply_skins(tree, tr.get('skin', {})))
    n_smali_files, n_smali = ((0, 0) if 'smali' in off
                              else apply_smali(tree, tr.get('smali', {})))
    n_disp = (0 if 'display' in off else display.apply_display(
        tree, [(e.msgid, e.msgstr) for e in entries
               if e.ctxt == 'display' and e.msgstr]))
    n_sub = (0 if 'display' in off else display.apply_replace_hook(
        tree, [(e.msgid, e.msgstr) for e in entries
               if e.ctxt == 'replace' and e.msgstr]))
    n_hdr = display.apply_header_hook(tree) if n_disp else 0
    n_btn = display.apply_button_hook(tree) if n_disp else 0
    n_menu = display.apply_menu_hook(tree) if n_disp else 0
    n_cover = display.apply_playback_menu_hook(tree) if n_disp else 0
    n_sub2 = display.apply_subtitle_hook(tree) if n_disp else 0
    n_adv = display.apply_settext_hook(tree, 'PrefsAdvanced.smali',
                                       'makeButtonRow') if n_disp else 0
    n_bench = display.apply_settext_hook(tree, 'BenchmarkNSI.smali',
                                         'setRowText') if n_disp else 0
    n_status = (display.apply_status_text_hooks(
        tree, 'PrefsAdvanced.smali', display.STATUS_TEXT_METHODS)
        if n_disp else 0)
    n_dlg = display.apply_dialog_hook(tree) if n_disp else 0
    n_val = display.apply_arg_hook(tree, 'PrefsAdvanced.smali', 'setTextVal',
                                   'p2') if n_disp else 0
    n_slider = display.apply_method_text_hook(tree, 'PrefsAdvanced.smali',
                                              'editItemSlider') if n_disp else 0
    n_slider2 = display.apply_argdict_hook(tree) if n_disp else 0
    n_rg = display.apply_rg_hook(
        tree, [e for e in entries if e.ctxt == 'replace' and e.msgstr]) if n_disp else 0

    unsigned = os.path.join(repo_root, 'build', 'rebuilt.apk')
    if os.path.exists(unsigned):
        os.remove(unsigned)
    run([shutil.which('apktool'), 'b', tree, '-o', unsigned], 'apktool b')
    if not os.path.exists(unsigned):
        # apktool.bat returns 0 even when aapt2 fails; never trust the exit code
        raise RuntimeError('apktool b produced no output - check the aapt2 errors above')

    zipalign, apksigner = find_tools()
    aligned = os.path.join(repo_root, 'build', 'aligned.apk')
    try:
        run([zipalign, '-P', '16', '-f', '4', unsigned, aligned], 'zipalign')
    except RuntimeError as exc:
        # 旧版 build-tools 没有 -P（16 KiB 页对齐），退回 -p（4 KiB）
        if 'unknown flag' not in str(exc):
            raise
        print('zipalign: -P 不受支持，退回 -p')
        run([zipalign, '-p', '-f', '4', unsigned, aligned], 'zipalign')

    ks = os.path.join(repo_root, 'keystore.p12')
    if not os.path.exists(ks):
        raise RuntimeError('keystore.p12 missing - run `make key` once')
    if out is None:
        base = os.path.basename(apk).replace('.apk', '')
        suffix = '-r%s' % release if release else ''
        out = os.path.join(repo_root, 'build', '%s-%s%s.apk'
                              % (base, lang, suffix))
    run([apksigner, 'sign', '--ks', ks, '--ks-type', 'PKCS12',
         '--ks-pass', 'pass:android', '--ks-key-alias', 'fb2k',
         '--v1-signing-enabled', 'false', '--v2-signing-enabled', 'true',
         '--v3-signing-enabled', 'true', '--v4-signing-enabled', 'false',
         '--out', out, aligned], 'apksigner sign')
    verify(out)

    print('elf:     %d strings, %d inline refs, %d relocations (%s)'
          % (report.get('applied', 0), report.get('adds', 0),
             report.get('relocs', 0), report.get('phdr', 'skipped')))
    print('arsc:    %d strings' % n_vals)
    print('layout:  %d files touched' % n_layout)
    print('skin:    %d files, %d strings' % (n_skin, n_skin_txt))
    print('smali:   %d const-string replaced in %d files' % (n_smali, n_smali_files))
    print('display: %d entries, %d getters hooked' % (
        len([e for e in entries if e.ctxt == 'display' and e.msgstr]), n_disp))
    print('replace: %d substring rules, %d hooks' % (
        len([e for e in entries if e.ctxt == 'replace' and e.msgstr]), n_sub))
    print('header:  %d hook' % n_hdr)
    print('button:  %d hook' % n_btn)
    print('menu:    %d hook' % n_menu)
    print('cover:   %d hook' % n_cover)
    print('rg:      %d hooks' % n_rg)
    print('subtitle:%d hook' % n_sub2)
    print('adv:     %d hook' % n_adv)
    print('bench:   %d hook' % n_bench)
    print('status:  %d hook' % n_status)
    print('dialog:  %d hook' % n_dlg)
    print('rowval:  %d hook' % n_val)
    print('slider:  %d hook' % n_slider)
    print('slider2: %d hook' % n_slider2)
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
