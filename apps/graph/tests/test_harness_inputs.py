"""SPEC-096 part 2 and 4: the files of a pass, offline (the header draft, the label map and KNOWN.tsv, the bounds, the review files)."""

import json
from types import SimpleNamespace

import pytest

from kos_graph import registry
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.registry_view import ModelView
from kos_graph.harness import inputs, pins
from kos_graph.store import Store


def view():
    return ModelView(registry.load_with_base([]))


def fake_read(body):
    segment = SimpleNamespace(char_start=0, byte_lo=0, text=body)
    return SimpleNamespace(eligible=SimpleNamespace(text=body, segments=[segment]), header={"kind": "text"}, fragments=[], source=body.encode())


def index_with(tmp_path, names):
    store = Store.open(tmp_path / "store")
    index = ObjectIndex(store)
    with store.tx():
        ids = [index.add_object("organization", name, [], run=None).object_id for name in names]
    return store, index, ids


def test_the_label_map_numbers_every_other_object_on_from_the_highest_candidate_label(tmp_path):
    store, index, ids = index_with(tmp_path, ["Alpha Ltd", "Beta Ltd", "Gamma Ltd"])
    object_ids = ids
    base = {"K-0007": object_ids[0]}
    mapped = inputs.build_label_map(index, base, {}, None)
    assert mapped.base == {"K-0007"} and mapped.order[0] == "K-0007"
    assert [l for l in mapped.order if l not in mapped.base] == ["K-0008", "K-0009"]
    assert set(mapped.labels.values()) == set(object_ids) and mapped.total == 3
    again = inputs.build_label_map(index, base, {}, None)
    assert again.labels == mapped.labels                       # the same in every pass


def test_known_tsv_has_a_header_one_row_per_object_and_cuts_the_newest_first_past_the_bound(tmp_path, monkeypatch):
    store, index, ids = index_with(tmp_path, [f"Org {n:03d}" for n in range(30)])
    mapped = inputs.build_label_map(index, {}, {}, None)
    data, rows, cut = inputs.known_file(mapped, view())
    lines = data.decode().splitlines()
    assert lines[0] == "label\ttype\tname\taliases" and rows == 30 and cut == 0 and len(lines) == 31
    assert lines[1].split("\t")[0] == "K-0001" and lines[1].split("\t")[2] == "Org 000"
    monkeypatch.setattr(pins, "KNOWN_MAX_BYTES", 300)
    data, rows, cut = inputs.known_file(mapped, view())
    assert len(data) <= 300 and rows + cut == 30 and cut > 0
    kept = [l.split("\t")[2] for l in data.decode().splitlines()[1:]]
    assert kept[-1] == "Org 029"                                # the newest stay


def test_a_base_with_a_file_past_its_bound_is_refused_before_any_pass(tmp_path):
    store, index, ids = index_with(tmp_path, ["Alpha Ltd"])
    mapped = inputs.build_label_map(index, {}, {}, None)
    header = {"from": "none", "rows": []}
    base = inputs.build_base(fake_read("one paragraph"), header=header, registry="r", candidates="c", label_map=mapped, view=view(), candidate_count=0)
    assert set(base.files) == {inputs.SOURCE_FILE, inputs.FACTS_FILE, inputs.HEADER_FILE, inputs.REGISTRY_FILE, inputs.CANDIDATES_FILE, inputs.KNOWN_FILE}
    assert base.files[inputs.SOURCE_FILE] == b"one paragraph" and base.known_rows == 1 and base.header_from == "none"
    with pytest.raises(inputs.InputLimit):
        inputs.build_base(fake_read("x"), header=header, registry="r" * (pins.REGISTRY_MAX_BYTES + 1), candidates="c", label_map=mapped, view=view(),
                          candidate_count=0)


def test_review_files_add_previous_and_remarks_and_refuse_a_file_past_a_mebibyte(tmp_path):
    store, index, ids = index_with(tmp_path, ["Alpha Ltd"])
    mapped = inputs.build_label_map(index, {}, {}, None)
    base = inputs.build_base(fake_read("text"), header={"from": "none", "rows": []}, registry="r", candidates="c", label_map=mapped, view=view(),
                             candidate_count=0)
    files = inputs.review_files(base, {"items": []}, [])
    assert set(files) == {*base.files, inputs.PREVIOUS_FILE, inputs.REMARKS_FILE} and set(base.files) <= set(files)
    assert json.loads(files[inputs.PREVIOUS_FILE]) == {"items": []}
    with pytest.raises(inputs.InputLimit):
        inputs.review_files(base, {"items": ["x" * (pins.REVIEW_FILE_MAX_BYTES + 1)]}, [])


def test_the_bundle_digest_follows_the_content():
    one = inputs.bundle_digest({"a": b"1", "b": b"2"})
    assert one == inputs.bundle_digest({"b": b"2", "a": b"1"}) != inputs.bundle_digest({"a": b"1", "b": b"3"})


def test_the_header_file_is_cut_at_512_kib_with_the_rows_left_counted():
    rows = [{"id": f"b{n}", "kind": "summary_point", "statement": "s" * 2000} for n in range(400)]
    data, kept, cut = inputs.header_file({"from": "compact", "rows": rows, "recorded_meeting": None})
    assert len(data) <= pins.HEADER_MAX_BYTES and kept + cut == 400 and cut > 0
    assert json.loads(data)["rows"][0]["id"] == "b0"


def test_merged_ranges_and_the_listing():
    assert inputs.merged([(5, 9), (0, 3), (3, 4), (8, 12)]) == [[0, 4], [5, 12]]
    assert inputs.listing({"b": b"12", "a": b""}) == {"a": 0, "b": 2}


def test_an_object_the_notes_allowance_does_not_show_is_left_out_of_the_map_and_of_known_tsv(tmp_path):
    store, index, ids = index_with(tmp_path, ["Allowed Ltd", "Hidden Ltd"])

    class Allowance:
        def known(self, known):
            return None if known.name == "Hidden Ltd" else known
    mapped = inputs.build_label_map(index, {}, {}, Allowance())
    data, rows, cut = inputs.known_file(mapped, view())
    assert rows == 1 and b"Allowed Ltd" in data and b"Hidden Ltd" not in data and mapped.total == 1


def test_an_object_to_skip_gets_no_label_of_its_own(tmp_path):
    store, index, ids = index_with(tmp_path, ["Alpha Ltd", "Meeting Record"])
    mapped = inputs.build_label_map(index, {}, {}, None, skip={ids[1]})
    assert list(mapped.labels.values()) == [ids[0]]


def test_a_compact_header_the_reader_cannot_read_gives_no_rows_and_logs_a_fixed_reason(monkeypatch, capsys):
    def broken(*args):
        raise KeyError("name-like text that must not be logged")
    monkeypatch.setattr(inputs, "_compact_rows", broken)
    read = SimpleNamespace(header={"section_map_version": 4})     # SPEC-097: version 2 of `enrich_format_version` is the Harness format 2 now
    draft, origin = inputs.header_draft(read, b"", None, None, run="r1")
    assert origin == "none" and draft["rows"] == []
    err = capsys.readouterr().err
    assert "HARNESS_HEADER_NONE" in err and "reason=compact_reader_failed" in err and "name-like" not in err
