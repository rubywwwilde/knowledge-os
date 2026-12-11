"""The normalisation N of quoted text (SPEC-091, "The check"), kept equal to the Harness's `harness_validation._needle`.

No import of this package or of the pipeline: a parity test of the pipeline loads this file by its path and compares it with
`_needle` on samples. `check_form` then adds NFC and case folding to both sides, which the Harness does not.
"""

from __future__ import annotations

import re
import string
import unicodedata

ENTITIES = {f"&#{ord(char)};": char for char in string.punctuation + "·"}
_ENTITY = re.compile(r"&#[0-9]{1,4};")
_QUOTES = {"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
           "“": '"', "”": '"', "„": '"', "‟": '"', "″": '"', "«": '"', "»": '"'}
_DASHES = {chr(c): "-" for c in (*range(0x2010, 0x2016), 0x2212)}


def n(text: str) -> str:
    """N: decimal references to ASCII punctuation and `·` read as the character, typographic quotes and dashes to ASCII,
    `…` to three dots, strong-emphasis markers removed, a run of whitespace one space; trimmed of spaces at both ends."""
    out: list[str] = []
    i, size = 0, len(text)
    while i < size:
        char = text[i]
        if char == "&":
            ref = _ENTITY.match(text, i)
            if ref and ref[0] in ENTITIES:
                out.append(ENTITIES[ref[0]])
                i += len(ref[0])
                continue
        if char in "*_" and text[i + 1:i + 2] == char:
            i += 2
            continue
        if char.isspace():
            if not out or out[-1] != " ":
                out.append(" ")
        else:
            out.append(_QUOTES.get(char) or _DASHES.get(char) or ("..." if char == "…" else char))
        i += 1
    return "".join(out).strip(" ")


def check_form(text: str) -> str:
    """What the check compares: N, then NFC and case folding."""
    return unicodedata.normalize("NFC", n(text)).casefold()
