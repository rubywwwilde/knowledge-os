"""SPEC-325 on the answer path: code decides nothing by the words of a language. The same facts in Russian, Kazakh and English get the
same marks, the same route and the same request to the meaning check; no module on the path holds a word list; a reason code is a
fixed list that reaches the log and the diagnostics but no free text. Every text here is invented."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from kos_search import answer as answer_module
from kos_search import claim_evidence
from kos_search.answer import REASONS, check, check_messages

SOURCE = Path(answer_module.__file__).parent

# The same two facts in three languages: a date and an amount, and a name the passage writes in its own script.
LANGUAGES = {
    "ru": ("Бассейн открывается во вторник в 10:30, абонемент стоит 4 500 тенге.",
           ("Бассейн открывается во вторник в 10:30.", "Абонемент стоит 5 400 тенге.", "Абонемент стоит четыре тысячи пятьсот тенге."), "Когда бассейн?"),
    "kk": ("Бассейн сейсенбі күні 10:30-да ашылады, абонемент 4 500 теңге тұрады.",
           ("Бассейн сейсенбі күні 10:30-да ашылады.", "Абонемент 5 400 теңге тұрады.", "Абонемент төрт мың бес жүз теңге тұрады."), "Бассейн қашан?"),
    "en": ("The pool opens on Tuesday at 10:30, the pass costs 4 500 tenge.",
           ("The pool opens on Tuesday at 10:30.", "The pass costs 5 400 tenge.", "The pass costs four thousand five hundred tenge."), "When is the pool?"),
}


@pytest.mark.parametrize("code", list(LANGUAGES))
def test_the_same_facts_get_the_same_marks_in_every_language(code):
    passage, statements, query = LANGUAGES[code]
    parsed = {"answerable": True, "missing": "", "statements": [{"text": t, "cites": [1]} for t in statements]}
    got = check(parsed, [{"n": 1, "text": passage, "context": ""}], query)
    assert [s["marks"] for s in got["kept"]] == [[], ["number_not_in_cited"], []]       # a number in words is the meaning check's to judge
    assert got["removedTotal"] == 0 and got["state"] == "answered"


@pytest.mark.parametrize("code", list(LANGUAGES))
def test_the_meaning_check_gets_the_same_request_shape_in_every_language(code):
    passage, statements, _ = LANGUAGES[code]
    todo = [{"text": t, "cites": [1], "marks": ["number_not_in_cited"] if "5 400" in t else [], "kinds": [], "facts": []} for t in statements]
    message = check_messages(todo, "Other facts are not given.", [{"n": 1, "text": passage, "context": "", "topic": None}, {"n": 2, "text": "Spare.", "context": "", "topic": None}], [])
    message = message[1]["content"]
    lines = message.splitlines()
    assert [l.split(" ")[0] for l in lines if re.match(r"^S\d+ ", l)] == ["S1", "S2", "S3"]
    assert any(l.startswith("M: ") for l in lines) and message.count("[1]") >= 1 and "[2]" in message           # every passage the writer saw
    assert "marks number_not_in_cited" in message


def test_a_number_written_in_words_a_markup_and_a_wrong_cite_are_told_apart_without_a_word_list():
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "Passes sold: twelve.", "cites": [1]}, {"text": "See [this](x).", "cites": [1]}, {"text": "Elsewhere.", "cites": [3]}]}
    got = check(parsed, [{"n": 1, "text": "Passes sold: 12.", "context": ""}, {"n": 2, "text": "x", "context": ""}], "How many passes?")
    assert [s["text"] for s in got["kept"]] == ["Passes sold: twelve."] and got["kept"][0]["marks"] == []
    assert got["removed"]["markup"] == 1 and got["removed"]["passage"] == 1


def test_a_long_statement_and_a_quotation_in_any_mark_style_are_kept_and_marked_only_by_the_text_not_found():
    text = "Delivery is set. " * 55                                                   # over 900 characters
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": text, "cites": [1]}, {"text": "Она написала «в среду».", "cites": [1]}, {"text": 'She wrote "on Monday".', "cites": [1]},
        {"text": "„Сейсенбі“ деп жазды.", "cites": [1]}]}
    got = check(parsed, [{"n": 1, "text": "Delivery is set. Она написала «в среду». She wrote \"on Monday\".", "context": ""}], "When?")
    marks = [s["marks"] for s in got["kept"]]
    assert len(got["kept"]) == 4 and got["removedTotal"] == 0
    assert marks[:3] == [[], [], []] and marks[3] == ["quote_not_verbatim"]


# -- AC-6: reason codes -------------------------------------------------------------------------------------------------------


def test_a_reason_is_a_fixed_code_and_the_schema_has_no_free_text_field():
    item = answer_module.CHECK_SCHEMA["properties"]["verdicts"]["items"]
    assert item["properties"]["reason"]["enum"] == list(REASONS) and len(REASONS) == 12
    assert {k: v["type"] for k, v in item["properties"].items() if k != "reason"} == {
        "item": "string", "verdict": "string", "absence": "boolean", "support": "array"}
    assert item["additionalProperties"] is False and set(item["required"]) == set(item["properties"])
    schema = str(answer_module.CHECK_SCHEMA)
    assert not re.search(r"explanation|comment|note|rationale|quote", schema)


# -- AC-7: no language is written into the answer path -------------------------------------------------------------------------

LANGUAGE_WORDS = [
    "january", "february", "march", "april", "june", "july", "august", "september", "october", "november", "december",
    "январ", "феврал", "апрел", "июнь", "июл", "август", "сентябр", "октябр", "ноябр", "декабр", "қаңтар", "ақпан", "наурыз", "сәуір",
    "million", "миллион", "тысяч", "thousand", "assignee", "attribution", "commitment",
]
LANGUAGE_MACHINERY = ["stems_of", "query_stems", "SUM_FORMS", "MONTHS_", "PHRASES", "KIND_CUES", "def tagged", "def judge_missing"]


@pytest.mark.parametrize("name", ["answer.py", "claim_evidence.py"])
def test_the_answer_and_evidence_modules_hold_no_word_list_and_no_stemmer(name):
    code = (SOURCE / name).read_text(encoding="utf-8")
    # comments and docstrings may name a thing; a list or a pattern of words of a language may not stand in the code
    stripped = re.sub(r'""".*?"""', "", code, flags=re.S)
    stripped = "\n".join(line.split("  # ")[0] for line in stripped.splitlines() if not line.lstrip().startswith("#"))
    folded = stripped.casefold()
    for word in LANGUAGE_WORDS:
        if word in ("assignee", "attribution", "commitment"):
            continue                                                        # the writer's own tags are schema values, never a gate
        assert word not in folded, (name, word)
    for machinery in LANGUAGE_MACHINERY:
        if name == "answer.py" and machinery == "PHRASES":
            continue
        assert machinery not in stripped, (name, machinery)


def test_the_writers_kinds_are_shown_and_never_a_gate():
    code = (SOURCE / "answer.py").read_text(encoding="utf-8")
    assert "kinds_by_code" not in code and "checkable_by_code" not in code
    parsed = {"answerable": True, "missing": "", "statements": [
        {"text": "It was decided.", "cites": [1], "kinds": ["decision"]}, {"text": "It was said.", "cites": [1], "kinds": []}]}
    got = check(parsed, [{"n": 1, "text": "It was decided. It was said.", "context": ""}], "What?")
    assert [s["kinds"] for s in got["kept"]] == [["decision"], []] and [s["marks"] for s in got["kept"]] == [[], []]


# SPEC-325 B1.4 (2026-12-22): a run is found when its joined digits are a run of a cited passage, or when each group of a grouping is a
# number of its own in the cited passages. Passages and a passage's text and context are read one by one.
NUMBER_ROWS = [
    ("5 May; 300 people", "May 5 300 people", False),
    ("Camp starts on 5 May; 300 people come", "On May 5 300 people come.", False),
    ("300 people come on 5 May", "On May 5 300 people come.", False),
    ("5 May; 300 people; 300 before 5", "May 5 300 people", False),
    ("+7 701 234-56-78", "701 234 56 78", True),
    ("2026-05-03", "3 May 2026", True),
    ("It costs 1200", "It costs 1 200", False),
    ("It costs 1 200", "It costs 1200", False),
    ("1 200", "1 300", True),
    ("3 000 for 5 people", "5 000", True),
    ("3 500 000", "500 000", True),
    ("$3,500,000.00", "$500,000.00", True),
    ("3 500 000,50", "500 000,50", True),
    ("1 room, 200 beds", "It costs 1 200", False),          # each group is a number of its own
    ("It is 0.5", "It is 0.05", True),                        # a leading zero counts
]


@pytest.mark.parametrize("passage,statement,marked", NUMBER_ROWS)
def test_the_number_rule_of_b14_row_by_row(passage, statement, marked):
    assert claim_evidence.number_missing(statement, [passage]) is marked
    got = check({"answerable": True, "missing": "", "statements": [{"text": statement, "cites": [1]}]},
                [{"n": 1, "text": passage, "context": ""}], "Q?")
    assert [s["marks"] for s in got["kept"]] == [["number_not_in_cited"] if marked else []]


def test_digits_never_join_across_passages_or_across_a_text_and_its_context():
    assert claim_evidence.number_missing("It costs 1200.", ["1", "200"])        # two sources never join into 1200
    assert not claim_evidence.number_missing("It costs 1 200.", ["1 room", "200 beds"])      # but each group is a number of its own
    assert not claim_evidence.number_missing("May 5 300 people", ["5 May", "300 people"])      # each group is a number of its own
    assert claim_evidence.number_missing("It costs 5 000.", ["3 000 for 5 people"])           # "5" alone does not make 5 000
