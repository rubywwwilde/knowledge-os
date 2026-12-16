"""SPEC-074 Amendments 1 and 2 in a backfill run (AC-11, AC-17): `<X> (<Y>)`, references by name, one item dropped (the answer taken), a
new subtype that names a known object of a sibling subtype, and the second release's block (Place alone)."""

import json

from extraction_support import answer, link, obj
from test_extraction_cli import CID, QUOTE, run, stand  # noqa: F401  (the stand fixture)
from test_types_backfill import BY, CLIENT, GOOD, _fault, answers_dir, apply, preview, prepared, rows  # noqa: F401


def test_x_in_y_is_taken_as_y_a_name_resolves_and_an_unknown_type_or_reference_drops_one_item_not_the_answer(stand, capsys):
    lake, data, tmp = prepared(stand, capsys)
    text = answer(
        obj("o1", "Organization (Supplier)", "Kestrel Supply Desk", QUOTE),
        obj("o9", "Gadget", "Wen Okafor", "Wen Okafor"),
        obj("o8", "System work", "Nightly deploy", "Wen Okafor"),                    # made by code: never a backfill's type
        link("l1", "supplies", "o1", "Brightwater Ltd", CLIENT),            # a name, not a label
        link("l2", "supplies", "o1", "Nobody", CLIENT),                       # no such object
        link("l3", "supplies", "o9", "K-0002", CLIENT))                       # to the object dropped for its type
    d = answers_dir(tmp, text)
    out, err = apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1 and out["backfills"]["requests"] == 0 and "ANSWER_REJECTED" not in err
    done = next(l for l in err.splitlines() if "STAGE_FINISHED" in l and "stage=backfill" in l)
    assert "dropped=2" in done and "by_name=1" in done
    run_row = rows(data, "SELECT run FROM run_runs WHERE mode='backfill'")[0]["run"]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row,))[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert (by["o1"]["type"], by["o1"]["type_as_given"], by["o1"]["decision"]) == ("supplier", "Organization (Supplier)", "new")
    assert by["o9"]["dropped"] == "unknown_type" and by["l2"]["dropped"] == "unknown_reference"
    assert (by["l1"]["to_as_given"], by["l1"]["ref_by"], by["l1"]["range"]) == ("Brightwater Ltd", "name", "ok")
    assert by["l3"]["range"] == "endpoint_unknown" and by["o8"]["dropped"] == "type_not_new" and by["o8"]["reserved"] is True
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='supplies'")[0]["n"] == 1


EXT_SUBTYPES = [("Vendor", "vendor"), ("Partner", "partner")]


def test_a_new_subtype_that_names_a_known_object_of_a_sibling_subtype_is_unsure_with_a_pair_and_one_of_its_root_is_enriched(stand, capsys):
    lake, data, _, tmp = stand
    prepared(stand, capsys, accept=False)
    for n, (name, key) in enumerate(EXT_SUBTYPES, 3):
        code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--level", "subtype", "--parent", "organization",
                            "--name", name, "--definition", f"A {key} organization.", "--key", key, *BY], lake, capsys)
        assert code == 0, out
        code, out, _ = run(["inbox", "accept", "--data", data, "--entry", f"P-000{n}", *BY], lake, capsys)
        assert code == 0, out
    apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--no-backfill")      # the subtypes are in the Lake before Brightwater is one of them
    from kos_graph.store import Store
    s = Store.open(data)
    with s.tx():                                        # Brightwater is a known Partner: a sibling of the new subtype Vendor (in the Lake too, SPEC-122)
        s.conn.execute("UPDATE idx_objects SET type_key='partner' WHERE name='Brightwater Ltd'")
        lid = s.one("SELECT lake_id FROM idx_objects WHERE name='Brightwater Ltd'")["lake_id"]
        pid = s.one("SELECT lake_id FROM asrt_registry_ids WHERE kind='object_type' AND key='partner'")["lake_id"]
        s.conn.execute("UPDATE asrt_refs SET type_key='partner' WHERE lake_id=?", (lid,))
    lake.objs[lid]["typeIds"] = [pid]
    s.close()
    text = answer(obj("a", "vendor", "Kestrel Shelving Ltd", QUOTE, match="K-0001"),
                  obj("b", "vendor", "Brightwater Ltd", CLIENT, match="K-0002"))
    d = answers_dir(tmp, text)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1
    run_row = rows(data, "SELECT run FROM run_runs WHERE mode='backfill'")[0]["run"]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row,))[0]["draft_json"])
    by = {i["id"]: i for i in draft["items"]}
    assert by["a"]["decision"] == "enriched"                                     # a known object of the root keeps its type
    assert by["b"]["decision"] == "unsure" and by["b"]["pairs"] and by["b"]["object_id"] not in by["b"]["pairs"]
    brightwater = rows(data, "SELECT object_id FROM idx_objects WHERE name='Brightwater Ltd' AND type_key='partner'")[0]["object_id"]
    assert by["b"]["pairs"] == [brightwater]
    assert rows(data, "SELECT type_key FROM idx_objects WHERE object_id=?", (by["b"]["object_id"],)) == [{"type_key": "vendor"}]
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_pairs")[0]["n"] == 1


def test_a_second_releases_block_names_its_own_type_and_the_classes_touching_it_never_the_first_releases(stand, capsys):
    lake, data, _, tmp = stand
    prepared(stand, capsys)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", answers_dir(tmp, GOOD))
    assert out["backfills"]["done"] == 1
    code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", "Place", "--definition", "A location.",
                        "--key", "place", *BY], lake, capsys)
    assert code == 0, out
    entry = json.loads(out.strip().splitlines()[-1])["added"][0]["entry"]
    code, out, _ = run(["inbox", "accept", "--data", data, "--entry", entry, *BY], lake, capsys)
    assert code == 0, out
    p2 = preview(lake, data, capsys)
    assert [c["types"] for c in p2["backfill"]["contents"]] == [["place"]]
    d = answers_dir(tmp, answer(obj("o1", "place", "Cedar Yard", QUOTE)))
    (tmp / "ans" / f"{CID.split(':')[1]}.backfill.1.json").write_text(answer(obj("o1", "place", "Kestrel", QUOTE)))
    out, err = apply(lake, data, capsys, p2["digest"], "--answer-dir", d)
    assert out["backfills"]["done"] == 1
    run_row = rows(data, "SELECT run FROM run_runs WHERE mode='backfill' ORDER BY started_at DESC")[0]["run"]
    blocks = {r["block"]: r["text"] for r in rows(data, "SELECT block, text FROM draft_stage_blocks WHERE run=? AND stage='backfill'", (run_row,))}
    assert blocks["new_types"].splitlines()[:2] == ["Object types:", "- Place: A location."] and "Supplies" not in blocks["new_types"]
    assert blocks["new_types"].endswith("Link types:\n(none)")
