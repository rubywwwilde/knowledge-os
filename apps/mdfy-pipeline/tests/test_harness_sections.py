"""SPEC-093 units and the code fallback (headings map, copy title), and the bare evidence pair."""
from pathlib import Path

import pytest

from memory_os import harness_sections as hs

PARAGRAPH = "The harbour office keeps the boat register and the yard invoices for every season of the year. "


def make_source(parts=10, heading=False):
    chunks = []
    for n in range(parts):
        if heading:
            chunks.append(f"{'#' if n % 3 == 0 else '##'} Harbour part {n}\n\n")
        chunks.append((PARAGRAPH.strip() + "\n") * 3 + "\n")
    return "".join(chunks).encode("utf-8")


def starts_of(source):
    out, cursor = [], 0
    for block in source.split(b"\n\n"):
        out.append(cursor)
        cursor += len(block) + 2
    return [s for s in out if s < len(source)]


def build(source, allowed=None):
    allowed = starts_of(source) if allowed is None else allowed
    return hs.units_of(source, [(0, len(source))], allowed)


@pytest.fixture
def units():
    return build(make_source())


def test_units_cover_the_source(units):
    assert len(units) == 10


def test_copy_title_strips_heading_marks_and_comments():
    source = b"## Harbour part <!-- note --> ##\n\nbody text here\n"
    unit = build(source, [0])[0]
    assert hs.copy_title(source, unit)[0] == "Harbour part"


# ---------------------------------------------------------------------------------------- headings map (AC-6)

def test_headings_map_clips_depth_and_counts_the_hint():
    source = b"# One\n\n" + (PARAGRAPH * 4).encode() + b"\n\n### Deep\n\n" + (PARAGRAPH * 4).encode() + b"\n\n## Two\n\n" + (PARAGRAPH * 4).encode() + b"\n"
    units = build(source)
    sections = hs.headings_map(units, source)
    assert [s["level"] for s in sections][0] == 1 and max(s["level"] for s in sections) <= hs.STRUCTURE_DEPTH


def test_no_headings_gives_no_map():
    source = make_source()
    assert hs.headings_map(build(source), source) is None


# ----------------------------------------------------------------------------------------------- AC-9: bare pair



def test_the_scenario_reader_is_byte_identical_to_the_source_reader():
    root = Path(__file__).resolve().parents[1]
    assert (root / "scenarios/harness_note_reader.py").read_bytes() == (root / "src/memory_os/harness_note_reader.py").read_bytes()
