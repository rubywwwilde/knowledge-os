"""SPEC-106 Amendment 3 on the answer: the two shapes of the script instruction (`other_script`), the half-answer rule and the
overrule, and the meaning check `c2`. A stub is the only model; every text is invented."""

from __future__ import annotations

import re

import pytest

from kos_search import answer as answer_module
from kos_search.answer import CHECK_PROMPT, check, other_script, system_prompt
from test_answer import OP, fake_search, rig, unit  # noqa: F401  (the `rig` fixture)
from test_answer_graph import written

SHORT = "Write every statement and missing in {} script, the script of the question."
LONG = ("Write every statement and missing in {} script, the script of the question, even when the passages are in another "
        "script; a name written in another script may stay as written, inside quotation marks.")
CYR = "Опционный пул составляет десять процентов."
ANSWER = {"answerable": True, "missing": "", "statements": [{"text": "Опционный пул составляет десять процентов.", "cites": [1]}]}


def messages_of(stub):
    return [r["body"]["messages"] for r in stub.of("/chat/completions") if (r["body"].get("response_format") or {}).get(
        "json_schema", {}).get("name") == "answer"][0]


def both_end_with(stub, line):
    system, user = messages_of(stub)
    return system["content"].endswith("\n" + line) and user["content"].endswith("\n\n" + line)


# -- AC-2: the shapes of the instruction ----------------------------------------------------------------------------------------


@pytest.mark.parametrize("passages,topic", [
    ([unit(1, "Опционный пул составляет десять процентов.", "Условия раунда")], "Раунд"),
    ([unit(1, "Опционный пул: 10%.", "Условия раунда / Опционный пул: 10%.")], "Раунд Qadam AI"),          # the "[3] topic" card
    ([unit(1, "Visual transcription (picture 1)\n\nМолоко 2 шт.", "Покупки")], "Список"),                      # the picture label
    ([unit(k, f"Заметка номер {k} о неделе лагеря и бассейне.", "Лагерь") for k in range(1, 6)] + [unit(6, "Pool.", "Camp")], "Лагерь"),
])
def test_a_cyrillic_question_over_cyrillic_passages_gets_the_short_shape_twice(rig, capfd, passages, topic):
    made, stub = rig(lambda body: ANSWER, result=fake_search(passages, topic=topic))
    made.ask(query="Какой опционный пул?")
    assert both_end_with(stub, SHORT.format("Cyrillic"))
    assert all(answer_module.QUOTE_RULE not in m["content"] and "double" not in m["content"] for m in messages_of(stub))
    assert "Script:" not in messages_of(stub)[1]["content"]
    line = written(capfd.readouterr().err)
    assert line["other_script"] == "false" and line["prompt_version"] == "a14"


def test_an_english_question_over_cyrillic_passages_gets_the_long_shape_and_the_quoting_rule(rig, capfd):
    made, stub = rig(lambda body: {"answerable": True, "missing": "", "statements": [{"text": "The pool is ten percent.", "cites": [1]}]},
                     result=fake_search([unit(1, "Опционный пул составляет десять процентов.", "Условия раунда")], topic="Раунд"))
    made.ask(query="What is the option pool?")
    assert both_end_with(stub, LONG.format("Latin"))
    assert "Words of a passage in another script" in messages_of(stub)[0]["content"]
    assert written(capfd.readouterr().err)["other_script"] == "true"


def test_no_script_gets_neither_line_and_the_quoting_rule_stays(rig):
    made, stub = rig(lambda body: ANSWER, result=fake_search([unit(1, "Опционный пул составляет десять процентов.")]))
    made.ask(query="Q3?")
    system, user = messages_of(stub)
    assert "script of the question" not in system["content"] + user["content"] and "Words of a passage in another script" in system["content"]


def test_other_script_decides_on_the_values_not_on_the_labels_or_one_short_passage():
    card = {"n": 3, "topic": "Раунд Qadam AI", "context": "Условия раунда / Опционный пул: 10%.", "text": "Опционный пул: 10%."}
    assert other_script([card], "cyrillic") is False                                  # "topic:", "place: page 2" are not read
    picture = {"n": 1, "topic": "Список", "context": "Покупки", "text": "Visual transcription (picture 1)\n\nМолоко 2 шт."}
    assert other_script([picture], "cyrillic") is False
    five = [{"n": k, "topic": "Лагерь", "context": "Лагерь", "text": "Заметка о неделе лагеря."} for k in range(5)]
    assert other_script(five + [{"n": 9, "topic": "T", "context": "C", "text": "Pool."}], "cyrillic") is False
    tie = [{"n": 1, "topic": "", "context": "", "text": "Заметка один."}, {"n": 2, "topic": "", "context": "", "text": "Note one."}]
    assert other_script(tie, "cyrillic") is False                                     # a tie is no script: the short shape
    assert other_script([{"n": 1, "topic": "", "context": "", "text": "Only English notes here."}], "cyrillic") is True
    assert other_script([card], None) is False
    assert "Words of a passage in another script" not in system_prompt(False, "cyrillic", False)
    assert "Words of a passage in another script" in system_prompt(False, "cyrillic", True) and "half" not in system_prompt()


# -- the half-answer ------------------------------------------------------------------------------------------------------------

TWO = "Какая ликвидационная привилегия и какой опционный пул?"
POOL = fake_search([unit(1, "Опционный пул: десять процентов.", "Условия раунда")], topic="Раунд")
HALF = {"answerable": True, "missing_parts": ["Какая ликвидационная привилегия"], "missing": "Не найдена ликвидационная привилегия.",
        "statements": [{"text": CYR, "cites": [1], "facts": [], "kinds": []}]}


def check_calls(stub):
    return [r for r in stub.of("/chat/completions") if (r["body"].get("response_format") or {}).get("json_schema", {}).get("name") == "check"]


def test_a_half_answer_with_answerable_true_is_answered_with_its_missing(rig, capfd):
    made, stub = rig(lambda body: HALF, result=POOL)
    got = made.ask(query=TWO)["answer"]
    assert got["state"] == "answered" and len(got["statements"]) == 1 and got["missing"] == HALF["missing"]
    line = written(capfd.readouterr().err)
    assert line["missing_outcome"] == "supported" and line["answerable_overruled"] == "false" and len(check_calls(stub)) == 1


def test_answerable_false_with_a_surviving_statement_is_overruled_and_every_statement_is_checked(rig, capfd):
    made, stub = rig(lambda body: {**HALF, "answerable": False}, result=POOL)
    got = made.ask(query=TWO)["answer"]
    assert got["state"] == "answered" and len(got["statements"]) == 1 and got["statements"][0]["check"] == "supported"
    assert got["missing"] == HALF["missing"] and len(check_calls(stub)) == 1                  # one call holds the statement and `missing`
    err = capfd.readouterr().err
    line = written(err)
    assert line["answerable_overruled"] == "true" and line["state"] == "answered"
    assert "set `answerable` to true" in messages_of(stub)[0]["content"] and "check_version=c6" in err


def test_answerable_false_with_no_statement_is_not_found(rig, capfd):
    made, stub = rig(lambda body: {"answerable": False, "missing_parts": [], "missing": "Ничего не найдено.", "statements": []}, result=POOL)
    got = made.ask(query=TWO)["answer"]
    assert got["state"] == "not_found" and got["missing"] == "Ничего не найдено." and len(check_calls(stub)) == 1     # `missing` is checked too
    assert written(capfd.readouterr().err)["answerable_overruled"] == "false"


def test_an_overruled_statement_that_only_says_the_notes_lack_it_falls_and_the_answer_is_not_found_never_rejected(rig, capfd):
    lacking = {"answerable": False, "missing_parts": [], "missing": "Не найдена ликвидационная привилегия.",
               "statements": [{"text": "В заметках не указана ликвидационная привилегия.", "cites": [1], "facts": [], "kinds": []}]}
    made, stub = rig(lambda body: lacking, result=POOL)
    stub.check_fn = lambda body: {"verdicts": [
        {"item": "S1", "verdict": "unsupported", "reason": "not_in_passages", "absence": True, "support": []},
        {"item": "M", "verdict": "supported", "reason": "matches", "absence": True, "support": []}]}
    got = made.ask(query=TWO)["answer"]
    assert got["state"] == "not_found" and got.get("reason") is None and got["statements"] == [] and got["missing"] == lacking["missing"]
    assert got["removedMeaning"] == 1 and len(check_calls(stub)) == 1
    assert written(capfd.readouterr().err)["answerable_overruled"] == "true"


def test_a_failing_meaning_check_fails_closed_and_shows_nothing_unchecked(rig):
    made, stub = rig(lambda body: {**HALF, "answerable": False}, result=POOL)
    stub.script = [{}] + [{"status": 500}] * 6
    got = made.ask(query=TWO)["answer"]
    assert (got["state"], got["reason"]) == ("rejected", "check_unavailable") and got["statements"] == [] and got["missing"] is None


def test_without_a_meaning_check_answerable_false_stays_not_found():
    parsed = {**HALF, "answerable": False}
    passages = [{"n": 1, "text": "Опционный пул: десять процентов.", "context": "Условия"}]
    got = check(parsed, passages, TWO, None, None)
    assert got["state"] == "not_found" and got["kept"] == [] and got["overruled"] is False


def test_the_meaning_check_prompt_version_is_pinned_and_judges_absence_against_all_passages(rig, capfd):
    assert answer_module.CHECK_VERSION == "c6"
    assert "absence" in CHECK_PROMPT and "all passages" in CHECK_PROMPT
    made, stub = rig(lambda body: {**HALF, "answerable": False}, result=POOL)
    made.ask(query=TWO)
    assert "check_version=c6" in capfd.readouterr().err
    assert CHECK_PROMPT == check_calls(stub)[0]["body"]["messages"][0]["content"]
