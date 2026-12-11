"""SPEC-096 Amendment (e), D5 and AC-18: a backfill's name check ignores one leading English article, and only that. Checking runs on the direct
and the Harness route with the same answer; invented data only."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import answer, obj
from harness_support import HARNESS_MODELS, items
from staged_support import links, roots
from test_backfill_type_conflict import apply, preview, scrub
from test_extraction_cli import CID, QUOTE, URL, NoteLake, process, run
from test_types_backfill import BY, CLIENT, HEX, rows

from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store

KNOWN = [("product", "new declaration form"), ("product", "Container List"), ("product", "план поставок"), ("work", "the weekly checklist"),
         ("organization", "The Harbour Group")]
ITEMS = ["the new declaration form", "the container list", "weekly checklist", "Harbour Group", "the old checklist",
         "the container list for March"]


def build(tmp_path, capsys, name):
    lake, data, tmp = NoteLake(), str(tmp_path / name), tmp_path / name
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    (tmp / "r.json").write_text(roots(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", CLIENT)))
    (tmp / "l.json").write_text(links())
    assert process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                   "--answer-file", f"links:{tmp}/l.json", "--today", "2027-02-01")[0] == 0
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Shipping paper", "--definition",
                        "A paper that travels with a shipment.", "--key", "shipping_paper", *BY], lake, capsys)
    assert code == 0, out
    assert run(["inbox", "accept", "--data", data, "--entry", "P-0001", "--key", "shipping_paper", *BY], lake, capsys)[0] == 0
    store = Store.open(data)
    with store.tx():
        index = ObjectIndex(store)
        for type_, text in KNOWN:
            index.add_object(type_, text, [], run=None)
    store.close()
    return lake, data, tmp


def the_run(tmp_path, capsys, monkeypatch, route):
    lake, data, tmp = build(tmp_path, capsys, route)
    before = {r["object_id"]: (r["type_key"], r["name"]) for r in rows(data, "SELECT object_id, type_key, name FROM idx_objects")}
    pairs = len(rows(data, "SELECT * FROM idx_pairs"))
    (tmp / "ans").mkdir()
    objects = [obj(f"b{n}", "shipping_paper", text, QUOTE) for n, text in enumerate(ITEMS, 1)]
    if route == "direct":
        (tmp / "ans" / f"{HEX}.backfill.1.json").write_text(answer(*objects))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--answer-dir", str(tmp / "ans"))
    else:
        monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
        (tmp / "ans" / f"{HEX}.backfill.1.json").write_text(items(*objects))
        (tmp / "ans" / f"{HEX}.backfill.2.json").write_text(items(changed=False))
        err = apply(lake, data, capsys, tmp, preview(lake, data, capsys)["digest"], "--route", "harness", "--spend-cap", "0.5",
                    "--answer-dir", str(tmp / "ans"))
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    after = {r["object_id"]: (r["type_key"], r["name"]) for r in rows(data, "SELECT object_id, type_key, name FROM idx_objects")}
    return dict(err=err, draft=draft, before=before, after=after, new=len(after) - len(before),
                pairs=len(rows(data, "SELECT * FROM idx_pairs")) - pairs,
                finished=next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "trigger=backfill" in l or "NOTE_RUN_FINISHED" in l))


@pytest.mark.parametrize("route", ["direct", "harness"])
def test_an_item_equal_to_a_known_name_in_the_bare_form_is_a_type_conflict_and_a_near_or_longer_name_is_not(tmp_path, capsys, monkeypatch, route):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    got = the_run(tmp_path, capsys, monkeypatch, route)
    by_id = {i["id"]: i for i in got["draft"]["items"] if i["id"].startswith("b")}
    assert [by_id[f"b{n}"].get("dropped") for n in range(1, 7)] == ["type_conflict"] * 4 + [None, None]
    assert "type_conflict=4" in got["err"] and "created=2" in got["finished"] and "possibly_same=0" in got["finished"]
    assert (got["new"], got["pairs"]) == (2, 0) and all(got["after"][k] == v for k, v in got["before"].items())


def test_the_two_routes_give_equal_drafts_after_the_scrub(tmp_path_factory, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    one = the_run(tmp_path_factory.mktemp("d"), capsys, monkeypatch, "direct")
    two = the_run(tmp_path_factory.mktemp("h"), capsys, monkeypatch, "harness")
    mine = lambda d: [t for t in scrub(d) if t[0].startswith("b")]       # the items of the answer; the earlier run's are the same on both routes
    assert mine(one["draft"]) == mine(two["draft"])


def test_the_bare_form_unit_cases():
    from kos_graph.inbox import backfill
    assert backfill.bare_keys("а план поставок")[0] == "а план поставок"            # a Cyrillic `а` is never dropped
    assert backfill.bare_keys("the")[0] == "the"                                     # no word follows
    assert backfill.bare_keys("the a list")[0] == "a list"                           # only one word is dropped
    assert backfill.bare_keys("An Harbour")[0] == "harbour"
