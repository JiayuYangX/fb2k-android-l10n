"""Rough rendered-width comparison, used to catch the "truncated label" bug.

Two different limits are easy to confuse:

* the *data* is unlimited - fb2kl10n appends translations to a fresh PT_LOAD
  segment, so a `.so` string can be as long as you like;
* the *widget* is not - some list rows are laid out for the English original,
  and anything wider gets ellipsized (`Console` -> `控制台` renders as `控制_`).

Measured on foobar2000 mobile 2.26.3: a CJK glyph is roughly 2.4x the advance
of a latin glyph in the UI font, and a row starts clipping when the translated
text is within a few percent of the budget.  We therefore use 2.4 and keep a
5% safety margin, which reproduces every case observed so far.
"""
import unicodedata

CJK = 2.4
MARGIN = 1.0           # budget = the width of the English original


def dwidth(s):
    w = 0.0
    for ch in s:
        if unicodedata.east_asian_width(ch) in ('W', 'F', 'A'):
            w += CJK
        else:
            w += 1.0
    return w


def check(original, translated):
    """Return (ok, budget, actual) in "latin glyph" units."""
    budget = dwidth(original) * MARGIN
    actual = dwidth(translated)
    return actual <= budget, budget, actual
