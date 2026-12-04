"""Golden version-3 notes (and the controlled editorial pass, below): the writer reproduces these exact bytes and the reader accepts them.

The files in `tests/fixtures/speech_v3/` are meant for the host's tests too, so both languages are
pinned to one set of bytes; the version-2 files of `tests/fixtures/speech_v2/` are the earlier writer's bytes and every reader still reads them. The timecodes below are written by hand from the recordings' times in
`speech_golden_cases.py` (a segment N starts at the given second and lasts 4 s; a label is the
floor of its first segment's start and the ceil of its last segment's end) and are not computed by
the code under test.
"""

import hashlib
import json
import re
import string
from pathlib import Path
from time import monotonic

import pytest
import yaml

import speech_note_reader
from memory_os import door_steps, text_synthesis
from memory_os.description import TYPE_SCHEMA
from memory_os.speech import guide
from memory_os.speech.brief import caps
from memory_os.speech.guide_wire import SpeechWireError, read_note
from memory_os.speech.timeline import build_base, read_base
from memory_os.text_fragments import FRAGMENT_SCHEMA
from speech_golden_cases import CASES, DURATION, FIXTURES, V2, V3, build, head, recording
from speech_guide_harness import CATALOG, chapter, final_answer, outcome, refs_for, roles, run

D = "–"

# case -> row -> the visible timecodes, hand-written
EXPECTED = {
    # b1: two passages (a tie: the earlier, then the latest). t1: three single passages, the earlier
    # and the latest of a tie.
    "brief_untyped": {
        "b1": f"[0:00:00{D}0:00:04](#speech-s1) [0:03:00{D}0:03:04](#speech-s4)",
        "b2": f"[0:02:00{D}0:02:04](#speech-s3)",
        "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:04:00{D}0:04:04](#speech-s5)",
    },
    # b1 is typed (matches o1); b2's proposal has no outcome, so its kind is dropped.
    "brief_typed": {
        "b1": f"[0:01:00{D}0:01:04](#speech-s2)",
        "b2": f"[0:03:00{D}0:03:04](#speech-s4)",
        "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:04:00{D}0:04:04](#speech-s5)",
        "o1": f"[0:01:00{D}0:01:04](#speech-s2)",
    },
    # t1: s1; s2 and s3 together (ten seconds apart); s4 much later. The heaviest, the latest and the
    # earliest are shown: all three.
    "contents_later_return": {
        "b1": f"[0:00:00{D}0:00:04](#speech-s1)",
        "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:10:00{D}0:10:14](#speech-s2) [0:30:00{D}0:30:04](#speech-s4)",
    },
    # o1: the statement in s1, the actor in s2, the due phrase in s3: three passages.
    "outcome_qualifiers": {
        "b1": f"[0:00:00{D}0:00:04](#speech-s1)",
        "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:05:00{D}0:05:04](#speech-s4)",
        "o1": f"[0:00:00{D}0:00:04](#speech-s1) [0:01:40{D}0:01:44](#speech-s2) [0:03:20{D}0:03:24](#speech-s3)",
    },
    # One topic at s1, at s2 to s4 (the heaviest) and at s5: three timecodes in a Brief, a Contents
    # and an Outcome row; o1 cites s2 and s3 only.
    "three_timecodes": {
        "b1": f"[0:00:00{D}0:00:04](#speech-s1) [0:05:00{D}0:05:14](#speech-s2) [0:25:00{D}0:25:04](#speech-s5)",
        "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:05:00{D}0:05:14](#speech-s2) [0:25:00{D}0:25:04](#speech-s5)",
        "o1": f"[0:05:00{D}0:05:09](#speech-s2)",
    },
    # b1 reaches s89 to s600 every ten seconds: passages of twelve segments (the first s89 to s100, the
    # last s593 to s600 with eight), all but the last equally heavy, so the earliest and the latest.
    # t1 reaches s1 to s88 the same way: first s1 to s12, last s85 to s88.
    "guide_more": {
        "b1": f"[0:14:40{D}0:16:34](#speech-s89) [1:38:40{D}1:39:54](#speech-s593)",
        "t1": f"[0:00:00{D}0:01:54](#speech-s1) [0:14:00{D}0:14:34](#speech-s85)",
    },
}
# Version 3, with fact rows: s2 and s3 are one passage (the value "45 seconds" lies in both).
FACTS_ALL = {
    "b1": f"[0:00:00{D}0:00:04](#speech-s1)",
    "k1": f"[0:00:00{D}0:00:04](#speech-s1)",
    "t1": f"[0:00:00{D}0:00:04](#speech-s1) [0:03:00{D}0:03:04](#speech-s5)",
    "k2": f"[0:00:00{D}0:00:04](#speech-s1)",
    "k3": f"[0:01:00{D}0:01:08](#speech-s2)",
    "k4": f"[0:02:00{D}0:02:04](#speech-s4)",
    "k5": f"[0:02:00{D}0:02:04](#speech-s4)",
    "k6": f"[0:03:00{D}0:03:04](#speech-s5)",
    "k7": f"[0:03:00{D}0:03:04](#speech-s5)",
}
EXPECTED["facts_all"] = FACTS_ALL


def shown(text):
    rows = {}
    for line in text.splitlines():
        match = re.fullmatch(r" *- .*?((?:\[[^\]]*\]\(#speech-s[0-9]+\) ?)+) <!--mdfy-speech-([btok][0-9]+)-->", line)
        if match:
            rows[match[2]] = match[1]
    return rows


def test_there_is_a_golden_note_for_every_case_and_no_other():
    skipped = {"meeting_editorial", "keywords_escaped"}
    assert sorted(CASES) == sorted(EXPECTED) == sorted(path.stem for path in FIXTURES.glob("*.md") if path.stem not in skipped)
    assert sorted(CASES) == sorted(path.stem for path in V3.glob("*.md") if path.stem not in skipped)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_writer_still_produces_the_golden_bytes(monkeypatch, name):
    assert build(name, monkeypatch) == (FIXTURES / f"{name}.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_reader_accepts_the_version_3_golden_note_and_it_shows_the_hand_written_timecodes(name):
    markdown = (V3 / f"{name}.md").read_text(encoding="utf-8")
    note = read_note(markdown, expected_digest="b" * 64)
    assert note.version == 3
    assert shown(markdown) == EXPECTED[name]
    assert {row.row_id: row.links for row in note.rows} == EXPECTED[name]


def header_of(markdown):
    return yaml.safe_load(markdown[4:].split("\n---\n\n", 1)[0])


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_the_reader_accepts_the_version_5_golden_note_and_its_contents_shows_the_hand_written_timecodes(name):
    markdown = (FIXTURES / f"{name}.md").read_text(encoding="utf-8")
    note = read_note(markdown, expected_digest="b" * 64)
    assert note.version == 5 and "speech_guide_version: 5" in markdown
    guide = markdown.split("<!--mdfy-speech-guide-->\n\n")[1].split("<!--mdfy-speech-guide-end-->")[0]
    assert guide.startswith("## Contents\n\n") and "## Brief" not in guide and "## Outcomes" not in guide
    assert shown(markdown) == {"t1": EXPECTED[name]["t1"]}
    # The visible Contents is the only place with timecodes; the other items name passages in the header.
    assert {row.row_id: row.links for row in note.rows if row.row_id == "t1"} == {"t1": EXPECTED[name]["t1"]}
    reader = speech_note_reader.read_speech_note(markdown.encode("utf-8"))
    assert reader["guide_version"] == 5 and len(reader["rows"]) == len(note.rows)


# Passages written by hand from the recordings' times (a segment N starts at the given second): ten seconds
# or less apart (here 20) and within 120 s of the first start, segments are one passage.
ANCHORS = {
    ("three_timecodes", "summary_points", "b1"): ["speech-s1..speech-s1", "speech-s2..speech-s4", "speech-s5..speech-s5"],
    ("three_timecodes", "outcomes", "o1"): ["speech-s2..speech-s3"],
    ("facts_all", "facts", "k3"): ["speech-s2..speech-s3"],
    ("facts_all", "facts", "k4"): ["speech-s4..speech-s4"],
    ("facts_all", "topics", "t1"): ["speech-s1..speech-s1", "speech-s4..speech-s4", "speech-s5..speech-s5"],
    ("outcome_qualifiers", "outcomes", "o1"): ["speech-s1..speech-s1", "speech-s2..speech-s2", "speech-s3..speech-s3"],
}


@pytest.mark.parametrize(("name", "key", "ident"), sorted(ANCHORS))
def test_the_version_5_header_names_the_hand_written_passages(name, key, ident):
    header = header_of((FIXTURES / f"{name}.md").read_text(encoding="utf-8"))
    assert next(item for item in header[key] if item["id"] == ident)["anchors"] == ANCHORS[name, key, ident]


def test_the_version_5_note_with_a_long_row_cites_every_passage_and_keeps_every_span():
    markdown = (FIXTURES / "guide_more.md").read_text(encoding="utf-8")
    anchors = header_of(markdown)["summary_points"][0]["anchors"]
    # s89 to s600 every ten seconds: passages of twelve segments, the last with eight.
    assert len(anchors) == 43 and anchors[0] == "speech-s89..speech-s100" and anchors[-1] == "speech-s593..speech-s600"
    assert markdown.count('["guide\\u002dmore","b1","statement",null,[') == 2
    note = read_note(markdown)
    assert note.rows[0].bindings["statement"] == list(range(89, 601)) and len(note.spans) == 600


def test_the_version_5_facts_note_lists_identity_first_then_the_other_facts_by_topic():
    markdown = (FIXTURES / "facts_all.md").read_text(encoding="utf-8")
    note = read_note(markdown)
    assert [(row.row_id, row.kind) for row in note.rows] == [
        ("b1", None), ("t1", None), ("k1", "identity"), ("k2", "event"), ("k3", "quantity"), ("k4", "quantity"),
        ("k5", "requirement"), ("k6", "target"), ("k7", "target")]
    facts = header_of(markdown)["facts"]
    assert [item.get("topic") for item in facts] == [None, *["t1"] * 6]
    assert facts[0] == {"id": "k1", "kind": "identity", "party": "Ilse Brandt", "role": "Harbor Office",
                        "anchors": ["speech-s1..speech-s1"]}
    assert [(d["id"], d["date"], d["items"]) for d in header_of(markdown)["dates"]] == [
        ("d1", "3 March", ["k2"]), ("d2", "before 18:00", ["k5"])]


def test_the_version_5_typed_note_keeps_one_kind_and_drops_the_other():
    markdown = (FIXTURES / "brief_typed.md").read_text(encoding="utf-8")
    assert [(row.row_id, row.kind) for row in read_note(markdown).rows] == [
        ("b1", "action"), ("b2", None), ("t1", None), ("o1", "action")]
    assert [point.get("kind") for point in header_of(markdown)["summary_points"]] == ["action", None]


def test_the_version_5_keywords_note_holds_each_keyword_as_written_in_the_header():
    markdown = KEYWORDS_NOTE_V5.read_text(encoding="utf-8")
    assert header_of(markdown)["topics"][0]["keywords"] == KEYWORDS
    row, = (row for row in read_note(markdown).rows if row.row_id == "t1")
    assert row.values["keywords"] == KEYWORDS and "Keywords" not in markdown.split("<!--mdfy-speech-guide-end-->")[0]


@pytest.mark.parametrize("name", ["meeting_editorial", "keywords_escaped"])
def test_the_version_3_notes_beside_the_cases_are_still_read(name):
    assert read_note((V3 / f"{name}.md").read_text(encoding="utf-8")).version == 3


@pytest.mark.parametrize("name", sorted(path.stem for path in V2.glob("*.md")))
def test_the_reader_still_reads_the_version_2_notes_of_the_earlier_writer(name):
    markdown = (V2 / f"{name}.md").read_text(encoding="utf-8")
    note = read_note(markdown, expected_digest="b" * 64)
    assert note.version == 2 and "speech_guide_version: 2" in markdown
    assert {row.row_id: row.links for row in note.rows} == EXPECTED[name]


def test_the_version_3_facts_golden_note_shows_identity_first_and_nests_the_other_facts():
    note = read_note((V3 / "facts_all.md").read_text(encoding="utf-8"))
    assert [(row.row_id, row.kind) for row in note.rows] == [
        ("b1", None), ("k1", "identity"), ("t1", None), ("k2", "event"), ("k3", "quantity"), ("k4", "quantity"),
        ("k5", "requirement"), ("k6", "target"), ("k7", "target")]
    assert note.rows[1].values == {"party": "Ilse Brandt", "role": "Harbor Office"}
    assert note.rows[4].values == {"statement": "The lead time is 45 seconds", "amount": "45 seconds"}
    assert note.rows[6].values["force"] == "must not" and note.rows[6].values["date"] == "before 18:00"
    # The value "45 seconds" is one quote in two segments: its spans are one per segment.
    assert [note.spans[i][0] for i in note.rows[4].bindings["amount"]] == [2, 3]


def test_the_version_3_golden_note_with_a_long_row_has_continuation_lines_and_every_span():
    markdown = (V3 / "guide_more.md").read_text(encoding="utf-8")
    assert markdown.count('["guide\\u002dmore","b1","statement",null,[') == 2
    note = read_note(markdown)
    assert note.rows[0].bindings["statement"] == list(range(89, 601))
    assert len(note.spans) == 600


def test_the_version_3_typed_golden_note_keeps_one_kind_and_drops_the_other():
    note = read_note((V3 / "brief_typed.md").read_text(encoding="utf-8"))
    assert [(row.row_id, row.kind) for row in note.rows] == [
        ("b1", "action"), ("b2", None), ("t1", None), ("o1", "action")]


# --- Keywords with escaped punctuation (SPEC-062, AC-5) --------------------------------------------------
# One Contents row whose keywords hold every character the writer escapes, each followed by a space (`p! q!`
# has its `!` before a space and at the keyword's end) and the keyword of the specification's example. The
# host reads the same bytes (`apps/server/src/PipelineSpeech.test.ts`). To rewrite the fixture after an
# intended change run `python -B tests/test_speech_golden_notes.py` from the module directory.

ESCAPED = list(string.punctuation + "·")
KEYWORDS = ["observations, not procedures", *(f"p{char} q{char}" for char in ESCAPED)]
KEYWORDS_NOTE = V3 / "keywords_escaped.md"  # version 3: the visible row carries the escaped keywords
KEYWORDS_NOTE_V5 = FIXTURES / "keywords_escaped.md"  # version 5: the header holds the keywords as written


def build_keywords_note(monkeypatch):
    segments = recording([0, 60, 120])
    texts = [head(n) for n in range(3)]

    def final(rows):
        concepts = [{"label": label, "evidence": refs_for(rows, texts, [n % 3])} for n, label in enumerate(KEYWORDS)]
        return final_answer(rows, texts, [{**chapter(rows, texts, [0, 2], "Escaped words"), "concepts": concepts}],
                            [("The harbor plan", [0], None)])

    state, reason, markdown, _, _ = run(monkeypatch, segments, [(0, [0, 1, 2])], final, duration_ms=DURATION)
    assert (state, reason) == ("done", "described")
    return markdown


def keyword_line(markdown):
    return next(line for line in markdown.splitlines() if line.startswith("- Escaped words"))


def test_the_writer_reproduces_the_escaped_keywords_note(monkeypatch):
    assert build_keywords_note(monkeypatch) == KEYWORDS_NOTE_V5.read_text(encoding="utf-8")


def test_the_reader_returns_each_keyword_as_written_and_the_fixture_holds_every_escape():
    markdown = KEYWORDS_NOTE.read_text(encoding="utf-8")
    line = keyword_line(markdown)
    assert "observations&#44; not procedures; " in line
    for char in ESCAPED:
        # the escaped character before a space, and at the keyword's end (before the separator or the links)
        assert f"p&#{ord(char)}; q&#{ord(char)};" in line
        assert re.search(rf"q&#{ord(char)};(?:; | \[)", line)
    row, = (row for row in read_note(markdown).rows if row.row_id == "t1")
    assert row.values["keywords"] == KEYWORDS
    assert read_note(markdown, expected_digest=re.search(r"^sha256: (.+)$", markdown, re.M)[1]).version == 3


@pytest.mark.parametrize("mutation", ["&#044;", "&#x2c;", "empty", "no space"])
def test_the_reader_refuses_non_canonical_keyword_writing(mutation):
    markdown = KEYWORDS_NOTE.read_text(encoding="utf-8")
    line = keyword_line(markdown)
    changed = {
        "&#044;": line.replace("&#44;", "&#044;", 1),
        "&#x2c;": line.replace("&#44;", "&#x2c;", 1),
        "empty": line.replace("procedures; ", "procedures; ; ", 1),
        "no space": line.replace("procedures; ", "procedures;", 1),
    }[mutation]
    assert changed != line
    with pytest.raises(SpeechWireError, match="media_timeline_invalid"):
        read_note(markdown.replace(line, changed))


# --- Controlled editorial pass (SPEC-011, AC-2) ---------------------------------------------------------
# Controlled editorial pass (SPEC-011, AC-2): the speech route's editorial request, end to end.
# 
# A stored base of the invented meeting goes through the shipped media description entry
# (`door_steps.describe`) with a scripted model role. Only the grouping `text_synthesis` imports as
# `_groups` is replaced, by a stand-in that does nothing but split the ordered records into two groups,
# so the synthesis reaches level 2 and sends the editorial request. Nothing later is replaced: not the
# intermediate reduction, `_editorial`, `restore_choices`, source review, the guide builder or the writer
# and its read-back. The service reads no setting for this, and no product file changes.
# 
# The published note equals `tests/fixtures/speech_v3/meeting_editorial.md` byte for byte (the host's own
# `speech-meeting-editorial.md` is the version-2 note of the earlier writer). To rewrite the fixture after an intended change run
# `python -B tests/test_speech_editorial_pass.py` from the module directory.

APPS = Path(__file__).resolve().parents[2]
MEETING = APPS / "server" / "src" / "fixtures" / "speech-meeting-base.md"
FIXTURE = FIXTURES / "meeting_editorial.md"
FIXTURE_V3 = V3 / "meeting_editorial.md"
BLOB = b"fictional media bytes"
DIGEST = hashlib.sha256(BLOB).hexdigest()
EMPTY_REVIEW = {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}

# 0-based segment indexes of the meeting (s1 is 0): fragments start at FIRST and quote the listed segments
PLAN = [(0, [0, 1, 2]), (8, [9, 10, 12]), (15, [20, 21]), (22, [22, 23]), (26, [])]
PROPOSAL, ACTION, QUESTION, OPENING = 20, 22, 23, 0


def meeting_segments():
    """The invented meeting's transcript, from the host's stored base."""
    _, _, segments = read_base(MEETING.read_text(encoding="utf-8"))
    return segments


def stored_item(tmp_path):
    blob = tmp_path / "blob"
    blob.write_bytes(BLOB)
    segments = meeting_segments()
    header, _, _ = read_base(MEETING.read_text(encoding="utf-8"))
    meta = {**header, "duration_ms": header["duration_ms"]}
    wire = build_base(DIGEST, len(BLOB), meta, [(s.start_ms, s.end_ms, s.text) for s in segments])
    base_header = read_base(wire)[0]
    sha = hashlib.sha256(wire.encode()).hexdigest()
    return {
        "kind": "media", "source": str(blob), "sha256": DIGEST, "epoch": 3,
        "note": json.dumps({"markdown": wire, "header": base_header, "sha256": sha}),
        "provenance": json.dumps({"epoch": 3, "note_sha256": sha, "transcript_sha256": base_header["transcript_sha256"],
                                  "timeline_sha256": base_header["timeline_sha256"]}),
    }, segments


class Script:
    """The scripted model role: one answer per kind of request, kept for the assertions."""

    def __init__(self, texts):
        self.texts = texts
        self.requests = []

    def rows(self, user):
        return [json.loads(line) for line in user.splitlines()]

    def ask(self, system, user, schema, timeout, **_):
        props = schema["properties"]
        if schema == FRAGMENT_SCHEMA:
            kind = "discovery"
        elif schema == TYPE_SCHEMA:
            kind = "type"
        elif "catalog" in props:
            kind = "review"
        elif "doc_type" in props:
            kind = "editorial" if "candidates" in props["chapters"]["items"]["properties"] else "final"
        else:
            kind = "intermediate"
        self.requests.append(kind)
        return getattr(self, kind)(user, schema)

    def discovery(self, user, schema):
        rows = self.rows(user)
        assert len(rows) == len(self.texts)  # the whole meeting is one discovery window
        window = list(range(len(rows)))
        fragments = []
        for first, quoted in PLAN:
            if first in window:
                fragments.append({
                    "start": window.index(first) + 1, "title": f"Part {first}", "summary": "A fictional survey.",
                    "credits": [], "claims": [], "mentions": [], "time_cues": [], "signals": [], "passages": [],
                    "concepts": [{"label": f"P{n}", "quote": self.texts[n]} for n in quoted if n in window]})
        return {"fragments": fragments}

    def type(self, user, schema):
        # The type request (SPEC-071): the type the golden note carries, and no meeting claim.
        return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": CATALOG["doc_type"]}

    def intermediate(self, user, schema):
        # Smaller than its input: four records become one, and the answer is a few short rows.
        rows = self.rows(user)
        chapters = [chapter(rows, self.texts, [0, 1, 2], "Opening"), chapter(rows, self.texts, [9, 10, 12, 20, 21, 22, 23], "Plans")]
        overview = [{"statement": "A tide survey opens", "evidence": refs_for(rows, self.texts, [OPENING])},
                    {"statement": "Plans for the survey", "evidence": refs_for(rows, self.texts, [9, 10])}]
        outcomes = [
            {**outcome(rows, self.texts, "proposal", "Use a second boat if the wind drops", [PROPOSAL]),
             "modality": "conditional", "certainty": "tentative"},
            outcome(rows, self.texts, "action", "Send the revised tide table", [ACTION],
                    due=("Tuesday", [ACTION])),
            outcome(rows, self.texts, "open_question", "Who returns the spare radio", [QUESTION]),
        ]
        return {"chapters": chapters, "synthesis": {"overview": overview, "outcomes": outcomes}}

    def editorial(self, user, schema):
        rows = self.rows(user)
        assert len(rows) == 1  # level 2 sees the one reduced record
        assert [c["title"] for c in rows[0]["chapters"]] == ["Opening", "Plans"]
        assert [o["kind"] for o in rows[0]["outcomes"]] == ["proposal", "action", "open_question"]
        return {
            **CATALOG,
            "chapters": [
                {"title": "Opening", "summary": "The survey begins.", "candidates": ["c1"], "concepts": [],
                 "grounded_concepts": []},
                {"title": "Plans", "summary": "Boats, a table and a radio.", "candidates": ["c2"], "concepts": [],
                 "grounded_concepts": []}],
            "synthesis": {
                "overview": [
                    {"statement": "A second boat may be used if the wind drops", "candidates": ["o1"], "kind": "proposal"},
                    {"statement": "The revised tide table is sent on Tuesday", "candidates": ["o2"], "kind": "action"},
                    # The next two become identical once the kind check drops the first one's kind.
                    {"statement": "A tide survey opens", "candidates": ["s1"], "kind": "action"},
                    {"statement": "A tide survey opens", "candidates": ["s1"], "kind": None}],
                "outcomes": ["o1", "o2", "o3"]},
        }

    def review(self, user, schema):
        rows = [json.loads(line) for line in user.splitlines()]
        quote = self.texts[QUESTION]
        row = next(r["id"] for r in rows if "text" in r and r["text"].count(quote) == 1)
        edit = {"statement": "Who returns the spare radio is still open",
                "evidence": [{"row": row, "quote": quote}], "kind": "open_question"}
        return {**EMPTY_REVIEW, "overview": [{"id": "new", "edit": "add", "row": edit}]}


def describe_entry(tmp_path, monkeypatch, *, two_groups=True):
    item, segments = stored_item(tmp_path)
    script = Script([s.text for s in segments])
    monkeypatch.setattr(guide._Dispatch, "ask", lambda self, system, user, schema, timeout, **_:
                        script.ask(system, user, schema, timeout))
    if two_groups:
        # The one stand-in: split the ordered records into two groups, nothing else.
        monkeypatch.setattr(text_synthesis, "_groups", lambda records: [records[:2], records[2:]])
    events = []
    result = door_steps.describe(item, roles(DIGEST), lambda imp, block, **facts: events.append((block, facts)),
                                 monotonic() + 60)
    return result, events, script, segments


def test_the_editorial_request_runs_end_to_end_and_publishes_the_fixture(tmp_path, monkeypatch):
    result, events, script, segments = describe_entry(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("done", "described"), result
    assert script.requests == ["discovery", "type", "intermediate", "editorial", "review"]

    selected = next(facts for block, facts in events if block == "SPEECH_REFERENCES_SELECTED")
    assert selected["editorial"] == 1
    assert selected["duplicate_rows_dropped"] == 1 and selected["brief_kind_unmatched"] == 1
    assert selected["typed_brief"] == 3  # proposal, action, and the open question added by review

    markdown = result.note["markdown"]
    note = read_note(markdown, expected_digest=DIGEST)  # the module's read-back accepts the note
    briefs = [row for row in note.rows if row.row_id[0] == "b"]
    contents = [row for row in note.rows if row.row_id[0] == "t"]
    brief_cap, contents_cap = caps(len("\n".join(s.text for s in segments).encode("utf-8")))
    assert [(row.row_id, row.kind) for row in briefs] == [
        ("b1", "proposal"), ("b2", "action"), ("b3", None), ("b4", "open_question")]
    assert len(briefs) <= brief_cap and len(contents) <= contents_cap
    assert [row.kind for row in note.rows if row.row_id[0] == "o"] == ["proposal", "action", "open_question"]
    assert len({row.values["statement"] for row in briefs}) == len(briefs)  # the duplicate is gone

    assert markdown == FIXTURE.read_text(encoding="utf-8")


def test_the_pass_bites_without_the_editorial_request(tmp_path, monkeypatch):
    # With `_editorial` stubbed out the controlled pass can no longer succeed: the editorial answer is never asked for.
    monkeypatch.setattr(text_synthesis, "_editorial", lambda *args, **kwargs: None)
    result, events, script, _ = describe_entry(tmp_path, monkeypatch)
    assert result.outcome != "done" and "editorial" not in script.requests


def test_the_pass_bites_without_the_two_group_stand_in(tmp_path, monkeypatch):
    # Without the stand-in the records fit one request: the final request runs and the editorial one never does.
    result, events, script, _ = describe_entry(tmp_path, monkeypatch, two_groups=False)
    assert result.outcome != "done" and script.requests == ["discovery", "type", "final"]


if __name__ == "__main__":
    import tempfile

    with pytest.MonkeyPatch.context() as patch:
        KEYWORDS_NOTE_V5.write_text(build_keywords_note(patch), encoding="utf-8")
        print("wrote", KEYWORDS_NOTE_V5.name)
    with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        outcome_, *_ = describe_entry(Path(directory), patch)
        assert outcome_.outcome == "done", outcome_
        FIXTURE.write_text(outcome_.note["markdown"], encoding="utf-8")
        print("wrote", FIXTURE.name)
