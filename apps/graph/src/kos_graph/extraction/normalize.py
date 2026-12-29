"""Name keys of the object index (SPEC-069, step 7): the normalised key, the Latin key and a trigram similarity."""

from __future__ import annotations

import itertools
import re
import unicodedata
from functools import lru_cache
from html import unescape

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


# ---- a note's text as names are looked for in it. For reading only: no key and no stored text is made of it

_ATTRIBUTES = r'(?:\s+[a-z-]+="[^"<>]*")*\s*/?'
_CELL_TAG = re.compile(rf"(?<!\\)</?(?:table|caption|thead|tbody|tfoot|tr|th|td){_ATTRIBUTES}>", re.IGNORECASE)
_ROW_EDGE = re.compile(rf"(?<!\\)(<tr{_ATTRIBUTES}>)|(?<!\\)</?(?:tr|table){_ATTRIBUTES}>", re.IGNORECASE)
_LINE_TAG = re.compile(rf"(?<!\\)<br{_ATTRIBUTES}>", re.IGNORECASE)
_ANCHOR_TAG = re.compile(rf"(?<!\\)</?a{_ATTRIBUTES}>", re.IGNORECASE)
_REFERENCE = re.compile(r"&(?:amp|lt|gt|#\d{1,4});")
_ESCAPED = re.compile(r"\\([!-/:-@\[-`{-~])")
_SIGN = re.compile(r"(?<=[^\s<>|=~])[<>|=~]+|(?<![<>|=~])[<>|=~]+(?=[^\s<>|=~])")      # a run of signs that touches a word


def apart(text: str) -> str:
    """The text with the signs that the converters and the note's format write beside a word set apart from it. `normalise` keeps a symbol, so
    `<td>` before a name makes another word of the name's first word. A tag of a table is a cell's border (` | `), `<br>` a line end, an
    anchor's tag a space; then a reference is its character, an escaped mark the mark, and `<`, `>`, `|`, `=`, `~` stand by themselves. Text in
    angle brackets that is no such tag stays text, and other symbols stay in their word (`C++`)."""
    if not any(sign in text for sign in "<>|=~&\\"):
        return text
    text = _ANCHOR_TAG.sub(" ", _LINE_TAG.sub("\n", _CELL_TAG.sub(" | ", text)))
    text = _ESCAPED.sub(r"\1", _REFERENCE.sub(lambda m: unescape(m[0]), text))
    return _SIGN.sub(r" \g<0> ", text)


def cells(text: str) -> list:
    """`apart`'s text between cell borders. Empty when nothing had to be set apart."""
    view = apart(text)
    return [] if view == text else [cell for cell in view.split("|") if cell.strip()]


def rows(text: str) -> list:
    """The `cells` of each row of the tables written with tags. A row ends at the next edge of a row or a table."""
    edges = list(_ROW_EDGE.finditer(text))
    return [cells(text[edge.start():after.start() if after else len(text)]) for edge, after in itertools.zip_longest(edges, edges[1:]) if edge[1]]


def beside(text: str) -> str:
    """The text as written and, past a border, as `apart` reads it, when that differs: what is found in the text stays found."""
    view = apart(text)
    return text if view == text else f"{text}\n|\n{view}"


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


# ---- spelling variants (SPEC-103 B)

VARIANT_MIN = 4          # a word pair of fewer letters than this must be equal
VARIANT_LONG = 8         # a pair whose longer word has this many letters or more may differ by two
VARIANT_MAX_WORDS = 4
_VARIANT_PAIRINGS_MAX = 24


def osa_distance(a: str, b: str) -> int:
    """The optimal-string-alignment (restricted Damerau-Levenshtein) distance of two words."""
    if a == b:
        return 0
    rows = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        rows[i][0] = i
    for j in range(len(b) + 1):
        rows[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            rows[i][j] = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[len(a)][len(b)]


def _word_bound(a: str, b: str) -> int:
    longer = max(len(a), len(b))
    return 0 if longer < VARIANT_MIN else (1 if longer < VARIANT_LONG else 2)


def spelling_variant(a: str, b: str) -> bool:
    """SPEC-103 B: whether two Latin keys (as stored) spell one name differently: the same number of words, 2 to 4; some one-to-one pairing
    of the words (at most 24 pairings, all tried) has every pair within its bound (0 under 4 letters, 1 for 4 to 7, 2 from 8); and at least
    one pair is not equal."""
    wa, wb = a.split(), b.split()
    if len(wa) != len(wb) or not 2 <= len(wa) <= VARIANT_MAX_WORDS or a == b:
        return False
    for order in itertools.islice(itertools.permutations(range(len(wb))), _VARIANT_PAIRINGS_MAX):
        pairs = [(wa[i], wb[j]) for i, j in enumerate(order)]
        if all(osa_distance(x, y) <= _word_bound(x, y) for x, y in pairs) and any(x != y for x, y in pairs):
            return True
    return False


# ---- word keys (SPEC-326 B1): a language-independent key for a word, and the prefix match of two keys

WORD_PREFIX_MIN = 4          # letters two keys must share at their start
PREFIX_SHORT_TAIL = 1        # letters the shorter key may have after the shared start
PREFIX_LONG_TAIL_AT_MIN = 1  # letters the longer key may have after it when the shared start is exactly WORD_PREFIX_MIN
PREFIX_LONG_TAIL = 3         # ... when the shared start is longer


def word_key(word: str) -> str:
    """NFC, case folding, then every combining mark (category `Mn`) removed (NFD, drop, NFC). No word list, no language rule."""
    folded = unicodedata.normalize("NFC", word).casefold()
    bare = "".join(ch for ch in unicodedata.normalize("NFD", folded) if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", bare)


def shared_start(a: str, b: str) -> int:
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def prefix_match(a: str, b: str, *, minimum: int = WORD_PREFIX_MIN, short_tail: int = PREFIX_SHORT_TAIL,
                 long_tail_at_min: int = PREFIX_LONG_TAIL_AT_MIN, long_tail: int = PREFIX_LONG_TAIL) -> bool:
    """Whether two word keys, not equal, match by prefix: they share a start of `c >= minimum` letters, the shorter has at most
    `short_tail` letters after it, the longer at most `long_tail_at_min` when `c == minimum` and `long_tail` when `c > minimum`."""
    if a == b:
        return False
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    c = shared_start(short, long_)
    if c < minimum or not (short[:c].isalpha()):
        return False
    return (len(short) - c <= short_tail
            and len(long_) - c <= (long_tail_at_min if c == minimum else long_tail))


def word_keys(text: str) -> list:
    """The word keys of the words of a text, in order."""
    return [word_key(w) for w in normalise(text).split(" ") if w]


@lru_cache(maxsize=8)
def _keys_in(text: str) -> frozenset:
    return frozenset(word_keys(beside(text)))


def names_form(text: str, form: str) -> bool:
    """SPEC-326 B1: whether a text names a form (a name or an alias): the matched words `s` of the form's `k` words satisfy
    `s >= min(k, 2)` and `s / k >= 0.6`, a form word being matched by an equal word key of the text or by a prefix match."""
    mine = list(dict.fromkeys(word_keys(form)))
    theirs = _keys_in(text)
    if not mine or not theirs:
        return False
    s = sum(1 for word in mine if word in theirs or any(prefix_match(word, other) for other in theirs))
    return s >= min(len(mine), 2) and s / len(mine) >= 0.6


def names_any(text: str, forms) -> bool:
    return any(names_form(text, form) for form in forms if form)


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


def alias_in_note(form: str, folded_text: str) -> bool:
    """Whether `form` occurs in the note as a whole word (folded text, SPEC-326 B1): letters or digits on neither side."""
    needle = unicodedata.normalize("NFC", form).casefold().strip()
    if not needle:
        return False
    start = folded_text.find(needle)
    while start >= 0:
        end = start + len(needle)
        before = folded_text[start - 1] if start else " "
        after = folded_text[end] if end < len(folded_text) else " "
        if not before.isalnum() and not after.isalnum():
            return True
        start = folded_text.find(needle, start + 1)
    return False
