"""The one rule for a literal value (SPEC-020): a shown value is a copy of the words of its source.

The writer and the speech reader use this module; the offline readers in `scenarios/` carry their own
copy of the same rule (`scenarios/literal_rule.py`) and a test holds the two equal.
"""

import re
import unicodedata

SEPARATORS = frozenset(",.'’    ")
JOINERS = frozenset(".:/\\@#%&=?~+-")
SIGNS = frozenset("+-−±∓")


def collapse(text):
    """Each maximal run of whitespace becomes one U+0020, removed at both ends."""
    return " ".join(text.split())


def _word(char):
    return bool(char) and (unicodedata.category(char)[0] in "LN" or char == "_")


def _digit(char):
    return bool(char) and unicodedata.category(char) == "Nd"


def value_fault(value):
    """True when the value cannot be a literal: empty, controlled, or not equal to its collapse."""
    return (type(value) is not str or not value or value != collapse(value)
            or any(unicodedata.category(char) == "Cc" for char in value))


def holds(value, text):
    """Whether at least one match of `value` in `text` (the field's text R) holds."""
    if value_fault(value):
        return False
    words = value.split(" ")
    pattern = re.compile(r"(?=(" + r"\s+".join(map(re.escape, words)) + r"))")
    for found in pattern.finditer(text):
        a, b = found.start(1), found.end(1)
        p1 = text[a - 1] if a >= 1 else ""
        p2 = text[a - 2] if a >= 2 else ""
        n1 = text[b] if b < len(text) else ""
        n2 = text[b + 1] if b + 1 < len(text) else ""
        if _word(p1) or _word(n1):
            continue
        if (p1 in JOINERS and _word(p2)) or (n1 in JOINERS and _word(n2)):
            continue
        if _digit(value[0]) and (p1 in SIGNS or (p1 in SEPARATORS and _digit(p2))):
            continue
        if _digit(value[-1]) and n1 in SEPARATORS and _digit(n2):
            continue
        return True
    return False


def joined(pieces):
    """R of a field: its spans' texts in ascending span order joined with one U+0020, not collapsed."""
    return " ".join(pieces)
