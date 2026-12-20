"""Task actions have direction. A shared object or a name does not establish a duty."""

import pytest
from extraction_support import StubReader, answer, link, make_note, obj
from test_extraction_run import CID1, env, hand_off, run_note  # noqa: F401


@pytest.mark.parametrize("text,actor,task,expected", [
    ("Лев получит три коробки от Иры.", "Лев", "Передать три коробки", False),
    ("Лев получит три коробки от Иры.", "Лев", "Получить три коробки", True),
    ("Лев передаёт три коробки Ире.", "Лев", "Передать три коробки", True),
    ("Лев передаёт три коробки Ире.", "Лев", "Получить три коробки", False),
    ("Ира: Лев передаёт три коробки.", "Лев", "Передать три коробки", True),
    ("Ира: Лев передаёт три коробки.", "Ира", "Передать три коробки", False),
    ("Лев: Я передам три коробки.", "Лев", "Передать три коробки", True),
    ("Лев: Я получу три коробки.", "Лев", "Передать три коробки", False),
    ("Ира сказала, что Лев согласился передать три коробки.", "Лев", "Передать три коробки", True),
    ("Лев сказал: «Я передам три коробки».", "Лев", "Передать три коробки", False),
    ("Ира согласилась передать три коробки, но Лев отказался.", "Ира", "Передать три коробки", True),
    ("Лев отказался, а Ира согласилась передать три коробки.", "Ира", "Передать три коробки", True),
    ("София проверяет запас топлива.", "София", "Проверить запас топлива", True),
    ("Владимир подтвердит оплату.", "Владимир", "Подтвердить оплату", True),
    ("Ирина отправит образцы Павлу.", "Ирина", "Отправить образцы", True),
    ("Павел получит образцы от Ирины.", "Павел", "Отправить образцы", False),
    ("Sam will receive the package from Elena.", "Sam", "Dispatch package", False),
    ("Sam will receive the package from Elena.", "Sam", "Receive package", True),
    ("Sam sends the package to Elena.", "Sam", "Send package", True),
    ("Sam sends the package to Elena.", "Elena", "Send package", False),
    ("Elena asked Sam to check samples.", "Sam", "Check samples", True),
    ("Elena asked Sam to check samples.", "Elena", "Check samples", False),
    ("Sam will ask Elena to check samples.", "Sam", "Check samples", False),
    ("Sam was sent a package.", "Sam", "Send package", False),
    ("Sam sends notes, but Ruth sends samples.", "Sam", "Send samples", False),
    ("Sam sends notes, but Ruth sends samples.", "Ruth", "Send samples", True),
    ("Михаил перешлёт сообщение.", "Михаил", "Переслать сообщение", True),
    ("Михаил перешлёт сообщение.", "Михаил", "Переслать письмо", False),
    ("Рая передаст три журнала, а Борис передаст три письма.", "Рая", "Передать три письма", False),
    ("Рая передаст три журнала, а Борис передаст три письма.", "Борис", "Передать три письма", True),
    ("Оксана вышлет 24 билета и Никита вышлет 34 билета.", "Оксана", "Выслать 34 билета", False),
    ("Оксана вышлет 24 билета и Никита вышлет 34 билета.", "Оксана", "Выслать 24 билета", True),
    ("Оксана завтра вышлет зелёные билеты.", "Оксана", "Выслать синие билеты", False),
    ("Оксана завтра вышлет зелёные билеты.", "Оксана", "Выслать зелёные билеты", True),
    ("David will pack two blue cups and Dana will pack two red cups.", "David", "Pack two red cups", False),
    ("David will pack two blue cups and Dana will pack two red cups.", "David", "Pack two blue cups", True),
    ("David will pack two blue cups and Dana will pack two red cups.", "Dana", "Pack three red cups", False),
    ("David will pack two blue cups and she will pack two red cups.", "David", "Pack two red cups", False),
    ("Лиза получит билеты и она передаст пакеты.", "Лиза", "Передать пакеты", False),
    ("Яна не передаст билеты и Лиза передаст пакеты.", "Лиза", "Передать пакеты", True),
    ("Иван передаст завтра бумаги.", "Иван", "Передать бумаги", True),
    ("Мария передаёт восемь ящиков к 23 марта.", "Мария", "Передать ящики", True),
    ("Мария передаёт восемь ящиков к 23 марта.", "Мария", "Передать восемь ящиков", True),
    ("Мария передаёт восемь ящиков к 23 марта.", "Мария", "Передать семь ящиков", False),
    ("Ася передаст три коробки.", "Ася", "Передать коробки", True),
    ("Дарья принесёт документы.", "Дарья", "Принести документы", True),
    ("Paul refused to pack parts and Ben refused to pack tools, but Jill accepted the task.", "Jill", "Pack tools", False),
    ("Иван передаст бумаги.", "Иван", "Передать бумаги", True),
])
def test_task_needs_the_actors_action(env, text, actor, task, expected):
    reader = StubReader()
    raw = make_note(reader, actor, text, people=[actor])
    payload = answer(obj("p", "person", actor, text), obj("t", "task", task, text),
                     link("a", "assigned_to", "t", "p", text))
    params, outcome = run_note(env, reader, raw, CID1, 1, [payload])
    hand_off(env, params, outcome)
    evidence = outcome.draft["claimEvidence"]
    facts = [f for f in evidence["facts"] if f["relation"] == "assigned_to"]
    assert bool(facts) == expected
    assert bool(env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")) == expected
    if expected:
        assert facts[0]["evidence"]["actor"] == actor
    else:
        assert any(r["reason"] == "actor_uncertain" and r["alternatives"] for r in evidence["review"])


def test_one_role_kept_when_two_tasks_describe_the_same_items(env):
    text = "Денис получит партию образцов от Тони."
    reader = StubReader()
    raw = make_note(reader, "bundle", text, people=["Денис"])
    payload = answer(obj("p", "person", "Денис", text), obj("send", "task", "Отправить партию образцов", text),
                     obj("accept", "task", "Получить партию образцов", text),
                     link("a", "assigned_to", "send", "p", text), link("b", "assigned_to", "accept", "p", text))
    params, outcome = run_note(env, reader, raw, CID1, 1, [payload])
    hand_off(env, params, outcome)
    evidence = outcome.draft["claimEvidence"]
    rows = env.store.q("""SELECT i.name FROM asrt_assertions a JOIN idx_objects i ON a.subject_id=i.lake_id
                          WHERE a.relation_key='assigned_to'""")
    assert [r["name"] for r in rows] == ["Получить партию образцов"]
    assert [r["reason"] for r in evidence["review"]] == ["actor_uncertain"]


@pytest.mark.parametrize("text,actor,task,quote,expected", [
    ("Леонид передаёт Артуру документы.", "Артур", "Передать документы", None, False),
    ("Леонид передаёт Артуру документы.", "Леонид", "Передать документы", None, True),
    ("Артур передаёт Леониду документы.", "Леонид", "Передать документы", None, False),
    ("Артур передаёт Леониду документы.", "Артур", "Передать документы", None, True),
    ("Леонид передаёт документы?", "Леонид", "Передать документы", "Леонид передаёт документы", False),
    ("Леонид передаёт документы! Кто получатель?", "Леонид", "Передать документы", "Леонид передаёт документы", True),
    ("Леонид передаёт документы? Артур уточнит.", "Леонид", "Передать документы", "Леонид передаёт документы", False),
    ("Liam will submit report?", "Liam", "Submit report", "Liam will submit report", False),
    ("Liam will submit report&#63;", "Liam", "Submit report", "Liam will submit report", False),
    ("Where is it? Liam will submit report.", "Liam", "Submit report", "Liam will submit report", True),
    ("Liam gave Otto a copy and will submit report.", "Otto", "Submit report", None, False),
])
def test_question_scope_and_indirect_object(env, text, actor, task, quote, expected):
    reader = StubReader()
    raw = make_note(reader, "context", text, people=[actor])
    phrase = quote or text
    payload = answer(obj("p", "person", actor, phrase), obj("t", "task", task, phrase),
                     link("a", "assigned_to", "t", "p", phrase))
    params, outcome = run_note(env, reader, raw, CID1, 1, [payload])
    hand_off(env, params, outcome)
    assert bool(env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")) is expected
    assert bool(outcome.draft["claimEvidence"]["review"]) is not expected
