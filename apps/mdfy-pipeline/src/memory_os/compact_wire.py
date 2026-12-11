"""The literal escape of visible text (SPEC-099 kept this much of the earlier compact guide: speech's timeline uses it)."""

from string import punctuation

_ESCAPES = str.maketrans({char: f"&#{ord(char)};" for char in punctuation + "·"})


def _literal(text):
    return text.translate(_ESCAPES)


literal = _literal  # the public name for modules that render or check visible text
