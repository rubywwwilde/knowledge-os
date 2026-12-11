"""The cross-script alias guard (SPEC-069, amendment 25).

A model once declared a Latin form of one person's name as an alias of another person whose name is in Cyrillic and differs by
one letter; later notes matched the first person to the second by that alias. The guard lets a form of a Person in another
script than the Person's name pass only when it reads as a transliteration of one of the Person's forms: each of its *variant
words* equals a variant word of that form, or is an initial. No edit distance is allowed: `satpaev` and `satbaev` are two names.
"""

from __future__ import annotations

import re
import unicodedata

from kos_graph.extraction.normalize import keys_of, _loosen

_LETTERS = {"ş": "sh", "ç": "ch", "ğ": "g", "ı": "i", "Ş": "sh", "Ç": "ch", "Ğ": "g", "İ": "i"}
_SINGLE = {"q": "k", "x": "ks", "w": "v"}
_VOWEL_IE = re.compile(r"(?<=[aeiou])ie")
INITIALS = ("sh", "ch")
REASON = "script_mismatch"


def _script(ch: str) -> str | None:
    """`cyrillic`, `latin` or `other` for a letter (Unicode category L); None for a character that is not a letter."""
    if not unicodedata.category(ch).startswith("L"):
        return None
    name = unicodedata.name(ch, "")
    if name.startswith("CYRILLIC"):
        return "cyrillic"
    if name.startswith("LATIN"):
        return "latin"
    return "other"


def script_of(form: str) -> str | None:
    """`cyrillic` when all the letters are Cyrillic, `latin` when all are Latin, `mixed` otherwise; None for a form with no letter."""
    kinds = {s for s in (_script(ch) for ch in form) if s is not None}
    if not kinds:
        return None
    if kinds == {"cyrillic"}:
        return "cyrillic"
    if kinds == {"latin"}:
        return "latin"
    return "mixed"


def scripts_differ(a: str, b: str) -> bool:
    """Two forms are in different scripts unless both are Cyrillic or both are Latin; a form with no letter counts as the same
    script as any form."""
    sa, sb = script_of(a), script_of(b)
    if sa is None or sb is None:
        return False
    return not (sa == sb and sa in ("cyrillic", "latin"))


def variant_words(form: str) -> list:
    """The words of the form's Latin key with the Kazakh Latin letters written plainly, other diacritics removed, `q` `x` `w` as
    `k` `ks` `v`, `ie` (from `ye`) as `e` at the start of a word and after a vowel, `iu` (from `yu`) as `u` at the start; then
    loosened again as the Latin key is."""
    _, latin = keys_of(form)
    words = []
    for word in latin.split(" "):
        word = "".join(_LETTERS.get(ch, ch) for ch in word)
        word = "".join(ch for ch in unicodedata.normalize("NFD", word) if not unicodedata.combining(ch))
        word = "".join(_SINGLE.get(ch, ch) for ch in word)
        if word.startswith("ie"):
            word = "e" + word[2:]
        elif word.startswith("iu"):
            word = "u" + word[2:]
        word = _VOWEL_IE.sub("e", word)
        word = _loosen(word)
        if word:
            words.append(word)
    return words


def _is_initial(word: str, other: list) -> bool:
    return (len(word) == 1 or word in INITIALS) and any(w.startswith(word) for w in other)


def meets(form: str, other: str) -> bool:
    """Whether every variant word of `form` equals one of `other`'s variant words or is an initial of one."""
    theirs = variant_words(other)
    return all(w in theirs or _is_initial(w, theirs) for w in variant_words(form))


def passes(form: str, name: str, forms) -> bool:
    """The guard for a form about to be added to a Person named `name` whose forms are `forms` (its name included): a form in the
    script of the name is not judged here; a form in another script passes when it meets at least one of the forms."""
    if not scripts_differ(form, name):
        return True
    return any(meets(form, other) for other in forms)


def is_person(registry, type_key: str) -> bool:
    """`person` and its subtypes (the guard's scope: organizations, products and works are judged as before)."""
    if type_key == "person":
        return True
    return registry is not None and type_key in registry.object_types and registry.is_a(type_key, "person")


def pick_refused(registry, item_name: str, known_type: str, known_name: str, known_forms) -> bool:
    """A model pick of a known Person for an item whose name is in another script than the Person's name is refused when the
    name does not pass the guard against every form of the Person."""
    return is_person(registry, known_type) and scripts_differ(item_name, known_name) \
        and not passes(item_name, known_name, known_forms)
