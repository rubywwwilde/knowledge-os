"""Only synthetic proposals, through normal decision and publication."""
import pytest

from extraction_support import link, obj
from test_second_look import Stand, by_id, pairs_answer, same


@pytest.mark.parametrize("pick", ["new", "K-0001"])
@pytest.mark.parametrize("quote", ["Iris", "Fresh supplies."])
def test_weak_identity(tmp_path, pick, quote):
    stand = Stand(tmp_path)
    first = "Iris will sign deeds."
    second = "Iris will order badges."
    def items(q, task, match):
        return [obj("a", "person", "Iris", q, match=match), obj("t", "task", task, q),
                link("l", "assigned_to", "t", "a", q)]
    origin = stand.run(1, first, items(first, "Sign deeds", "new"))
    assert "assigned_to" in [f["relation"] for f in origin.draft["claimEvidence"]["facts"]]
    later = stand.run(2, second + "\n\nFresh supplies.", items(second, "Order badges", pick),
                      second=pairs_answer(same(1, quote)))
    person = by_id(later)["a"]
    assert person["second_look"]["same"] and person["second_look"]["outcome"] == "refused"
    assert person["decision"] == "unsure" and person["object_id"] != by_id(origin)["a"]["object_id"]
    assert len({p.lake_id for p in stand.objects("person") if p.name == "Iris"}) == 2
    assert len(stand.env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")) == 1
    assert any(r["reason"] == "identity_uncertain" for r in later.draft["claimEvidence"]["review"])


@pytest.mark.parametrize("words,quote,accepted", [
    ("Mira: We approved project Kite.", "approved project Kite.", False),
    ("Mira: I participate in project Kite.", "I participate in project Kite.", True),
    ("Mira: I suggested joining project Kite.", "joining project Kite.", False),
    ("Mira: We decided. I will join project Kite.", "We decided. I will join project Kite.", True),
    ("Mira: Мы утвердили проект Kite.", "утвердили проект Kite.", False),
    ("Mira: Я участвую в проекте Kite.", "Я участвую в проекте Kite.", True),
    ("Mira: I participate in project River. Project Kite.", "I participate in project River. Project Kite.", False),
])
def test_participation(tmp_path, words, quote, accepted):
    run = Stand(tmp_path).run(1, words, [obj("p", "person", "Mira", words), obj("g", "project", "Kite", words),
                                         link("l", "participant_of", "p", "g", quote)])
    rec = run.draft["claimEvidence"]
    assert any(f["relation"] == "participant_of" for f in rec["facts"]) == accepted
    assert accepted or rec["review"]


@pytest.mark.parametrize("prefix,accepted", [("Project Kite\n", False), ("For project Kite, ", True)])
def test_project(tmp_path, prefix, accepted):
    q = prefix + "Mira will deliver copper."
    run = Stand(tmp_path).run(1, q, [obj("p", "person", "Mira", q), obj("g", "project", "Kite", q),
                                    obj("t", "task", "Deliver copper", q), link("a", "assigned_to", "t", "p", q),
                                    link("l", "part_of", "t", "g", q)])
    rec = run.draft["claimEvidence"]
    assert "assigned_to" in [f["relation"] for f in rec["facts"]]
    assert any(f["relation"] == "part_of" for f in rec["facts"]) == accepted
    assert accepted or rec["review"]


@pytest.mark.parametrize("order", [(0,), (0, 1), (1, 0)])
def test_product_mention(tmp_path, order):
    lines = ["The delivery was late.", "Solstice XL is on sale."]
    run = Stand(tmp_path).run(1, " ".join(lines), [obj(str(i), "product", "Solstice XL", lines[i]) for i in order])
    quotes = [c["quote"] for c in run.batch["claims"] if c["relation"] == "mentioned_in"]
    assert quotes == ([lines[1]] if 1 in order else [])


def test_two_full_names_and_a_later_epoch(tmp_path):
    s = Stand(tmp_path)
    for n in (1, 2):
        q = f"Iris May will attend session {n}."
        run = s.run(n, q, [obj("a", "person", "Iris May", q)])
        if n == 1:
            person = by_id(run)["a"]["object_id"]
        else:
            assert by_id(run)["a"]["object_id"] == person
    for n in (3, 4, 4):
        q = f"Rina will deliver order {n}."
        run = s.run(n, q, [obj("p", "person", "Rina", q), obj("t", "task", f"Deliver order {n}", q),
                           link("a", "assigned_to", "t", "p", q)], second=pairs_answer(same(1, q)))
        if n == 4:
            assert any(r["reason"] == "identity_uncertain" for r in run.draft["claimEvidence"]["review"])
            assert not any(f["relation"] == "assigned_to" for f in run.draft["claimEvidence"]["facts"])
            s.epoch += 1
    assert len([p for p in s.objects("person") if p.name == "Rina"]) == 2


@pytest.mark.parametrize("duty,recipient", [("Доставить груз", "Дарина"), ("Передать груз", "Елена")])
def test_duties(tmp_path, duty, recipient):
    q = "Дарина доставит груз, а Елена передаст груз."
    run = Stand(tmp_path).run(1, q, [obj("d", "person", "Дарина", q), obj("e", "person", "Елена", q),
                                     obj("t", "task", duty, q), link("l", "assigned_to", "t", "d", q),
                                     link("m", "assigned_to", "t", "e", q)])
    rec = run.draft["claimEvidence"]
    assert [f["evidence"]["actor"] for f in rec["facts"] if f["relation"] == "assigned_to"] == [recipient]
    assert any(r["reason"] == "actor_uncertain" for r in rec["review"])


@pytest.mark.parametrize("given,alias", [(True, False), (False, True), (True, True)])
@pytest.mark.parametrize("match", ["new", "K-0001"])
def test_short_name_cannot_reuse_a_long_identity(tmp_path, given, alias, match):
    s = Stand(tmp_path)
    initial = "Нурия Ахметова пишет договор."
    current = "Нурия готовит план."
    if not alias and match != "new":
        # Offer the candidate without identifying the duty holder.
        current += "\n\nОтдельно обсуждалась Нурия Ахметова."
    for n, (q, person) in enumerate([(initial, "Нурия Ахметова"), (current, "Нурия")], 1):
        item = obj("a", "person", person, q.splitlines()[0], match=match if n == 2 else "new",
                   aliases=["Нурия"] if n == 1 and alias else [])
        if given:
            item["given"] = "Нурия"
        result = s.run(n, q, [item], second=pairs_answer(same(1, q)))
    assert by_id(result)["a"]["decision"] == "unsure"
    assert any(r["reason"] == "identity_uncertain" for r in result.draft["claimEvidence"]["review"])


@pytest.mark.parametrize("q,accepted", [
    ("Мы решили доставить рамы. Я доставлю рамы.", True),
    ("Я доставлю рамы. Мы решили доставить рамы.", True),
    ("Мы решили доставить рамы.", False),
])
def test_personal_action(tmp_path, q, accepted):
    line = "Рауан: " + q
    result = Stand(tmp_path).run(1, line, [obj("a", "person", "Рауан", line),
                                           obj("t", "task", "Доставить рамы", q), link("l", "assigned_to", "t", "a", q)])
    assert any(c["relation"] == "assigned_to" for c in result.batch["claims"]) == accepted


@pytest.mark.parametrize("q,accepted", [
    ("Она сказала: «Я участвую». Я участвую в проекте Ель.", True),
    ("Мен Ель жобасына қатысамын.", True),
    ("Біз Ель жобасын мақұлдадық.", False),
])
def test_personal_role(tmp_path, q, accepted):
    line = "Рауан: " + q
    result = Stand(tmp_path).run(1, line, [obj("a", "person", "Рауан", line),
                                           obj("g", "project", "Ель", q), link("l", "participant_of", "a", "g", q)])
    assert any(c["relation"] == "participant_of" for c in result.batch["claims"]) == accepted


@pytest.mark.parametrize("words,accepted", [
    ("Вера доставит рамы для проекта Ольха, стёкла для проекта Ель.", False),
    ("Вера доставит рамы для проекта Ольха, составить счёт для проекта Ель.", False),
    ("Вера доставит рамы для проекта Ель, составить счёт для проекта Ольха.", True),
])
def test_two_projects(tmp_path, words, accepted):
    result = Stand(tmp_path).run(1, words, [obj("a", "person", "Вера", words), obj("g", "project", "Ель", words),
                                            obj("t", "task", "Доставить рамы", words), link("d", "assigned_to", "t", "a", words),
                                            link("l", "part_of", "t", "g", words)])
    assert any(c["relation"] == "part_of" for c in result.batch["claims"]) == accepted


@pytest.mark.parametrize("person,first,second,task,project,other,another", [
    ("Eve", "deliver tools for project Salt", "order paint for project Lake", "Deliver tools", "Salt", "Lake", "Max"),
    ("Eve", "order paint for project Lake", "deliver tools for project Salt", "Order paint", "Lake", "Salt", "Max"),
    ("Вера", "доставит рамы для проекта Ель", "подготовит счёт для проекта Кедр", "Доставить рамы", "Ель", "Кедр", "Алия"),
    ("Вера", "подготовит счёт для проекта Кедр", "доставит рамы для проекта Ель", "Подготовить счёт", "Кедр", "Ель", "Алия"),
])
@pytest.mark.parametrize("order", ["first", "last", "different"])
def test_shared_subject(tmp_path, person, first, second, task, project, other, another, order):
    join, modal = (" and ", " will ") if person.isascii() else (" и ", " ")
    if order == "different":
        first = another + modal + first
    words = person + modal + join.join([first, second] if order == "first" else [second, first]) + "."
    items = [obj("a", "person", person, words), obj("t", "task", task, words),
             link("d", "assigned_to", "t", "a", words)]
    if order == "different":
        items.extend([obj("b", "person", another, words), link("s", "assigned_to", "t", "b", words)])
    for i, target in enumerate((project, other)):
        run = Stand(tmp_path / str(i)).run(1, words, [*items, obj("g", "project", target, words),
                                                     link("l", "part_of", "t", "g", words)])
        rec = run.draft["claimEvidence"]
        actors = [c["evidence"]["actor"] for c in rec["facts"] if c["relation"] == "assigned_to"]
        assert actors == [another if order == "different" else person]
        assert any(c["relation"] == "part_of" for c in rec["facts"]) == (target == project)


@pytest.mark.parametrize("person,short,body,quote", [
    ("Асхат Сулеев", "Руководитель", "Асхат Сулеев был там.\n\nРуководитель отдела подписал.", "Руководитель отдела подписал."),
    ("Бекзат Омаров", "Бекзат", "Бекзат Омаров прислал схему стойки. Бекзат: схему выложил в папку.", "Бекзат: схему выложил в папку."),
])
def test_unrelated_introduction(tmp_path, person, short, body, quote):
    s = Stand(tmp_path)
    initial = person + " был на встрече."
    known = s.run(1, initial, [obj("p", "person", person, initial)])
    result = s.run(2, body, [obj("x", "person", short, quote, match="K-0001")], second=pairs_answer(same(1, quote)))
    item = by_id(result)["x"]
    assert item["decision"] == "unsure" and item["object_id"] != by_id(known)["p"]["object_id"]
    assert item["second_look"]["reason"] == "identity_uncertain"


@pytest.mark.parametrize("pick", ["new", "K-0001"])
@pytest.mark.parametrize("another", [False, True])
def test_full_form_in_broad_quote(tmp_path, pick, another):
    first = "Юлия Громова передала груз."
    later = "Юлия Громова отказалась. Другая Юлия оплатит счёт." if another else "Юлия Громова оплатит счёт."
    s = Stand(tmp_path)
    old = s.run(1, first, [obj("p", "person", "Юлия Громова", first, aliases=["Юлия"])])
    line = later.split(". ")[-1]
    result = s.run(2, later, [obj("p", "person", "Юлия", later, match=pick), obj("t", "task", "Оплатить счёт", line),
                              link("d", "assigned_to", "t", "p", line)], second=pairs_answer(same(1, "Юлия")))
    assert (by_id(old)["p"]["object_id"] == by_id(result)["p"]["object_id"]) == (not another)
    assert any(c["relation"] == "assigned_to" for c in result.batch["claims"]) == (not another)


def test_different_review_alternatives_at_same_span(tmp_path):
    words = "Mira: We agreed to deliver copper for project Kite."
    quote = "deliver copper for project Kite."
    run = Stand(tmp_path).run(1, words, [obj("p", "person", "Mira", words), obj("g", "project", "Kite", words),
                                        obj("t", "task", "Deliver copper", quote), link("a", "assigned_to", "t", "p", quote),
                                        link("l", "participant_of", "p", "g", quote)])
    rec = run.draft["claimEvidence"]
    assert not any(f["relation"] in {"assigned_to", "participant_of"} for f in rec["facts"])
    alternatives = {tuple(r["alternatives"]) for r in rec["review"] if r["reason"] == "actor_uncertain"}
    assert ("participant", "other_role") in alternatives and len(alternatives) == 2


@pytest.mark.parametrize("clause,actor,belongs", [
    ("а ведомость для проекта Ива подпишет Алексей.", "Алексей", True),
    ("а ведомость для проекта Ива не подпишет Алексей.", None, False),
    ("а ведомость для проекта Ива подпишет она.", None, True),
    ("а ведомость для проекта Ива подпишет Алексею другой сотрудник.", None, True),
    ("а ведомость для проекта Ива передаст Алексей.", None, False),
    ("а ведомость для проекта Ива, возможно, подпишет Алексей.", None, False),
])
def test_object_then_finite_verb(tmp_path, clause, actor, belongs):
    q = "Ася проверит отчёт для проекта Ель, " + clause
    items = [obj("a", "person", "Ася", q), obj("b", "person", "Алексей", q),
             obj("g", "project", "Ива", q), obj("f", "project", "Ель", q),
             obj("t", "task", "Подписать ведомость", q), obj("u", "task", "Проверить отчёт", q),
             link("a1", "assigned_to", "t", "a", q), link("a2", "assigned_to", "t", "b", q),
             link("a3", "assigned_to", "u", "a", q), link("a4", "assigned_to", "u", "b", q),
             link("p1", "part_of", "t", "g", q), link("p2", "part_of", "t", "f", q),
             link("p3", "part_of", "u", "g", q), link("p4", "part_of", "u", "f", q)]
    s = Stand(tmp_path)
    rec = s.run(1, q, items).draft["claimEvidence"]
    actors = [c["evidence"]["actor"] for c in rec["facts"] if c["relation"] == "assigned_to"]
    assert actors == ([actor] if actor else []) + ["Ася"]
    assert any(c["reason"] == "actor_uncertain" for c in rec["review"])
    pairs = s.env.store.q("""SELECT t.name AS task, p.name AS project FROM asrt_assertions a
                             JOIN idx_objects t ON a.subject_id=t.lake_id
                             JOIN idx_objects p ON a.value=p.lake_id WHERE relation_key='part_of'""")
    assert {(p["task"], p["project"]) for p in pairs} == (
        {("Проверить отчёт", "Ель")} | ({("Подписать ведомость", "Ива")} if belongs else set()))
