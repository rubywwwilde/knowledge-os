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
    assert len(stand.env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")) == 2      # SPEC-326: kept, marked
    assert any(r["reason"] == "identity_uncertain" for r in later.draft["claimEvidence"]["review"])
    assert any("identity_unresolved" in f["evidence"]["marks"] for f in later.draft["claimEvidence"]["facts"])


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
            if run.draft["claimEvidence"]["facts"]:      # the first run of the note; the repeat records nothing new
                assert any("identity_unresolved" in f["evidence"]["marks"] for f in run.draft["claimEvidence"]["facts"]
                           if f["relation"] == "assigned_to")      # SPEC-326: kept on the unsure object, marked
            s.epoch += 1
    assert len([p for p in s.objects("person") if p.name == "Rina"]) == 2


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
    assert any(c["relation"] == "assigned_to" for c in result.batch["claims"])      # SPEC-326: kept; an unsure identity only marks it


