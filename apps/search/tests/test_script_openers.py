"""SPEC-106 Amendment 5 (T-141): a capital that opens a sentence is grammar, not a name. `script_of` on the question's side, the
passages' side (`other_script`) and the answer's side, and the stub provider's three answers. Every text is invented."""

from __future__ import annotations

import pytest

from kos_search.answer import other_script, script_of
from test_answer import fake_search, rig, unit  # noqa: F401  (the `rig` fixture)
from test_answer_graph import checked, written

# -- the examples' table (the question's side): (text, script today at 01d6b88, script after). The "today" column is
# documentation of what failed before the fix; only "after" is asserted -----------------------------------

TABLE = [
    ("Кто CTO в Qadam AI?", "latin", "cyrillic"),
    ("Кто CTO в Qadam AI", "latin", "cyrillic"),
    ("(Кто CTO в Qadam AI?)", "latin", "cyrillic"),
    ("— Кто CTO в Qadam AI?", "latin", "cyrillic"),
    ("1. Кто CTO в Qadam AI?", "latin", "cyrillic"),
    ("Qadam AI — кто CTO?", "cyrillic", "cyrillic"),
    ("Qadam AI? Кто CTO?", "latin", "cyrillic"),
    ("Qadam AI. Кто CTO?", "latin", "cyrillic"),
    ("Где работает Timur Bekov?", "cyrillic", "cyrillic"),
    ("Что решили на Damu kickoff?", "cyrillic", "cyrillic"),
    ("Когда Series A у Qadam?", "latin", "cyrillic"),
    ("Кто CTO и CFO в Qadam AI?", "latin", "cyrillic"),
    ("Кто такой Damu owner?", None, "cyrillic"),
    ("Timur Bekov? Кто он?", "latin", "cyrillic"),
    ("Who is Тимур Беков?", "cyrillic", "latin"),
    ("Who is Марат Султанов?", "cyrillic", "latin"),
    ("Тимур Беков. Who?", "cyrillic", "latin"),
    ("Qadam AI! Кто CTO?", "latin", "cyrillic"),
    ("Qadam AI… Кто CTO?", "latin", "cyrillic"),
    ("k8s где?", "cyrillic", "cyrillic"),
    ("ok кто?", "cyrillic", "cyrillic"),
    ("v2.0 Damu: кто?", "cyrillic", "cyrillic"),
    ("кто owner?", "latin", "latin"),
    ("What did Алия decide about Damu?", "latin", "latin"),
    ("Алия Нурланова — who is she?", "latin", "latin"),
    ("Is Марат the owner?", "latin", "latin"),
    ("Тимур? Алия? Who leads?", "latin", "latin"),
    ("Кто?", "cyrillic", "cyrillic"),
    ("CTO?", "latin", "latin"),
    ("Who?", "latin", "latin"),
    ("Q3?", None, None),
    ("Какие задачи у Timur Bekov и Aigerim Sadykova?", "cyrillic", "cyrillic"),
    ("Что решили по Knowledge OS pilot?", "cyrillic", "cyrillic"),
    ("potok 4 course plan dates", "latin", "latin"),
    ("Тимур contract tasks", "latin", "latin"),
    ("Задачи Timur?", "cyrillic", "cyrillic"),
    ('Что такое "project plan"?', "cyrillic", "cyrillic"),
    ('"Поток 4" ok?', "cyrillic", "cyrillic"),
    ("Скажи, что такое API gateway Kafka?", "cyrillic", "cyrillic"),
    ("Owner: Марат Султанов.", "cyrillic", "latin"),
]

LIMITS = [
    ('"Кто CTO в Qadam AI?"', "latin"),
    ("«Кто CTO в Qadam AI?»", "latin"),
    ("Qadam AI: Кто CTO?", "latin"),
    ("Qadam AI\nКто CTO?", "latin"),
    ("1) Кто CTO в Qadam AI?", "latin"),
    ("Кто ведёт т.е. Damu?", "cyrillic"),
    ("Кто J. Smith?", "latin"),
    ("Who's А.Б. Сидоров?", "cyrillic"),
    ("Тимур? Алия? Марат? Who leads?", "cyrillic"),
    ("Damu. Qadam. Atlas. Что общего?", "latin"),
    ("Кто owner?", "latin"),
    ("Кто CTO? Qadam AI.", "latin"),
    ("Кто... Damu?", "latin"),
    ("Где Qadam.AI?", "latin"),
]


@pytest.mark.parametrize("text,today,after", TABLE)
def test_the_question_side_follows_the_examples_table(text, today, after):
    assert script_of(text) == after


@pytest.mark.parametrize("text,after", LIMITS)
def test_the_known_limits_give_the_results_they_state(text, after):
    assert script_of(text) == after


def test_the_answers_side_is_unchanged():
    assert script_of("Owner: Марат Султанов.", answer=True) is None
    assert script_of("The owner is Марат Султанов.", answer=True) == "latin"
    assert script_of("Марат Султанов.", answer=True) is None
    assert script_of("Тимур Беков. CTO.", answer=True) is None
    assert script_of("Да.", answer=True) is None
    assert script_of("Решено. Принято.", answer=True) is None
    assert script_of("Опционный пул составляет десять процентов.", answer=True) == "cyrillic"
    assert script_of("会議は金曜日に行われます", answer=True) == "cjk"
    assert script_of("الاجتماع يوم الجمعة", answer=True) == "arabic"


def test_both_keywords_at_once_are_a_programming_error():
    with pytest.raises(ValueError):
        script_of("Кто CTO?", answer=True, passages=True)


def note(text, topic="", context=""):
    return {"n": 1, "topic": topic, "context": context, "text": text}


def test_the_passages_count_their_openers_but_not_the_last_opener_step():
    tie = [note("Заметка один."), note("Note one.")]
    assert other_script(tie, "cyrillic") is False and other_script(tie[::-1], "cyrillic") is False
    assert script_of("Заметка один.\nNote one.", passages=True) == "cyrillic"           # the letters decide, in both orders
    assert script_of("Note one.\nЗаметка один.", passages=True) == "cyrillic"
    roadmap = [note("Roadmap. Q1 launch. Q2 pilot. Тимур отвечает за запуск.", topic="Damu", context="Damu / Roadmap")]
    assert other_script(roadmap, "cyrillic") is True
    assert other_script(roadmap, "latin") is False
    assert script_of("Damu\nDamu / Roadmap\nRoadmap. Q1 launch. Q2 pilot. Тимур отвечает за запуск.", passages=True) == "latin"
    assert other_script([note("Only English notes here.")], "cyrillic") is True
    assert other_script([note("Заметка о неделе лагеря.", "Лагерь", "Лагерь")] * 5 + [note("Pool.", "T", "C")], "cyrillic") is False


# -- the stub provider's three answers ---------------------------------------------------------------------------------------

PASSAGE = "Тимур Беков — технический директор Qadam AI. Раунд Series A закрыт в марте."
CASES = [
    ("Кто CTO в Qadam AI?", "Тимур Беков — CTO компании Qadam AI.", "cyrillic", "Cyrillic"),
    ("Who is Тимур Беков?", "Тимур Беков is the CTO of Qadam AI.", "latin", "Latin"),
    ("Когда Series A у Qadam?", "Раунд Series A у Qadam закрыли в марте.", "cyrillic", "Cyrillic"),
]


@pytest.mark.parametrize("query,statement,script,word", CASES)
def test_a_question_that_names_things_in_the_other_script_is_answered_in_its_own(rig, capfd, query, statement, script, word):
    reply = {"answerable": True, "missing": "", "statements": [{"text": statement, "cites": [1]}]}
    made, stub = rig(lambda body: reply, result=fake_search([unit(1, PASSAGE, "Раунд")], topic="Qadam AI"))
    got = made.ask(query=query)["answer"]
    assert got["state"] == "answered"
    err = capfd.readouterr().err
    line = written(err)
    assert line["question_script"] == script and line["answer_script"] == script and line["state"] == "answered"
    assert line["retried"] in (0, "0") and line["prompt_version"] == "a11"
    assert checked(err)["check_version"] == "c3"
    system, user = [m["content"] for m in [r for r in stub.of("/chat/completions")][0]["body"]["messages"]][:2]
    assert system.splitlines()[-1].startswith("Write every statement and missing in " + word + " script")
    assert user.rstrip().splitlines()[-1].startswith("Write every statement and missing in " + word + " script")
    assert len([r for r in stub.of("/chat/completions") if (r["body"].get("response_format") or {}).get("json_schema", {}).get("name") == "answer"]) == 1
