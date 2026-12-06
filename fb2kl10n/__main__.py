"""Command line entry point: python -m fb2kl10n <command>."""
import argparse
import os
import subprocess
import sys

from . import audit, build as build_mod, config
from . import fetch as fetch_mod, lint
from . import device, po, scan, width

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def cmd_scan(a):
    if a.like:
        scan.like(a.apk, a.like, a.lang, ROOT)
        return
    scan.scan(a.apk, a.lang, ROOT)


def cmd_fetch(a):
    fetch_mod.fetch(ROOT, a.abi, a.version, a.force)
    return 0


def cmd_build(a):
    cfg = config.load(ROOT)
    jobs = []
    if a.apk:
        jobs.append(a.apk)
    else:
        abis = cfg.get('abis') or ['arm64']
        if a.all:
            wanted = abis
        elif a.abi:
            wanted = a.abi
        else:
            wanted = abis[:1]
        for abi in wanted:
            path = config.local_path(ROOT, cfg['version'], abi)
            if not os.path.exists(path):
                raise SystemExit('缺少 %s，先执行 scan/fetch' % path)
            jobs.append(path)

    for i, apk in enumerate(jobs):
        out = a.out if len(jobs) == 1 else None
        build_mod.build(apk, a.lang, ROOT, out=out, keep_tree=a.keep_tree,
                    skip=a.skip,
                        release=a.release)
    return 0


def cmd_lint(a):
    return lint.run(ROOT, a.lang)


def cmd_verify(a):
    build_mod.verify(a.apk)
    entries = po.load(os.path.join(ROOT, 'po', '%s.po' % a.lang))
    bad = []
    for e in entries:
        if not e.msgstr:
            continue
        ok, budget, actual = width.check(e.msgid, e.msgstr)
        if not ok:
            bad.append((e, budget, actual))
    if bad:
        print('\n%d translations are wider than the English original '
              '(may be clipped):' % len(bad))
        for e, b, act in bad[:20]:
            print('  %-40r %s -> %s  (%d > %d)' % (e.msgid, e.msgstr, e.ctxt, act, b))

    # 有条目、译文为空、但界面资源里确实出现的（漏翻）
    unsigned = os.path.join(ROOT, 'build', 'apktool')
    if os.path.isdir(unsigned):
        gaps = audit.untranslated_in_resources(unsigned, entries)
        if gaps:
            print('\n%d entries exist in the resources but have no translation:'
                  % len(gaps))
            for ctxt, msgid in gaps[:30]:
                print('  %-8s %r' % (ctxt, msgid))
    return 0


def cmd_preview(a):
    entries = po.load(os.path.join(ROOT, 'po', '%s.po' % a.lang))
    out = os.path.join(ROOT, 'build', 'preview.html')
    os.makedirs(os.path.dirname(out), exist_ok=True)
    rows = []
    for e in entries:
        ok, budget, actual = width.check(e.msgid, e.msgstr) if e.msgstr else (True, 0, 0)
        status = 'todo' if not e.msgstr else ('wide' if not ok else 'ok')
        rows.append((e.ctxt, e.msgid, e.msgstr, status, budget, actual,
                     ' '.join(e.refs)))
    order = {'todo': 0, 'wide': 1, 'ok': 2}
    rows.sort(key=lambda r: (order[r[3]], r[0], r[1]))
    html = ['<!doctype html><meta charset="utf-8"><title>translation preview</title>',
            '<style>body{font:14px/1.5 system-ui;margin:24px}table{border-collapse:collapse;width:100%}'
            'th,td{border-bottom:1px solid #ddd;padding:4px 8px;text-align:left;vertical-align:top}'
            '.todo{background:#fff4e5}.wide{background:#ffe8e8}.ok{color:#666}'
            'code{color:#666;font-size:12px}</style>',
            '<h1>%s</h1>' % a.lang,
            '<p>%d entries, %d translated, %d pending</p>'
            % (len(rows), sum(1 for r in rows if r[3] != 'todo'),
               sum(1 for r in rows if r[3] == 'todo')),
            '<table><tr><th>layer</th><th>English</th><th>translation</th>'
            '<th>width</th><th>status</th><th>where</th></tr>']
    for ctxt, en, zh, st, b, act, refs in rows:
        html.append('<tr class="%s"><td>%s</td><td>%s</td><td>%s</td><td>%s</td>'
                    '<td>%s</td><td><code>%s</code></td></tr>'
                    % (st, ctxt, _h(en), _h(zh), ('%d/%d' % (act, b)) if zh else '',
                       st, _h(refs[:80])))
    html.append('</table>')
    open(out, 'w', encoding='utf-8').write('\n'.join(html))
    print('wrote', out)


def _h(s):
    return (s or '').replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def cmd_test(a):
    serial = a.serial
    devs = device.devices()
    if not devs:
        print('no device; run `adb connect 127.0.0.1:<port>` first')
        return 1
    device.install(a.apk, serial=serial or devs[0])
    device.launch(serial=serial or devs[0])
    shot = os.path.join(ROOT, 'build', 'screenshot.png')
    device.screenshot(shot, serial=serial or devs[0])
    bad = device.crashes(serial=serial or devs[0])
    print('screenshot:', shot)
    print('crashes:', len(bad))
    for l in bad[:5]:
        print('  ', l)
    return 0 if not bad else 1


def cmd_key(a):
    ks = os.path.join(ROOT, 'keystore.p12')
    if os.path.exists(ks):
        print('keystore.p12 already exists - keep it, releases must share it')
        return 0
    keytool = 'keytool'
    subprocess.run([keytool, '-genkeypair', '-keystore', ks, '-storetype', 'PKCS12',
                    '-alias', 'fb2k', '-keyalg', 'RSA', '-keysize', '2048',
                    '-validity', '10000', '-dname', 'CN=fb2k l10n',
                    '-storepass', 'android', '-keypass', 'android'], check=True)
    print('generated', ks, '- BACK THIS FILE UP, losing it forces users to reinstall')
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog='fb2kl10n')
    sub = p.add_subparsers(dest='cmd', required=True)

    s = sub.add_parser('scan', help='scan an APK and refresh po/<lang>.po')
    s.add_argument('--apk', required=True)
    s.add_argument('--lang', default='zh_CN')
    s.add_argument('--like', metavar='TEXT',
                   help='只列出包含该片段的字面量（含末尾换行等变体）')
    s.set_defaults(func=cmd_scan)

    f = sub.add_parser('fetch', help='download the official APKs into src/')
    f.add_argument('--abi', action='append', choices=sorted(config.ABI_DIR),
                   help='只取指定架构，可重复；默认取 fb2k.json 里的 abis')
    f.add_argument('--version', help='覆盖 fb2k.json 里的版本号')
    f.add_argument('--force', action='store_true', help='已存在也重新下载')
    f.set_defaults(func=cmd_fetch)

    b = sub.add_parser('build', help='produce a localized APK')
    b.add_argument('--apk', help='显式指定原版 APK；省略时按 fb2k.json 从 src/ 取')
    b.add_argument('--abi', action='append', choices=sorted(config.ABI_DIR),
                   help='按 fb2k.json 的版本取指定架构，可重复')
    b.add_argument('--all', action='store_true',
                   help='构建 fb2k.json 里列出的全部架构')
    b.add_argument('--release', metavar='N',
                   help='版本后缀，写入 versionName 为 -rN，versionCode 乘 100 后加 N')
    b.add_argument('--lang', default='zh_CN')
    b.add_argument('-o', '--out')
    b.add_argument('--keep-tree', action='store_true')
    b.add_argument('--skip', default='', metavar='LAYERS',
                   help='逗号分隔的层名，构建时跳过'
                        '（elf/arsc/layout/skin/smali/display），用于排查问题')
    b.set_defaults(func=cmd_build)

    l = sub.add_parser('lint', help='check the PO, glossary and doc links')
    l.add_argument('--lang', default='zh_CN')
    l.set_defaults(func=cmd_lint)

    v = sub.add_parser('verify', help='check the signature and translation widths')
    v.add_argument('apk')
    v.add_argument('--lang', default='zh_CN')
    v.set_defaults(func=cmd_verify)

    pv = sub.add_parser('preview', help='render build/preview.html')
    pv.add_argument('--lang', default='zh_CN')
    pv.set_defaults(func=cmd_preview)

    t = sub.add_parser('test', help='install on the connected device and screenshot')
    t.add_argument('apk')
    t.add_argument('--serial')
    t.set_defaults(func=cmd_test)

    k = sub.add_parser('key', help='generate keystore.p12 (once)')
    k.set_defaults(func=cmd_key)

    a = p.parse_args(argv)
    return a.func(a) or 0


if __name__ == '__main__':
    sys.exit(main())
