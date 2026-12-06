"""fb2kpatch - retarget hard-coded UI strings inside libfoobar2000.so.

Strategy
--------
The UI text of foobar2000 mobile is compiled into libfoobar2000.so .rodata as
NUL terminated literals.  A literal is addressed either

  * inline   : `adrp xN, page` + `add xN, xN, #lo12`   (pc-relative, 2 insns)
  * via reloc: an 8 byte pointer initialised by an R_AARCH64_RELATIVE entry
               in .rela.dyn whose r_addend is the string address.

Both forms can be *rewritten*, so the bytes of the literal do not have to fit
in the original slot.  New, arbitrarily long UTF-8 text is appended in a fresh
PT_LOAD segment (program header table moved to the end of the file), and every
reference is repointed at it.

This module is import-only; see patch_cli.py for the command line.
"""
import struct

import capstone

PAGE = 0x4000          # 16 KiB: Android 15+ requires 16 KiB page alignment
PT_LOAD = 1
R_AARCH64_RELATIVE = 1027


# ---------------------------------------------------------------- ELF helpers
class Elf:
    def __init__(self, b):
        self.b = b
        assert b[:4] == b'\x7fELF' and b[4] == 2, 'need 64-bit ELF'
        self.e_phoff = struct.unpack_from('<Q', b, 0x20)[0]
        self.e_phentsize = struct.unpack_from('<H', b, 0x36)[0]
        self.e_phnum = struct.unpack_from('<H', b, 0x38)[0]
        self.e_shoff = struct.unpack_from('<Q', b, 0x28)[0]
        self.e_shentsize = struct.unpack_from('<H', b, 0x3a)[0]
        self.e_shnum = struct.unpack_from('<H', b, 0x3c)[0]
        self.e_shstrndx = struct.unpack_from('<H', b, 0x3e)[0]
        self.phdrs = []
        for i in range(self.e_phnum):
            o = self.e_phoff + i * self.e_phentsize
            t, fl = struct.unpack_from('<II', b, o)
            off, va, pa, fsz, msz, al = struct.unpack_from('<QQQQQQ', b, o + 8)
            self.phdrs.append(dict(idx=i, type=t, flags=fl, off=off, va=va,
                                   pa=pa, filesz=fsz, memsz=msz, align=al))
        self.sections = {}
        if self.e_shoff and self.e_shnum:
            s0 = self._sh(self.e_shstrndx)
            base = s0['off']
            def nm(n):
                s = b[base + n:]
                return s[:s.index(b'\0')].decode()
            for i in range(self.e_shnum):
                s = self._sh(i)
                self.sections[nm(s['name'])] = s

    def _sh(self, i):
        o = self.e_shoff + i * self.e_shentsize
        name, typ, flags, addr, off, size, link, info, align, entsize = \
            struct.unpack_from('<IIQQQQIIQQ', self.b, o)
        return dict(name=name, typ=typ, flags=flags, addr=addr, off=off,
                    size=size, entsize=entsize, index=i)

    # -- virtual <-> file translation, using PT_LOAD only (sections may be gone)
    def va2off(self, va):
        for p in self.phdrs:
            if p['type'] == PT_LOAD and p['va'] <= va < p['va'] + p['filesz']:
                return p['off'] + (va - p['va'])
        raise KeyError('va %#x not mapped by any PT_LOAD' % va)

    def off2va(self, off):
        for p in self.phdrs:
            if p['type'] == PT_LOAD and p['off'] <= off < p['off'] + p['filesz']:
                return p['va'] + (off - p['off'])
        raise KeyError('off %#x not in any PT_LOAD' % off)

    @property
    def bss_end(self):
        return max(p['va'] + p['memsz'] for p in self.phdrs if p['type'] == PT_LOAD)


# --------------------------------------------------------------- string table
def rodata_strings(b, elf):
    ro = elf.sections['.rodata']
    d = b[ro['off']:ro['off'] + ro['size']]
    out = {}
    i, n = 0, len(d)

    def printable(c):
        # tab / newline appear inside multi-line UI strings
        # ("Nowhere to search, library is empty.\nPlease add some music first.")
        return 0x20 <= c < 0x7f or c in (0x09, 0x0a)

    while i < n:
        if printable(d[i]):
            j = i
            while j < n and printable(d[j]):
                j += 1
            if j < n and d[j] == 0:
                out[ro['addr'] + i] = d[i:j].decode('ascii')
            i = j
        else:
            i += 1
    return out


# ------------------------------------------------------------------ reference
def find_refs(b, elf, wanted):
    """Return (adrp_pairs, rela_entries) for the addresses in `wanted`."""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64 import ARM64_OP_IMM
    text = elf.sections['.text']
    code = b[text['off']:text['off'] + text['size']]
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True
    adrp = {}
    pairs, conflicts = [], {}
    for ins in md.disasm(code, text['addr']):
        m = ins.mnemonic
        if m == 'adrp' and len(ins.operands) == 2:
            try:
                adrp[ins.operands[0].reg] = (ins.operands[1].imm, ins.address)
            except Exception:
                pass
            continue
        elif m == 'add' and len(ins.operands) == 3:
            try:
                rd, rn, o2 = ins.operands[0].reg, ins.operands[1].reg, ins.operands[2]
                if o2.type == ARM64_OP_IMM and rn in adrp:
                    page, a_addr = adrp[rn]
                    tgt = (page + o2.imm) & 0xffffffffffffffff
                    if tgt in wanted:
                        pairs.append(dict(adrp_addr=a_addr, add_addr=ins.address,
                                          tgt=tgt, rd=rd, rn=rn))
            except Exception:
                pass
        try:
            for w in ins.regs_access()[1]:
                adrp.pop(w, None)
        except Exception:
            pass

    rela = elf.sections['.rela.dyn']
    rel = b[rela['off']:rela['off'] + rela['size']]
    relocs = []
    for o in range(0, len(rel), 24):
        off, info, add = struct.unpack_from('<QQq', rel, o)
        if (info & 0xffffffff) == R_AARCH64_RELATIVE and add in wanted:
            relocs.append(dict(entry_off=rela['off'] + o, addend_off=rela['off'] + o + 16,
                               slot=off, addend=add))
    return pairs, relocs


# ------------------------------------------------------------------- rewriting
def encode_adrp(pc, target, rd):
    delta = (target & ~0xfff) - (pc & ~0xfff)
    if delta % 0x1000:
        raise ValueError('unaligned adrp delta')
    imm21 = delta >> 12
    if not (-(1 << 20) <= imm21 < (1 << 20)):
        raise ValueError('adrp out of range')
    immlo = imm21 & 3
    immhi = (imm21 >> 2) & 0x7FFFF
    return (1 << 31) | (immlo << 29) | (0b10000 << 24) | (immhi << 5) | rd


def encode_add_imm(pc, page, target, rd, rn, sf=1):
    off = target - page
    if not (0 <= off < 0x1000):
        raise ValueError('add imm12 out of range: %#x' % off)
    return ((sf << 31) | (0b100010 << 23) | (off << 10) | (rn << 5) | rd)


def _fix_length_immediate(out, elf, add_addr, old_len, new_len):
    """Find `movz wN, #old_len` near the call site and rewrite it.

    The length immediate sits either just *after* adrp+add (the common case)
    or a few instructions *before* it, when the compiler hoisted it above the
    adrp pair - both shapes are matched here."""
    from capstone import Cs, CS_ARCH_ARM64, CS_MODE_ARM
    from capstone.arm64 import ARM64_OP_IMM, ARM64_OP_REG
    md = Cs(CS_ARCH_ARM64, CS_MODE_ARM)
    md.detail = True

    def _try(addr, length):
        off = elf.va2off(addr)
        code = bytes(out[off:off + length])
        seen_add = False
        for ins in md.disasm(code, addr):
            if not seen_add:
                seen_add = ins.address == add_addr
                continue
            if ins.mnemonic not in ('mov', 'movz'):
                if ins.mnemonic in ('ret', 'br', 'b', 'bl', 'blr'):
                    break
                continue
            if len(ins.operands) != 2:
                continue
            rd, imm = ins.operands
            if rd.type != ARM64_OP_REG or imm.type != ARM64_OP_IMM:
                continue
            if imm.imm != old_len:
                continue
            reg = ins.reg_name(rd.reg) or ''
            if not (reg.startswith('w') or reg.startswith('x')):
                continue
            w_off = elf.va2off(ins.address)
            word = struct.unpack_from('<I', out, w_off)[0]
            word = (word & ~(0xFFFF << 5)) | ((new_len & 0xFFFF) << 5)
            struct.pack_into('<I', out, w_off, word)
            return True
        return False

    if _try(add_addr, 0x20):
        return True
    # hoisted-before case: scan the 0x30 bytes leading up to the add
    before = add_addr - 0x30
    best = None
    off = elf.va2off(before)
    for ins in md.disasm(bytes(out[off:off + 0x30]), before):
        if ins.mnemonic in ('mov', 'movz') and len(ins.operands) == 2:
            rd, imm = ins.operands
            if (rd.type == ARM64_OP_REG and imm.type == ARM64_OP_IMM
                    and imm.imm == old_len):
                best = ins.address
    if best is not None:
        w_off = elf.va2off(best)
        word = struct.unpack_from('<I', out, w_off)[0]
        word = (word & ~(0xFFFF << 5)) | ((new_len & 0xFFFF) << 5)
        struct.pack_into('<I', out, w_off, word)
        return True
    return False


def apply(b, elf, translations, verbose=True):
    """translations: {english: chinese}.  Returns (new_bytes, report)."""
    b = bytearray(b)
    strs = rodata_strings(b, elf)
    by_text = {}
    for va, s in strs.items():
        by_text.setdefault(s, []).append(va)

    todo = {}
    missing = []
    suffix_hit = {}
    for en, zh in translations.items():
        if en not in by_text:
            # Some UI strings sit at the tail of a packed blob (they are
            # preceded by non-printable bytes, so the scanner sees "junk+text"
            # as one literal).  Fall back to a suffix match and overwrite just
            # the tail in place.
            best = None
            for s, vas in by_text.items():
                if len(s) > len(en) and s.endswith(en):
                    head = s[:len(s) - len(en)]
                    # Only trust the suffix when the text is really a separate
                    # string glued to junk.  'Address' inside 'deviceIPAddress'
                    # or 'Status' inside 'refreshStatus' are identifiers - never
                    # touch those.
                    if head and (head[-1].isalnum() or head[-1] in '_$/'):
                        continue
                    if best is None or len(s) < len(best[0]):
                        best = (s, vas[0])
            if best is not None:
                suffix_hit[en] = best[1] + len(best[0]) - len(en)
                continue
            missing.append(en)
            continue
        todo[en] = by_text[en]
    if missing:
        for m in missing:
            print('  !! not found in .rodata: %r' % m)

    wanted = set()
    for vas in todo.values():
        wanted.update(vas)
    pairs, relocs = find_refs(b, elf, wanted)

    # ---- build the new string blob in a fresh PT_LOAD segment
    base_off = (len(b) + PAGE - 1) // PAGE * PAGE
    base_va = (elf.bss_end + PAGE - 1) // PAGE * PAGE
    blob = bytearray()
    new_va = {}
    for en in todo:
        zh = translations[en]
        new_va[en] = base_va + len(blob)
        blob += zh.encode('utf-8') + b'\0'
    if len(blob) == 0:
        return bytes(b), dict(applied=0)

    pad = base_off - len(b)
    out = bytearray(b) + bytearray(pad)
    out += blob

    # va -> english / chinese, used to fix hard-coded length immediates below
    old_text = {}
    new_for_va_text = {}
    for en, vas in todo.items():
        for va in vas:
            old_text[va] = en
            new_for_va_text[va] = translations[en]

    # ---- program headers: reuse an in-image slot if possible.
    # Moving the whole phdr table past the end of the file works on bionic, but
    # some loaders (MuMu's ARM translator logs "base+e_phoff invalid") treat the
    # table as part of the mapped image.  Repurposing the PT_NOTE entry keeps
    # e_phoff/e_phnum untouched, which every loader handles identically.
    new_phdr = struct.pack('<IIQQQQQQ', PT_LOAD, 4, base_off, base_va,
                           base_va, len(blob), len(blob), PAGE)
    note_idx = next((p['idx'] for p in elf.phdrs if p['type'] == 4), None)  # PT_NOTE
    if note_idx is not None:
        struct.pack_into('<IIQQQQQQ', out, elf.e_phoff + note_idx * elf.e_phentsize,
                         PT_LOAD, 4, base_off, base_va, base_va, len(blob),
                         len(blob), PAGE)
        phdr_mode = 'in-place (PT_NOTE repurposed)'
    else:
        phoff = (len(out) + 7) // 8 * 8
        out += bytearray(phoff - len(out))
        phdrs = [struct.pack('<IIQQQQQQ', p['type'], p['flags'], p['off'],
                             p['va'], p['pa'], p['filesz'], p['memsz'], p['align'])
                 for p in elf.phdrs]
        phdrs.append(new_phdr)
        out += b''.join(phdrs)
        struct.pack_into('<Q', out, 0x20, phoff)
        struct.pack_into('<H', out, 0x38, len(phdrs))
        phdr_mode = 'relocated to end of file'

    # ---- retarget inline adrp+add
    new_for_va = {}
    for en, vas in todo.items():
        for va in vas:
            new_for_va[va] = new_va[en]
    patched_adds = 0
    bad = []
    # group adds by their adrp so a shared adrp is written once
    per_adrp = {}
    for p in pairs:
        per_adrp.setdefault(p['adrp_addr'], []).append(p)
    for a_addr, ps in per_adrp.items():
        tgt_new = new_for_va[ps[0]['tgt']]
        if any(new_for_va[p['tgt']] != tgt_new for p in ps):
            bad.append(a_addr)
            continue
        page_new = tgt_new & ~0xfff
        a_off = elf.va2off(a_addr)
        word = struct.unpack_from('<I', out, a_off)[0]
        rd = word & 0x1f
        try:
            struct.pack_into('<I', out, a_off, encode_adrp(a_addr, tgt_new, rd))
        except ValueError as e:
            bad.append((a_addr, str(e)))
            continue
        for p in ps:
            d_off = elf.va2off(p['add_addr'])
            dword = struct.unpack_from('<I', out, d_off)[0]
            if (dword >> 22) & 3:      # sh == 1 (lsl #12) -> not expected
                bad.append((p['add_addr'], 'shifted add'))
                continue
            sf = dword >> 31
            rd2 = dword & 0x1f
            rn2 = (dword >> 5) & 0x1f
            struct.pack_into('<I', out, d_off,
                             encode_add_imm(p['add_addr'], page_new, tgt_new, rd2, rn2, sf))
            patched_adds += 1

    # ---- retarget relocation addends
    for r in relocs:
        struct.pack_into('<Q', out, r['addend_off'], new_for_va[r['addend']])

    # ---- strings we could not find any reference to
    #
    # Some literals are reached in ways this scanner does not model (the label
    # of a menu entry, for instance, is "Volume" at an address with no
    # adrp+add and no relocation).  When the translation is not longer than the
    # original, overwrite the bytes in place instead - that works no matter how
    # the address is obtained.
    inplace = []
    referenced = {p['tgt'] for p in pairs} | {r['addend'] for r in relocs}
    for en, vas in todo.items():
        if any(va in referenced for va in vas):
            continue
        zh = translations[en].encode('utf-8')
        old_len = len(en.encode('utf-8'))
        if len(zh) > old_len:
            continue
        patched_one = False
        for va in vas:            # patch *every* copy, not just the first
            off = elf.va2off(va)
            out[off:off + len(zh)] = zh
            out[off + len(zh)] = 0
            patched_one = True
        if patched_one:
            inplace.append(en)

    for en, va in suffix_hit.items():
        zh = translations[en].encode('utf-8')
        if len(zh) > len(en.encode('utf-8')):
            continue
        off = elf.va2off(va)
        out[off:off + len(zh)] = zh
        out[off + len(zh)] = 0
        inplace.append(en)

    # ---- 尾部 4 字节被写成立即数的字符串（见 INLINE_TAIL）
    tail_fixed = 0
    for en, old_tail in INLINE_TAIL.items():
        if en not in todo:
            continue
        zh = translations[en].encode('utf-8')
        if len(zh) != 12:
            print('  !! %r 译文需正好 12 字节（现 %d），跳过尾部补丁'
                  % (en, len(zh)))
            continue
        new_tail = zh[8:12]
        for p_ in pairs:
            if old_text.get(p_['tgt']) == en:
                if _fix_inline_tail(out, elf, p_['add_addr'], old_tail, new_tail):
                    tail_fixed += 1

    # ---- fix hard-coded string lengths at the call sites
    #
    # Some call sites pass the literal *and* its byte length as an immediate:
    #
    #     adrp x1, page ; add x1, x1, #lo   ; mov w2, #7 ; br x3
    #                                        ^^^^^^^^^^^ strlen("Console")
    #
    # A longer translation handed to such a call gets truncated to the old
    # length (that is why "Console" -> "控制台" rendered as "控制_").  Rewrite
    # the immediate to the new byte length.
    len_fixed = 0
    import os
    if os.environ.get('FB2K_NO_LENFIX'):
        pairs = []          # 调试用：跳过长度立即数改写
    for p in pairs:
        new_len = len(new_for_va_text[p['tgt']].encode('utf-8'))
        if new_len > 0xffff:
            continue
        old_len = len(old_text[p['tgt']].encode('utf-8'))
        if new_len == old_len:
            continue
        if _fix_length_immediate(out, elf, p['add_addr'], old_len, new_len):
            len_fixed += 1

    report = dict(applied=len(todo), strings=sum(len(v) for v in todo.values()),
                  adrp_adrps=len(per_adrp), adds=patched_adds, relocs=len(relocs),
                  inplace=len(inplace),
                  len_immediates=len_fixed,
                  inline_tails=tail_fixed,
                  blob=len(blob), seg_off=base_off, seg_va=base_va,
                  phdr=phdr_mode,
                  missing=missing, bad=bad, new_va=new_va)
    return bytes(out), report


# 有些字符串的尾部 4 字节不是从指针读的，而是写死在 mov/movk 立即数里：
#
#     ldr  x10, [x10]        ; 前 8 字节走指针
#     mov  w9, #0x6465       ; 'e' 'd'
#     movk w9, #0xa3a, lsl16 ; ':' '\n'
#
# 指针重定向后，前 8 字节是译文，尾部仍是原文字节，拼出来半中半英。
# 这张表给出 (原文尾部 4 字节, 译文尾部 4 字节)，构建时改写那两条立即数。
# 值只给原文的尾部 4 字节；新尾部由译文自动取 [8:12]，
# 因此译文必须正好 12 字节（例如「已添加：」= 3+3+3+3）。
INLINE_TAIL = {
    'Bookmarked:\n': b'ed:\n',
}


def _fix_inline_tail(out, elf, add_addr, old_tail, new_tail):
    """改写 add_addr 之后那对 mov/movk 立即数，返回是否命中。"""
    md = capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM)
    start = add_addr
    off = elf.va2off(start)
    lo = struct.unpack_from('<H', old_tail[:2])[0]
    hi = struct.unpack_from('<H', old_tail[2:])[0]
    new_lo = struct.unpack_from('<H', new_tail[:2])[0]
    new_hi = struct.unpack_from('<H', new_tail[2:])[0]
    mov_addr = movk_addr = None
    for ins in md.disasm(out[off:off + 0x40], start):
        if ins.mnemonic == 'mov' and mov_addr is None and ins.op_str.startswith('w'):
            try:
                imm = int(ins.op_str.split('#')[1], 0)
            except (IndexError, ValueError):
                continue
            if imm == lo:
                mov_addr = ins.address
        elif ins.mnemonic == 'movk' and mov_addr and movk_addr is None:
            try:
                imm = int(ins.op_str.split('#')[1].split(',')[0], 0)
            except (IndexError, ValueError):
                continue
            if imm == hi:
                movk_addr = ins.address
                break
    if not (mov_addr and movk_addr):
        return False

    def _write_movz(addr, imm16):
        o = elf.va2off(addr)
        word = struct.unpack_from('<I', out, o)[0]
        hw = (word >> 21) & 3
        word &= ~(0xFFFF << 5)
        word |= (imm16 & 0xFFFF) << 5
        struct.pack_into('<I', out, o, word)
        return hw

    _write_movz(mov_addr, new_lo)
    _write_movz(movk_addr, new_hi)
    return True


def apply_bytes(b, translations):
    """按字节原地覆盖，完全不碰指令。

    用于非 AArch64 的库（arm32 是 ELF32、x86_64 是另一套寻址），这类库无法复用
    `apply()` 里的 adrp+add 重定向。约束与原地覆盖一致：译文（含结尾 NUL）
    不得超过原文字节数，超出的一律跳过。

    返回 (patched, report)。
    """
    out = bytearray(b)
    applied = skipped = 0
    for en, zh in translations.items():
        if not zh:
            continue
        src = en.encode() + b'\x00'
        dst = zh.encode() + b'\x00'
        if len(dst) > len(src):
            skipped += 1
            continue
        dst = dst + b'\x00' * (len(src) - len(dst))   # 余下补 NUL
        idx = out.find(src)
        if idx < 0:
            skipped += 1
            continue
        while idx >= 0:
            out[idx:idx + len(src)] = dst
            idx = out.find(src, idx + len(src))
        applied += 1
    return bytes(out), {'applied': applied, 'adds': 0, 'relocs': 0,
                        'phdr': 'byte patch', 'skipped': skipped}
