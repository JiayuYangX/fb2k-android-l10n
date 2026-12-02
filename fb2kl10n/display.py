"""Generate a smali helper *inside* an existing class (BrowseItem) and hook its
text getters - adding a brand new class file made apktool's smali choke.

Usage (build.py): display.apply_display(tree, [(en, zh), ...])
"""
import os
import re

HELPER = '''
# ---- fb2kl10n display-time substitution -------------------------------
.method public static l10ntr(Ljava/lang/String;)Ljava/lang/String;
    .locals 1
    if-eqz p0, :fin

%s
:fin
    return-object p0
.end method
'''


def _escape(s):
    return s.replace('\\', '\\\\').replace('"', '\\"')


def build_method(pairs):
    body = []
    last = len(pairs) - 1
    for i, (en, zh) in enumerate(pairs):
        nxt = ':fin' if i == last else ':c%d' % i
        body.append('    const-string v0, "%s"' % _escape(en))
        body.append('    invoke-virtual {p0, v0}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z')
        body.append('    move-result v0')
        body.append('    if-eqz v0, %s' % nxt)
        body.append('    const-string p0, "%s"' % _escape(zh))
        body.append('    return-object p0')
        if i != last:
            body.append(':c%d' % i)
    return HELPER % ('\n'.join(body))


HOOKS = ('getTitle', 'getSubTitle')


def apply_display(tree, pairs):
    if not pairs:
        return 0
    limit = os.environ.get('FB2K_DISPLAY_LIMIT')
    if limit:
        pairs = pairs[:int(limit)]

    target = None
    for d in os.listdir(tree):
        if not d.startswith('smali'):
            continue
        p = os.path.join(tree, d, 'com', 'foobar2000', 'foobar2000')
        if os.path.isdir(p):
            target = p
            break
    if target is None:
        return 0

    path = os.path.join(target, 'BrowseItem.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n display-time' in text:
        return 0

    hooked = 0
    for name in HOOKS:
        m = re.search(r'(\.method public %s\(\)Ljava/lang/String;\n(.*?)\n\.end\s*method)'
                      % name, text, re.S)
        if not m:
            continue
        body = m.group(2)
        mres = re.search(r'\n\s*move-result-object (p0|v0)', body)
        if not mres:
            continue
        reg = mres.group(1)
        keep = mres.group(0)
        ins = (keep + '\n\n    invoke-static {%s}, Lcom/foobar2000/foobar2000/'
               'BrowseItem;->l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
               '    move-result-object %s' % (reg, reg))
        new_body = body[:mres.start()] + ins + body[mres.end():]
        text = text[:m.start(2)] + new_body + text[m.end(2):]
        hooked += 1

    if hooked:
        text += build_method(pairs)
        open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hooked
