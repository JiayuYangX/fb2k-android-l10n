"""仓库自检：PO 结构、占位符、术语一致性、文档链接。

供本地与 CI 共用。错误以非零退出码结束，术语类问题只作提示。
"""

import os
import re

from . import po

PLACEHOLDER = re.compile(r'%[sdufxX%]')
LINK = re.compile(r'\]\((?!https?:|#|mailto:)([^)]+)\)')

# 术语表里最不该走样的几组，命中英文时要求译文包含对应中文
STRICT_TERMS = [
    ('Track', '音轨'),
    ('Item', '条目'),
    ('Media Library', '媒体库'),
    ('Playlist', '播放列表'),
    ('ReplayGain', '播放增益'),
]


def _placeholders(s):
    return sorted(PLACEHOLDER.findall(s))


def _glossary(root):
    path = os.path.join(root, 'po', 'glossary.tsv')
    terms = []
    if not os.path.exists(path):
        return terms
    for line in open(path, encoding='utf-8'):
        if not line.strip() or line.startswith('#'):
            continue
        parts = line.rstrip('\n').split('\t')
        if len(parts) >= 2 and parts[0] and parts[1]:
            terms.append((parts[0], parts[1]))
    return terms


def _docs(root):
    out = []
    for dirpath, _dirs, files in os.walk(root):
        if '.git' in dirpath or 'build' in dirpath.split(os.sep):
            continue
        for name in files:
            if name.endswith('.md'):
                out.append(os.path.join(dirpath, name))
    return out


def run(root, lang='zh_CN'):
    errors = []
    warnings = []

    po_path = os.path.join(root, 'po', '%s.po' % lang)
    if not os.path.exists(po_path):
        print('missing %s' % po_path)
        return 1
    entries = po.load(po_path)

    # 1. 重复条目
    seen = set()
    for e in entries:
        key = (e.ctxt, e.msgid)
        if key in seen:
            errors.append('duplicate entry: %s %r' % (e.ctxt, e.msgid))
        seen.add(key)

    # 2. 占位符
    for e in entries:
        if not e.msgstr:
            continue
        a, b = _placeholders(e.msgid), _placeholders(e.msgstr)
        if a != b:
            errors.append('placeholder mismatch: %r -> %r' % (e.msgid, e.msgstr))

    # 3. 术语
    for english, chinese in _glossary(root):
        if (english, chinese) not in STRICT_TERMS:
            continue
        pattern = re.compile(r'\b%s\b' % re.escape(english), re.IGNORECASE)
        for e in entries:
            if e.msgstr and pattern.search(e.msgid) and chinese not in e.msgstr:
                warnings.append('term %s -> %s not used: %r'
                                % (english, chinese, e.msgstr))

    # 4. 文档链接
    for path in _docs(root):
        base = os.path.dirname(path)
        text = open(path, encoding='utf-8', errors='replace').read()
        for target in LINK.findall(text):
            target = target.split('#')[0].strip()
            if not target or target.startswith('/'):
                continue      # 站内绝对路径由 GitHub 解析，不检查文件系统
            if not os.path.exists(os.path.join(base, target)):
                errors.append('broken link in %s: %s'
                              % (os.path.relpath(path, root), target))

    for w in warnings[:20]:
        print('warn  ' + w)
    if len(warnings) > 20:
        print('warn  ... %d more' % (len(warnings) - 20))
    for err in errors[:40]:
        print('error ' + err)
    if len(errors) > 40:
        print('error ... %d more' % (len(errors) - 40))

    print('\n%d entries, %d translated, %d errors, %d warnings'
          % (len(entries), sum(1 for e in entries if e.msgstr),
             len(errors), len(warnings)))
    return 1 if errors else 0
