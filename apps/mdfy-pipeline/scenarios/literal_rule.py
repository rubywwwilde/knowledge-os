"""The literal-value rule of SPEC-020 for the standalone offline readers (no import from the module).

A shown value is a copy of its source. `holds(value, R)`, with R the field's source text, is true when some
match of the value in R is not cut at a word, a joined token, a digit group or a sign.
"""

import re
import unicodedata

SEPARATORS = set(",.'’    ")
JOINERS = set(".:/\\@#%&=?~+-")
SIGNS = set("+-−±∓")


def collapse(text):
    return " ".join(text.split())


def word(char):
    return bool(char) and (unicodedata.category(char)[0] in "LN" or char == "_")


def digit(char):
    return bool(char) and unicodedata.category(char) == "Nd"


def holds(value, text):
    if (not value or value != collapse(value)
            or any(unicodedata.category(c) == "Cc" for c in value)):
        return False
    pattern = r"(?=(" + r"\s+".join(re.escape(w) for w in value.split(" ")) + r"))"
    for found in re.finditer(pattern, text):
        a, b = found.span(1)
        p1, p2 = (text[a - 1] if a >= 1 else ""), (text[a - 2] if a >= 2 else "")
        n1, n2 = (text[b] if b < len(text) else ""), (text[b + 1] if b + 1 < len(text) else "")
        bad = (word(p1) or word(n1)
               or (p1 in JOINERS and word(p2)) or (n1 in JOINERS and word(n2))
               or (digit(value[0]) and (p1 in SIGNS or (p1 in SEPARATORS and digit(p2))))
               or (digit(value[-1]) and n1 in SEPARATORS and digit(n2)))
        if not bad:
            return True
    return False
