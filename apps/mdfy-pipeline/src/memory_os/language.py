"""Name the language of a text by code: one table, one function, no model, no hint rather than a wrong hint.

Specification: SPEC-013, language hint for visual reading; decision record DEC-022. The result is
always a code from `LANGUAGES` or `None`, so it is safe to send to a model as a fixed word.
"""

from collections import Counter
from dataclasses import dataclass
from fractions import Fraction
import unicodedata

MIN_LETTERS = 200
DOMINANT_SHARE = Fraction(90, 100)


def _pct(value: str) -> Fraction:
    return Fraction(value) / 100


@dataclass(frozen=True)
class Row:
    """One language: present markers to hold, absent markers to stay under."""

    code: str
    name: str
    script: str
    present_unit: str
    present: tuple[str, ...]          # letters (one character each) or words
    present_key: str                  # count key; the count is per marker
    present_share: Fraction           # minimum combined share (letters of the dominant script, or all words)
    distinct: int                     # minimum number of different present markers that occur
    required: tuple[str, ...]         # markers that must be among them
    absent: tuple[tuple[str, str, tuple[str, ...], Fraction], ...]  # (count key, unit, markers, maximum share)


_KK_RUSSIAN_WORDS = tuple(
    "и во на что со по для как это из за или но при до если когда чтобы также который которая которое "
    "которые его её ее их они она мы вы был была было были уже только можно нужно через после между".split())

# Tunable values are marked; every marker list, the `kk` shares and the numbers of distinct markers are fixed.
TABLE = (
    Row("ru", "Russian", "CYRILLIC", "letters", tuple("ыэ"), "ru_present_letters", _pct("0.5"), 1, (), (
        ("ru_excluded_letters", "letters", tuple("ъәғқңөұүһіїєґўҳӯӣҷҗҡҙҫјљњћђџѓќѕ"), _pct("0.7")),
        ("ru_absent_words", "words",
         tuple("жане мен пен ушин туралы бойынша бул осы кейин дейин жок керек".split())
         + ("ушiн", "кейiн", "дейiн"), _pct("0.5")),
    )),
    Row("kk", "Kazakh", "CYRILLIC", "letters", tuple("әқғұі"), "kk_present_letters", _pct("4.0"), 3, ("і",), (
        ("kk_absent_letters", "letters", tuple("ҳӯӣҷҗҡҙҫўїєґјљњ"), _pct("0.1")),
        ("kk_russian_words", "words", _KK_RUSSIAN_WORDS, _pct("5.0")),
    )),
    Row("en", "English", "LATIN", "words", ("the", "and", "of"), "en_present_words", _pct("3"), 2, (), (
        ("en_absent_words", "words", tuple("het van een und der les des el los il".split()), _pct("0.5")),
        ("en_absent_letters", "letters", tuple("äöüßéèêëàâçñışğ"), _pct("0.1")),
    )),
)

LANGUAGES = {row.code: row.name for row in TABLE}


def _script(char: str) -> str:
    return unicodedata.name(char, "UNKNOWN").split(" ", 1)[0]


def measure(text: str) -> dict:
    """Whole counts of everything the table reads, as step 1 defines letters and words."""
    text = unicodedata.normalize("NFC", text).lower()
    letters = [c for c in text if c.isalpha()]
    scripts = Counter(map(_script, letters))
    words = []
    run = []
    for char in text + " ":
        if char.isalpha():
            run.append(char)
        elif run:
            words.append("".join(run))
            run = []
    dominant = scripts.most_common(1)[0][0] if scripts else ""
    on_script = [c for c in letters if _script(c) == dominant]
    letter_counts = Counter(letters)
    word_counts = Counter(words)
    counts = {"letters": len(letters), "dominant_script": dominant, "dominant_script_letters": len(on_script),
              "cyrillic_letters": scripts["CYRILLIC"], "latin_letters": scripts["LATIN"],
              "other_letters": len(letters) - scripts["CYRILLIC"] - scripts["LATIN"], "words": len(words)}
    for row in TABLE:
        source = letter_counts if row.present_unit == "letters" else word_counts
        counts[row.present_key] = {marker: source[marker] for marker in row.present}
    for row in TABLE:
        for key, unit, markers, _ in row.absent:
            source = letter_counts if unit == "letters" else word_counts
            counts[key] = sum(source[marker] for marker in markers)
    return counts


def _passes(row: Row, counts: dict) -> bool:
    letters, words = counts["dominant_script_letters"], counts["words"]
    present = counts[row.present_key]
    total = letters if row.present_unit == "letters" else words
    seen = {marker for marker, number in present.items() if number}
    if sum(present.values()) < row.present_share * total or len(seen) < row.distinct:
        return False
    if any(marker not in seen for marker in row.required):
        return False
    return all(counts[key] <= share * (letters if unit == "letters" else words)
               for key, unit, _, share in row.absent)


def decide(counts: dict) -> str | None:
    """The code of the one row that passes for the dominant script, else None."""
    if counts["letters"] < MIN_LETTERS or counts["dominant_script_letters"] < DOMINANT_SHARE * counts["letters"]:
        return None
    passing = [row.code for row in TABLE if row.script == counts["dominant_script"] and _passes(row, counts)]
    return passing[0] if len(passing) == 1 else None


def language_hint(text: str) -> str | None:
    """`ru`, `kk`, `en` or None. Never raises on text; a non-string has no hint."""
    if not isinstance(text, str):
        return None
    return decide(measure(text))
