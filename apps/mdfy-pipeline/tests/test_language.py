"""`language_hint` against the fixed corpus of `tests/fixtures/language/` (SPEC-013, AC-8)."""

from hashlib import sha256
import json
from pathlib import Path

import pytest

from memory_os import language
from memory_os.language import LANGUAGES, language_hint, measure

CORPUS = Path(__file__).parent / "fixtures" / "language"
# Recorded in T-022 before tuning: `shasum -a 256 *` in the folder, `LC_ALL=C` sort, hashed.
DIGEST = "8deb8b3285ab071f20770d6637aec7cbd1a4160b883d88d4323aa49a0ceca722"
MANIFEST = json.loads((CORPUS / "manifest.json").read_text(encoding="utf-8"))["files"]


def read(name):
    return (CORPUS / name).read_text(encoding="utf-8")


def test_the_corpus_is_the_recorded_one():
    lines = sorted(f"{sha256(path.read_bytes()).hexdigest()}  {path.name}" for path in CORPUS.iterdir())
    assert len(lines) == len(MANIFEST) + 1
    assert sha256(("\n".join(lines) + "\n").encode()).hexdigest() == DIGEST
    assert sorted(MANIFEST) == sorted(path.name for path in CORPUS.glob("*.txt"))


@pytest.mark.parametrize("name", sorted(MANIFEST))
def test_every_text_is_recounted_exactly_and_gets_its_stated_result(name):
    entry = MANIFEST[name]
    counts = measure(read(name))
    assert {key: counts[key] for key in entry["counts"]} == entry["counts"]
    assert language_hint(read(name)) == entry["expected"]


def test_the_corpus_holds_every_stated_kind():
    expected = [entry["expected"] for entry in MANIFEST.values()]
    assert {code for code in expected if code} == set(LANGUAGES)
    assert [expected.count(code) for code in LANGUAGES] >= [5, 8, 5]


def test_the_floor_of_200_letters_is_checked_on_a_199_letter_cut():
    full = read("ru-01-technical.txt")
    assert language_hint(full) == "ru"
    seen = 0
    for end, char in enumerate(full, 1):
        seen += char.isalpha()
        if seen == 199:
            break
    assert measure(full[:end])["letters"] == 199 and language_hint(full[:end]) is None


def test_shares_are_decided_exactly_on_whole_counts():
    # 4 of 100 is exactly 4.0%; 3 of 100 is not. No rounding or floating point is involved.
    counts = {"letters": 300, "dominant_script": "CYRILLIC", "dominant_script_letters": 300, "words": 60,
              "kk_present_letters": {"ә": 4, "қ": 4, "ғ": 4, "ұ": 0, "і": 0},
              "ru_present_letters": {"ы": 0, "э": 0}, "ru_excluded_letters": 12, "ru_absent_words": 0,
              "kk_absent_letters": 0, "kk_russian_words": 3, "en_present_words": {}, "en_absent_words": 0,
              "en_absent_letters": 0}
    assert language.decide(counts) is None  # `і` is required
    counts["kk_present_letters"] = {"ә": 4, "қ": 4, "ғ": 0, "ұ": 0, "і": 4}
    assert language.decide(counts) == "kk"  # 12 of 300 is 4.0%, 3 of 60 words is 5.0%
    counts["kk_present_letters"]["і"] = 3
    assert language.decide(counts) is None
    counts["kk_present_letters"]["і"] = 4
    counts["kk_russian_words"] = 4
    assert language.decide(counts) is None


def test_edge_inputs_get_no_hint():
    for value in ("", " ", "123 456 " * 100, "😀" * 500, None, b"bytes", "я" * 100):
        assert language_hint(value) is None
