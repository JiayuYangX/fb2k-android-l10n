"""Minimal gettext PO reader/writer.

We only use a subset: msgctxt / msgid / msgstr plus comments.  Keeping our own
parser avoids depending on `polib` and keeps the file format stable.

Entry identity is (msgctxt, msgid).  The msgctxt is the *layer* name ('elf',
'arsc', ...), never a memory address, so translations survive app upgrades.
Addresses and file names live in `#:` comments and are regenerated on every
scan.
"""
import os
import re

_ESC = {'\\': '\\\\', '"': '\\"', '\n': '\\n', '\t': '\\t', '\r': '\\r'}
_UNESC = {'\\\\': '\\', '\\"': '"', '\\n': '\n', '\\t': '\t', '\\r': '\r'}


class Entry:
    def __init__(self, ctxt='', msgid='', msgstr='', refs=None, obsolete=False,
                 fuzzy=False, note=''):
        self.ctxt = ctxt
        self.msgid = msgid
        self.msgstr = msgstr
        self.refs = refs or []
        self.obsolete = obsolete
        self.fuzzy = fuzzy
        self.note = note

    @property
    def key(self):
        return (self.ctxt, self.msgid)

    def __repr__(self):
        return 'Entry(%r, %r, %r)' % (self.ctxt, self.msgid, self.msgstr)


def _quote(s):
    return '"' + ''.join(_ESC.get(c, c) for c in s) + '"'


def _unquote(s):
    out = []
    i = 0
    while i < len(s):
        if s[i] == '\\' and i + 1 < len(s):
            out.append(_UNESC.get(s[i:i + 2], s[i + 1]))
            i += 2
        else:
            out.append(s[i])
            i += 1
    return ''.join(out)


def load(path):
    """Parse a .po file into a list of Entry."""
    if not os.path.exists(path):
        return []
    entries = []
    cur = Entry()
    started = False

    def flush():
        nonlocal cur, started
        if started and (cur.msgid or cur.msgstr):
            entries.append(cur)
        cur = Entry()
        started = False

    for raw in open(path, encoding='utf-8'):
        line = raw.rstrip('\n')
        if not line.strip():
            flush()
            continue
        if line.startswith('#~'):
            continue
        if line.startswith('#:'):
            parts = line[2:].split()
            cur.refs += parts
            started = True
            continue
        if line.startswith('#.'):
            cur.note = line[2:].strip()
            started = True
            continue
        if line.startswith('#'):
            started = True
            continue
        m = re.match(r'^(msgctxt|msgid|msgstr)\s+(.*)$', line)
        if not m:
            continue
        field, val = m.group(1), m.group(2).strip()
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = _unquote(val[1:-1])
        if field == 'msgctxt':
            cur.ctxt = val
        elif field == 'msgid':
            cur.msgid = val
        else:
            cur.msgstr = val
        started = True
    flush()
    return [e for e in entries if e.msgid]


def save(path, entries, header=True):
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    out = []
    if header:
        out.append('msgid ""\nmsgstr ""\n'
                   '"Project-Id-Version: fb2k-android-l10n\\n"\n'
                   '"MIME-Version: 1.0\\n"\n'
                   '"Content-Type: text/plain; charset=UTF-8\\n"\n'
                   '"Content-Transfer-Encoding: 8bit\\n"\n')
    for e in entries:
        if e.obsolete:
            continue
        if e.refs:
            out.append('#: ' + ' '.join(e.refs))
        if e.note:
            out.append('#. ' + e.note)
        if e.fuzzy:
            out.append('#, fuzzy')
        if e.ctxt:
            out.append('msgctxt ' + _quote(e.ctxt))
        out.append('msgid ' + _quote(e.msgid))
        out.append('msgstr ' + _quote(e.msgstr))
        out.append('')
    open(path, 'w', encoding='utf-8', newline='\n').write('\n'.join(out))


def as_map(entries):
    """{layer: {english: chinese}} for the translated entries only."""
    out = {}
    for e in entries:
        if e.msgstr and not e.obsolete:
            out.setdefault(e.ctxt or 'elf', {})[e.msgid] = e.msgstr
    return out


def merge(old, scanned):
    """Keep translations from `old`, refresh refs from `scanned`.

    Unmatched old entries that already have a translation are kept (marked
    `stale`) instead of being thrown away - a string may simply fall below the
    scan filter, and losing the translation would be worse than a stale row.
    """
    known = {e.key: e for e in old if not e.obsolete}
    merged, new, kept, dropped, stale = [], [], 0, 0, 0
    for s in scanned:
        prev = known.pop(s.key, None)
        if prev is not None:
            prev.refs = s.refs
            prev.note = s.note or prev.note
            merged.append(prev)
            kept += 1
        else:
            merged.append(s)
            new.append(s)
    for e in known.values():
        if e.msgstr:
            e.refs = []
            e.note = 'stale: not found in this build'
            merged.append(e)
            stale += 1
        else:
            dropped += 1
    return merged, dict(new=len(new), kept=kept, dropped=dropped, stale=stale)
