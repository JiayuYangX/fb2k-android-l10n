"""Display-time substitution for strings the app builds at runtime.

The browse tree titles are not literals: they are produced from tag-field names
(`album` -> `Album`).  Translating those names would break library lookups, so
instead we translate **the text on its way to the screen**:

  * append a static `l10ntr(String)String` to `BrowseItem.smali`, built from the
    `msgctxt "display"` entries of the PO file;
  * call it from `getTitle()` / `getSubTitle()` right after the native call
    returns.

The native side keeps its English identifiers; only the rendered string differs.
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

HOOKS = ('getTitle', 'getSubTitle')


def _escape(s):
    return (s.replace('\\', '\\\\').replace('"', '\\"')
             .replace('\n', '\\n').replace('\r', '\\r').replace('\t', '\\t'))


def build_method(pairs):
    """Return the smali source of l10ntr() for the given (english, chinese) list."""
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


def _app_package(tree):
    for name in os.listdir(tree):
        if not name.startswith('smali'):
            continue
        path = os.path.join(tree, name, 'com', 'foobar2000', 'foobar2000')
        if os.path.isdir(path):
            return path
    return None


def _return_value_match(body):
    """Find the move-result-object that feeds the method's `return-object`.

    A getter can contain several move-result-object instructions (getStatusText()
    first receives String[] from getStatusLines()), and `.line` directives sit
    between instructions - so look for the return statement first, then walk back
    to the nearest move-result-object writing the same register.
    """
    returns = list(re.finditer(r'return-object (p\d+|v\d+)', body))
    if not returns:
        return None
    for ret in reversed(returns):
        reg = ret.group(1)
        pat = r'\n\s*move-result-object (%s)\b' % reg
        for m in reversed(list(re.finditer(pat, body))):
            if m.start() < ret.start():
                return m
    return None


def apply_display(tree, pairs):
    """Append l10ntr() to BrowseItem and route its text getters through it."""
    if not pairs:
        return 0
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'BrowseItem.smali')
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
        result = _return_value_match(body)
        if not result:
            continue
        reg = result.group(1)
        insert = (result.group(0) +
                  '\n\n    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
                  'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
                  '    move-result-object %s' % (reg, reg))
        new_body = body[:result.start()] + insert + body[result.end():]
        text = text[:m.start(2)] + new_body + text[m.end(2):]
        hooked += 1

    if hooked:
        text += build_method(pairs)
        open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hooked


REPLACE_HELPER = '''
# ---- fb2kl10n substring replacement -----------------------------------
.method public static l10nsub(Ljava/lang/String;)Ljava/lang/String;
    .locals 2
    if-eqz p0, :out

%s
:out
    return-object p0
.end method
'''


def build_replace_method(pairs):
    body = []
    for src, dst in pairs:
        body.append('    const-string v0, "%s"' % _escape(src))
        body.append('    const-string v1, "%s"' % _escape(dst))
        body.append('    invoke-virtual {p0, v0, v1}, Ljava/lang/String;->replace('
                    'Ljava/lang/CharSequence;Ljava/lang/CharSequence;)Ljava/lang/String;')
        body.append('    move-result-object p0')
    return REPLACE_HELPER % ('\n'.join(body))


def apply_button_hook(tree):
    """Translate list-row buttons/titles built by the obfuscated adapters.

    frida showed these chains:
        FixedListView.onAttachedToWindow -> c1.getView -> ga.a -> setText("Reset")
        FixedListView.onAttachedToWindow -> c1.getView -> ha.a -> setText("Edit Radio URL")

    Both adapters live in the default package as `<x>.smali`, keep the label in
    field `b` and push it straight into a TextView.  Insert a dictionary lookup
    right after that field load - one rule per adapter file.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    smali_root = os.path.abspath(os.path.join(package, '..', '..', '..'))

    pattern = re.compile(
        r'(iget-object (p\d+|v\d+), p0, L[A-Za-z0-9_$]+;->b:Ljava/lang/String;)')
    hits = 0
    for name in sorted(os.listdir(smali_root)):
        if not name.endswith('.smali'):
            continue                      # default-package (obfuscated) classes only
        path = os.path.join(smali_root, name)
        text = open(path, encoding='utf-8', errors='replace').read()
        if 'fb2kl10n button' in text:
            continue
        for m in pattern.finditer(text):
            reg = m.group(2)
            after = text[m.end():m.end() + 600]
            if ('{%s, %s}' % ('p1', reg)) not in after or 'TextView;->setText' not in after:
                continue
            insert = (m.group(1) +
                      '\n\n    # fb2kl10n button\n'
                      '    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
                      'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
                      '    move-result-object %s\n\n'
                      '    invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
                      'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
                      '    move-result-object %s' % (reg, reg, reg, reg))
            text = text[:m.start()] + insert + text[m.end():]
            open(path, 'w', encoding='utf-8', newline='\n').write(text)
            hits += 1
            break
    return hits


MENU_HELPER = '''
# ---- fb2kl10n context menu titles --------------------------------------
.method public static l10nmenu(Landroid/view/Menu;)V
    .locals 4
    if-eqz p0, :out
    invoke-interface {p0}, Landroid/view/Menu;->size()I
    move-result v0
    const/4 v1, 0x0
:loop
    if-ge v1, v0, :out
    invoke-interface {p0, v1}, Landroid/view/Menu;->getItem(I)Landroid/view/MenuItem;
    move-result-object v2
    invoke-interface {v2}, Landroid/view/MenuItem;->getTitle()Ljava/lang/CharSequence;
    move-result-object v3
    if-eqz v3, :next
    invoke-virtual {v3}, Ljava/lang/Object;->toString()Ljava/lang/String;
    move-result-object v3
    invoke-static {v3}, Lcom/foobar2000/foobar2000/BrowseItem;->l10ntr(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v3
    invoke-interface {v2, v3}, Landroid/view/MenuItem;->setTitle(Ljava/lang/CharSequence;)Landroid/view/MenuItem;
:next
    add-int/lit8 v1, v1, 0x1
    goto :loop
:out
    return-void
.end method
'''


def apply_menu_hook(tree):
    """Translate context-menu (long-press) item titles.

    frida showed the popup is a plain Android ContextMenu filled by the native
    side (ListMenuItemView.setTitle <- MenuAdapter.getView).  Post-process the
    menu right before the app hands it over.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'Fb2kViewPager.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n context menu' in text:
        return 0
    m = re.search(r'\.method public final onCreateContextMenu\(Landroid/view/ContextMenu;\)V\n'
                  r'(.*?)\n\.end method', text, re.S)
    if not m:
        return 0
    body = m.group(1)
    pos = body.rfind('return-void')
    if pos < 0:
        return 0
    body = (body[:pos] +
            '\n\n    # fb2kl10n context menu\n'
            '    invoke-static {p1}, Lcom/foobar2000/foobar2000/BrowseItem;->'
            'l10nmenu(Landroid/view/Menu;)V\n\n    ' +
            body[pos:])
    text = text[:m.start(1)] + body + text[m.end(1):]
    # helper goes next to l10ntr (BrowseItem)
    helper_path = os.path.join(package, 'BrowseItem.smali')
    helper = open(helper_path, encoding='utf-8').read()
    if 'l10nmenu' not in helper:
        helper += MENU_HELPER
        open(helper_path, 'w', encoding='utf-8', newline='\n').write(helper)
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


def _hook_getter(tree, class_file, method_sig, helper_class, helper):
    """Insert `<helper>(result)` after every call to a native String getter."""
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    marker = 'fb2kl10n getter %s' % helper
    if marker in text:
        return 0
    cls = 'Lcom/foobar2000/foobar2000/%s;' % class_file[:-6]
    pattern = re.compile(
        r'invoke-direct \{p0[^}]*\}, %s->%s\s*'
        r'(?:\.line \d+\s*)*'
        r'move-result-object (p\d+|v\d+)' % (re.escape(cls), re.escape(method_sig)), re.S)
    hits = [0]

    def repl(m):
        hits[0] += 1
        reg = m.group(1)
        return (m.group(0) +
                '\n\n    # %s\n'
                '    invoke-static {%s}, %s->%s(Ljava/lang/String;)Ljava/lang/String;\n\n'
                '    move-result-object %s' %
                (marker, reg, helper_class, helper, reg))

    text = pattern.sub(repl, text)
    if not hits[0]:
        return 0
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hits[0]


def apply_rg_hook(tree, replace_pairs):
    """ReplayGain scanner: row titles (Scan/Clear/...) and their descriptions."""
    n = _hook_getter(tree, 'PrefsReplayGainData.smali',
                     'getRowTitle(I)Ljava/lang/String;',
                     'Lcom/foobar2000/foobar2000/BrowseItem;', 'l10ntr')
    if replace_pairs:
        n += _hook_getter(tree, 'PrefsReplayGainData.smali',
                          'getRowSubTitle(I)Ljava/lang/String;',
                          'Lcom/foobar2000/foobar2000/PrefsLibraryNSI;', 'l10nsub')
    return n


def apply_settext_hook(tree, class_file, method_name):
    """Map the argument of `TextView.setText(...)` inside one method.

    PrefsAdvanced.makeButtonRow renders rows like
    "图片缓存: 336 files, 82.5 MB" - the prefix is already translated, the counts
    are not.  Wrapping the setText argument in l10nsub covers them.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    marker = 'fb2kl10n settext %s' % method_name
    if marker in text:
        return 0
    m = re.search(r'\.method [^\n]* %s\([^\n]*\)L?[^\n]*\n(.*?)\n\.end\s*method'
                  % re.escape(method_name), text, re.S)
    if not m:
        return 0
    body = m.group(1)
    call = re.search(
        r'invoke-virtual \{(v\d+|p\d+), (v\d+|p\d+)\}, '
        r'Landroid/widget/TextView;->setText\(Ljava/lang/CharSequence;\)V', body)
    if not call:
        return 0
    view, arg = call.group(1), call.group(2)
    insert = ('invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
              'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
              '    move-result-object %s\n\n    ' % (arg, arg))
    body = body[:call.start()] + '# %s\n    %s' % (marker, insert) + body[call.start():]
    text = text[:m.start(1)] + body + text[m.end(1):]
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


def _find_smali_by(tree, needles):
    """按内容找被混淆的顶层类，返回 (路径, 类描述符) 或 None。

    R8 每次发版都会重命名这些类（2.26.3 的 dg/ag 到了 2.26.4 变成 eg/bg），
    所以钩子不能写死文件名，只能按被挂钩的方法里的固定特征去找。
    """
    package = _app_package(tree)
    if package is None:
        return None
    smali_root = os.path.abspath(os.path.join(package, '..', '..', '..'))
    if not os.path.isdir(smali_root):
        return None
    for name in sorted(os.listdir(smali_root)):
        if not name.endswith('.smali'):
            continue
        path = os.path.join(smali_root, name)
        try:
            text = open(path, encoding='utf-8', errors='ignore').read()
        except OSError:
            continue
        if all(n in text for n in needles):
            m = re.search(r'^\.class[^\n]* (L[^;\s]+;)', text, re.M)
            if m:
                return path, m.group(1)
    return None


def apply_argdict_hook(tree, class_file=None):
    """Map `TextView.setText` arguments in one class through both dictionaries.

    The slider dialog paints its value text there: 'none', 'default',
    '9 times' ... - exact entries plus the substring rules must both apply.
    The class is obfuscated (ag in 2.26.3, bg in 2.26.4), so when `class_file`
    is None it is located by the shape of its fields and listener interface.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    if class_file is None:
        found = _find_smali_by(tree, (
            'implements Landroid/widget/SeekBar$OnSeekBarChangeListener;',
            '.field public final synthetic b:Landroid/widget/SeekBar;',
            '.field public final synthetic e:Landroid/widget/TextView;'))
        if not found:
            return 0
        path = found[0]
    else:
        smali_root = os.path.abspath(os.path.join(package, '..', '..', '..'))
        path = os.path.join(smali_root, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    marker = 'fb2kl10n argdict'
    if marker in text:
        return 0
    pattern = re.compile(
        r'invoke-virtual \{(p\d+|v\d+), (p\d+|v\d+)\}, '
        r'Landroid/widget/TextView;->setText\(Ljava/lang/CharSequence;\)')
    hits = [0]

    def repl(m):
        hits[0] += 1
        view, arg = m.group(1), m.group(2)
        return ('invoke-virtual {%s}, Ljava/lang/Object;->toString()Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    # %s\n'
                '    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
                'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
                'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    %s'
                % (arg, arg, marker, arg, arg, arg, arg, m.group(0)))

    text = pattern.sub(repl, text)
    if not hits[0]:
        return 0
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hits[0]


STATUS_TEXT_METHODS = ('lambda$makeButtonRow$8', 'buttonAction', 'toggleItem',
                       'makeFilePickerRow', 'lambda$makeFilePickerRow$10')


def apply_status_text_hooks(tree, class_file, method_names):
    """Wrap every TextView.setText argument of the given methods with l10nsub.

    设置里的状态行画好之后还会被重画：点「清除」会再次调 buttonStatus() 并把结果
    setText 回捕获的 TextView，这条路不经过 makeButtonRow，所以刷新后的
    "Image cache: 0 files, 0 B" 只剩前缀是中文（那是 .so 里翻好的），
    " files" 仍是英文。这些 lambda / 动作方法就是刷新路径。

    这些 setText 的参数都是 Java String（buttonStatus / buttonDetail /
    Long.toString / stringGet 的结果），可以直接过 l10nsub（其内部对 null 安全）。
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    call_re = re.compile(
        r'invoke-virtual \{(?P<view>p\d+|v\d+), (?P<arg>p\d+|v\d+)\}, '
        r'Landroid/widget/TextView;->setText\(Ljava/lang/CharSequence;\)V')
    total = 0
    for name in method_names:
        marker = 'fb2kl10n status %s' % name
        if marker in text:
            continue
        m = re.search(r'\.method [^\n]* %s\([^\n]*\n(.*?)\n\.end method'
                      % re.escape(name), text, re.S)
        if not m:
            continue
        hits = [0]

        def repl(mm):
            hits[0] += 1
            arg = mm.group('arg')
            return ('# ' + marker + '\n'
                    '    invoke-static {' + arg + '}, Lcom/foobar2000/foobar2000/'
                    'PrefsLibraryNSI;->l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
                    '    move-result-object ' + arg + '\n\n    ' + mm.group(0))

        body = call_re.sub(repl, m.group(1))
        if not hits[0]:
            continue
        text = text[:m.start(1)] + body + text[m.end(1):]
        total += hits[0]
    if total:
        open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return total


def apply_method_text_hook(tree, class_file, method_name):
    """Wrap the `TextView.setText` arguments inside one method with both
    dictionaries (exact entries first, then the substring rules)."""
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    marker = 'fb2kl10n mtext %s' % method_name
    if marker in text:
        return 0
    m = re.search(r'(\.method [^\n]* %s\([^\n]*\n.*?)\n\.end\s*method'
                  % re.escape(method_name), text, re.S)
    if not m:
        return 0
    body = m.group(1)
    pattern = re.compile(
        r'invoke-virtual \{(p\d+|v\d+), (p\d+|v\d+)\}, '
        r'Landroid/widget/TextView;->setText\(Ljava/lang/CharSequence;\)')
    hits = [0]

    def repl(mm):
        hits[0] += 1
        view, arg = mm.group(1), mm.group(2)
        return ('invoke-virtual {%s}, Ljava/lang/Object;->toString()Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    # %s\n'
                '    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
                'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
                'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
                '    move-result-object %s\n\n'
                '    %s'
                % (arg, arg, marker, arg, arg, arg, arg, mm.group(0)))

    body = pattern.sub(repl, body)
    if not hits[0]:
        return 0
    text = text[:m.start(1)] + body + text[m.end(1):]
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hits[0]


def apply_subtitle_hook(tree):
    """Route BrowseItem.getSubTitle() through the substring rules.

    Subtitles look like "0 tracks, 0:00" - exact matching is useless there, so
    they go through the same `replace` rules the media-library status uses.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'BrowseItem.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n subtitle' in text:
        return 0
    m = re.search(r'\.method private getSubTitle\(\)Ljava/lang/String;\n(.*?)\n\.end\s*method',
                  text, re.S)
    if not m:
        return 0
    body = m.group(1)
    result = _return_value_match(body)
    if not result:
        return 0
    reg = result.group(1)
    insert = (result.group(0) +
              '\n\n    # fb2kl10n subtitle\n'
              '    invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
              'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
              '    move-result-object %s' % (reg, reg))
    new_body = body[:result.start()] + insert + body[result.end():]
    text = text[:m.start(1)] + new_body + text[m.end(1):]
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


DIALOG_HELPER = '''
# ---- fb2kl10n dialog item labels ---------------------------------------
.method public static l10narrcs([Ljava/lang/CharSequence;)[Ljava/lang/CharSequence;
    .locals 3
    if-eqz p0, :out
    const/4 v0, 0x0
:loop
    array-length v1, p0
    if-ge v0, v1, :out
    aget-object v1, p0, v0
    if-eqz v1, :next
    invoke-virtual {v1}, Ljava/lang/Object;->toString()Ljava/lang/String;
    move-result-object v1
    invoke-static {v1}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->l10nsub(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v1
    invoke-static {v1}, Lcom/foobar2000/foobar2000/BrowseItem;->l10ntr(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v1
    aput-object v1, p0, v0
:next
    add-int/lit8 v0, v0, 0x1
    goto :loop
:out
    return-object p0
.end method
'''


def apply_arg_hook(tree, class_file, method_name, reg):
    """Map one String parameter of a method through the exact dictionary.

    Used for `PrefsAdvanced.setTextVal(View, String)` - the right-hand value of
    a settings row (e.g. the Speex quality currently selected).
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, class_file)
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    marker = 'fb2kl10n arg %s' % method_name
    if marker in text:
        return 0
    m = re.search(r'(\.method [^\n]* %s\([^)\n]*Ljava/lang/String;\)[^\n]*\n\s*\.locals \d+\n)'
                  % re.escape(method_name), text)
    if not m:
        return 0
    insert = (m.group(1) +
              '\n    # %s\n'
              '    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
              'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
              '    move-result-object %s\n' % (marker, reg, reg))
    text = text[:m.start(1)] + insert + text[m.end(1):]
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


def apply_dialog_hook(tree):
    """Translate the items of the native-driven choice dialog.

    The DSP option lists (Speex quality, ...) are handed to
    `AlertDialog.Builder.setSingleChoiceItems`, built inside `dg.a` from an
    ArrayList; the strings themselves have no reachable reference in the binary,
    so the only place to translate them is here.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    find_ = _find_smali_by(tree, (
        'check-cast p1, [Ljava/lang/CharSequence;',
        'setSingleChoiceItems([Ljava/lang/CharSequence;I'))
    if not find_:
        return 0
    path, cls = find_
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n dialog' in text:
        return 0
    needle = 'check-cast p1, [Ljava/lang/CharSequence;'
    if needle not in text:
        return 0
    insert = (needle +
              '\n\n    # fb2kl10n dialog\n'
              '    invoke-static {p1}, %s->l10narrcs([Ljava/lang/CharSequence;)'
              '[Ljava/lang/CharSequence;\n\n'
              '    move-result-object p1' % cls)
    text = text.replace(needle, insert, 1)
    text += DIALOG_HELPER
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


def apply_replace_hook(tree, pairs):
    if not pairs:
        return 0
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'PrefsLibraryNSI.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n substring' in text:
        return 0
    m = re.search(r'(\.method private getStatusText\(\)Ljava/lang/String;\n(.*?)\n\.end\s*method)',
                  text, re.S)
    if not m:
        return 0
    body = m.group(2)
    result = _return_value_match(body)
    if not result:
        return 0
    reg = result.group(1)
    insert = (result.group(0) +
              '\n\n    invoke-static {%s}, Lcom/foobar2000/foobar2000/PrefsLibraryNSI;->'
              'l10nsub(Ljava/lang/String;)Ljava/lang/String;\n\n'
              '    move-result-object %s' % (reg, reg))
    new_body = body[:result.start()] + insert + body[result.end():]
    text = text[:m.start(2)] + new_body + text[m.end(2):]
    text += build_replace_method(pairs)
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1


ARRAY_HELPER = '''
# ---- fb2kl10n array substitution --------------------------------------
.method public static l10narr([Ljava/lang/String;)[Ljava/lang/String;
    .locals 3
    if-eqz p0, :out
    const/4 v0, 0x0
:loop
    array-length v1, p0
    if-ge v0, v1, :out
    aget-object v1, p0, v0
    invoke-static {v1}, Lcom/foobar2000/foobar2000/BrowseItem;->l10ntr(Ljava/lang/String;)Ljava/lang/String;
    move-result-object v1
    aput-object v1, p0, v0
    add-int/lit8 v0, v0, 0x1
    goto :loop
:out
    return-object p0
.end method
'''

HEADER_WRAPPER = '''
# ---- fb2kl10n header button labels ------------------------------------
.method private headerButtonNames()[Ljava/lang/String;
    .locals 1
    invoke-direct {p0}, Lcom/foobar2000/foobar2000/BrowseNSI;->headerButtonNamesN()[Ljava/lang/String;
    move-result-object v0
    invoke-static {v0}, Lcom/foobar2000/foobar2000/BrowseNSI;->l10narr([Ljava/lang/String;)[Ljava/lang/String;
    move-result-object v0
    return-object v0
.end method
'''


def apply_header_hook(tree):
    """Translate page header button labels (`BrowseNSI.headerButtonNames`).

    The method is `native`, and JNI binds by name - renaming it breaks the app,
    so instead every *call site* inside the class gets the result mapped:
    `move-result-object` -> `l10narr(...)`.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'BrowseNSI.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n array' in text:
        return 0

    pattern = re.compile(
        r'invoke-direct \{p0\}, Lcom/foobar2000/foobar2000/BrowseNSI;->'
        r'headerButtonNames\(\)\[Ljava/lang/String;\s*'
        r'(?:\.line \d+\s*)*'
        r'move-result-object (p\d+|v\d+)', re.S)
    hits = [0]

    def repl(m):
        hits[0] += 1
        reg = m.group(1)
        return (m.group(0) +
                '\n\n    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseNSI;->'
                'l10narr([Ljava/lang/String;)[Ljava/lang/String;\n\n'
                '    move-result-object %s' % (reg, reg))

    text = pattern.sub(repl, text)
    if not hits[0]:
        return 0
    text += ARRAY_HELPER
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return hits[0]


def apply_playback_menu_hook(tree):
    """Translate the playback cover menu (label plus type list).

    PlaybackMenu.setupAA builds it with a StringBuilder from English fragments plus
    the picture-type name, then hands it to Menu.add.  The type name itself cannot be
    translated in the .so: the same string is passed to the native
    Utility.canShowCurrentCover, which looks it up in its own table - a translated
    name makes that call return false and the entry disappears.

    The label is therefore translated here, after it has been built, via l10ntr.
    """
    package = _app_package(tree)
    if package is None:
        return 0
    path = os.path.join(package, 'PlaybackMenu.smali')
    if not os.path.exists(path):
        return 0
    text = open(path, encoding='utf-8').read()
    if 'fb2kl10n cover menu' in text:
        return 0
    m = re.search(r'\.method public static setupAA\([^\n]*\n(.*?)\n\.end method',
                  text, re.S)
    if not m:
        return 0
    body_text = m.group(1)
    # 顺序必须是：toString -> move-result-object -> 我们的调用，
    # 否则 move-result 拿不到结果，校验器直接拒绝。
    target = re.search(
        r'(invoke-virtual \{v\d+\}, Ljava/lang/StringBuilder;->toString\(\)Ljava/lang/String;\n)'
        r'((?:\s*\.line \d+\n|\s)*)(move-result-object (v\d+))', body_text)
    if not target:
        return 0
    call, between, move, reg = (target.group(1), target.group(2),
                                target.group(3), target.group(4))
    insert = (
        call + between + move +
        '\n    # fb2kl10n cover menu\n'
        '    invoke-static {%s}, Lcom/foobar2000/foobar2000/BrowseItem;->'
        'l10ntr(Ljava/lang/String;)Ljava/lang/String;\n\n'
        '    move-result-object %s' % (reg, reg))
    body_text = body_text[:target.start()] + insert + body_text[target.end():]

    # setupAA 还会把封面类型的单选列表加进同一个菜单；这些项在
    # Fb2kViewPager.onCreateContextMenu 的钩子执行时并不走那条分支，
    # 所以在方法返回前就地翻译整张菜单。
    tail = body_text.rfind('return-void')
    if tail > 0:
        body_text = (body_text[:tail] +
                     'invoke-static {p0}, Lcom/foobar2000/foobar2000/BrowseItem;->'
                     'l10nmenu(Landroid/view/Menu;)V\n\n    ' +
                     body_text[tail:])

    text = text[:m.start(1)] + body_text + text[m.end(1):]
    open(path, 'w', encoding='utf-8', newline='\n').write(text)
    return 1
