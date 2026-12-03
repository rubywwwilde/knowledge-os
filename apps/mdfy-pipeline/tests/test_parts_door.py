"""SPEC-076: the count of dropped part spans reaches NOTE_HEADER_WRITTEN through the real describe step.

`publish_text` hands the count on as an attribute of the dict it returns, so a copy of that dict before the
event would read 0 silently; test_parts.py calls the event function directly and cannot see that. Here parts
are added to the fields synthesis returns, as the long route will do, and `door_steps.describe` runs with the
module's scripted model answers. Invented data only; no model, no network.
"""

import copy

import pytest

import compact_note_reader as reader
from header_fact_cases import describe_text
from memory_os import door_steps

REAL_SYNTHESIS = door_steps.synthesize_text


def with_parts(make):
    def synthesize(*args, **kwargs):
        fields = REAL_SYNTHESIS(*args, **kwargs)
        make(fields)
        return fields
    return synthesize


def two_parts(neighbour):
    def make(fields):
        chapters = fields["chapters"]
        assert len(chapters) == 2
        second = copy.deepcopy(chapters[1]["evidence"])
        if neighbour:
            second += copy.deepcopy(chapters[0]["evidence"])  # a span of part one carried into part two
        fields["parts"] = [
            {"title": "Terms of the agreement", "summary": "Who gives what, by when.", "chapters": [1, 1],
             "evidence": copy.deepcopy(chapters[0]["evidence"])},
            {"title": "Limits and defaults", "chapters": [2, 2], "evidence": second},
        ]
    return make


def events_named(events, name):
    return [facts for block, facts in events if block == name]


@pytest.mark.parametrize("neighbour,dropped", [(False, 0), (True, 1)])
def test_describe_counts_dropped_part_spans(tmp_path, monkeypatch, neighbour, dropped):
    monkeypatch.setattr(door_steps, "synthesize_text", with_parts(two_parts(neighbour)))
    result, events, _ = describe_text(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("done", "described")
    (written,) = events_named(events, "NOTE_HEADER_WRITTEN")
    assert (written["family"], written["version"], written["parts"], written["part_spans_dropped"]) == (
        "compact", 6, 2, dropped)
    note = reader.read_note(result.note["markdown"])
    assert [part["id"] for part in note["parts"]] == ["p1", "p2"]
    assert "summary" not in note["parts"][1]


def test_describe_without_parts_reports_zero(tmp_path, monkeypatch):
    result, events, _ = describe_text(tmp_path, monkeypatch)
    assert result.outcome == "done"
    (written,) = events_named(events, "NOTE_HEADER_WRITTEN")
    assert (written["parts"], written["part_spans_dropped"]) == (0, 0)
    assert "parts" not in result.note["header"]


def bad_chapter_range(fields):
    fields["parts"] = [{"title": "Terms", "chapters": [1, 1], "evidence": fields["chapters"][0]["evidence"]},
                       {"title": "Limits", "chapters": [3, 3], "evidence": fields["chapters"][1]["evidence"]}]


def evidence_outside_part(fields):
    two_parts(False)(fields)
    fields["parts"][1]["evidence"] = copy.deepcopy(fields["chapters"][0]["evidence"])


def too_many_chapters(fields):
    fields["chapters"] = [copy.deepcopy(fields["chapters"][0]) for _ in range(2049)]


@pytest.mark.parametrize("make,reason", [
    (bad_chapter_range, "section_map_invalid"),
    (evidence_outside_part, "section_map_invalid"),
    (lambda fields: fields.update(parts=None), "section_map_invalid"),
    (too_many_chapters, "section_map_limit"),
])
def test_describe_refuses_bad_parts(tmp_path, monkeypatch, make, reason):
    monkeypatch.setattr(door_steps, "synthesize_text", with_parts(make))
    result, events, _ = describe_text(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("failed", reason)
    (failed,) = events_named(events, "DESCRIPTION_FAILED")
    assert failed["reason"] == reason
    assert not events_named(events, "NOTE_HEADER_WRITTEN")
