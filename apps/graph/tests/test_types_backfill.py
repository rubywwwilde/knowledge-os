"""The targeted backfill and the types a file adds, through the entry point on a fake Lake that serves one note (SPEC-074 slice 6;
AC-11 injected half): which notes, the narrow request, the drops, the coverage, and a second apply that does nothing."""

import json

import pytest

from kos_graph import fault
from kos_graph.store import Store

from extraction_support import answer, link, obj
from staged_support import links, roots
from test_extraction_cli import CID, QUOTE, URL, last, process, run, stand  # noqa: F401  (the stand fixture)

BY = ["--by", "tester", "--basis", "invented"]
HEX = CID.split(":")[1]
CLIENT = '(the "Client")'


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


def rows(data, sql, args=()):
    s = Store.open(data, write=False)
    try:
        return s.q(sql, args)
    finally:
        s.close()


def prepared(stand, capsys, accept=True):
    """The note run staged (two organizations), then the owner's own types Supplier (object) and Supplies (link) accepted."""
    lake, data, _, tmp = stand
    (tmp / "r.json").write_text(roots(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE),
                                      obj("o2", "organization", "Brightwater Ltd", CLIENT)))
    (tmp / "l.json").write_text(links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", "2027-02-01")
    assert code == 0, out
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Supplier", "--definition",
                        "A party that supplies goods.", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "link_type", "--name", "Supplies", "--definition",
                        "A supplier supplies an organization.", "--domain", "supplier", "--range", "organization",
                        "--key", "supplies", *BY], lake, capsys)
    assert code == 0, out
    if accept:
        for entry, key in (("P-0001", "supplier"), ("P-0002", "supplies")):
            code, out, _ = run(["inbox", "accept", "--data", data, "--entry", entry, "--key", key, *BY], lake, capsys)
            assert code == 0, out
    return lake, data, tmp


def preview(lake, data, capsys, *more):
    code, out, _ = run(["types", "preview", "--data", data, "--json", *more], lake, capsys)
    assert code == 0, out
    return json.loads(out)


def apply(lake, data, capsys, digest, *more, expected=0):
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today",
                          "2027-02-01", *more], lake, capsys)
    assert code == expected, (code, out, err[-1500:])
    return last(out), err


def answers_dir(tmp, text, attempt=1):
    d = tmp / "ans"
    d.mkdir(exist_ok=True)
    (d / f"{HEX}.backfill.{attempt}.json").write_text(text)
    return str(d)


GOOD = answer(
    obj("o1", "supplier", "Kestrel Supply Desk", QUOTE),               # a name no known object has: an object of a new root never names one (Amendment (c))
    obj("o2", "person", "Wen Okafor", "Wen Okafor"),
    link("l1", "supplies", "o1", "K-0002", CLIENT),
    link("l2", "supplies", "o2", "K-0002", CLIENT),
    link("l3", "member_of", "o1", "K-0002", CLIENT))


def test_the_preview_lists_the_note_with_its_missing_types_and_the_estimate(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys, "--price-in", "2", "--price-out", "10")
    b = p["backfill"]
    assert [(c["content_id"], c["types"]) for c in b["contents"]] == [(CID, ["supplier", "supplies"])]
    assert (b["notes"], b["calls"], b["minutes"], b["minutes_method"], b["tokens_out"]) == (1, 1, 0.5, "default", 1500)
    assert b["tokens_in"] > 1500 and b["cost"] == round(b["tokens_in"] * 2 / 1e6 + 1500 * 10 / 1e6, 6)
    assert p["from_draft"]["contents"] == [] and p["release"]["object_types"] == 1 and p["release"]["link_classes"] == 1


def test_the_backfill_adds_only_the_new_types_drops_the_rest_one_by_one_and_is_never_repeated(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    d = answers_dir(tmp, GOOD)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1 and out["backfills"]["requests"] == 0 and out["claims_refused"] == 0
    assert "type_not_new=1" in err and "link_type_not_shown=1" in err and "endpoint_unknown=1" in err
    assert "LINKS_CHECKED" in err and "links=2 ok=1 out_of_range=0 proposed=0 endpoint_unknown=1 outside_backfill=0" in err
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    assert run_row["result"] == "done" and run_row["from_run"] and run_row["extractor_version"] == "3.11"
    assert run_row["registry_version"] == "0.1.1" and run_row["registry_release"] == 1
    by = {r["type_key"]: r["n"] for r in rows(data, "SELECT type_key, COUNT(*) AS n FROM idx_objects GROUP BY type_key")}
    assert by["supplier"] == 1 and by["organization"] == 2 and by.get("person") == 1          # the owner only: no Person was made
    assert rows(data, "SELECT type_key, how FROM reg_coverage ORDER BY type_key") == [
        {"type_key": "supplier", "how": "backfill"}, {"type_key": "supplies", "how": "backfill"}]
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='supplies'")[0]["n"] == 1
    assert rows(data, "SELECT complete FROM asrt_batches ORDER BY batch_id DESC LIMIT 1") == [{"complete": 0}]
    assert "WITHDRAWN" not in err and "ALIAS_ADDED" not in err
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    assert draft["mode"] == "backfill" and draft["prompt_digest"] == run_row["prompt_digest"] != "-"
    by_id = {i["id"]: i for i in draft["items"]}
    assert by_id["o2"]["dropped"] == "type_not_new" and by_id["l3"]["dropped"] == "link_type_not_shown"
    assert (by_id["l1"]["range"], by_id["l2"]["range"]) == ("ok", "endpoint_unknown") and by_id["o1"]["decision"] == "new"
    # the stored request names only the note's missing types and the link class shown
    blocks = {r["block"]: r["text"] for r in rows(data, "SELECT block, text FROM draft_stage_blocks WHERE run=? AND stage='backfill'",
                                                  (run_row["run"],))}
    assert "- Supplier" in blocks["new_types"] and "- Supplies (Supplier -> Organization)" in blocks["new_types"]
    assert "Person" not in blocks["new_types"] and blocks["known"].splitlines()[0].startswith("K-0000 | person")
    assert blocks["known"].splitlines()[-1] == "C-NOTE | content | this note"
    # a second preview and apply do nothing
    p = preview(lake, data, capsys)
    assert p["backfill"]["notes"] == 0 and p["from_draft"]["contents"] == []
    events, runs = lake.events, len(rows(data, "SELECT * FROM run_runs"))
    out, err = apply(lake, data, capsys, p["digest"])
    assert out["backfills"]["done"] == 0 and lake.events == events and len(rows(data, "SELECT * FROM run_runs")) == runs
    assert "ANSWER_INJECTED" not in err and "MODEL_CALL_SENT" not in err


def test_an_object_of_a_new_subtype_that_names_a_known_object_of_its_root_enriches_it(stand, capsys):
    lake, data, _, tmp = stand
    prepared(stand, capsys, accept=False)
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--level", "subtype", "--parent", "organization",
                        "--name", "Vendor", "--definition", "A selling organization.", "--key", "vendor", *BY], lake, capsys)
    assert code == 0, out
    code, out, _ = run(["inbox", "accept", "--data", data, "--entry", "P-0003", *BY], lake, capsys)
    assert code == 0, out
    d = answers_dir(tmp, answer(obj("o1", "vendor", "Kestrel Shelving Ltd", QUOTE)))
    p = preview(lake, data, capsys)
    assert p["backfill"]["contents"][0]["types"] == ["vendor"]
    before = rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"]
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects")[0]["n"] == before
    kestrel = rows(data, "SELECT type_key FROM idx_objects WHERE name='Kestrel Shelving Ltd'")
    assert kestrel == [{"type_key": "organization"}]
    run_row = rows(data, "SELECT run FROM run_runs WHERE mode='backfill'")[0]["run"]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row,))[0]["draft_json"])
    item = [i for i in draft["items"] if i["kind"] == "object"][0]
    assert item["decision"] == "enriched" and item["type"] == "vendor"
    assert rows(data, "SELECT type_key FROM reg_coverage") == [{"type_key": "vendor"}]


def test_no_backfill_leaves_the_notes_for_a_later_apply(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--no-backfill")
    assert out["release"] == 1 and out["backfills"]["done"] == 0
    assert rows(data, "SELECT COUNT(*) AS n FROM run_runs WHERE mode='backfill'")[0]["n"] == 0
    p2 = preview(lake, data, capsys)
    assert p2["release"] is None and [c["content_id"] for c in p2["backfill"]["contents"]] == [CID]
    out, err = apply(lake, data, capsys, p2["digest"], "--answer-dir", answers_dir(tmp, GOOD))
    assert out["release"] is None and out["backfills"]["done"] == 1 and "RELEASE_APPLIED" not in err


def test_a_configuration_refusal_ends_the_backfill_not_done_and_the_release_stands(stand, capsys, monkeypatch):
    lake, data, tmp = prepared(stand, capsys)
    monkeypatch.delenv("KOS_MODELS_CONFIG")
    out, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], expected=7)
    assert out["release"] == 1 and out["backfills"]["not_done"] == 1 and out["backfills"]["done"] == 0
    row = rows(data, "SELECT result, reason, calls FROM run_runs WHERE mode='backfill'")[0]
    assert (row["result"], row["reason"]) == ("not_done", "model_not_configured")
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_coverage")[0]["n"] == 0


def test_two_malformed_answers_end_the_run_schema_failed_and_the_note_stays_to_be_read(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    d = answers_dir(tmp, "not json")
    out, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--answer-dir", d, expected=7)
    row = rows(data, "SELECT result, reason FROM run_runs WHERE mode='backfill'")[0]
    assert (row["result"], row["reason"]) == ("not_done", "schema_failed")
    assert [r["attempt"] for r in rows(data, "SELECT attempt FROM draft_calls WHERE stage='backfill' ORDER BY attempt")] == [1, 2]
    assert preview(lake, data, capsys)["backfill"]["notes"] == 1


def test_an_unlisted_answer_kind_is_refused_and_a_link_class_that_is_no_class_refuses_the_answer(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    bad = json.dumps({"items": [{"id": "x", "kind": "value", "about": "K-0000", "class": "role", "value": "v", "quote": QUOTE}]})
    d = answers_dir(tmp, bad)
    answers_dir(tmp, bad, 2)
    out, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--answer-dir", d, expected=7)
    assert "reason=unknown_kind" in err


def test_the_limits_and_the_checking_switch(stand, capsys, monkeypatch):
    lake, data, tmp = prepared(stand, capsys)
    digest = preview(lake, data, capsys)["digest"]
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--max-calls", "0"],
                         lake, capsys)
    assert code == 6 and last(out)["reason"] == "backfill_over_limit"
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_releases")[0]["n"] == 0
    d = answers_dir(tmp, GOOD)
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--answer-dir", d],
                         lake, capsys)
    assert code == 2 and last(out)["reason"] == "checking_off"
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    out, err = apply(lake, data, capsys, digest, "--max-calls", "1", "--answer-dir", d)
    assert out["backfills"]["done"] == 1


def test_a_note_that_changed_is_skipped_and_the_next_process_gives_it_a_full_run(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    s = Store.open(data)
    with s.tx():
        s.conn.execute("UPDATE run_runs SET note_content_id='sha256:' || ? WHERE mode='staged'", ("c" * 64,))
    s.close()
    out, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--answer-dir", answers_dir(tmp, GOOD))
    assert out["backfills"]["skipped"] == 1 and out["backfills"]["done"] == 0
    row = rows(data, "SELECT result, reason FROM run_runs WHERE mode='backfill'")[0]
    assert (row["result"], row["reason"]) == ("skipped", "note_changed")
    assert rows(data, "SELECT COUNT(*) AS n FROM reg_coverage")[0]["n"] == 0


EXT = 'format = "kos-graph.registry/1"\nversion = "0.2"\n[[object_type]]\nkey = "badge"\nname = "Badge"\nparent = "thing"\nsince = "0.2"\n'


def test_a_type_a_file_adds_is_backfilled_with_no_open_release(stand, capsys):
    lake, data, _, tmp = stand
    prepared(stand, capsys, accept=False)
    ext = tmp / "ext.toml"
    ext.write_text(EXT)
    code, out, _ = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(ext)], lake, capsys)
    assert code == 0, out
    p = preview(lake, data, capsys)
    assert p["release"] is None and p["version"] == "0.2"
    assert [(c["content_id"], c["types"]) for c in p["backfill"]["contents"]] == [(CID, ["badge"])]
    d = answers_dir(tmp, answer(obj("o1", "badge", "Gold Star", QUOTE)))
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    assert out["release"] is None and out["backfills"]["done"] == 1 and "RELEASE_APPLIED" not in err
    assert rows(data, "SELECT type_key, how FROM reg_coverage") == [{"type_key": "badge", "how": "backfill"}]
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE type_key='badge'")[0]["n"] == 1
    assert preview(lake, data, capsys)["backfill"]["notes"] == 0


def test_a_backfill_answer_with_three_repeats_collapses_them_and_their_link_resolves_to_the_kept_item(stand, capsys):
    """SPEC-069 amendment 29, change 4, in a backfill run: the repeats are set aside, decided by nothing, and their links go to the kept item."""
    lake, data, tmp = prepared(stand, capsys)
    loop = answer(obj("o1", "supplier", "Kestrel Shelving Desk", QUOTE), obj("o2", "supplier", "Kestrel Shelving", "Kestrel Shelving"),
                  obj("o3", "supplier", "Kestrel", "Kestrel"), obj("o4", "supplier", "Shelving", "Shelving Ltd"),
                  link("l1", "supplies", "o3", "K-0002", CLIENT))
    d = answers_dir(tmp, loop)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1
    assert "ANSWER_REPEATS" in err and "stage=backfill items=4 repeats=3 kept=1" in err
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    by_id = {i["id"]: i for i in draft["items"]}
    assert by_id["o1"]["decision"] == "new"
    for n in ("o2", "o3", "o4"):
        assert by_id[n]["decision"] == "repeat" and by_id[n]["repeat_of"] == by_id["o1"]["key"] and by_id[n]["object_id"] == by_id["o1"]["object_id"]
    assert by_id["l1"]["range"] == "ok"
    by = {r["type_key"]: r["n"] for r in rows(data, "SELECT type_key, COUNT(*) AS n FROM idx_objects GROUP BY type_key")}
    assert by["supplier"] == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='supplies'")[0]["n"] == 1
    assert "repeats=3" in err.split("NOTE_RUN_FINISHED")[-1]
