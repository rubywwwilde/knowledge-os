"""SPEC-326 A4: a review pass writes a change set, the host merges it into PREVIOUS.json and checks the merged answer. Offline, invented text."""

import json

import pytest

from extraction_support import link, obj
from harness_support import Q2, events, good, items, process, stand  # noqa: F401  (stand: the fixture)
from test_extraction_cli import QUOTE, last

from kos_graph.harness import passes
from kos_graph.store import Store


def names(data):
    store = Store.open(data, write=False)
    return sorted(r["name"] for r in store.q("SELECT name FROM draft_items WHERE kind='object'"))


def change(*rows, delete=None, changed=True) -> str:
    body = {"items": list(rows), "changed": changed}
    if delete is not None:
        body["delete"] = delete
    return json.dumps(body, ensure_ascii=False)


def checked(err, number):
    return [e for e in events(err, "HARNESS_PASS_CHECKED") if e["pass"] == str(number)][0]


# ---- the merge, alone --------------------------------------------------------------------------------------------------------------

PREVIOUS = [{"id": "a", "kind": "object", "name": "A"}, {"id": "b", "kind": "object", "name": "B"}, {"id": "c", "kind": "object", "name": "C"},
            {"id": "d", "kind": "object", "name": "D"}, {"id": "e", "kind": "object", "name": "E"}]


def test_the_merge_replaces_adds_carries_and_deletes_in_order_and_the_classes_add_up():
    merged = passes.merge_review(
        PREVIOUS, [{"id": "b", "kind": "object", "name": "B2"}, {"id": "n", "kind": "object", "name": "N"}, {"id": "e", "kind": "object", "name": "E2"},
                   {"id": "e", "kind": "object", "name": "E3"}],
        [{"id": "a", "reason": "duplicate"}, {"id": "c"}, {"id": "zzz", "reason": "duplicate"}, "oops"])
    assert [i["name"] for i in merged.items] == ["B2", "C", "D", "E", "N"]          # a gone, b replaced, c kept (no reason), e kept (named twice)
    assert (merged.carried, len(merged.replaced), len(merged.deleted), merged.kept_refused) == (1, 1, 1, 2)
    assert merged.carried + len(merged.replaced) + len(merged.deleted) + merged.kept_refused == len(PREVIOUS)
    assert (merged.added, merged.delete_unknown, merged.proposed) == (1, 2, 8)
    assert sorted((r.item, r.reason, r.kept) for r in merged.remarks) == [("c", "delete_invalid", True), ("e", "change_ambiguous", True)]


def test_an_id_named_in_a_replacement_and_a_delete_is_not_changed_at_all():
    merged = passes.merge_review(PREVIOUS, [{"id": "a", "kind": "object", "name": "A2"}], [{"id": "a", "reason": "duplicate"}])
    assert [i["name"] for i in merged.items] == ["A", "B", "C", "D", "E"] and merged.kept_refused == 1 and not merged.deleted


def test_parse_parts_reads_deletes_from_any_part_of_a_review_only():
    parts = [change(), json.dumps({"items": [], "delete": [{"id": "a", "reason": "duplicate"}]})]
    assert passes.parse_parts(parts, single=False, review=True)[3]["deletes"] == [{"id": "a", "reason": "duplicate"}]
    _, _, remarks, stats = passes.parse_parts(parts, single=False)
    assert stats["deletes"] == [] and [r.reason for r in remarks] == ["field_unknown"]


# ---- through a pass ----------------------------------------------------------------------------------------------------------------

def test_a_review_deletes_an_item_with_a_listed_reason_and_carries_the_rest(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(delete=[{"id": "o2", "reason": "duplicate"}]), 3: items(changed=False)})
    assert names(data) == ["Kestrel Shelving Ltd"]
    row = checked(err, 2)
    assert (row["carried"], row["replaced"], row["deleted"], row["kept_refused"], row["added"], row["delete_unknown"]) == ("2", "0", "1", "0", "0", "0")
    assert (row["proposed"], row["merged"], row["kept"], row["dropped"], row["restored"]) == ("1", "2", "2", "0", "0")
    gone = events(err, "HARNESS_ITEM_DELETED")
    assert [(e["kind"], e["reason"]) for e in gone] == [("object", "duplicate")] and "o2" not in json.dumps(gone)


def test_a_delete_with_no_listed_reason_keeps_the_item_with_a_remark(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(delete=[{"id": "o2", "reason": "because"}, {"id": "nope", "reason": "duplicate"}]),
                                                      3: items(changed=False)})
    assert names(data) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]
    row = checked(err, 2)
    assert (row["deleted"], row["kept_refused"], row["delete_unknown"]) == ("0", "1", "1")
    assert any(e["reason"] == "delete_invalid" and e["kept"] == "1" for e in events(err, "HARNESS_ITEM_REMARK"))


def test_a_replacement_the_checks_drop_puts_the_earlier_item_back_and_both_remarks_stay(stand, capsys):
    lake, data, tmp = stand
    bad = obj("o2", "organization", "Brightwater Renamed", "words the note does not hold")
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(bad), 3: items(changed=False)})
    assert names(data) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]
    row = checked(err, 2)
    assert (row["replaced"], row["merged"], row["kept"], row["restored"], row["dropped"]) == ("1", "3", "3", "1", "1")
    remarks = [(e["reason"], e["kept"]) for e in events(err, "HARNESS_ITEM_REMARK")]
    assert ("quote_not_found", "0") in remarks and ("replacement_refused", "1") in remarks


def test_an_empty_change_set_is_unchanged_whatever_changed_says_and_pass_3_does_not_run(stand, capsys):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(changed=True)})
    assert [e["outcome"] for e in events(err, "HARNESS_PASS_ENDED")] == ["described", "unchanged"]
    assert names(data) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]


def test_a_new_id_written_twice_is_refused_the_second_time(stand, capsys):
    lake, data, tmp = stand
    one, two = obj("n1", "organization", "Alder Co", QUOTE), obj("n1", "organization", "Alder Two", QUOTE)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(one, two), 3: items(changed=False)})
    assert "Alder Co" in names(data) and "Alder Two" not in names(data)
    assert any(e["reason"] == "id_repeated" for e in events(err, "HARNESS_ITEM_REMARK"))


def test_the_merged_answer_is_written_to_the_bundle(stand, capsys):
    lake, data, tmp = stand
    bundles = tmp / "bundles"
    process(lake, data, capsys, tmp, {1: good(), 2: change(delete=[{"id": "o2", "reason": "not_stated"}]), 3: items(changed=False)}, "--bundle-dir", str(bundles))
    merged = json.loads((next(bundles.iterdir()) / "extract" / "2" / "merged.json").read_text())
    assert [i["id"] for i in merged["items"]] == ["o1", "l1"]


# ---- the review fixes -------------------------------------------------------------------------------------------------------------

def test_a_new_item_that_reuses_the_id_of_another_kind_never_replaces_it():
    merged = passes.merge_review(PREVIOUS, [{"id": "b", "kind": "link", "relation": "x"}, {"id": "c", "kind": "object", "name": "C2"}], [])
    assert [i["name"] for i in merged.items] == ["A", "B", "C2", "D", "E"]
    assert merged.kind_mismatch == 1 and merged.kept_refused == 1 and len(merged.replaced) == 1 and merged.added == 0
    assert [(r.item, r.reason, r.kept) for r in merged.remarks] == [("b", "replacement_kind_mismatch", True)]
    assert merged.carried + len(merged.replaced) + len(merged.deleted) + merged.kept_refused == len(PREVIOUS)


def test_the_kind_mismatch_is_logged_and_counted_through_a_pass(stand, capsys):
    lake, data, tmp = stand
    wrong = link("o2", "mentioned_in", "o1", "C-NOTE", QUOTE)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(wrong), 3: items(changed=False)})
    assert names(data) == ["Brightwater Ltd", "Kestrel Shelving Ltd"]
    assert checked(err, 2)["kind_mismatch"] == "1" and checked(err, 2)["kept_refused"] == "1"
    assert any(e["reason"] == "replacement_kind_mismatch" for e in events(err, "HARNESS_ITEM_REMARK"))


def test_changed_false_does_not_discard_a_non_empty_change_set(stand, capsys):
    lake, data, tmp = stand
    one = obj("n1", "organization", "Alder Co", QUOTE)
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(one, changed=False), 3: items(changed=False)})
    assert "Alder Co" in names(data)
    assert events(err, "HARNESS_CHANGED_DISAGREES")[0]["items"] == "1"


def test_items_that_depend_on_a_restored_item_come_back_without_a_dropped_remark(stand, capsys):
    lake, data, tmp = stand
    bad = obj("o1", "organization", "Kestrel Renamed", "words the note does not hold")
    code, out, err = process(lake, data, capsys, tmp, {1: good(), 2: change(bad), 3: items(changed=False)})
    row = checked(err, 2)
    assert (row["merged"], row["kept"], row["restored"], row["dropped"]) == ("3", "3", "1", "1")
    dropped = [e for e in events(err, "HARNESS_ITEM_REMARK") if e["pass"] == "2" and e["kept"] == "0"]
    assert [e["reason"] for e in dropped] == ["quote_not_found"]                 # the link l1 is not among the dropped: it came back
    assert (row["quotes_found"], row["quotes"]) == ("3", "3") or row["quotes"] == row["quotes_found"]
