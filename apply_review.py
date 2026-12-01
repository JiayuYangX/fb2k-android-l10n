"""Apply the reviewer's corrections (round 1)."""
import sys
sys.path.insert(0, '.')

from fb2kl10n import po

PATH = 'po/zh_CN.po'

# msgid -> new msgstr   (None means "add this translation")
EDITS = {
    # 产品名统一为「foobar2000 移动版」
    'Welcome to foobar2000 mobile': '欢迎使用 foobar2000 移动版',
    'foobar2000 mobile setup': 'foobar2000 移动版设置',
    'Transfer music to foobar2000 mobile': '把音乐传输到 foobar2000 移动版',
    'foobar2000 mobile': 'foobar2000 移动版',
    'foobar2000 Mobile': 'foobar2000 移动版',
    'This skin requires a newer version of foobar2000 mobile':
        '该皮肤需要更新版本的 foobar2000 移动版',
    'This will kill the current foobar2000 mobile instance. Are you sure':
        '这会强制结束当前的 foobar2000 移动版进程，确定吗？',
    # 跟 PC 汉化版统一
    'Repeat': '重复',
    # 用户偏好，宽度待实测
    'Console': '控制台',
}

entries = po.load(PATH)
hit, miss = set(), []
for e in entries:
    if e.msgid in EDITS:
        old = e.msgstr
        e.msgstr = EDITS[e.msgid]
        hit.add(e.msgid)
        print('  %-10s %-52r %r -> %r' % (e.ctxt, e.msgid[:50], old, e.msgstr))
for k in EDITS:
    if k not in hit:
        miss.append(k)
if miss:
    print('!! not found:', miss)
po.save(PATH, entries)
print('updated %d entries' % len(hit))
