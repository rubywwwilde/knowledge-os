"""SPEC-096 AC-3: the host's check drops item by item and reports every remark in one pass (H1 to H10), the index labels, the hidden subtype,
the proposals, an answer in parts, an answer of 301 objects and an answer with no items. Checking runs with recorded answers, offline."""

import json

import pytest

from conftest import write_stand_models
from extraction_support import date, link, obj, value
from harness_support import HARNESS_MODELS, Q2, events, good, items, process, stand, write  # noqa: F401
from staged_support import proposal
from test_extraction_cli import CID, QUOTE, URL, last, run

from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store

Q_DATE = "15 January 2027"


def reasons(err):
    return sorted(e["reason"] for e in events(err, "HARNESS_ITEM_REMARK"))


def draft_of(data):
    store = Store.open(data, write=False)
    return json.loads(store.one("SELECT draft_json FROM draft_drafts WHERE status != 'schema_failed' ORDER BY rowid DESC LIMIT 1")["draft_json"])


def seed(data, *rows):
    """Index objects the note does not mention: `(type, name)` rows."""
    store = Store.open(data)
    index = ObjectIndex(store)
    with store.tx():
        for type_, name in rows:
            index.add_object(type_, name, [], run=None)
    store.close()


def known_label(data, tmp, name, lake, capsys):
    """The label the run's map gives an index object: read from `KNOWN.tsv` of a run that sends no answer."""
    bundles = tmp / "probe"
    process(lake, data, capsys, tmp, {}, "--bundle-dir", str(bundles))
    folder = next(bundles.iterdir()) / "extract" / "1"
    for row in (folder / "KNOWN.tsv").read_text().splitlines()[1:]:
        label, type_, found, *_ = row.split("\t")
        if found == name:
            return label
    raise AssertionError("not in KNOWN.tsv")


def test_one_answer_with_each_failure_of_h3_to_h10_gives_one_remark_each_and_keeps_the_valid_items(stand, capsys):
    lake, data, tmp = stand
    answer = [
        obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE),
        obj("o2", "organization", "Brightwater Ltd", Q2),
        "not an object",                                                                   # not_an_object
        {"id": "u1", "kind": "nothing"},                                                   # unknown_kind
        {"id": "f1", "kind": "object", "type": "organization"},                            # field_missing
        {**obj("f2", "organization", "Extra Ltd", QUOTE), "colour": "red"},                # field_unknown
        {**obj("f3", "organization", "Typed Ltd", QUOTE), "name": 5},                      # field_type
        obj("K-0009", "organization", "Label Ltd", QUOTE),                                 # id_invalid
        obj("o1", "organization", "Again Ltd", QUOTE),                                     # id_repeated
        proposal("p1", "weird", "Thing", "A thing.", QUOTE),                               # level_invalid
        obj("o9", "organization", "Long Ltd", "x" * 401),                                  # quote_too_long
        value("v1", "o1", "nonesuch", "x", QUOTE),                                         # unknown_class
        value("v2", "o1", "state", "bogus", QUOTE),                                        # unknown_member
        obj("o3", "organization", "Wen Okafor Inc", QUOTE, match="K-9999"),                # match_unknown, kept
        obj("o4", "spaceship", "Nautilus", QUOTE),                                         # unknown_type
        link("l9", "mentioned_in", "o1", "zz", QUOTE),                                     # unknown_reference
        obj("o5", "organization", "Nowhere Ltd", "this is not in the note"),               # quote_not_found
    ]
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: items(*answer), 2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0 and last(out)["done"] == 1
    assert reasons(err) == sorted(["not_an_object", "unknown_kind", "field_missing", "field_unknown", "field_type", "id_invalid", "id_repeated",
                                   "level_invalid", "quote_too_long", "unknown_class", "unknown_member", "match_unknown", "unknown_type",
                                   "unknown_reference", "quote_not_found"])
    folder = next(bundles.iterdir()) / "extract" / "2"
    rows = json.loads((folder / "REMARKS.json").read_text())
    assert len(rows) == 15 and [r["kept"] for r in rows].count(True) == 1
    unknown = next(r for r in rows if r["reason"] == "match_unknown")
    assert unknown["kept"] is True and unknown["as_written"] and "K-9999" in unknown["as_written"]
    previous = {i["id"]: i for i in json.loads((folder / "PREVIOUS.json").read_text())["items"]}
    assert set(previous) == {"o1", "o2", "o3"} and previous["o3"]["match"] == "new"           # kept, with "new"
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert checked["match_unknown"] == "1" and checked["known_named"] == "0"
    draft = draft_of(data)
    assert {i["id"] for i in draft["items"] if i["kind"] == "object" and not i.get("dropped")} >= {"o1", "o2", "o3"}


def test_a_pass_root_and_a_known_label_outside_the_candidates_reach_the_draft_and_the_index_label_is_not_refused(stand, capsys):
    lake, data, tmp = stand
    seed(data, ("person", "Zephyr Reed"), ("person", "Quill Adams"))
    label = known_label(data, tmp, "Zephyr Reed", lake, capsys)
    other = known_label(data, tmp, "Quill Adams", lake, capsys)
    answer = [
        obj("o1", "person", "Zephyr Reed", QUOTE, match=label),
        link("l1", "mentioned_in", label, "C-NOTE", QUOTE),
        value("v1", label, "role", "Supplier", QUOTE),
        date("d1", "l1", "15 January 2027", "starts", Q_DATE),
        obj("o2", "spaceship", "Nautilus", QUOTE, match=other),                                 # dropped: `other` is named only by it
        obj("o3", "project", "Harbour Works", QUOTE),                                           # a pass root under Work
    ]
    code, out, err = process(lake, data, capsys, tmp, {1: items(*answer), 2: items(changed=False)}, "--again")
    assert code == 0 and last(out)["done"] == 1, err[-2000:]
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert checked["known_named"] == "2" and "check_failed" not in err        # `other` too: part 4 leaves it in the block
    draft = draft_of(data)
    assert label in draft["given"]["labels"] and other in draft["given"]["labels"]      # part 4: an item H9 drops leaves its label in the block
    by_id = {i["id"]: i for i in draft["items"]}
    assert by_id["o1"].get("match") == label and by_id["o3"]["type"] == "project"
    assert by_id["o1"]["decision"] in ("enriched", "unsure") and by_id["o1"]["layer"]      # the label reached `matching.decide`

    assert by_id["l1"].get("dropped") is None and by_id["v1"].get("dropped") is None and by_id["d1"].get("dropped") is None
    assert by_id["o2"]["dropped"] == "unknown_type"
    assert "MATCHES_DECIDED" in err


SUPPLIER_EXT = '''format = "kos-graph.registry/1"
version = "0.1"

[[object_type]]
key = "supplier"
name = "Supplier"
parent = "organization"
aliases = []
since = "0.1"
system = false
'''


def test_a_hidden_subtype_of_an_invented_registry_release_types_its_object_by_hint(stand, capsys, tmp_path):
    lake, data, tmp = stand
    ext = tmp / "supplier.toml"
    ext.write_text(SUPPLIER_EXT)
    code, out, err = process(lake, data, capsys, tmp, {1: items(obj("o1", "supplier", "Kestrel Shelving Ltd", QUOTE)), 2: items(changed=False)},
                             "--registry", str(ext))
    assert code == 0 and last(out)["done"] == 1, err[-2000:]
    draft = draft_of(data)
    row = next(i for i in draft["items"] if i["id"] == "o1")
    assert row["type"] == "supplier" and row["type_by"] == "hint"
    assert "check_failed" not in err and "HARNESS_MODEL_REQUEST" not in err          # no request for a subtype


def test_a_root_and_a_link_type_proposal_with_instances_reach_the_inbox(stand, capsys):
    lake, data, tmp = stand
    answer = [
        obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE),
        proposal("p1", "root", "Warehouse", "A building where goods are kept.", QUOTE),
        obj("o2", "p1", "North Warehouse", QUOTE),
        proposal("p2", "link", "supplies", "One party supplies another.", QUOTE),
        link("l1", "p2", "o1", "o2", QUOTE),
    ]
    code, out, err = process(lake, data, capsys, tmp, {1: items(*answer), 2: items(changed=False)})
    assert code == 0 and last(out)["done"] == 1, err[-2000:]
    assert "PROPOSALS_FOUND" in err
    names = sorted(r["name"] for r in Store.open(data, write=False).q("SELECT name FROM inbox_entries"))
    assert names == ["Warehouse", "supplies"]


def test_an_answer_in_three_parts_is_joined_in_order(stand, capsys):
    lake, data, tmp = stand
    parts = [items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE)), items(obj("o2", "organization", "Brightwater Ltd", Q2)),
             items(link("l1", "mentioned_in", "o1", "C-NOTE", QUOTE))]
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: parts, 2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0 and last(out)["done"] == 1
    folder = next(bundles.iterdir()) / "extract" / "2"
    assert [i["id"] for i in json.loads((folder / "PREVIOUS.json").read_text())["items"]] == ["o1", "o2", "l1"]
    assert events(err, "HARNESS_PASS_CHECKED")[0]["proposed"] == "3"


def test_an_answer_of_301_objects_drops_the_301st_over_limit(stand, capsys):
    lake, data, tmp = stand
    many = [obj(f"o{n}", "organization", f"Company {n}", QUOTE) for n in range(301)]
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: items(*many), 2: items(changed=False)}, "--bundle-dir", str(bundles))
    rows = json.loads((next(bundles.iterdir()) / "extract" / "2" / "REMARKS.json").read_text())
    assert [(r["item"], r["reason"]) for r in rows] == [("o300", "over_limit")]


def test_an_answer_with_no_items_list_is_a_pass_without_output(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: json.dumps({"changed": False}), 2: good(), 3: items(changed=False)})
    ended = events(err, "HARNESS_PASS_ENDED")
    assert [(e["outcome"], e["reason"]) for e in ended][0] == ("no_output", "harness_answer_invalid")
    assert decided_published(err) == "2"


def decided_published(err):
    return events(err, "HARNESS_PASSES_DECIDED")[-1]["published"]


def test_no_log_line_holds_an_item_id_a_quote_a_name_or_a_label(stand, capsys):
    lake, data, tmp = stand
    seed(data, ("person", "Zephyr Reed"))
    label = known_label(data, tmp, "Zephyr Reed", lake, capsys)
    answer = [obj("secretid1", "person", "Zephyr Reed", QUOTE, match=label), obj("secretid2", "spaceship", "Nautilus", "no such words"),
              obj("secretid3", "organization", "Brightwater Ltd", Q2, match="K-9999")]
    code, out, err = process(lake, data, capsys, tmp, {1: items(*answer), 2: items(changed=False)}, "--again")
    for text in ("secretid", "Zephyr", "Nautilus", "Brightwater", "no such words", "Kestrel", label, "K-9999"):
        assert text not in "\n".join(l for l in err.splitlines() if "harness" in l.lower() or "HARNESS" in l), text


def test_an_unknown_kind_written_as_a_name_never_reaches_the_log_but_stays_in_the_remarks_file(stand, capsys):
    lake, data, tmp = stand
    odd = {"id": "x1", "kind": "Dauren Alzhanov", "name": "Dauren Alzhanov"}
    bundles = tmp / "b"
    code, out, err = process(lake, data, capsys, tmp, {1: items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), odd),
                                                       2: items(changed=False)}, "--bundle-dir", str(bundles))
    assert code == 0 and "Dauren" not in err and "Alzhanov" not in err
    remark = next(e for e in events(err, "HARNESS_ITEM_REMARK") if e["reason"] == "unknown_kind")
    assert remark["kind"] == "-"
    rows = json.loads((next(bundles.iterdir()) / "extract" / "2" / "REMARKS.json").read_text())
    assert rows[0]["reason"] == "unknown_kind" and "Dauren Alzhanov" in rows[0]["as_written"]


def test_a_review_that_keeps_nothing_does_not_replace_the_previous_pass(stand, capsys):
    lake, data, tmp = stand
    typographic = items(obj("o1", "organization", "Kestrel Shelving Ltd", "words that are not in the note"),
                        obj("o2", "organization", "Brightwater Ltd", "more words that are not there"), changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: typographic, 3: items(changed=False)})
    ended = [(e["pass"], e["outcome"], e.get("reason")) for e in events(err, "HARNESS_PASS_ENDED")]
    # A4: the replacements the checks drop put the earlier items back, so the review is a pass that changed nothing
    assert ended[1] == ("2", "described", "-") and ended[2][1] == "unchanged"
    assert sum(e["reason"] == "replacement_refused" and e["kept"] == "1" for e in events(err, "HARNESS_ITEM_REMARK")) == 2
    decided = events(err, "HARNESS_PASSES_DECIDED")[-1]
    assert decided["reason"] == "unchanged"
    assert {i["id"] for i in draft_of(data)["items"]} >= {"o1", "o2"}


def test_a_review_that_keeps_nothing_and_a_third_pass_that_is_empty_too_publish_the_first_pass(stand, capsys):
    lake, data, tmp = stand
    empty = items(obj("o1", "organization", "Kestrel Shelving Ltd", "not in the note"), changed=True)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: empty, 3: empty})
    decided = events(err, "HARNESS_PASSES_DECIDED")[-1]
    assert decided["reason"] != "last_pass_empty" and {i["id"] for i in draft_of(data)["items"]} >= {"o1", "o2"}      # A4: refused replacements restore the items


def test_a_check_failed_pass_keeps_its_earlier_remarks_and_counts(stand, capsys, monkeypatch):
    from kos_graph.extraction import draft as draft_mod
    lake, data, tmp = stand
    real = draft_mod.validate_stage

    def refuse(answer, ctx):
        raise draft_mod.AnswerRejected("invented_refusal")
    monkeypatch.setattr(draft_mod, "validate_stage", refuse)
    code, out, err = process(lake, data, capsys, tmp, {1: items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), "not an object")})
    assert any(e["reason"] == "not_an_object" for e in events(err, "HARNESS_ITEM_REMARK"))
    assert events(err, "HARNESS_PASS_ENDED")[0]["reason"] == "check_failed"
    store = Store.open(data, write=False)
    stored = store.one("SELECT reason, findings FROM run_harness_attempts WHERE attempt = 1 ORDER BY rowid DESC LIMIT 1")
    assert (stored["reason"], stored["findings"]) == ("check_failed", 1)
    monkeypatch.setattr(draft_mod, "validate_stage", real)
