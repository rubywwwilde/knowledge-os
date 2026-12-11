"""SPEC-069 amendment 28, revision 2 in the backfill (AC-20 (vi), `types apply --answer-dir`) and in the preview's estimate. Round 1 of
the two rounds leaves the command's `MemIndex` as it found it. Invented text only."""

import json

import pytest

from kos_graph import fault, log, registry
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import answer, obj
from test_extraction_cli import CID, QUOTE, last, process, run, stand  # noqa: F401  (the stand fixture)
from test_types_backfill import BY, HEX, _fault, answers_dir, apply, preview, prepared, rows  # noqa: F401

CLIENT = '(the "Client")'


def with_vendor(stand, capsys):
    """The note run staged, then a new subtype `vendor` under organization accepted: a backfill reads the note for it."""
    lake, data, _, tmp = stand
    prepared(stand, capsys, accept=False)
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--level", "subtype", "--parent", "organization",
                        "--name", "Vendor", "--definition", "A selling organization.", "--key", "vendor", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "accept", "--data", data, "--entry", "P-0003", *BY], lake, capsys)
    assert code == 0, out
    return lake, data, tmp


def pick(ident, name="Polka Co", label="K-0001"):
    """A vendor whose name has no key of Kestrel and whose quote names none of its forms: the merge guard refuses the pick."""
    return obj(ident, "vendor", name, CLIENT, match=label)


def backfill(stand, capsys, items, second=None):
    lake, data, tmp = with_vendor(stand, capsys)
    d = answers_dir(tmp, answer(*items))
    if second is not None:
        (tmp / "ans" / f"{HEX}.second_look.json").write_text(second)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    return data, out, err, run_row, {i["id"]: i for i in draft["items"] if i["kind"] == "object"}, draft


def test_vi_a_a_backfill_pick_with_no_second_look_file_is_unsure_with_a_pair_and_counts_the_pair_as_asked_and_refused(stand, capsys):
    data, out, err, run_row, items, draft = backfill(stand, capsys, [pick("o1")])
    kestrel = rows(data, "SELECT object_id FROM idx_objects WHERE name='Kestrel Shelving Ltd'")[0]["object_id"]
    item = items["o1"]
    assert (item["decision"], item["layer"], item["pairs"]) == ("unsure", "none", [kestrel])
    assert item["merge_refused"] == {"object_id": kestrel, "reason": "merge_unquoted"}
    assert (item["second_look"]["outcome"], item["second_look"]["reason"], item["second_look"]["pair"]) == ("refused", "no_answer", "P1")
    finished = next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "merges_unquoted=1" in l)
    assert "second_look_asked=1 second_look_same=0 second_look_refused=1" in finished
    assert "MATCHES_DECIDED" not in err.split("BACKFILL_SELECTED")[1]                      # a backfill writes no such line
    assert "SECOND_LOOK_ASKED" in err and "SECOND_LOOK_DECIDED" in err and "no_answer=1" in err
    assert draft["extractor_version"] == "3.11" and "second_look" in draft["prompt_digests"]
    stages = json.loads(run_row["stages_json"])
    assert stages["passes"]["second_look"]["pairs"] == 1 and "backfill" in stages["passes"]
    block = rows(data, "SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look' AND block='pairs'", (run_row["run"],))[0]["text"]
    assert block.startswith("P1\nfound: vendor | Polka Co | aliases: (none)\nfound in: " + CLIENT + "\nknown: K-0001 | organization | Kestrel Shelving Ltd")
    assert "known from: (no passage)" in block              # the object's only passage is of this very content, so none is shown


def test_vi_b_a_second_look_file_restores_the_merge_into_the_known_object_with_the_layer_second_look(stand, capsys):
    data, out, err, run_row, items, draft = backfill(
        stand, capsys, [pick("o1")], second=json.dumps({"pairs": [{"id": "P1", "same": True, "quote": QUOTE}]}))
    kestrel = rows(data, "SELECT object_id FROM idx_objects WHERE name='Kestrel Shelving Ltd'")[0]["object_id"]
    item = items["o1"]
    assert (item["decision"], item["layer"], item["object_id"]) == ("enriched", "second_look", kestrel) and "merge_refused" not in item
    assert item["second_look"]["outcome"] == "merged" and item["second_look"]["quote_found"] is True
    assert item["alias_forms"] == []
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE type_key='organization'")[0]["n"] == 2
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_keys WHERE object_id=?", (kestrel,))[0]["n"] == 1      # its name only: no alias added
    finished = next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "merges_unquoted=1" in l)
    assert "second_look_asked=1 second_look_same=1 second_look_refused=0" in finished
    assert rows(data, "SELECT COUNT(*) AS n FROM draft_calls WHERE stage='second_look'")[0]["n"] == 1


def test_round_one_leaves_the_command_wide_index_as_it_found_it_so_two_refused_items_meet_only_in_round_two(stand, capsys):
    """A round 1 that added its new objects to the command's `MemIndex` would give the second item a rule hit on a ghost object."""
    data, out, err, run_row, items, draft = backfill(stand, capsys, [pick("o1"), pick("o2")])
    a, b = items["o1"], items["o2"]
    assert a["decision"] == "unsure" and (b["decision"], b["layer"], b["object_id"]) == ("enriched", "rule", a["object_id"])
    assert "pairs" not in b and rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name='Polka Co'")[0]["n"] == 1
    assert "merges_unquoted=2" in next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "merges_unquoted=2" in l)


def test_a_fork_of_the_memindex_never_reaches_the_index_it_came_from_and_adopt_takes_its_objects_over(tmp_path):
    s = Store.open(tmp_path / "m")
    ix = ObjectIndex(s)
    with s.tx():
        ix.add_object("product", "Grok-бот дайджеста рынка", ["Бот"], run="r0", object_id="g1")
    mem = MemIndex(s, registry.compose([registry.BASE_PATH], []))
    snapshot = {k: {**v, "forms": list(v["forms"])} for k, v in mem.objs.items()}
    fork = mem.fork()
    item = {"id": "a", "key": "b.a", "kind": "object", "type": "product", "name": "Grok", "aliases": ["Гроки"], "match": "K-0001",
            "quote": "Grok: держи его на подставке.", "quote_found": True}
    out = fillpolicy.decide([item], fork, labels={"K-0001": "g1"}, shown=frozenset({"g1"}), model=True)
    assert out.refusals == [("b.a", "g1")] and len(fork.objs) == 2 and mem.objs == snapshot and mem.baseline == fork.baseline
    fork.add_alias("g1", "Грок2")
    assert [f[0] for f in mem.objs["g1"]["forms"]] == ["Grok-бот дайджеста рынка", "Бот"]            # the fork's new form is not in `mem`
    mem.adopt(fork)
    assert mem.objs is fork.objs
    s.close()


def test_a_confirmed_backfill_pick_goes_on_past_the_guard_and_one_that_a_made_object_contradicts_is_a_conflict(tmp_path):
    s = Store.open(tmp_path / "m")
    with s.tx():
        ObjectIndex(s).add_object("product", "Grok-бот дайджеста рынка", [], run="r0", object_id="g1")
    mem = MemIndex(s, registry.compose([registry.BASE_PATH], []))
    items = [{"id": k, "key": f"b.{k}", "kind": "object", "type": "product", "name": "Grok", "aliases": [], "match": "K-0001",
              "quote": q, "quote_found": True} for k, q in (("a", "Grok: один."), ("b", "Grok: два."))]

    def decide(confirmed):
        return fillpolicy.decide(items, mem.fork(), labels={"K-0001": "g1"}, shown=frozenset({"g1"}), model=True, confirmed=confirmed)
    out = decide(frozenset({("b.a", "g1")}))                       # the first confirmed, the second not
    a, b = out.decisions["b.a"], out.decisions["b.b"]
    assert (a.decision, a.layer, a.object_id, a.restored, a.merge_refused) == ("enriched", "second_look", "g1", "g1", None)
    assert (b.decision, b.layer, b.pairs, b.merge_refused) == ("unsure", "none", ["g1"], "g1")
    assert out.by_second_look == 1 and out.merges_unquoted == 2 and (out.enriched, out.unsure) == (1, 1)
    out = decide(frozenset({("b.b", "g1")}))                       # the first refused, the second confirmed: a conflict
    a, b = out.decisions["b.a"], out.decisions["b.b"]
    assert (a.decision, a.merge_refused) == ("unsure", "g1")
    assert (b.decision, b.layer, b.pairs, b.merge_refused, b.restored) == ("unsure", "none", ["g1", a.object_id], None, "g1")
    assert out.by_second_look == 0 and out.merges_unquoted == 2
    s.close()


# ---- the preview's estimate -----------------------------------------------------------------------------------------------------------


def test_the_estimate_gives_the_second_looks_upper_bound_beside_the_extractions(stand, capsys):
    lake, data, tmp = with_vendor(stand, capsys)
    b = preview(lake, data, capsys, "--price-in", "2", "--price-out", "10")["backfill"]
    sl = b["second_look"]
    assert b["calls"] == 1 and sl["calls_max"] == 1 and sl["tokens_out"] == 600 and sl["tokens_out_upper_bound"] is True
    chars = len(rows(data, "SELECT text FROM draft_blocks WHERE block='eligible_text'")[0]["text"])
    assert sl["tokens_in"] == chars // 3 + 1000 and sl["cost"] == round(sl["tokens_in"] * 2 / 1e6 + 600 * 10 / 1e6, 6)
    assert "cost" not in preview(lake, data, capsys)["backfill"]["second_look"]
    code, out, _ = run(["types", "preview", "--data", data], lake, capsys)
    assert code == 0 and "Second look: up to 1 calls" in out and "an upper bound" in out.split("Second look")[1]
    s = Store.open(data)                                                            # this store's last second-look answers set the mean
    with s.tx():
        run_id = s.one("SELECT run FROM run_runs LIMIT 1")["run"]
        for n, out_tokens in enumerate((100, 300), 20):
            s.conn.execute("INSERT INTO draft_calls (run, attempt, tokens_out, injected, stage) VALUES (?,?,?,0,'second_look')",
                           (run_id, n, out_tokens))
    s.close()
    sl = preview(lake, data, capsys)["backfill"]["second_look"]
    assert sl["tokens_out"] == 200 and "tokens_out_upper_bound" not in sl
    assert preview(lake, data, capsys)["backfill"]["tokens_out"] == b["tokens_out"]                  # the extraction's figures keep their meaning
