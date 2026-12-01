"""Rough rendered-width comparison, used to catch the "truncated label" bug.

foobar2000 sizes some list rows from the original English text; a wider
translation gets clipped (`Console` -> `控制台` showed up as `控制_`).
CJK/full-width characters count as 2, everything else as 1.
"""
import unicodedata


def dwidth(s):
    w = 0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ('W', 'F'):
            w += 2
        elif unicodedata.east_asian_width(ch) == 'A':
            w += 2
        else:
            w += 1
    return w


def check(original, translated):
    """Return (ok, budget, actual).  ok is False when the translation is wider."""
    budget = dwidth(original)
    actual = dwidth(translated)
    return actual <= budget, budget, actual
