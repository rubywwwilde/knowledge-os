"""T-328 (SPEC-081 amendment 10, second live correction 2026-12-08, F2 and AC-67's F2 cases): N reads a decimal reference to ASCII
punctuation or the middle dot as that character, so a quote written with plain punctuation locates in a base whose rows are
entity-escaped, and the published range holds whole references.

Offline, invented data only: bases built by `build_base`, a scripted generator and reviewer."""

import hashlib
import html
import json
from pathlib import Path
import re


from memory_os import door_steps, harness_validation as hv
from memory_os.notes import split_note
from memory_os.speech.timeline import build_base, eligible_ranges
from harness_support import plan_for
from test_harness_amendment10 import harness_roles  # noqa: F401
from test_harness_amendment10_kinds import EPOCH, profile, row_of  # noqa: F401
from test_docling_default import isolated_route  # noqa: F401

HERE = Path(__file__).resolve().parent
ROWS = [(0, 3_000, "Well, it's a long-time harbour."), (3_000, 6_000, "Tom's boat - the red one - leaves at nine."),
        (6_000, 9_000, "Lanterns, again: lit at dusk.")]
META = {"duration_ms": 9_000, "audio_stream": 0, "media_kind": "audio", "container": "wav"}


def media(tmp_path):
    path = tmp_path / "talk.wav"
    data = b"invented audio bytes"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    markdown = build_base(digest, len(data), META, ROWS)
    note = door_steps._note(markdown)
    row = {"kind": "media", "sha256": digest, "source": str(path), "epoch": EPOCH, "item_id": "i-media",
           "note": json.dumps(note), "note_sha256": note["sha256"],
           "provenance": json.dumps({"epoch": EPOCH, "note_sha256": note["sha256"],
                                     "transcript_sha256": note["header"]["transcript_sha256"],
                                     "timeline_sha256": note["header"]["timeline_sha256"]})}
    return row, markdown


def media_plan(markdown):
    body = split_note(markdown)[1]
    _, ranges = eligible_ranges(markdown)
    spans = door_steps._spans_of_ranges(body, ranges)
    return body.encode(), plan_for(body.encode(), spans)


def hits(plan, quote):
    return hv._normalised_hits(plan, plan.eligible, hv._needle(quote))


def test_a_plain_punctuation_quote_is_located_once_on_whole_references(tmp_path):
    row, markdown = media(tmp_path)
    body, plan = media_plan(markdown)
    quote = "Well, it's a long-time harbour."
    assert b"&#44;" in body and quote.encode() not in body                     # the base escapes it; the quote is plain
    [(a, b)] = hits(plan, quote)
    text = body[a:b].decode()
    assert text.startswith("Well") and text.endswith("&#46;")                  # the range ends on a whole reference
    assert html.unescape(text) == quote                                      # decoding the published bytes gives the quote
    assert not re.search(r"&#[0-9]{0,3}$", text) and not re.match(r"^[0-9;]", text)




def test_a_plain_quote_across_two_rows_is_refused_crosses_masked(tmp_path):
    row, markdown = media(tmp_path)
    _, plan = media_plan(markdown)
    quote = "long-time harbour.        Tom's boat"
    assert not hits(plan, quote)
    facts = hv.quote_facts(plan, quote, "doc_type", "string")
    assert facts["found"] == "crosses_masked" and facts.offset is not None


def test_a_docling_text_base_with_a_literal_reference_locates_a_plain_quote():
    raw = b"The lamps&#44; the boats and the pier were checked.\n"
    plan = plan_for(raw)
    [(a, b)] = hits(plan, "The lamps, the boats and the pier")
    assert raw[a:b] == b"The lamps&#44; the boats and the pier"
    assert hv.normal_steps("lamps, boats") == [] and hv.normal_steps("lamps&#44; boats") == ["entities"]
    assert hv.normal_steps("The  lamps") == ["space"]


def test_a_decoded_emphasis_character_is_text_not_emphasis():
    chars, spans = hv._normalise("a &#42;&#42; b &#95;&#95;c&#95;&#95;")
    assert "".join(chars) == "a ** b __c__"
    assert spans[2] == (2, 7) and spans[3] == (7, 12)                        # each decoded character spans its whole reference
    chars, _ = hv._normalise("a **bold** b")
    assert "".join(chars) == "a bold b"                                       # a written marker is still emphasis


def test_no_eligible_range_of_a_media_base_holds_two_spaces_or_a_leading_space(tmp_path):
    _, markdown = media(tmp_path)
    body = split_note(markdown)[1].encode()
    _, ranges = eligible_ranges(markdown)
    assert len(ranges) == len(ROWS)
    for a, b in ranges:
        text = body[a:b].decode()
        assert "  " not in text and not text.startswith(" ")
