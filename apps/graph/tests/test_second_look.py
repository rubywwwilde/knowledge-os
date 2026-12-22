"""SPEC-069 amendment 28, revision 2 (AC-20, unit level): the second look by the model. Invented text only.

The Grok case with the second look's answers, a paraphrased task restored, the owner, the passages, the egress filter, the answer's check,
the counts, the draft, the log, the bound, a failed call and a backfill. A scripted stand-in stands for the transport; no network."""

import json

import pytest

from kos_graph import log
from kos_graph.extraction import matching, model as model_mod, prompt as prompt_mod, run as run_mod, secondlook
from kos_graph.extraction.index import ObjectIndex

from extraction_support import StubReader, answer, link, make_note, obj, params, registry_base
from helpers import Env

GROK = "Grok-бот дайджеста рынка"
G1_TEXT = f"{GROK} присылает сводку каждое утро."
CHAT1 = "Grok: у этого ноутбука нет вентилятора, он тихий."
CHAT2 = "Grok: держи его на подставке."
G2_BODY = f"{GROK} опять молчит с утра.\n\n{CHAT1}\n\n{CHAT2}"
CIDS = {n: "sha256:" + str(n) * 64 for n in range(1, 10)}


def pairs_answer(*entries) -> str:
    return json.dumps({"pairs": list(entries)}, ensure_ascii=False)


def same(n, quote=None):
    return {"id": f"P{n}", "same": True, **({} if quote is None else {"quote": quote})}


def not_same(n):
    return {"id": f"P{n}", "same": False}


class Stand:
    """A store with the owner, a fake Lake, a stub reader and a way to run one invented note with a second-look answer."""

    def __init__(self, tmp_path, level=4):
        self.env = Env(tmp_path, level=level)
        log.setup("00000000-0000-7000-8000-000000000001", level, "test")
        with self.env.store.tx():
            ObjectIndex(self.env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
        self.reader = StubReader()
        self.epoch = 0

    def run(self, n, body, items, *, second=None, setup=None, source=None, hand_off=True, again=False, note_date=None, **more):
        raw = make_note(self.reader, f"n{n}-{len(self.reader.notes)}", body, doc_type="note", date=note_date)
        src = source or model_mod.InjectedSource([answer(*items)], second_look=second)
        p = params(self.env.store, src, self.reader, setup=setup, **more)
        outcome = run_mod.process_note(p, content_id=CIDS[n], note=raw, epoch=self.epoch, file=f"F{n}",
                                       modified_at="2026-12-01T10:00:00Z", again=again)
        if hand_off and outcome.result == "handoff":
            run_mod.complete_handoff(p, outcome, self.env.enter([outcome.batch], run=outcome.run))
        return outcome

    def g1(self):
        return self.run(1, G1_TEXT, [obj("p", "product", GROK, G1_TEXT)])

    def objects(self, type_key):
        return ObjectIndex(self.env.store).all(type_key)


def by_id(outcome):
    return {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}


def label_of(outcome, name_part=GROK, stand=None):
    labels = outcome.draft["given"]["labels"]
    index = ObjectIndex(stand.env.store)
    return next(k for k, v in labels.items() if index.get(v) is not None and index.get(v).name.startswith(name_part))


def g2_items(label):
    return [obj("a", "product", "Grok", CHAT1, match=label), obj("b", "product", "Grok", CHAT2, match=label)]


def run_g2(stand, second, label="K-0001", **more):
    return stand.run(2, G2_BODY, g2_items(label), second=second, **more)


@pytest.fixture
def stand(tmp_path):
    s = Stand(tmp_path)
    s.g1()
    return s


def events(err: str, name: str) -> list:
    return [line for line in err.splitlines() if f"[{name}]" in line]


# ---- AC-20 (i): the Grok case with the second look -----------------------------------------------------------------------------------

def test_i_a_both_not_same_keeps_revision_ones_outcome_and_asks_two_pairs_with_the_first_notes_passage(stand, capsys):
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = run_g2(stand, pairs_answer(not_same(1), not_same(2)))
    err = capsys.readouterr().err
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["decision"], a["layer"], a["pairs"]) == ("unsure", "none", [known.object_id])
    assert (b["decision"], b["layer"], b["object_id"]) == ("enriched", "rule", a["object_id"]) and "pairs" not in b
    for item in (a, b):
        assert item["merge_refused"] == {"object_id": known.object_id, "reason": "merge_unquoted"}
        assert item["second_look"]["outcome"] == "refused" and item["second_look"]["reason"] == "not_same"
        assert item["second_look"]["object_id"] == known.object_id and item["second_look"]["same"] is False
    assert (a["second_look"]["pair"], b["second_look"]["pair"]) == ("P1", "P2")
    c = out.counts
    assert (c["merges_unquoted"], c["second_look_asked"], c["second_look_same"], c["second_look_refused"]) == (2, 2, 0, 2)
    assert len(stand.objects("product")) == 2 and stand.objects("product")[0].aliases == []
    block = stand.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look' AND block='pairs'", (out.run,))["text"]
    assert block.count("known: K-0001 | product | " + GROK) == 2 and block.count("known from: " + G1_TEXT) == 2
    assert block.startswith("P1\nfound: product | Grok | aliases: (none)\nfound in: " + CHAT1 + "\nknown: K-0001")
    assert "\n\nP2\n" in block
    decided = events(err, "SECOND_LOOK_DECIDED")[0]
    assert "pairs=2 same=0 merged=0 conflict=0 not_same=2" in decided and "unused=0" in decided
    asked = events(err, "SECOND_LOOK_ASKED")[0]
    assert "pairs=2 not_asked=0 passages_shown=2 passages_withheld=0 objects_without_passage=0" in asked
    assert "stage=second_look" in events(err, "ANSWER_INJECTED")[-1] and "MODEL_CALL_SENT" not in err
    for line in err.splitlines():
        assert "вентилятор" not in line and "подставке" not in line and "дайджеста" not in line and "Grok" not in line
    stages = json.loads(stand.env.store.one("SELECT stages_json FROM run_runs WHERE run=?", (out.run,))["stages_json"])
    assert stages["passes"]["second_look"]["pairs"] == 2 and stages["passes"]["second_look"]["same"] == 0
    assert stages["passes"]["single"]["requests"] == 0 and "second_look" in stages["passes"]


def test_i_b_a_same_with_no_quote_or_a_quote_of_another_note_is_refused(stand):
    known = stand.objects("product")[0]
    out = run_g2(stand, pairs_answer(same(1, G1_TEXT), same(2)))
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["second_look"]["reason"], b["second_look"]["reason"]) == ("quote_not_found", "no_quote")
    assert (a["second_look"]["same"], a["second_look"]["quote_found"], a["second_look"]["quote"]) == (True, False, G1_TEXT)
    assert b["second_look"]["quote"] is None and b["second_look"]["quote_found"] is None
    assert (a["decision"], b["decision"], b["layer"]) == ("unsure", "enriched", "rule") and len(stand.objects("product")) == 2
    assert stand.objects("product")[0].object_id == known.object_id and known.aliases == []
    assert out.counts["second_look_same"] == 0 and out.counts["second_look_refused"] == 2


def test_i_c_a_conflict_keeps_no_merge_refused_and_makes_pairs_to_the_pick_and_to_the_first_item(stand, capsys):
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = run_g2(stand, pairs_answer(not_same(1), same(2, CHAT2)))
    err = capsys.readouterr().err
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["decision"], a["pairs"]) == ("unsure", [known.object_id])
    assert (b["decision"], b["layer"]) == ("unsure", "none") and b["pairs"] == [known.object_id, a["object_id"]]
    assert "merge_refused" not in b and "merge_refused" in a
    sl = b["second_look"]
    assert (sl["same"], sl["quote_found"], sl["outcome"], sl["reason"]) == (True, True, "conflict", None)
    assert sl["unit"] and sl["byte_range"] and sl["inside_item_quote"] is True      # the quote is the item's own passage
    c = out.counts
    assert (c["merges_unquoted"], c["second_look_same"], c["second_look_refused"]) == (2, 1, 1)
    assert "by_second_look=0" in events(err, "MATCHES_DECIDED")[0] and "conflict=1" in events(err, "SECOND_LOOK_DECIDED")[0]
    assert len(stand.objects("product")) == 3 and stand.objects("product")[0].aliases == []


def test_the_first_confirmed_and_the_second_not_merges_the_first_and_makes_the_second_a_new_grok_with_one_pair(stand, capsys):
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = run_g2(stand, pairs_answer(same(1, f"{GROK} опять молчит с утра."), not_same(2)))
    err = capsys.readouterr().err
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["decision"], a["layer"], a["object_id"]) == ("enriched", "second_look", known.object_id)
    assert (b["decision"], b["pairs"]) == ("unsure", [known.object_id]) and "merge_refused" not in a
    assert a["second_look"]["outcome"] == "merged" and a["second_look"]["inside_item_quote"] is False
    assert a["alias_forms"] == ["Grok"] and a["name"] == "Grok" and "aliases_kept" not in a             # revision 3: planned as a direct merge's
    c = out.counts
    assert (c["merges_unquoted"], c["second_look_asked"], c["second_look_same"], c["second_look_refused"]) == (2, 2, 1, 1)
    assert "by_second_look=1" in events(err, "MATCHES_DECIDED")[-1] and c["aliases"] == 1
    assert stand.objects("product")[0].aliases == ["Grok"] and ObjectIndex(stand.env.store).get(known.object_id).aliases == ["Grok"]


# ---- AC-20 (ii-b): a paraphrased task the second look restores ---------------------------------------------------------------------

K1_TEXT = "Подготовить квартальный отчёт для банка — до конца месяца."
K2_BODY = "Квартальный отчёт для банка — за мной. Отчёт для банка соберу к пятнице, цифры возьму у бухгалтерии."


def test_ii_b_a_paraphrased_task_merges_on_a_found_same_and_records_its_name_as_a_form(tmp_path, capsys):
    s = Stand(tmp_path)
    s.run(3, K1_TEXT, [obj("t", "task", "Подготовить квартальный отчёт для банка", K1_TEXT),
                                  link("a", "assigned_to", "t", "K-0000", K1_TEXT)])
    task = s.objects("task")[0]
    capsys.readouterr()
    probe = s.run(4, K2_BODY, [], hand_off=False)
    label = next(k for k, v in probe.draft["given"]["labels"].items() if v == task.object_id)
    answer_text = pairs_answer(same(1, "Квартальный отчёт для банка — за мной."))
    out = s.run(4, K2_BODY, [obj("t", "task", "Собрать отчёт для банка", "Отчёт для банка соберу к пятнице", match=label)],
                second=answer_text, again=True)
    err = capsys.readouterr().err
    item = by_id(out)["t"]
    assert (item["decision"], item["layer"], item["object_id"]) == ("enriched", "second_look", task.object_id) and "merge_refused" not in item
    sl = item["second_look"]
    assert (sl["same"], sl["quote_found"], sl["inside_item_quote"], sl["outcome"]) == (True, True, False, "merged")
    assert len(s.objects("task")) == 1 and s.objects("task")[0].aliases == ["Собрать отчёт для банка"]      # revision 3: the form is recorded
    assert ObjectIndex(s.env.store).has_form(task.object_id, "Собрать отчёт для банка") and item["alias_forms"] == ["Собрать отчёт для банка"]
    c = out.counts
    assert (c["merges_unquoted"], c["second_look_asked"], c["second_look_same"]) == (1, 1, 1)
    assert "by_second_look=1" in events(err, "MATCHES_DECIDED")[-1]
    block = s.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look'", (out.run,))["text"]
    assert f"known from: {K1_TEXT}" in block
    exported = __import__("kos_graph.extraction.draft", fromlist=["x"]).export_v1(out.draft)
    assert next(i for i in exported["items"] if i["id"] == "t")["merged_by"] == "second_look"


# ---- the answer's check ------------------------------------------------------------------------------------------------------------------

LONG = "я" * 401


@pytest.mark.parametrize("text, reasons", [
    ("not json", ("answer_invalid", "answer_invalid")),
    ("[1, 2]", ("answer_invalid", "answer_invalid")),
    ('{"pairs": "x"}', ("answer_invalid", "answer_invalid")),
    ('{"other": []}', ("answer_invalid", "answer_invalid")),
    (pairs_answer(not_same(1)), ("not_same", "not_answered")),
    (pairs_answer(not_same(1), {"id": "P9", "same": True}), ("not_same", "not_answered")),                  # an unknown id is ignored
    (pairs_answer(not_same(1), not_same(1), not_same(2)), ("answer_invalid", "not_same")),                  # an id given twice
    (pairs_answer({"id": "P1"}, not_same(2)), ("answer_invalid", "not_same")),                               # no boolean `same`
    (pairs_answer({"id": "P1", "same": "yes"}, not_same(2)), ("answer_invalid", "not_same")),
    (pairs_answer(same(1, ""), {"id": "P2", "same": True, "quote": 5}), ("no_quote", "no_quote")),
    (pairs_answer(same(1, LONG), not_same(2)), ("quote_too_long", "not_same")),
    (pairs_answer(same(1, CHAT1 + " и ещё"), same(2, "   ")), ("quote_not_found", "no_quote")),
])
def test_an_answer_that_fails_the_check_is_not_asked_again_and_keeps_revision_ones_outcome(stand, capsys, text, reasons):
    capsys.readouterr()
    out = run_g2(stand, text)
    err = capsys.readouterr().err
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["second_look"]["reason"], b["second_look"]["reason"]) == reasons
    assert a["second_look"]["outcome"] == b["second_look"]["outcome"] == "refused"
    assert (a["decision"], b["decision"], b["layer"]) == ("unsure", "enriched", "rule") and "merge_refused" in a and "merge_refused" in b
    assert out.counts["second_look_asked"] == 2 and out.counts["second_look_same"] == 0 and out.counts["second_look_refused"] == 2
    assert err.count("ANSWER_INJECTED") == 2 and "ANSWER_REJECTED" not in err.split("SECOND_LOOK_ASKED")[1]      # no schema retry
    assert len(stand.objects("product")) == 2


def test_a_same_quote_over_four_hundred_characters_is_quote_too_long_and_one_of_the_prompts_twenty_five_words_is_not_counted(stand):
    long_but_found = " ".join(["слово"] * 30)                                     # 30 words: over the prompt's 25, under the 400 characters
    out = run_g2(stand, pairs_answer(same(1, long_but_found), same(2, LONG)))
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert a["second_look"]["reason"] == "quote_not_found" and b["second_look"]["reason"] == "quote_too_long"
    assert b["second_look"]["quote"] == LONG and b["second_look"]["quote_found"] is None


def test_inside_item_quote_is_decided_by_text_so_a_passage_repeated_elsewhere_in_the_note_is_still_inside():
    item = "Grok: держи  его на подставке."                                         # the item's passage, with a doubled space
    assert secondlook.inside_item_quote("Grok: держи его на подставке.", item) is True
    assert secondlook.inside_item_quote("  держи его  ", item) is True              # a part of it, whitespace collapsed and trimmed
    assert secondlook.inside_item_quote("Grok: держи его на подставке. А ещё", item) is False
    assert secondlook.inside_item_quote("Квартальный отчёт", item) is False


def test_a_same_quote_that_is_the_items_passage_repeated_elsewhere_is_inside_and_one_found_only_outside_is_not(stand):
    body = f"{GROK} опять молчит с утра.\n\n{CHAT1}\n\n{CHAT2}\n\nИтог: {CHAT2}"
    out = stand.run(2, body, g2_items("K-0001"), second=pairs_answer(same(1, CHAT2), same(2, f"{GROK} опять молчит с утра.")))
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert a["second_look"]["quote_found"] is True and a["second_look"]["inside_item_quote"] is False      # CHAT2 is not item a's passage
    assert b["second_look"]["inside_item_quote"] is False and b["second_look"]["outcome"] == "merged"
    assert by_id(out)["a"]["decision"] == "enriched" and by_id(out)["a"]["layer"] == "second_look"


def test_the_second_looks_quote_is_the_items_own_passage_when_the_model_repeats_it(stand):
    body = f"{GROK} опять молчит с утра.\n\n{CHAT1}\n\n{CHAT2}\n\nИтог: {CHAT1}"
    out = stand.run(2, body, g2_items("K-0001"), second=pairs_answer(same(1, CHAT1), not_same(2)))
    sl = by_id(out)["a"]["second_look"]
    assert sl["quote_found"] is True and sl["inside_item_quote"] is True and sl["outcome"] == "merged"


# ---- the bound, and a pick that only round 2 refuses ------------------------------------------------------------------------------------

def test_the_twenty_first_refused_pick_is_not_asked_and_keeps_revision_ones_outcome(tmp_path, capsys):
    s = Stand(tmp_path)
    names = ["Агат", "Борей", "Вектор", "Гелий", "Дозор", "Ермак", "Жасмин", "Зенит", "Иней", "Кварц", "Лотос", "Маяк", "Нептун", "Орион",
             "Пилот", "Ракета", "Сокол", "Титан", "Улей", "Фонтан", "Хутор"]
    s.run(1, "\n\n".join(f"{n} описан." for n in names), [obj(f"e{k}", "product", n, f"{n} описан.") for k, n in enumerate(names, 1)])
    body = "\n\n".join(f"{n} и Предмет {k}." for k, n in enumerate(names, 1))
    assert len(names) == 21
    probe = s.run(2, body, [], hand_off=False)
    labels = {ObjectIndex(s.env.store).get(v).name: k for k, v in probe.draft["given"]["labels"].items() if k != "K-0000"}
    items = [obj(f"i{k}", "product", f"Предмет {k}", f"Предмет {k}.", match=labels[n]) for k, n in enumerate(names, 1)]
    capsys.readouterr()
    out = s.run(2, body, items, second=pairs_answer(*[not_same(k) for k in range(1, 21)]), again=True)
    err = capsys.readouterr().err
    by = by_id(out)
    assert out.counts["merges_unquoted"] == 21 and out.counts["second_look_asked"] == 20 and out.counts["second_look_refused"] == 20
    assert by["i20"]["second_look"]["pair"] == "P20" and by["i20"]["second_look"]["reason"] == "not_same"
    last = by["i21"]["second_look"]
    assert (last["pair"], last["outcome"], last["reason"], last["same"]) == (None, "not_asked", "over_bound", None)
    assert "merge_refused" in by["i21"] and by["i21"]["decision"] == "unsure"
    block = s.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look'", (out.run,))["text"]
    assert "\nP20\n" in "\n" + block and "P21" not in block
    assert "pairs=20 not_asked=1" in events(err, "SECOND_LOOK_ASKED")[0]


def test_a_pick_that_only_round_two_refuses_is_not_asked_and_keeps_revision_ones_outcome(tmp_path, capsys):
    """An owner pick admitted through an alias only once an earlier item's restoration has taken its made object away (not_in_round_one)."""
    s = Stand(tmp_path)
    s.run(1, "Асхат Сулеев был на встрече.", [obj("p", "person", "Асхат Сулеев", "Асхат Сулеев был на встрече.")])
    body = "Асхат Сулеев (Руководитель отдела подписал.)\n\nРуководитель проекта утвердил план."
    items = [obj("a", "person", "Руководитель", "Руководитель отдела подписал.", match="K-0001"),
             obj("b", "person", "Руководитель", "Руководитель проекта утвердил план.", match="K-0000", aliases=["Берик Нурланов"])]
    probe = s.run(2, body, [], hand_off=False)
    assert probe.draft["given"]["labels"]["K-0001"] == ObjectIndex(s.env.store).all("person")[1].object_id
    capsys.readouterr()
    out = s.run(2, body, items, second=pairs_answer(same(1, "Асхат Сулеев (Руководитель отдела подписал.)")), again=True)
    err = capsys.readouterr().err
    a, b = by_id(out)["a"], by_id(out)["b"]
    owner = ObjectIndex(s.env.store).owner()
    assert (a["decision"], a["layer"]) == ("enriched", "second_look") and a["second_look"]["outcome"] == "merged"
    assert (b["decision"], b["pairs"]) == ("unsure", [owner.object_id]) and b["merge_refused"]["object_id"] == owner.object_id
    assert (b["second_look"]["pair"], b["second_look"]["outcome"], b["second_look"]["reason"]) == (None, "not_asked", "not_in_round_one")
    assert out.counts["merges_unquoted"] == 2 and out.counts["second_look_asked"] == 1 and out.counts["second_look_same"] == 1
    assert "pairs=1 not_asked=0" in events(err, "SECOND_LOOK_ASKED")[0]


def test_an_owner_pick_admitted_only_through_an_alias_is_asked_like_any_other_and_restored_it_is_second_look_and_adds_forms_to_the_owner(tmp_path):
    s = Stand(tmp_path)
    body = "Напишите мне до пятницы, что решили.\n\nРуководитель проекта утвердил план."
    item = obj("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000", aliases=["Берик Нурланов"])
    out = s.run(2, body, [item], second=pairs_answer(same(1, "Руководитель проекта утвердил план.")))
    owner = ObjectIndex(s.env.store).owner()
    b = by_id(out)["b"]
    assert (b["decision"], b["layer"], b["object_id"]) == ("enriched", "second_look", owner.object_id) and "merge_refused" not in b
    assert len(ObjectIndex(s.env.store).all("person")) == 1 and ObjectIndex(s.env.store).get(owner.object_id).aliases == ["я", "Руководитель проекта"]
    assert "aliases_dropped" not in b and b["alias_forms"] == ["Руководитель проекта"] and b["second_look"]["outcome"] == "merged"     # revision 3, (iv-b)


def test_an_owner_pick_with_no_second_look_answer_is_unsure_with_one_pair_and_reason_no_answer(tmp_path):
    s = Stand(tmp_path)
    item = obj("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000", aliases=["Берик Нурланов"])
    out = s.run(2, "Руководитель проекта утвердил план.", [item])
    owner = ObjectIndex(s.env.store).owner()
    b = by_id(out)["b"]
    assert (b["decision"], b["layer"], b["pairs"]) == ("unsure", "none", [owner.object_id])
    assert (b["second_look"]["reason"], b["second_look"]["outcome"]) == ("no_answer", "refused") and b["aliases_dropped"] == ["Берик Нурланов"]
    assert (out.counts["merges_unquoted"], out.counts["second_look_asked"], out.counts["second_look_refused"]) == (1, 1, 1)
    assert ObjectIndex(s.env.store).get(owner.object_id).aliases == ["я"]


# ---- the passages ----------------------------------------------------------------------------------------------------------------------------

def seed(store, n, source, version, rows, status="complete", object_id="X"):
    """A draft of the source's run as the store would hold it: each row is (quote, decision, layer, quote_found)."""
    from kos_graph.extraction import persist
    run = f"seeded-{n}"
    with store.tx():
        persist.start_run(store, run=run, run_id="r", trigger="cli", content_id=source, note_content_id=source, epoch=0,
                          extractor_version=version, prompt_digest="-", registry_version="0.1", model="none", injected=True)
        draft_id = store.conn.execute(
            "INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version, registry_version, "
            "prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at) VALUES (?,?,?,0,?,2,'0.1','-','-','{}',?,'{}','t')",
            (run, source, source, version, status)).lastrowid
        for k, (quote, decision, layer, found) in enumerate(rows):
            store.conn.execute("INSERT INTO draft_items (draft_id, item_id, kind, type_key, name, quote, quote_found, decision, layer, object_id) "
                               "VALUES (?,?,?,?,?,?,?,?,?,?)", (draft_id, f"i{k}", "object", "product", "n", quote, found, decision, layer, object_id))


@pytest.fixture
def store(tmp_path):
    from kos_graph.store import Store
    s = Store.open(tmp_path / "p")
    yield s
    s.close()


OWN = CIDS[9]


def test_the_version_gate_compares_dotted_parts_as_numbers_within_the_major_part():
    passes = secondlook.version_passes
    assert [passes(v) for v in ("3.3", "3.4", "3.10", "3.5", "2.3", "2.4", "2.10", "2.9")] == [False, False, True, True, False, False, True, True]
    assert [passes(v) for v in ("3", "2", "1.9", "4.9", "x.y", "3.x", "")] == [False] * 7


def test_a_model_pick_is_shown_only_from_a_draft_of_the_guard_era_and_never_one_of_layer_second_look(store):
    seed(store, 1, CIDS[1], "3.3", [("pick of 3.3", "enriched", "model", 1)])
    seed(store, 2, CIDS[2], "3.4", [("pick of 3.4", "enriched", "model", 1)])
    seed(store, 3, CIDS[3], "2.10", [("pick of 2.10", "enriched", "model", 1)])
    seed(store, 4, CIDS[4], "2.3", [("pick of 2.3", "enriched", "model", 1)])
    seed(store, 5, CIDS[5], "3.4", [("restored", "enriched", "second_look", 1)])
    seed(store, 6, CIDS[6], "3.5", [("pick of 3.5", "enriched", "model", 1)])         # revision 4: a 3.4 pick is no longer shown, a 3.5 one is
    shown, withheld = secondlook.passages(store, "X", OWN, None)
    assert shown == ["pick of 2.10", "pick of 3.5"] and withheld == 0                 # the first, then the last of another source


def test_the_passage_rules_exclude_the_same_content_other_decisions_unfound_and_out_of_range_quotes_and_incomplete_drafts(store):
    seed(store, 1, OWN, "3.4", [("of this content", "new", "none", 1)])
    seed(store, 2, CIDS[1], "3.4", [("not found", "new", "none", 0), ("", "new", "none", 1), ("я" * 401, "new", "none", 1),
                                     ("recorded meeting", "recorded_meeting", "none", 1), ("quote not found", "quote_not_found", "none", 1)])
    seed(store, 3, CIDS[2], "3.4", [("unfinished", "new", "none", 1)], status="schema_failed")
    seed(store, 4, CIDS[3], "3.4", [("by rule", "enriched", "rule", 1)])
    seed(store, 5, CIDS[4], "3.4", [("placeholder", "enriched", "placeholder", 1), ("exactly 400", "unsure", "none", 1)])
    seed(store, 6, CIDS[5], "3.4", [("я" * 400, "new", "none", 1)])
    seed(store, 7, CIDS[6], "3.4", [("another object", "new", "none", 1)], object_id="Y")
    shown, withheld = secondlook.passages(store, "X", OWN, None)
    assert shown == ["by rule", "я" * 400] and withheld == 0


def test_the_selection_is_the_first_then_the_last_whose_source_differs_and_else_the_last_whose_text_differs(store):
    seed(store, 1, CIDS[1], "3.4", [("one", "new", "none", 1), ("two", "unsure", "none", 1)])
    seed(store, 2, CIDS[1], "3.4", [("three", "new", "none", 1)])
    assert secondlook.passages(store, "X", OWN, None)[0] == ["one", "three"]                  # all of one source: the last whose text differs
    seed(store, 3, CIDS[2], "3.4", [("four", "new", "none", 1)])
    seed(store, 4, CIDS[3], "3.4", [("five", "new", "none", 1)])
    assert secondlook.passages(store, "X", OWN, None)[0] == ["one", "five"]                   # the last whose source differs from the first's
    assert secondlook.passages(store, "Z", OWN, None) == ([], 0)


def test_a_passage_is_shown_only_when_its_source_is_judged_allowed_and_the_withheld_ones_are_counted(store):
    seed(store, 1, CIDS[1], "3.4", [("allowed one", "new", "none", 1)])
    seed(store, 2, CIDS[2], "3.4", [("refused one", "new", "none", 1)])
    seed(store, 3, CIDS[3], "3.4", [("unjudged one", "new", "none", 1)])
    digest = lambda n: CIDS[n].split(":")[1]
    shown, withheld = secondlook.passages(store, "X", OWN, {digest(1): True, digest(2): False})
    assert shown == ["allowed one"] and withheld == 2
    assert secondlook.passages(store, "X", OWN, {digest(1): False, digest(2): False, digest(3): False}) == ([], 3)
    assert secondlook.passages(store, "X", OWN, None)[1] == 0                              # no egress question was asked: nothing is filtered


# ---- the egress rule filters the passages ---------------------------------------------------------------------------------------------------

def listed_setup(tmp_path, *contents):
    from test_extraction_model import HEAD, JOB, OPENAI, models_file
    body = '[[egress]]\nto = "openai"\nlayers = ["synthetic"]\nmaterial = ["text"]\nsources = "listed"\n'
    body += "".join(f'[[egress.listed]]\nsha256 = "{CIDS[n].split(":")[1]}"\n' for n in contents)
    path = models_file(tmp_path, HEAD + OPENAI + JOB + body, "narrow.toml")
    return model_mod.configure_injected({model_mod.CONFIG_VARIABLE: path})


def test_i_d_a_passage_of_a_source_the_rule_does_not_list_is_withheld_and_the_run_logs_the_scope_and_the_count(tmp_path, capsys):
    s = Stand(tmp_path / "st")
    s.g1()
    s.run(3, "Grok-бот дайджеста рынка снова прислал сводку с опозданием.",
          [obj("p", "product", GROK, "Grok-бот дайджеста рынка снова прислал сводку с опозданием.")])
    assert [i.name for i in s.objects("product")] == [GROK]
    setup = listed_setup(tmp_path, 1, 2)
    capsys.readouterr()
    out = run_g2(s, pairs_answer(not_same(1), not_same(2)), setup=setup)
    err = capsys.readouterr().err
    assert out.result == "handoff"
    decided = events(err, "EGRESS_DECIDED")[0]
    assert "scope=listed" in decided and "injected=1" in decided and "also_refused=1" in decided and "model=gpt-6.1-terra" in decided
    block = s.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look'", (out.run,))["text"]
    assert G1_TEXT in block and "снова прислал" not in block and block.count("known from:") == 2
    assert "passages_shown=2 passages_withheld=1" in events(err, "SECOND_LOOK_ASKED")[0]              # two pairs show one object: its one withheld row counts once (acceptance D1)
    assert by_id(out)["a"]["second_look"]["reason"] == "not_same"
    assert "BLOCKS_FILTERED" in err


def test_a_run_whose_rule_does_not_list_the_note_is_refused_before_any_second_look(tmp_path, capsys):
    s = Stand(tmp_path / "st")
    s.g1()
    setup = listed_setup(tmp_path, 1)                                                        # G2's source (2) is not listed
    capsys.readouterr()
    out = run_g2(s, pairs_answer(not_same(1), not_same(2)), setup=setup)
    err = capsys.readouterr().err
    assert (out.result, out.reason) == ("not_done", "egress_not_allowed") and "EGRESS_REFUSED" in err
    assert "SECOND_LOOK_ASKED" not in err and "EGRESS_DECIDED" not in err and len(s.objects("product")) == 1


def test_an_object_whose_name_is_not_shown_under_the_listed_scope_is_not_asked_and_sends_no_request(store):
    ix = ObjectIndex(store)
    from kos_graph.extraction import persist
    with store.tx():
        persist.start_run(store, run="seeded-name", run_id="r", trigger="cli", content_id=CIDS[1], note_content_id=CIDS[1], epoch=0,
                          extractor_version="3.4", prompt_digest="-", registry_version="0.1", model="none", injected=False)
        known = ix.add_object("product", GROK, [], run="seeded-name")           # its name came from the content 1's run
    p = params(store, model_mod.InjectedSource([]), StubReader())
    item = {**obj("a", "product", "Grok", CHAT1, match="K-0001"), "quote_found": True}
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    looked = secondlook.look(p, run="r-now", read=None, content_id=OWN, refusals=[("a", known.object_id)], items={"a": item}, index=ix,
                             judged={}, listed=True, number=2)                  # the rule allows no other source
    assert looked.pairs == [] and looked.not_asked == {("a", known.object_id): "not_shown"} and looked.calls == []
    looked = secondlook.look(p, run="seeded-name", read=None, content_id=OWN, refusals=[("a", known.object_id)], items={"a": item}, index=ix,
                             judged={CIDS[1].split(":")[1]: True}, listed=True, number=2)
    assert [pair.id for pair in looked.pairs] == ["P1"] and looked.not_asked == {}


def test_finish_gives_an_asked_pair_the_outcome_unused_when_round_two_no_longer_judges_its_pick(capsys):
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    item = {**obj("a", "product", "Grok", CHAT1, match="K-0001"), "quote_found": True}
    pair = secondlook.Pair("P1", "a", "known", item, confirmed=True, same=True, quote="q")
    looked = secondlook.Looked(pairs=[pair], refused_keys={("a", "known")}, order=[("a", "known")])
    counts, stat = secondlook.finish(looked, {"a": item}, {"a": matching.Decision("a", "new", "none", "made")}, [], run="r")
    assert item["second_look"]["outcome"] == "unused" and item["second_look"]["reason"] == "not_judged" and item["second_look"]["pair"] == "P1"
    assert counts == {"second_look_asked": 1, "second_look_same": 1, "second_look_refused": 0} and stat["pairs"] == 1
    decided = events(capsys.readouterr().err, "SECOND_LOOK_DECIDED")[0]
    assert "pairs=1 same=1 merged=0 conflict=0" in decided and "unused=1" in decided


# ---- step 11's two rounds at decision level (matching.decide) -----------------------------------------------------------------------------

def _decide_stand(tmp_path):
    from kos_graph.store import Store
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    owner = ix.add_object("person", "Берик Нурланов", ["я", "Берик"], run=None, owner=True)
    product = ix.add_object("product", GROK, [], run="r0")
    return s, ix, owner, product


def _item(ident, name, quote, match, type_="product", aliases=()):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def _block(ix, *mentions):
    from kos_graph.extraction.normalize import normalise
    return matching.build_candidates(ix, list(mentions), normalise(" ".join(m[0] for m in mentions)), None)


def test_round_one_lists_each_refused_pick_in_answer_order_and_changes_nothing_in_the_index(tmp_path):
    s, ix, owner, product = _decide_stand(tmp_path)
    block = _block(ix, (GROK, "product"))
    label = next(k for k, v in block.labels.items() if v == product.object_id)
    refusals = []
    before = len(ix.all())
    out = matching.decide([_item("a", "Grok", CHAT1, label), _item("b", "Grok", CHAT2, label),
                           _item("c", GROK, "Тот же", label)],                                 # a key of a form: not judged
                          block, ix, has_meeting=False, registry=registry_base(), refusals=refusals)
    assert refusals == [("a", product.object_id), ("b", product.object_id)] and len(ix.all()) == before
    assert [out[k].unquoted for k in "abc"] == [True, True, False] and out["c"].layer == "model"
    s.close()


def test_a_confirmed_pick_goes_on_past_the_guard_as_one_it_let_pass_and_counts_in_both_fields(tmp_path):
    s, ix, owner, product = _decide_stand(tmp_path)
    block = _block(ix, (GROK, "product"))
    label = next(k for k, v in block.labels.items() if v == product.object_id)
    items = [_item("a", "Grok", CHAT1, label), _item("b", "Grok", CHAT2, label)]
    out = matching.decide(items, block, ix, has_meeting=False, registry=registry_base(), confirmed=frozenset({("a", product.object_id)}))
    a, b = out["a"], out["b"]
    assert (a.decision, a.layer, a.object_id, a.restored, a.merge_refused) == ("enriched", "second_look", product.object_id, product.object_id, None)
    assert (b.decision, b.layer, b.pairs, b.merge_refused) == ("unsure", "none", [product.object_id], product.object_id)
    counts = matching.counts(out, items)
    assert counts["merges_unquoted"] == 2 and counts["by_second_look"] == 1 and counts["by_model"] == 0 and counts["by_rule"] == 0
    out = matching.decide(items, block, ix, has_meeting=False, registry=registry_base(), confirmed=frozenset({("b", product.object_id)}))
    assert (out["a"].decision, out["a"].merge_refused) == ("unsure", product.object_id)
    b = out["b"]
    assert (b.decision, b.layer, b.merge_refused, b.restored) == ("unsure", "none", None, product.object_id)
    assert b.pairs == [product.object_id, out["a"].object_id]                                 # a conflicting pick's pairs
    s.close()


def test_a_confirmed_pick_that_is_not_in_round_ones_list_does_nothing_and_an_unrefused_pick_is_never_listed(tmp_path):
    s, ix, owner, product = _decide_stand(tmp_path)
    block = _block(ix, (GROK, "product"))
    label = next(k for k, v in block.labels.items() if v == product.object_id)
    refusals = []
    out = matching.decide([_item("a", "Grok", "Grok-бот дайджеста рынка снова молчит", label)], block, ix, has_meeting=False,
                          registry=registry_base(), confirmed=frozenset({("zz", "nothing")}), refusals=refusals)
    assert refusals == [] and (out["a"].decision, out["a"].layer, out["a"].restored) == ("enriched", "model", None)
    s.close()


def test_an_owner_pick_admitted_through_an_alias_is_listed_and_when_confirmed_enriches_with_the_layer_second_look(tmp_path):
    s, ix, owner, product = _decide_stand(tmp_path)
    block = _block(ix)
    item = _item("b", "Руководитель проекта", "Руководитель проекта утвердил план.", "K-0000", "person", ["Берик Нурланов"])
    refusals = []
    first = matching.decide([item], block, ix, has_meeting=False, registry=registry_base(), refusals=refusals)
    assert refusals == [("b", owner.object_id)] and first["b"].layer == "none" and first["b"].decision == "unsure"
    out = matching.decide([item], block, ix, has_meeting=False, registry=registry_base(), confirmed=frozenset(refusals))
    assert (out["b"].decision, out["b"].layer, out["b"].object_id) == ("enriched", "second_look", owner.object_id)
    assert matching.counts(out, [item])["owner_guard"] == 0
    s.close()


# ---- amendment 28, revision 3: a second-look merge records its forms as a direct merge does ---------------------------------------------

def _label_of_object(probe, object_id):
    return next(k for k, v in probe.draft["given"]["labels"].items() if v == object_id)


def _bekzat_history(tmp_path, name, *, via_second_look):
    """AC-20 (ii-c): B0 makes Бекзат Омаров; B1 picks him as "Бекзат" (a direct model merge when its quote holds his name, a second-look
    merge when it does not); B2 then picks him as "Бекзат" again, with no second-look answer."""
    s = Stand(tmp_path / name)
    s.run(1, "Сетью в офисе занимается Бекзат Омаров.", [obj("p", "person", "Бекзат Омаров", "Сетью в офисе занимается Бекзат Омаров.")])
    person = s.objects("person")[-1]
    b1 = "Бекзат Омаров прислал схему стойки. Бекзат Омаров — Бекзат: схему выложил в папку."
    label = _label_of_object(s.run(2, b1, [], hand_off=False), person.object_id)
    quote = "Бекзат: схему выложил в папку." if via_second_look else "Бекзат Омаров прислал схему стойки."
    second = pairs_answer(same(1, "Бекзат Омаров — Бекзат: схему выложил в папку.")) if via_second_look else None
    out1 = s.run(2, b1, [obj("x", "person", "Бекзат", quote, match=label)], second=second, again=True)
    b2 = "Бекзат: роутер перезагрузил, всё работает."
    label2 = _label_of_object(s.run(3, b2, [], hand_off=False), person.object_id)
    out2 = s.run(3, b2, [obj("y", "person", "Бекзат", b2, match=label2)], again=True)
    return s, person, out1, out2


def test_ii_c_the_stored_forms_and_the_later_decision_are_the_same_whichever_path_merged_first(tmp_path):
    a, person, a1, a2 = _bekzat_history(tmp_path, "a", via_second_look=False)
    b, person_b, b1, b2 = _bekzat_history(tmp_path, "b", via_second_look=True)
    x_a, x_b = by_id(a1)["x"], by_id(b1)["x"]
    assert (x_a["decision"], x_a["layer"]) == ("enriched", "model") and (a1.counts["merges_unquoted"], a1.counts["second_look_asked"]) == (0, 0)
    assert (x_b["decision"], x_b["layer"]) == ("enriched", "second_look") and x_b["second_look"]["outcome"] == "merged"
    assert (b1.counts["merges_unquoted"], b1.counts["second_look_asked"], b1.counts["second_look_same"]) == (1, 1, 1)
    assert x_a["alias_forms"] == x_b["alias_forms"] == ["Бекзат"] and x_b["second_look"]["inside_item_quote"] is False
    forms = lambda st, obj_id: ObjectIndex(st.env.store).get(obj_id)
    assert forms(a, person.object_id).aliases == forms(b, person_b.object_id).aliases == ["Бекзат"]
    y_a, y_b = by_id(a2)["y"], by_id(b2)["y"]
    # A has a strong alias and B a hint, but neither alone identifies the new speaker.
    assert (y_a["decision"], y_a["layer"]) == ("unsure", "none")
    assert y_a["merge_refused"] == {"object_id": person.object_id, "reason": "form_weak"}
    assert (a2.counts["merges_unquoted"], a2.counts["merges_hint_only"], a2.counts["second_look_asked"]) == (1, 0, 1)
    assert (y_b["decision"], y_b["layer"]) == ("unsure", "none") and y_b["pairs"] == [person_b.object_id]
    assert y_b["merge_refused"] == {"object_id": person_b.object_id, "reason": "alias_hint"}
    assert (y_b["second_look"]["cause"], y_b["second_look"]["outcome"], y_b["second_look"]["reason"]) == ("alias_hint", "refused", "no_answer")
    assert (b2.counts["merges_unquoted"], b2.counts["merges_hint_only"], b2.counts["second_look_asked"], b2.counts["second_look_refused"]) == (1, 1, 1, 1)
    assert len(a.objects("person")) == len(b.objects("person")) == 3          # B2 made one more Person: asked, not merged
    assert forms(b, person_b.object_id).aliases == ["Бекзат"]                       # his forms are unchanged


def test_a_second_look_merges_forms_are_judged_as_a_direct_merges_are(tmp_path):
    """Revision 3: the name as written goes through `alias_plan`: a form the object has is skipped, a Person's form in another script that
    fails the script guard is refused, a form is added otherwise."""
    s = Stand(tmp_path)
    s.run(1, "Ерлан Сатпаев был на встрече.", [obj("p", "person", "Ерлан Сатпаев", "Ерлан Сатпаев был на встрече.")])
    person = s.objects("person")[-1]
    body = "Ерлан Сатпаев — Ерлан: счёт оплатил."
    label = _label_of_object(s.run(2, body, [], hand_off=False), person.object_id)
    item = obj("x", "person", "Ерлан", "Ерлан: счёт оплатил.", match=label, aliases=["Ерлан Сатпаев", "Erlan Smith"])
    out = s.run(2, body, [item], second=pairs_answer(same(1, "Ерлан Сатпаев — Ерлан: счёт оплатил.")), again=True)
    x = by_id(out)["x"]
    assert (x["decision"], x["layer"]) == ("enriched", "second_look")
    assert x["alias_forms"] == ["Ерлан"]                                           # his own name is skipped; the Latin form fails the guard
    assert [r["form"] for r in x["alias_refused"]] == ["Erlan Smith"] and out.counts["aliases_script_refused"] == 1
    assert ObjectIndex(s.env.store).get(person.object_id).aliases == ["Ерлан"]


def test_a_second_look_merges_form_claims_its_key_in_taken_so_a_later_item_naming_another_object_by_it_is_not_given_it(tmp_path):
    """Revision 3, amendment 23: the order of items is the order of claims, whatever the layer."""
    s = Stand(tmp_path)
    s.run(1, "Бекзат Омаров занимается сетью.", [obj("p", "person", "Бекзат Омаров", "Бекзат Омаров занимается сетью.")])
    s.run(3, "Айдос Кенжебаев занимается складом.", [obj("p", "person", "Айдос Кенжебаев", "Айдос Кенжебаев занимается складом.")])
    bek, aidos = [p for p in s.objects("person") if p.name in ("Бекзат Омаров", "Айдос Кенжебаев")]
    body = "Бекзат Омаров — Бекзат: схему выложил.\n\nАйдос Кенжебаев подтвердил: Бекзат тоже был."
    labels = s.run(2, body, [], hand_off=False).draft["given"]["labels"]
    key = {v: k for k, v in labels.items()}
    items = [obj("a", "person", "Бекзат", "Бекзат: схему выложил.", match=key[bek.object_id]),
             obj("b", "person", "Айдос Кенжебаев", "Айдос Кенжебаев подтвердил", match=key[aidos.object_id], aliases=["Бекзат"])]
    out = s.run(2, body, items, second=pairs_answer(same(1, "Бекзат Омаров — Бекзат: схему выложил.")), again=True)
    a, b = by_id(out)["a"], by_id(out)["b"]
    assert (a["decision"], a["layer"], a["alias_forms"]) == ("enriched", "second_look", ["Бекзат"])
    assert b["decision"] == "enriched" and b["alias_forms"] == [] and b["aliases_kept"] == ["Бекзат"]
    assert ObjectIndex(s.env.store).get(aidos.object_id).aliases == [] and ObjectIndex(s.env.store).get(bek.object_id).aliases == ["Бекзат"]


def test_iv_b_a_second_look_merge_into_the_owner_adds_its_role_form_while_another_item_of_the_run_loses_the_owners_forms(tmp_path):
    s = Stand(tmp_path)
    body = "Напишите мне до пятницы, что решили.\n\nРуководитель проекта утвердил план.\n\nАйдар Жумабаев ответил."
    items = [obj("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000", aliases=["Берик Нурланов"]),
             obj("c", "person", "Айдар Жумабаев", "Айдар Жумабаев ответил.", aliases=["я", "Берик Нурланов"])]
    out = s.run(2, body, items, second=pairs_answer(same(1, "Руководитель проекта утвердил план.")))
    owner = ObjectIndex(s.env.store).owner()
    b, c = by_id(out)["b"], by_id(out)["c"]
    assert (b["layer"], b["object_id"], b["alias_forms"]) == ("second_look", owner.object_id, ["Руководитель проекта"])
    assert "aliases_dropped" not in b and c["aliases_dropped"] == ["я", "Берик Нурланов"] and c["alias_forms"] == []
    assert out.counts["owner_aliases_dropped"] == 2
    index = ObjectIndex(s.env.store)
    assert index.get(owner.object_id).aliases == ["я", "Руководитель проекта"]
    for other in index.all("person"):
        if other.object_id != owner.object_id:
            assert "я" not in other.aliases and "Руководитель проекта" not in other.aliases and "Берик Нурланов" not in other.aliases


def test_without_the_alias_row_the_later_pick_is_refused_by_code_the_history_revision_3_removes(tmp_path):
    """(ii-c)'s B2 on an index with no "Бекзат" row: the merge guard refuses it (its quote holds no form of him), so it goes to the second look.
    The body holds his full name so that his label is shown; the item quotes only the first-name sentence."""
    s = Stand(tmp_path)
    s.run(1, "Сетью в офисе занимается Бекзат Омаров.", [obj("p", "person", "Бекзат Омаров", "Сетью в офисе занимается Бекзат Омаров.")])
    person = s.objects("person")[-1]
    body = "Бекзат Омаров прислал схему стойки. Бекзат: роутер перезагрузил, всё работает."
    label = _label_of_object(s.run(3, body, [], hand_off=False), person.object_id)
    out = s.run(3, body, [obj("y", "person", "Бекзат", "Бекзат: роутер перезагрузил, всё работает.", match=label)], again=True)
    y = by_id(out)["y"]
    assert y["decision"] == "unsure" and y["merge_refused"]["object_id"] == person.object_id and out.counts["merges_unquoted"] == 1


# ---- acceptance D1: a withheld passage row counts once per note run ----------------------------------------------------------------------

def test_d1_a_withheld_row_is_counted_once_per_note_run_however_many_pairs_show_its_object(store):
    seed(store, 1, CIDS[1], "3.4", [("refused one", "new", "none", 1)])
    seed(store, 2, CIDS[2], "3.4", [("allowed one", "new", "none", 1)])
    judged = {CIDS[1].split(":")[1]: False, CIDS[2].split(":")[1]: True}
    counted: set = set()
    assert secondlook.passages(store, "X", OWN, judged, counted) == (["allowed one"], 1)
    assert secondlook.passages(store, "X", OWN, judged, counted) == (["allowed one"], 0)      # a second pair on the same object
    assert len(counted) == 1
    assert secondlook.passages(store, "X", OWN, judged) == (["allowed one"], 1)               # no set: every row counts, as before


def test_a_spelling_variant_pair_under_the_listed_scope_is_shown_under_a_minted_label_only_when_the_allowance_returns_the_target(store):
    ix = ObjectIndex(store)
    from kos_graph.extraction import persist
    with store.tx():
        persist.start_run(store, run="seeded-name", run_id="r", trigger="cli", content_id=CIDS[1], note_content_id=CIDS[1], epoch=0,
                          extractor_version="3.4", prompt_digest="-", registry_version="0.1", model="none", injected=False)
        known = ix.add_object("person", "Сымбат Нуржанова", [], run="seeded-name")
    p = params(store, model_mod.InjectedSource([]), StubReader())
    item = {**obj("a", "person", "Сымбад Нуржонова", CHAT1), "quote_found": True}
    pair = ("a", known.object_id)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    withheld = secondlook.look(p, run="r-now", read=None, content_id=OWN, refusals=[pair], items={"a": item}, index=ix, judged={},
                               listed=True, number=2, labels={}, causes={pair: "spelling_variant"})
    assert withheld.pairs == [] and withheld.not_asked == {pair: "not_shown"} and "V1" not in withheld.text      # the name is withheld: no minted label
    shown = secondlook.look(p, run="seeded-name", read=None, content_id=OWN, refusals=[pair], items={"a": item}, index=ix,
                            judged={CIDS[1].split(":")[1]: True}, listed=True, number=2, labels={}, causes={pair: "spelling_variant"})
    assert [x.id for x in shown.pairs] == ["P1"] and shown.not_asked == {} and "V1" in shown.text
    other = secondlook.look(p, run="seeded-name", read=None, content_id=OWN, refusals=[pair], items={"a": item}, index=ix,
                            judged={CIDS[1].split(":")[1]: True}, listed=True, number=2, labels={}, causes={pair: "merge_unquoted"})
    assert other.pairs == [] and other.not_asked == {pair: "not_shown"}                                       # another cause keeps `not_shown`
