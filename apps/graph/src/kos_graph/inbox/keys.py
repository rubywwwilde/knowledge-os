"""The keys of a proposed type's name (SPEC-074 "Proposals reach the inbox", item 1, and Amendment 1, item 2).

SPEC-069's normalised key and Latin key (with, for this purpose only, a final `s` dropped from a Latin word of more than 3
letters, so `Concepts` and `Concept` meet), and the **proposal stem key** of Amendment 1, which replaces SPEC-069 amendment
21's stem key for proposals only (amendment 21's stems for object candidates stay in `extraction/normalize.py`).
"""

from __future__ import annotations

import re

from kos_graph.extraction.normalize import STOP_WORDS, TABLE, _loosen, normalise


def _latin(normalised: str) -> str:
    """SPEC-069's Latin key, with a final `s` dropped from a transliterated word of more than 3 letters before it is loosened
    (so `Concepts` and `Concept` meet; the loosening alone would turn `ts` into `c`)."""
    words = []
    for word in normalised.split(" "):
        latin = "".join(TABLE.get(ch, ch) for ch in word)
        if len(latin) > 3 and latin.endswith("s"):
            latin = latin[:-1]
        words.append(_loosen(latin))
    return " ".join(w for w in words if w)


# ---- the proposal stem key (Amendment 1, item 2)

_KAZAKH_LETTERS = frozenset("әғқңөұүһі")
_CYRILLIC = re.compile(r"^[Ѐ-ӿ]+$")
_LATIN_WORD = re.compile(r"^[a-z]+$")
_MIN_LEFT = 3


def _endings(spec: str) -> tuple:
    return tuple(sorted(set(spec.split()), key=lambda e: (-len(e), e)))


_KK_CASE = _endings("ның нің дың дің тың тің дан ден тан тен нан нен ға ге қа ке да де та те ды ді ты ті ны ні")
_KK_PLURAL = _endings("лар лер дар дер тар тер")
_RU = _endings("иями ями ами иях ах ях ией ием ий ия ии ие ью ья ье ьи ей ой ом ем ам ям ов ев ых их ым им ый ая яя ое ее ую юю ые "
               "а я о е и ы у ю ь й")


def _cut(word: str, endings: tuple) -> str:
    """The longest ending of `endings` that the word has and that leaves at least 3 letters (a shorter one when a longer one
    would leave fewer); one removal."""
    for ending in endings:
        if word.endswith(ending) and len(word) - len(ending) >= _MIN_LEFT:
            return word[: -len(ending)]
    return word


def stem_proposal_word(word: str) -> str:
    """One word of a normalised name as the proposal stem key reads it: Kazakh (a Kazakh-only letter) a case ending then a
    plural ending; other Cyrillic a Russian ending; Latin `ies` to `y`, else `es` after `s x z ch sh`, else a final `s` unless
    `ss`; digits and other scripts as they are."""
    if _CYRILLIC.match(word):
        if _KAZAKH_LETTERS & set(word):
            return _cut(_cut(word, _KK_CASE), _KK_PLURAL)
        return _cut(word, _RU)
    if _LATIN_WORD.match(word):
        if word.endswith("ies") and len(word) - 3 >= _MIN_LEFT:
            return word[:-3] + "y"
        if word.endswith("es") and len(word) - 2 >= _MIN_LEFT and word[:-2].endswith(("s", "x", "z", "ch", "sh")):
            return word[:-2]
        if word.endswith("s") and not word.endswith("ss") and len(word) - 1 >= _MIN_LEFT:
            return word[:-1]
    return word


def proposal_stem_key(normalised: str) -> str:
    """The stems of a normalised name (stop words dropped) sorted, without repeats, joined by one space; empty when none."""
    return " ".join(sorted({stem_proposal_word(w) for w in normalised.split(" ") if w and w not in STOP_WORDS}))


def proposal_keys(name: str) -> tuple:
    """`(normalised, latin, stem)` keys of a name; the stem key is the proposal stem key (empty when none)."""
    n = normalise(name)
    return n, _latin(n), proposal_stem_key(n)


def same_keys(a: tuple, b: tuple) -> bool:
    """Whether two key triples are equal on the normalised, the Latin or the stem key (an empty key never matches)."""
    return any(x and x == y for x, y in zip(a, b))


# ---- the Lake's built-in types (SPEC-101 Amendment (a))

def _builtin_table() -> tuple:
    """`((normalised keys, stem keys), name)` per built-in type, built once from `registry.BUILTIN_TYPES`."""
    from kos_graph.registry import BUILTIN_TYPES
    rows = []
    for name, _lake_id, forms in BUILTIN_TYPES:
        keys = [proposal_keys(f) for f in (name, *forms)]
        rows.append((name, frozenset(k[0] for k in keys if k[0]), frozenset(k[2] for k in keys if k[2])))
    return tuple(rows)


_BUILTIN = _builtin_table()


def builtin_of(name: str) -> str | None:
    """The built-in type (its name as the app gives it) that a name meets, else None: its normalised key equals a form's, or its proposal
    stem key is not empty and equals a form's. The Latin key is never used, so a name meets only forms of its own script."""
    n, _latin, stem = proposal_keys(name or "")
    for builtin, normalised, stems in _BUILTIN:
        if (n and n in normalised) or (stem and stem in stems):
            return builtin
    return None


def builtin_lake_id(builtin: str) -> str:
    from kos_graph.registry import BUILTIN_TYPES
    return next(b[1] for b in BUILTIN_TYPES if b[0] == builtin)
