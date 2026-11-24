"""Reading base, version-1 and version-2 speech notes back, and refusing every inconsistency."""

import re

import json
from types import SimpleNamespace

import pytest

from memory_os.compact_index import checked_record, guide_records
from memory_os.compact_wire import literal
from memory_os.speech.guide_wire import read_note
from memory_os.speech.timecodes import derive
from memory_os.speech.timeline import SpeechWireError, build_base, build_enriched, read_base

DIGEST = "c" * 64
INVALID = "media_timeline_invalid"


def render(kind, display):
    """The visible text of a row from its values, as the writer prints them (a string is a statement)."""
    display = {"statement": display} if isinstance(display, str) else display
    if "title" in display:
        parts = [literal(display["title"]), literal(display["description"])]
        if "keywords" in display:
            parts.append("; ".join(map(literal, display["keywords"])))
        return " \u00b7 ".join(parts)
    head = literal(display["statement"])
    parts = [f"**{kind}** {head}" if kind else head]
    parts += [f"{field.title()}={literal(value)}" for field, value in display.items() if field != "statement"]
    return " \u00b7 ".join(parts)


def compose(segments, spans, rows, *, version=2, duration=7_200_000):
    """A note built by hand: rows are `(row_id, kind, text, bindings)`; spans `(ordinal, lo, hi)`."""
    meta = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": duration}
    header, visible, timed = read_base(base := build_base(DIGEST, 9, meta, segments))
    assert base
    timeline = [(s.start_ms, s.end_ms) for s in timed]
    ordinal_of = {number: span[0] for number, span in enumerate(spans, 1)}
    guide, index = ["<!--mdfy-speech-guide-->\n\n"], [checked_record(["span", n, *span])
                                                        for n, span in enumerate(spans, 1)]
    for heading, prefix in (("Brief", "b"), ("Contents", "t"), ("Outcomes", "o")):
        group = [row for row in rows if row[0].startswith(prefix)]
        if not group:
            continue
        guide.append(f"## {heading}\n\n")
        for row_id, kind, text, bindings in group:
            flat = {name: [i for item in ids for i in item] if name == "keywords" else ids
                    for name, ids in bindings.items()}
            if version == 1:
                links = " ".join(f"[§{o}](#speech-s{o})" for o in sorted({ordinal_of[i] for v in flat.values()
                                                                          for i in v}))
            else:
                links = derive(bindings, ordinal_of, timeline, outcome=prefix == "o")[1]
            guide.append(f"- {render(kind, text)} {links} <!--mdfy-speech-{row_id}-->\n")
            index.extend(guide_records(row_id, kind, bindings))
        guide.append("\n")
    guide.append("<!--mdfy-speech-guide-end-->\n\n")
    return build_enriched(header, visible, timed, {}, "".join(guide), index, version)


def segments_of(count, spacing, length=1_000):
    return [(n * spacing, n * spacing + length, f"Fiction line {n}") for n in range(count)]


def small(version=2):
    """Five segments a minute apart with a typed Brief row, a Contents row and two outcomes."""
    segments = segments_of(5, 60_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, 6)]
    rows = [
        ("b1", "action", "We will build the pier", {"statement": [1, 5]}),
        ("b2", None, "The harbor has a tide", {"statement": [3]}),
        ("t1", None, {"title": "Harbor topic", "description": "About the harbor", "keywords": ["tide"]}, {"title": [2], "description": [2, 3], "keywords": [[4]]}),
        ("o1", "action", {"statement": "Build the pier", "actor": "Mo", "due": "Friday"}, {"statement": [1], "actor": [2], "due": [5]}),
        ("o2", "proposal", "Add a quay", {"statement": [3, 4]}),
    ]
    if version == 1:
        rows[0] = ("b1", None, "We will build the pier", {"statement": [1, 5]})
    return compose(segments, spans, rows, version=version)


def test_a_version_2_note_is_read_back_with_its_rows_and_selections():
    note = read_note(small(), expected_digest=DIGEST)
    assert note.version == 2 and len(note.segments) == 5 and len(note.spans) == 5
    assert [(row.row_id, row.kind) for row in note.rows] == [
        ("b1", "action"), ("b2", None), ("t1", None), ("o1", "action"), ("o2", "proposal")]
    first = note.rows[0]
    assert first.links == "[0:00:00–0:00:01](#speech-s1) [0:04:00–0:04:01](#speech-s5)"
    assert first.reached == (1, 5) and [p.first for p in first.selection.shown] == [1, 5]
    # The Contents row shows only its description passages (a tie, then the latest), not segment 4.
    assert note.rows[2].reached == (2, 3, 4)
    assert [p.first for p in note.rows[2].selection.shown] == [2, 3]


def test_a_version_1_note_and_a_base_note_are_still_read_as_before():
    note = read_note(small(version=1))
    assert note.version == 1
    assert note.rows[0].links == "[§1](#speech-s1) [§5](#speech-s5)"
    assert all(row.selection is None for row in note.rows)
    meta = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": 400_000}
    base = build_base(DIGEST, 9, meta, segments_of(3, 60_000))
    note = read_note(base, expected_digest=DIGEST)
    assert note.version == 0 and note.rows == () and len(note.segments) == 3


@pytest.mark.parametrize(("change", "why"), [
    (lambda text: text.replace("[0:04:00–0:04:01](#speech-s5)", "", 1).replace("s1) \n", "s1)\n"),
     "a timecode dropped"),
    (lambda text: text.replace("[0:04:00–0:04:01]", "[0:04:01–0:04:01]", 1), "a label shifted by one second"),
    (lambda text: text.replace("[0:04:00–0:04:01](#speech-s5)", "[0:04:00–0:04:01](#speech-s4)", 1),
     "a target segment changed"),
    (lambda text: text.replace("**action** We will build", "**proposal** We will build", 1), "a kind prefix changed"),
    (lambda text: text.replace('["guide","b1","action"', '["guide","b1","goal"', 1), "a record kind changed"),
    (lambda text: text.replace('["guide","b1","action",{"statement":[1,5]}]',
                               '["guide","b1","action",{"statement":[1]}]', 1), "a span removed from a record"),
    (lambda text: text.replace("speech_guide_version: 2", "speech_guide_version: 4"), "an unknown version"),
    (lambda text: text.replace("Fiction line 3", "Fiction line X", 1), "transcript text altered"),
    (lambda text: text.replace('["span",5,5,0,14]\n', "", 1), "a span record missing"),
    (lambda text: text.replace("## Outcomes", "## Contents", 1), "a heading changed"),
])
def test_every_mutation_of_a_version_2_note_is_refused(change, why):
    original = small()
    assert read_note(original)
    mutated = change(original)
    assert mutated != original, why
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(mutated)


def test_a_typed_brief_kind_without_a_matching_outcome_is_refused():
    segments = segments_of(5, 60_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, 6)]
    rows = [("b1", "action", "We will build the pier", {"statement": [1]}),
            ("t1", None, {"title": "Harbor topic", "description": "Words"}, {"title": [2], "description": [3]}),
            ("o1", "action", "Build the quay", {"statement": [4, 5]})]
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(compose(segments, spans, rows))
    rows[0] = ("b1", None, "We will build the pier", {"statement": [1]})
    rows.append(("o2", "proposal", "Another", {"statement": [1]}))
    assert read_note(compose(segments, spans, rows))


def test_a_version_2_header_over_version_1_links_and_the_reverse_are_refused():
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(small(version=1).replace("speech_guide_version: 1", "speech_guide_version: 2"))
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(small(version=2).replace("speech_guide_version: 2", "speech_guide_version: 1"))


def test_a_version_1_brief_row_may_not_carry_a_kind():
    segments = segments_of(3, 60_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, 4)]
    rows = [("b1", "action", "We will build the pier", {"statement": [1]}),
            ("t1", None, {"title": "Harbor topic", "description": "Words"}, {"title": [2], "description": [3]}),
            ("o1", "action", "Build the pier", {"statement": [1]})]
    assert read_note(compose(segments, spans, rows, version=2))
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(compose(segments, spans, rows, version=1))


def test_a_long_row_joins_its_continuation_lines_and_every_span_stays_in_the_index():
    count = 600
    segments = segments_of(count, 10_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, count + 1)]
    rows = [
        ("b1", None, "A very long account", {"statement": list(range(1, 601))}),
        ("t1", None, {"title": "Long topic", "description": "Words", "keywords": ["one", "two"]},
         {"title": [1], "description": list(range(2, 22)),
          "keywords": [list(range(22, 301)), list(range(301, 601))]}),
        ("o1", "action", {"statement": "A task", "actor": "Mo"}, {"statement": [1, 2], "actor": [3]}),
    ]
    markdown = compose(segments, spans, rows)
    assert markdown.count('["guide\\u002dmore",') >= 4
    note = read_note(markdown)
    first, topic, task = note.rows
    assert first.bindings["statement"] == list(range(1, 601))
    assert topic.bindings["keywords"] == [list(range(22, 301)), list(range(301, 601))]
    assert len(note.spans) == count
    # 600 statement spans reach segments in passages of at most 120 s: only the first and the last are shown.
    assert len(first.selection.passages) > 3 and len(first.selection.shown) == 2  # earliest tie, latest
    assert len(topic.selection.reached) == 600 and len(topic.selection.shown) == 2
    assert len(task.selection.shown) == 1
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(re.sub(r'\["guide\\u002dmore","b1","statement",null,\[', '["guide\\\\u002dmore","b1","statement",null,[0,',
                         markdown, count=1))


def duplicate_note(group, *, same):
    """Six segments; two rows of `group` (identical when `same`, else the second says other words)."""
    segments = segments_of(6, 60_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, 7)]
    brief = [("b1", None, "Plain remark", {"statement": [1]})]
    topics = [("t1", None, {"title": "Harbor topic", "description": "Words"}, {"title": [2], "description": [3]})]
    outcomes = [("o1", "goal", {"statement": "Reach it"}, {"statement": [4, 5, 6]})]
    rows = {"b": brief, "t": topics, "o": outcomes}
    first = rows[group][0]
    second = list(first)
    second[0] = f"{group}2"
    if not same:
        second[2] = ("Another" if group == "b" else {**second[2], "description": "Other"} if group == "t"
                     else {"statement": "Another"})
    rows[group] = [first, tuple(second)]
    return compose(segments, spans, [*rows["b"], *rows["t"], *rows["o"]])


@pytest.mark.parametrize("group", ["b", "t", "o"])
def test_two_identical_rows_of_a_group_are_refused_and_rows_that_differ_are_not(group):
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(duplicate_note(group, same=True))
    assert len(read_note(duplicate_note(group, same=False)).rows) == 4


def test_a_row_that_differs_only_by_kind_or_by_one_span_id_is_not_a_duplicate():
    segments = segments_of(6, 60_000)
    spans = [(n, 0, len(segments[n - 1][2])) for n in range(1, 7)]
    rows = [("o1", "goal", {"statement": "Reach it"}, {"statement": [4, 5]}),
            ("o2", "proposal", {"statement": "Reach it"}, {"statement": [4, 5]}),
            ("o3", "goal", {"statement": "Reach it"}, {"statement": [4, 6]}),
            ("b1", None, "Plain remark", {"statement": [1, 2, 3]}),
            ("t1", None, {"title": "Harbor topic", "description": "Words"}, {"title": [1], "description": [2]})]
    assert len(read_note(compose(segments, spans, rows)).rows) == 5


def test_a_record_line_over_2048_bytes_is_refused_before_it_is_parsed(monkeypatch):
    from memory_os.speech import guide_wire

    markdown = small()
    long_line = '["guide","b2",null,{"statement":[3]}]' + " " * 2100
    mutated = markdown.replace('["guide","b2",null,{"statement":[3]}]', long_line, 1)
    assert mutated != markdown

    def boom(*args):
        raise AssertionError("parsed an oversize line")

    monkeypatch.setattr(guide_wire, "json", SimpleNamespace(loads=boom, dumps=json.dumps))
    with pytest.raises(SpeechWireError, match=INVALID):
        read_note(mutated)


@pytest.mark.parametrize("line", ["[" * 1500 + "]" * 1500, "[" * 2000, '{"a":' * 400, "\x00", "null", "[[[[]]]]"])
def test_a_malformed_record_line_never_leaves_as_another_error(line):
    markdown = small()
    for target in ('["span",1,1,0,14]', '["guide","b1","action",{"statement":[1,5]}]'):
        assert target in markdown
        with pytest.raises(SpeechWireError, match=INVALID):
            read_note(markdown.replace(target, line, 1))


@pytest.mark.parametrize("cut", [0, 10, 200, 600, 1500])
def test_a_truncated_or_garbled_note_is_refused_with_the_one_reason(cut):
    markdown = small()
    for broken in (markdown[:cut], markdown[:cut] + "\x00" * 5, markdown.replace("---\n", "---\n[[[[", 1)):
        with pytest.raises(SpeechWireError, match=INVALID):
            read_note(broken)
