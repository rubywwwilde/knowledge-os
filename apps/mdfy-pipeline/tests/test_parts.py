"""SPEC-076: a long text's note carries its parts in the header, a Contents tree and part records in the index.

Model-free: notes are written by the writer from scripted fields (`parts_cases.py`) and edited by hand for the
malformed ones. Invented data only."""

import copy
import json
import re

import pytest

import compact_note_reader as reader
import parts_cases as pc
from memory_os import header_items
from memory_os.section_windows import SectionMapError
from memory_os.text_guide import publish_text
from test_note_header import read_both

PPTX = pc.FIXTURES / "pptx_v6" / "parts.md"
TEXT = pc.FIXTURES / "text_v6" / "parts.md"


def _read(markdown):
    return reader.read_note(markdown)


@pytest.fixture(scope="module")
def small_pptx():
    return pc.small("pptx")


@pytest.fixture(scope="module")
def long_note():
    events = []
    case, fields, header, markdown = pc.long_note(trace=lambda *args, **facts: events.append((args[1], facts)))
    header_items.written_event(lambda *args, **facts: events.append((args[1], facts)), "compact", 6, header, markdown, 0)
    return case, fields, header, markdown, events


# --- AC-1: the writer renders the parts -----------------------------------------------------------------------------

@pytest.mark.parametrize("name,kind", pc.GOLDENS.items())
def test_the_small_goldens_are_what_the_writer_writes(name, kind):
    case, fields = pc.small(kind)
    assert pc.write(case, fields)[2] == (pc.FIXTURES / name).read_text(encoding="utf-8")


def test_the_small_golden_has_the_header_the_contents_tree_and_the_part_records(small_pptx):
    markdown = PPTX.read_text(encoding="utf-8")
    note = _read(markdown)
    header = note["header"]
    keys = [key for key in header if key in header_items.ITEM_KEYS]
    assert keys == ["summary_points", "topics", "parts"]
    assert [part["id"] for part in header["parts"]] == ["p1", "p2", "p3"]
    assert [list(topic)[:2] for topic in header["topics"]] == [["id", "part"]] * 9
    assert [topic["part"] for topic in header["topics"]] == ["p1"] * 4 + ["p2"] + ["p3"] * 4
    # The part of one fragment has one anchor and no summary; its record binds the title only.
    assert header["parts"][1] == {"id": "p2", "title": 'Berth "A" rules 2', "anchors": ["mdfy-v3-0-f5"]}
    assert header["parts"][0]["anchors"] == ["mdfy-v3-0-f1", "mdfy-v3-0-f4"]
    parts = [entry for entry in note["guide"] if entry["id"][0] == "p"]
    assert [(entry["id"], entry["kind"], entry["links"], entry["indent"], list(entry["fields"])) for entry in parts] == [
        ("p1", None, [1, 4], False, ["title", "summary"]), ("p2", None, [5], False, ["title"]),
        ("p3", None, [6, 9], False, ["title", "summary"])]
    assert [list(entry["evidence"]) for entry in parts] == [["title", "summary"], ["title"], ["title", "summary"]]
    assert note["guide"][-4]["id"] == "t9" and note["parts"] == header["parts"]
    assert [entry.get("part") for entry in note["guide"] if entry["id"][0] == "t"] == [t["part"] for t in header["topics"]]
    contents = markdown.split("## Contents\n\n")[1].split("\n\n<!--", 1)[0].split("\n")
    assert [line.startswith("  - ") for line in contents] == [False, True, True, True, True, False, True, False,
                                                              True, True, True, True]


def test_the_header_is_read_alike_by_both_parsers_and_has_no_part_key_without_parts():
    for path in (PPTX, TEXT):
        one, two = read_both(path.read_text(encoding="utf-8"))
        assert one == two and one["parts"][0]["id"] == "p1"
    case, fields = pc.small("pptx")
    del fields["parts"]
    note = pc.write(case, fields)[2]
    assert "parts" not in note.split("\n---\n\n")[0] and "part:" not in note and "\n  - " not in note
    assert "parts" not in _read(note) and all("part" not in entry for entry in _read(note)["guide"])


def test_the_long_note_has_65_parts_over_600_topics_in_order(long_note):
    case, fields, header, markdown, events = long_note
    assert [p["id"] for p in header["parts"]] == [f"p{n}" for n in range(1, 66)]
    assert [t["id"] for t in header["topics"]] == [f"t{n}" for n in range(1, 601)]
    note = _read(markdown)
    assert len(note["parts"]) == 65 and len([e for e in note["guide"] if e["id"][0] == "p"]) == 65
    one, two = read_both(markdown)
    assert one == two
    written = next(facts for name, facts in events if name == "NOTE_HEADER_WRITTEN")
    assert (written["family"], written["version"], written["topics"], written["parts"],
            written["part_spans_dropped"]) == ("compact", 6, 600, 65, 0)
    # The long route's shape: `evidence` alone binds the title and the summary, all spans inside the part.
    for entry in (e for e in note["guide"] if e["id"][0] == "p"):
        low, high = entry["links"][0], entry["links"][-1]
        assert all(low <= note["spans"][i]["fragment"] <= high for ids in entry["evidence"].values() for i in ids)
        if "summary" in entry["fields"]:
            assert entry["evidence"]["summary"] == entry["evidence"]["title"]


def test_a_span_in_a_neighbouring_part_is_dropped_counted_and_the_note_is_published(small_pptx):
    case, fields = copy.deepcopy(small_pptx[0]), copy.deepcopy(small_pptx[1])
    fields["parts"][1]["evidence"].append(case.quote(2))   # a line of part one, carried in by an overlapping window
    events = []
    header, marked, markdown = pc.write(case, fields, lambda *args, **facts: events.append((args[1], facts)))
    header_items.written_event(lambda *args, **facts: events.append((args[1], facts)), "compact", 6, header, markdown, 0)
    written = next(facts for name, facts in events if name == "NOTE_HEADER_WRITTEN")
    assert written["part_spans_dropped"] == 1 and written["parts"] == 3 and header.part_spans_dropped == 1
    assert markdown == PPTX.read_text(encoding="utf-8")   # the dropped span leaves no trace in the note
    _read(markdown)


def test_title_and_summary_evidence_bind_separately_when_given(small_pptx):
    case, fields = copy.deepcopy(small_pptx[0]), copy.deepcopy(small_pptx[1])
    part = fields["parts"][0]
    part["title_evidence"], part["summary_evidence"] = [case.quote(1)], [case.quote(2)]
    note = _read(pc.write(case, fields)[2])
    entry = next(e for e in note["guide"] if e["id"] == "p1")
    assert [note["spans"][i]["fragment"] for i in entry["evidence"]["title"]] == [1]
    assert [note["spans"][i]["fragment"] for i in entry["evidence"]["summary"]] == [2]


def test_a_note_without_parts_reports_parts_zero_and_nothing_dropped():
    case, fields = pc.small("pptx")
    del fields["parts"]
    events = []
    header, _, markdown = pc.write(case, fields)
    header_items.written_event(lambda *args, **facts: events.append(facts), "compact", 6, header, markdown, 0)
    assert events[0]["parts"] == 0 and events[0]["part_spans_dropped"] == 0 and "parts" not in header


# --- AC-3: the writer refuses what it cannot render -----------------------------------------------------------------

def _refused(mutate, reason="section_map_invalid", kind="pptx"):
    case, fields = pc.small(kind)
    mutate(case, fields)
    with pytest.raises(SectionMapError) as caught:
        publish_text(case.body, case.spans, case.fragments, {}, fields, None, kind=case.kind)
    assert caught.value.reason == reason


def _set(key, value):
    return lambda case, fields: fields.__setitem__(key, value)


def _part(number, **changes):
    def mutate(case, fields):
        for key, value in changes.items():
            if value is KeyError:
                fields["parts"][number].pop(key)
            else:
                fields["parts"][number][key] = value
    return mutate


@pytest.mark.parametrize("name,mutate", {
    "none": _set("parts", None),
    "not a list": _set("parts", {"title": "x"}),
    "empty": _set("parts", []),
    "a part with no chapters": _part(1, chapters=[]),
    "a part without the key": _part(1, chapters=KeyError),
    "skips a chapter": _part(1, chapters=[6, 6]),
    "overlaps": _part(1, chapters=[4, 5]),
    "runs backwards": _part(1, chapters=[5, 4]),
    "stops short": _part(2, chapters=[6, 8]),
    "runs past the last chapter": _part(2, chapters=[6, 10]),
    "positions as text": _part(0, chapters=["1", "4"]),
    "evidence that does not resolve": _part(0, evidence=[{"fragment_id": "f1", "source": "native", "quote": "no",
                                                         "start_byte": 0, "end_byte": 2}]),
    "evidence of an unknown fragment": _part(0, evidence=[{"fragment_id": "f99", "source": "native", "quote": "x",
                                                          "start_byte": 0, "end_byte": 1}]),
    "no evidence": _part(0, evidence=[]),
    "evidence missing": _part(0, evidence=KeyError),
    "title missing": _part(0, title=KeyError),
    "title empty": _part(0, title=""),
    "title not a string": _part(0, title=7),
    "summary empty": _part(0, summary=""),
    "summary not a string": _part(0, summary=["x"]),
    "summary null": _part(0, summary=None),
    "title with a control character": _part(0, title="a\u0007b"),
}.items())
def test_the_writer_refuses_parts_it_cannot_render(name, mutate):
    _refused(mutate)


def test_every_span_outside_its_part_leaves_a_field_empty():
    def outside(case, fields):
        fields["parts"][1]["evidence"] = [case.quote(1)]
    _refused(outside)


def test_a_field_with_only_outside_spans_refuses_even_when_the_other_field_has_inside_ones():
    def outside(case, fields):
        fields["parts"][0]["title_evidence"] = [case.quote(9)]
    _refused(outside)


def test_parts_whose_fragment_ranges_overlap_are_refused():
    def overlapping(case, fields):
        # A chapter of the first part cites a fragment after the first fragment of the second part.
        fields["chapters"][3]["evidence"] = [case.quote(6)]
    _refused(overlapping)


def test_more_than_2048_topics_fail_with_the_limit():
    case, fields = pc.small("text")
    fields["chapters"] = fields["chapters"] * 228   # 2,052
    del fields["parts"]
    with pytest.raises(SectionMapError) as caught:
        publish_text(case.body, case.spans, case.fragments, {}, fields, None)
    assert caught.value.reason == "section_map_limit"


# --- AC-4: the compact reader ---------------------------------------------------------------------------------------

def _index_lines(markdown):
    lines = markdown.split("\n")
    start = next(n for n, line in enumerate(lines) if line.endswith("-index"))
    return lines, start + 1, len(lines) - 2


def _edit_record(markdown, ident, change):
    lines, first, stop = _index_lines(markdown)
    for n in range(first, stop):
        row = json.loads(lines[n])
        if row[0] == "guide" and row[1] == ident:
            result = change(row)
            lines[n:n + 1] = [] if result is None else [reader.encode(result)]
            break
    else:
        raise AssertionError(ident)
    return "\n".join(lines)


def _swap(markdown, one, two):
    lines, first, stop = _index_lines(markdown)
    at = {json.loads(lines[n])[1]: n for n in range(first, stop) if json.loads(lines[n])[0] == "guide"}
    lines[at[one]], lines[at[two]] = lines[at[two]], lines[at[one]]
    return "\n".join(lines)


def _replace(markdown, old, new, count=1):
    assert markdown.count(old) >= 1, old
    return markdown.replace(old, new, count)


def _span_in(markdown, fragment):
    note = _read(markdown)
    return next(i for i, span in note["spans"].items() if span["fragment"] == fragment)


def _without_parts():
    case, fields = pc.small("pptx")
    del fields["parts"]
    return pc.write(case, fields)[2]


GOLD = PPTX.read_text(encoding="utf-8")
T1 = "{id: t1, part: p1, "
P1 = "{id: p1, title: 'Night [watch] crew 1', summary: What part 1 covers., anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}"
P1_ROW = "- Night &#91;watch&#93; crew 1 [§1](#mdfy-v3-0-f1) [§4](#mdfy-v3-0-f4) <!--mdfy-v3-0-p1-->"
P2_ROW = '- Berth &#34;A&#34; rules 2 [§5](#mdfy-v3-0-f5) <!--mdfy-v3-0-p2-->'
MALFORMED = {
    "a topic without part while parts is present": _replace(GOLD, T1, "{id: t1, "),
    "a topic with part in a note without parts": _replace(_without_parts(), "{id: t1, ", T1),
    "a topic part naming no part": _replace(GOLD, T1, "{id: t1, part: p9, "),
    "part ids p1 and p3": _replace(GOLD, "{id: p2,", "{id: p3,"),
    "a duplicate part id": _replace(GOLD, "{id: p2,", "{id: p1,"),
    "a part with an extra key": _replace(GOLD, P1, P1.replace("anchors:", "extra: x, anchors:")),
    "a part with keys out of order": _replace(GOLD, "title: 'Night [watch] crew 1', summary: What part 1 covers.",
                                              "summary: What part 1 covers., title: 'Night [watch] crew 1'"),
    "a part anchor inside": _replace(GOLD, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}", "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f3]}"),
    "a part anchor past": _replace(GOLD, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}", "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f5]}"),
    "a part anchor repeated": _replace(GOLD, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}", "anchors: [mdfy-v3-0-f4, mdfy-v3-0-f4]}"),
    "a part anchor in descending order": _replace(GOLD, "anchors: [mdfy-v3-0-f1, mdfy-v3-0-f4]}", "anchors: [mdfy-v3-0-f4, mdfy-v3-0-f1]}"),
    "parts overlapping": _replace(GOLD, "{id: p2, title: Berth \"A\" rules 2, anchors: [mdfy-v3-0-f5]}",
                                  "{id: p2, title: Berth \"A\" rules 2, anchors: [mdfy-v3-0-f4]}"),
    "a part with no topic": _replace(GOLD, "{id: t5, part: p2, ", "{id: t5, part: p3, "),
    "a topic of p1 after a topic of p2": _replace(_replace(GOLD, "{id: t4, part: p1, ", "{id: t4, part: p2, "),
                                                  "{id: t5, part: p2, ", "{id: t5, part: p1, "),
    "a topic row not indented": _replace(GOLD, "\n  - Tides", "\n- Tides"),
    "an indented row in a note without parts": _replace(_without_parts(), "\n- Quay &#38;", "\n  - Quay &#38;"),
    "a part row in a note without parts": _replace(_without_parts(), "## Contents\n\n", "## Contents\n\n" + P1_ROW + "\n"),
    "a part row whose title differs": _replace(GOLD, P1_ROW, P1_ROW.replace("Night &#91;watch&#93; crew 1", "Night crew 1")),
    "a part row whose links differ": _replace(GOLD, P1_ROW, P1_ROW.replace(" [§4](#mdfy-v3-0-f4)", "")),
    "a part row missing": _replace(GOLD, P2_ROW + "\n", ""),
    "a part record missing": _edit_record(GOLD, "p2", lambda row: None),
    "part records out of header order": _swap(GOLD, "p1", "p2"),
    "a part record with title unbound": _edit_record(GOLD, "p1", lambda row: [*row[:3], {"summary": row[3]["summary"]}]),
    "a part record with a span outside the part": _edit_record(
        GOLD, "p1", lambda row: [*row[:3], {"title": [_span_in(GOLD, 5)], "summary": row[3]["summary"]}]),
    "summary bound but absent from the header": _edit_record(
        GOLD, "p2", lambda row: [*row[:3], {**row[3], "summary": row[3]["title"]}]),
    "summary in the header but not bound": _edit_record(GOLD, "p1", lambda row: [*row[:3], {"title": row[3]["title"]}]),
    "a summary field in a topic record": _edit_record(GOLD, "t1", lambda row: [*row[:3], {**row[3], "summary": [1]}]),
    "a part record with spans in an earlier part": _edit_record(GOLD, "p3", lambda row: [*row[:3], {"title": [_span_in(GOLD, 2)],
                                                                                               "summary": row[3]["summary"]}]),
}


def test_the_reader_accepts_the_goldens_and_the_note_without_parts():
    _read(GOLD)
    _read(TEXT.read_text(encoding="utf-8"))
    note = _read(_without_parts())
    assert "parts" not in note and not any(e["id"][0] == "p" for e in note["guide"])


@pytest.mark.parametrize("name", sorted(MALFORMED))
def test_the_reader_refuses_every_malformed_tree(name):
    assert MALFORMED[name] != GOLD or name == "a topic with part in a note without parts"
    with pytest.raises(ValueError) as caught:
        _read(MALFORMED[name])
    assert str(caught.value)


def test_the_refusal_reasons_are_stable():
    reasons = {}
    for name, markdown in MALFORMED.items():
        try:
            _read(markdown)
        except ValueError as error:
            reasons[name] = str(error.__cause__ or error)
    assert reasons == json.loads((pc.FIXTURES / "parts_refusals.json").read_text(encoding="utf-8"))
