"""A note the Harness described from a recording: its units hold the spoken words, not the speech note's markup (SPEC-063,
"Text, coverage and identifiers"), and their byte ranges stay those of the raw source. The pipeline hands the Harness the speech
note's body without its front matter (`door_steps.py`: `_, body = split_note(base["markdown"])`), so the sources here start at
`## Time Contents`; one case keeps the front matter, which the cut also reads."""

from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256

import re
import sys
from pathlib import Path

import yaml

from kos_search import semantic
from kos_search.cut import LIMIT, cut_note
from support import check_units, speech_base_note

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "scenarios"))

from spec097_base_generator import make_note  # noqa: E402

CONTENT = "sha256:" + "1" * 64
PREFIX = "mdfy-v3-17-"
FORBIDDEN = ('<a id=', "](#speech-", "&#", "<!--", "-->")
SPOKEN = ["Hello, this is the bench check.", "The fuse reads 5.5 volts; it's fine.", "Next, we open the cabinet (slowly).",
          "Thanks · that is all."]


def digest(data: bytes) -> str:
    return "sha256:" + sha256(data).hexdigest()


def described(fragments: list[bytes], **header) -> bytes:
    """A real harness note whose source is the concatenation of `fragments`, built the way the module's own tests build one."""
    source = b"".join(fragments)
    fields = {"kind": "media", "doc_type": "meeting_notes", "summary": "Invented recording.", "sha256": CONTENT.removeprefix("sha256:"),
              "enrich_format_version": 1, "source_bytes": len(source), "source_sha256": digest(source), **header}
    front = "---\n" + yaml.safe_dump(fields, allow_unicode=True) + "---\n\n"
    guide = [f"<!--{PREFIX}guide-->\n## Contents\n"]
    for topic in fields.get("topics", []):
        links = " ".join(f"[§{name.removeprefix(PREFIX + 'f')}](#{name})" for name in topic["anchors"])
        guide.append(f"- {topic['title']} {links} <!--{PREFIX}{topic['id']}-->\n")
    guide.append(f"<!--{PREFIX}guide-end-->\n")
    note = bytearray(front.encode() + "".join(guide).encode())
    for number, payload in enumerate(fragments, 1):
        note.extend(f'<!--{PREFIX}open-f{number}--><a id="{PREFIX}f{number}"></a>\n'.encode() + payload
                    + (b"" if payload.endswith(b"\n") else b"\n") + f"<!--{PREFIX}close-f{number}-->\n".encode())
    return bytes(note)




def split_at(source: bytes, *needles: bytes | int) -> list[bytes]:
    """The source cut before each needle (a byte string, found in the source, or a byte index), in order."""
    cuts = [0, *(source.index(n) if isinstance(n, bytes) else n for n in needles), len(source)]
    return [source[a:b] for a, b in zip(cuts, cuts[1:])]


BLOCK = b"<!-- mdfy-speech-timeline-v1"


def row(n: int) -> bytes:
    return f'- <a id="speech-s{n}"></a>'.encode()


def pipeline_body(texts: list[str]) -> tuple[bytes, bytes]:
    """The speech note, and its body as the pipeline hands it to the Harness: the bytes after the front matter."""
    raw = speech_base_note(texts)
    return raw, raw[raw.index(b"\n---\n\n") + 6:]


def recording(texts: list[str]) -> list[bytes]:
    """The body in four fragments: the Time Contents list, the heading and the first row; the other rows; the timeline block cut
    in two, between its first and second line."""
    _, body = pipeline_body(texts)
    inside = body.index(b"\ns1 ") + 1 + body[body.index(b"\ns1 ") + 1:].index(b"\n") + 1
    return split_at(body, row(2) if len(texts) > 1 else len(body), body.index(BLOCK), inside)


def fragment_ranges(note: bytes, fragments: list[bytes]) -> list[tuple[int, int, int, int]]:
    """(source start, source end, note start, note end) of each fragment, found independently of the cut."""
    out, at, source_at = [], 0, 0
    for number, payload in enumerate(fragments, 1):
        opening = f'<!--{PREFIX}open-f{number}--><a id="{PREFIX}f{number}"></a>\n'.encode()
        at = note.index(opening, at) + len(opening)
        out.append((source_at, source_at + len(payload), at, at + len(payload)))
        source_at += len(payload)
        at += len(payload)
    return out


def clean(cut) -> None:
    for unit in cut.units:
        assert unit.family == "fragment" and unit.decoding == "entities" and unit.text
        assert not any(mark in unit.text for mark in FORBIDDEN), unit.text
        assert unit.text == unit.text.strip() and "  " not in unit.text and "\n" not in unit.text


def test_a_described_recording_as_the_pipeline_hands_it_over_is_cut_into_the_spoken_words():
    fragments = recording(SPOKEN)
    assert len(fragments) == 4 and fragments[0].startswith(b"## Time Contents") and b"speech-s1" in fragments[0]
    note = described(fragments)
    cut = cut_note(note)
    assert cut.reader == "semantic"
    ranges = fragment_ranges(note, fragments)
    clean(cut)
    # f1 holds the Time Contents link and the first row: the row's words are its unit; f2 holds the other rows; the two parts of
    # the timeline block hold no word
    assert [unit.anchor for unit in cut.units] == [f"{PREFIX}f1", f"{PREFIX}f2"]
    assert [unit.text for unit in cut.units] == [SPOKEN[0], " ".join(SPOKEN[1:])]
    for unit, (source_start, source_end, note_start, note_end) in zip(cut.units, ranges):
        assert (unit.source_start, unit.source_end, unit.note_start, unit.note_end) == (source_start, source_end, note_start, note_end)
        assert note[unit.note_start:unit.note_end] == b"".join(fragments)[unit.source_start:unit.source_end]
    assert cut.dropped_units == 2
    check_units(note, cut)


def test_a_source_with_the_speech_notes_front_matter_is_read_the_same_way():
    raw, _ = pipeline_body(SPOKEN)
    fragments = split_at(raw, row(2), raw.index(BLOCK))
    note = described(fragments)
    cut = cut_note(note)
    clean(cut)
    assert [unit.text for unit in cut.units] == [SPOKEN[0], " ".join(SPOKEN[1:])]
    assert not any("sha256" in unit.text or "speech_timeline" in unit.text for unit in cut.units)
    assert (cut.units[0].source_start, cut.units[0].source_end) == (0, len(fragments[0]))


def test_every_row_of_a_long_recording_keeps_its_words_and_the_ranges_of_the_raw_bytes():
    texts = [f"Segment {n}, with a comma (and brackets); about {n * 7}.5 volts. " + "Plenty of words here. " * 12 for n in range(1, 31)]
    _, body = pipeline_body(texts)
    fragments = split_at(body, body.index(b"## Transcript"), body.index(BLOCK))
    note = described(fragments)
    cut = cut_note(note)
    ranges = fragment_ranges(note, fragments)
    expected = []   # the pieces the module's own splitter makes of the raw rows fragment
    start, _, note_start, _ = ranges[1]
    raw_fragment = fragments[1].decode()
    consumed = 0
    for first, last, _ in semantic.split_fragment(raw_fragment, LIMIT):
        width = len(raw_fragment[first:last].encode())
        if "(#speech-s" in raw_fragment[first:last]:   # a piece with no row (here the heading line) holds no words
            expected.append((start + consumed, start + consumed + width, note_start + consumed, note_start + consumed + width))
        consumed += width
    assert len(expected) > 1
    got = [(u.source_start, u.source_end, u.note_start, u.note_end) for u in cut.units]
    assert got == expected
    assert [json_range(u) for u in cut.units] == [(a, b) for a, b, _, _ in expected]
    clean(cut)
    assert " ".join(u.text for u in cut.units).split() == " ".join(texts).split()
    check_units(note, cut)


def json_range(unit) -> tuple[int, int]:
    import json
    projected = json.loads(unit.semantic)["sourceRange"]
    return projected["offset"], projected["offset"] + projected["bytes"]


def test_a_row_longer_than_a_unit_is_never_split_inside_a_character_reference():
    inside_once = False
    for pad in range(10):
        text = "x" * pad + ",word" * 500   # about 4,500 characters once the commas are `&#44;`; no white space, so the cut is hard
        _, body = pipeline_body([text])
        fragments = split_at(body, body.index(b"## Transcript") + len(b"## Transcript\n\n"), body.index(BLOCK))
        raw_text = fragments[1].decode()
        raw_cuts = [last for _, last, _ in semantic.split_fragment(raw_text, LIMIT)][:-1]
        inside_once |= any(raw_text.rfind("&", 0, edge) > raw_text.rfind(";", 0, edge) for edge in raw_cuts)
        cut = cut_note(described(fragments))
        clean(cut)
        assert len(cut.units) > 1
        for unit in cut.units:
            piece = fragments[1][unit.source_start - len(fragments[0]):unit.source_end - len(fragments[0])]
            assert not re.search(rb"&#[0-9]*$", piece) and not re.match(rb"[0-9]+;", piece), piece[-12:]
        assert "".join("".join(u.text.split()) for u in cut.units) == "".join(text.split())
    assert inside_once   # at least one padding put the raw boundary inside a reference, so the test shows the move


def test_a_fragment_with_no_words_is_no_unit_and_its_cards_go_to_a_unit_that_has_words():
    fragments = recording(SPOKEN)
    topic = {"id": "t1", "title": "Bench check", "description": "The bench.", "keywords": ["fuse"],
             "anchors": [f"{PREFIX}f2", f"{PREFIX}f3"]}
    cut = cut_note(described(fragments, topics=[topic]))
    assert [unit.anchor for unit in cut.units] == [f"{PREFIX}f1", f"{PREFIX}f2"]
    cards = [card for card in cut.cards if card.type == "contents"]
    assert {card.unit_id for card in cards} == {cut.units[1].unit_id} and len(cards) == 1
    assert cut.moved_cards == 1 and cut.dropped_units == 2


def test_a_card_that_lands_on_no_unit_is_not_counted_as_moved():
    body = (b'## Time Contents\n\n- [0:00:00.000](#speech-s1)\n\n## Transcript\n\n- <a id="speech-s1"></a>[0:00:00.000](#speech-s1) \n')
    fragments = split_at(body, b"## Transcript")
    topic = {"id": "t1", "title": "Nothing said", "description": "Silence.", "keywords": ["x"],
             "anchors": [f"{PREFIX}f1", f"{PREFIX}f2"]}
    cut = cut_note(described(fragments, topics=[topic]))
    assert cut.reader == "semantic" and cut.units == [] and [c.type for c in cut.cards] == ["note"] and cut.moved_cards == 0 and cut.dropped_units == 2


def test_a_heading_fragment_is_kept_when_the_later_fragment_that_would_have_held_its_title_has_no_words():
    _, body = pipeline_body(SPOKEN)
    body = body.replace(BLOCK, b"## Notes\n\n" + BLOCK)
    fragments = split_at(body, body.index(b"## Notes"), body.index(BLOCK))
    cut = cut_note(described(fragments))
    assert [unit.text for unit in cut.units][-1] == "## Notes"
    assert cut.units[-1].anchor == f"{PREFIX}f2"


def test_a_format_two_recording_puts_the_cards_of_its_dropped_fragments_on_units_that_have_words():
    _, body = pipeline_body(SPOKEN)
    time_contents_only = body.index(b"## Transcript")
    middle = body.index(b"\n", body.index(BLOCK)) + 1   # the end of the timeline block's first line
    fragments = split_at(body, time_contents_only, body.index(BLOCK), middle)
    assert len(fragments) == 4 and b"speech-s1" in fragments[1] and fragments[2].startswith(BLOCK)
    sections = [dict(level=1, title="Opening", title_from="none", anchor_fragment=1, gist="Where the talk goes."),
                dict(level=2, title="Timeline", title_from="none", anchor_fragment=4, gist="The timeline of the recording.", keywords=["timeline"])]
    note = make_note(body.decode(), cuts=[0, time_contents_only, body.index(BLOCK), middle], sections=sections,
                     points=[dict(statement="The talk starts with a greeting.", quotes=["Hello"])],
                     topics=[dict(title="Contents", description="The list.", keywords=["list"], quotes=["Time Contents"]),
                             dict(title="Fuse", description="The fuse.", keywords=["fuse"], quotes=["The fuse reads"])])
    note = note.replace(b"kind: text\n", b"kind: media\n", 1)
    cut = cut_note(note)
    assert cut.reader == "semantic", (cut.attempted, cut.refusal)
    clean(cut)
    assert [unit.anchor for unit in cut.units] == ["mdfy-v3-0-f2"]
    ids = {unit.unit_id for unit in cut.units}
    assert all(card.unit_id in ids for card in cut.cards if card.type != "note")
    by_id = {card.card_id.split(".")[0]: card for card in cut.cards}
    assert by_id["t1"].unit_id in ids                      # the quote starts in the Time Contents fragment, which has no unit
    assert by_id["section-s1"].unit_id in ids and by_id["section-s2"].unit_id in ids   # the second is anchored on the last fragment
    assert cut.moved_cards == 1 and cut.dropped_units == 3   # the one range that starts in the Time Contents fragment


def test_a_source_that_is_not_a_recording_keeps_its_raw_text_and_its_decoding():
    _, body = pipeline_body(SPOKEN)
    fragments = split_at(body, row(2), body.index(BLOCK))
    # the note's own header is not `media`: the source is cut as it always was
    cut = cut_note(described(fragments, kind="text"))
    assert [unit.decoding for unit in cut.units] == ["none"] * len(cut.units)
    assert [unit.text.encode() for unit in cut.units] == fragments
    # a media note whose source has not the speech shape (a video's page, say) is not cleaned either
    plain = [b'# A page\n\n', b'- <a id="x"></a>[0:00:00.260](#speech-s1) a line with &#44; in it.\n']
    cut = cut_note(described(plain))
    assert cut.units[-1].text.encode() == plain[1] and {unit.decoding for unit in cut.units} == {"none"}


def test_the_cut_is_the_same_for_the_same_bytes():
    note = described(recording(SPOKEN))
    assert [asdict(u) for u in cut_note(note).units] == [asdict(u) for u in cut_note(note).units]
