"""Name keys of the object index (SPEC-069, step 7): the normalised key, the Latin key and a trigram similarity."""

from __future__ import annotations

import re
import unicodedata

_APOSTROPHES = "'’ʼ`′"
_RU = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k",
       "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh",
       "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya"}
_KK = {"ә": "a", "ғ": "g", "қ": "k", "ң": "n", "ө": "o", "ү": "u", "ұ": "u", "һ": "h", "і": "i"}
TABLE = {**_RU, **_KK}
_DOUBLED = re.compile(r"(.)\1+")
_SPACES = re.compile(r"\s+")


def normalise(text: str) -> str:
    """Unicode NFC, case folded, `ё` as `е`, punctuation dropped, spaces collapsed.

    An apostrophe is dropped without a gap (it sits inside a word); any other punctuation separates words.
    """
    text = unicodedata.normalize("NFC", text).casefold().replace("ё", "е")
    out = []
    for ch in text:
        if ch in _APOSTROPHES:
            continue
        out.append(" " if unicodedata.category(ch).startswith("P") else ch)
    return _SPACES.sub(" ", "".join(out)).strip()


def _loosen(word: str) -> str:
    word = word.replace("zh", "j").replace("kh", "h").replace("ts", "c")
    word = word.replace("iy", "i").replace("yi", "i").replace("y", "i")
    return _DOUBLED.sub(r"\1", word)


def latin_key(normalised: str) -> str:
    """The normalised key transliterated by the fixed table for Russian and Kazakh letters, then loosened."""
    words = []
    for word in normalised.split(" "):
        words.append(_loosen("".join(TABLE.get(ch, ch) for ch in word)))
    return " ".join(w for w in words if w)


def keys_of(text: str) -> tuple[str, str]:
    n = normalise(text)
    return n, latin_key(n)


def trigrams(text: str) -> set[str]:
    padded = f"  {text} "
    return {padded[i:i + 3] for i in range(len(padded) - 2)}


def similarity(a: str, b: str) -> float:
    """Character-trigram similarity (Jaccard) of two Latin keys, 0 to 1."""
    if not a or not b:
        return 0.0
    ta, tb = trigrams(a), trigrams(b)
    return len(ta & tb) / len(ta | tb)


# ---- stems (SPEC-069, amendment 21)

_RU_SUFFIXES = ("ться тся ать ять ить еть ала али ало ила или ыла ыли ами ями ого его ому ему ыми ими ая яя ое ее ую юю ой ей "
                "ий ый ом ем ам ям ах ях ов ев ал ил ыл ет ит ут ют ат ят а я о е и ы у ю ь й").split()
_KK_SUFFIXES = ("лар лер дар дер тар тер ның нің дың дің тың тің дан ден тан тен нан нен ға ге қа ке да де та те ды ді ты ті ны ні").split()
_SUFFIXES = sorted(set(_RU_SUFFIXES + _KK_SUFFIXES), key=lambda x: (-len(x), x))
STOP_WORDS = frozenset("и в во на по с со к ко от до за из у о об при для не ни а но the of and to in on for by with a an".split())
_CYRILLIC = re.compile(r"^[\u0400-\u04ff]+$")


def stem_word(word: str) -> str:
    """One closed suffix list, the longest suffix first, only while at least 3 letters remain; Cyrillic words only."""
    if not _CYRILLIC.match(word):
        return word
    for suffix in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)]
    return word


def stems(normalised: str) -> frozenset:
    """The stems of a normalised key: stop words dropped, digit words kept; a set (`k` is its size)."""
    return frozenset(stem_word(w) for w in normalised.split(" ") if w and w not in STOP_WORDS)


def stem_match(mention_stems, form_stems) -> tuple[int, int] | None:
    """`(s, k)` when the mention's stems share `s` of the form's `k` stems with `s >= min(k, 2)` and `s / k >= 0.6`."""
    k = len(form_stems)
    if not k:
        return None
    s = len(mention_stems & form_stems)
    return (s, k) if s >= min(k, 2) and s / k >= 0.6 else None


_SENTENCE = re.compile(r"[^.!?\n]+")


def sentences(text: str) -> list:
    """The sentences of the eligible text: split at `.`, `!`, `?` and line ends."""
    return [m.group(0).strip() for m in _SENTENCE.finditer(text) if m.group(0).strip()]
