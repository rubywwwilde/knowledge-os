"""Reading a note into eligible text and seeds with the pipeline's own reader; the reference dates (SPEC-069, steps 3, 5, 6)."""

import hashlib
from pathlib import Path

import pytest

from kos_graph.extraction import note as note_mod
from kos_graph.extraction.reference import normalise_modified, resolve_references

FIXTURE = Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "tests" / "fixtures" / "text_v4" / "facts.md"


FIXTURE_V6 = FIXTURE.parents[1] / "text_v6" / "facts.md"


@pytest.fixture(scope="module")
def read():
    return note_mod.read_note_bytes(FIXTURE.read_bytes())


def test_a_version_six_header_is_read_by_the_same_path_and_gives_the_same_seeds_as_version_four(read):
    """The note-header session's hand-off: the reader accepts `section_map_version` 6 and returns the same guide entry shape; nothing in
    `note.py` changes."""
    assert b"section_map_version: 6" in FIXTURE_V6.read_bytes() and b"section_map_version: 4" in FIXTURE.read_bytes()
    v6 = note_mod.read_note_bytes(FIXTURE_V6.read_bytes())
    seeds = v6.seeds
    assert seeds.doc_type == "article" and seeds.title.value == "Harbour Works Agreement" and seeds.date.value == "15 January 2027"
    assert [(p.value, p.role) for p in seeds.parties] == [("Kestrel Shelving Ltd", "Supplier"), ("Brightwater Ltd", "Client")]
    assert list(seeds.outcomes) == [] and len(seeds.dated) == 3 and v6.records_meeting is False
    assert note_mod.render_seeds(seeds) == note_mod.render_seeds(read.seeds)
    assert v6.eligible.text == v6.source.decode() == read.eligible.text
    lo, hi = seeds.date.passage.byte_range
    assert v6.source[lo:hi].decode() == seeds.date.passage.quote and "15 January 2027" in seeds.date.passage.quote


def test_the_real_reader_gives_eligible_text_whose_digest_is_of_the_text(read):
    assert read.note_content_id == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    assert read.eligible.sha256 == hashlib.sha256(read.eligible.text.encode()).hexdigest()
    assert read.eligible.text == read.source.decode()          # no front matter: the eligible run is the whole body
    assert read.eligible.chars < note_mod.MAX_ELIGIBLE_CHARS


def test_seeds_come_from_the_header_identity_rows_and_facts(read):
    seeds = read.seeds
    assert seeds.doc_type == "article" and seeds.title.value == "Harbour Works Agreement"
    assert seeds.date.value == "15 January 2027"
    assert [(p.value, p.role) for p in seeds.parties] == [("Kestrel Shelving Ltd", "Supplier"), ("Brightwater Ltd", "Client")]
    assert any(d["date"] == "by 1 March 2027" for d in seeds.dated)
    assert ("Kestrel Shelving Ltd", "person") in seeds.mentions()
    assert "Title: Harbour Works Agreement" in note_mod.render_seeds(seeds)


def test_the_passage_of_an_identity_row_is_the_readers_span_with_its_byte_range(read):
    passage = read.seeds.date.passage
    assert passage.unit.startswith("fragment:")
    lo, hi = passage.byte_range
    assert read.source[lo:hi].decode() == passage.quote and "15 January 2027" in passage.quote


def test_a_note_the_reader_refuses_raises_reader_refused():
    with pytest.raises(note_mod.ReaderRefused):
        note_mod.read_note_bytes(b"plain text, not a compact note")


def test_the_modification_time_is_a_utc_second_or_none():
    assert normalise_modified("2026-11-03T12:00:00.000Z") == "2026-11-03T12:00:00Z"
    assert normalise_modified("2026-11-03T15:00:00+03:00") == "2026-11-03T12:00:00Z"
    assert normalise_modified(1_793_707_200_000) == "2026-11-03T12:00:00Z"
    assert normalise_modified("yesterday") is None and normalise_modified(None) is None


MOD = "2026-10-23T09:00:00Z"


@pytest.mark.parametrize("written, modified, document", [
    ("15 January 2027", None, "2027-01-15"),              # a date with its year resolves alone
    ("22.10.", MOD, "2026-10-22"),                        # day and month, trailing dot, against the modification time
    ("22.10.", None, None),                               # no reference: null
    ("15 сентября", MOD, "2026-09-15"),
    ("сентябрь 2026", MOD, None),                         # a month is not a day
    ("2026", MOD, None),
    ("Q1 2027", MOD, None),                               # prose outside the grammar
    ("with the year unwritten", None, None),
    (None, MOD, None),
])
def test_the_document_date_is_set_only_when_it_resolves_to_one_day(written, modified, document):
    refs = resolve_references(written, False, modified)
    assert refs.document_date == document and refs.document_as_written == written
    assert refs.meeting_date is None and refs.meeting_as_written is None     # a note that records no meeting


def test_a_meeting_note_has_the_meeting_date_of_the_same_row():
    refs = resolve_references("3 ноября", True, "2026-11-03T12:00:00.000Z")
    assert refs.document_date == refs.meeting_date == "2026-11-03"
    assert refs.as_batch() == {"document_date": "2026-11-03", "meeting_date": "2026-11-03", "modified_at": "2026-11-03T12:00:00Z"}
    assert refs.as_draft()["document_date"] == {"as_written": "3 ноября", "resolved": "2026-11-03"}


def test_the_yearless_date_is_read_from_the_nearest_year():
    assert resolve_references("30.12.", True, "2027-01-02T00:00:00Z").meeting_date == "2026-12-30"


def test_eligible_runs_are_joined_with_nothing_between_and_digested_as_bytes():
    class Reader:
        def read_note(self, raw):
            return {"source": "ab\nÜcd\nef".encode(), "header": {}, "fragments": [], "spans": {}, "guide": [],
                    "eligible_runs": [(0, 2), (3, 6)]}

    read = note_mod.read_note_bytes(b"x", Reader())
    assert read.eligible.text == "abÜc"
    assert read.eligible.sha256 == hashlib.sha256("abÜc".encode()).hexdigest()
    assert [s.char_start for s in read.eligible.segments] == [0, 2]


def versioned_note(source):
    digest = hashlib.sha256(source).hexdigest()
    return (
        f"---\nkind: text\nenrich_format_version: 1\nsource_bytes: {len(source)}\n"
        f"source_sha256: sha256:{digest}\ndoc_type: note\nsummary: A workshop plan.\n"
        "title: Workshop\nmentions:\n"
        "  - {id: m1, name: 'Róisín', type: Person, anchors: [mdfy-v3-0-f1]}\n"
        "  - {id: m2, name: Marlow, type: Project, anchors: [mdfy-v3-0-f1]}\n"
        "  - {id: m3, name: Hidden, type: Person, anchors: [mdfy-v3-0-f1]}\n"
        "---\n\n<!--mdfy-v3-0-guide-->\n## Contents\n<!--mdfy-v3-0-guide-end-->\n"
        '<!--mdfy-v3-0-open-f1--><a id="mdfy-v3-0-f1"></a>\n'
    ).encode() + source + (b"" if source.endswith(b"\n") else b"\n") + b"<!--mdfy-v3-0-close-f1-->\n"


def test_versioned_note_keeps_typed_literal_seeds_and_source_coordinates():
    source = "---\nprivate: Hidden\n---\n# Workshop\nRóisín leads Marlow.".encode()
    read = note_mod.read_note_bytes(versioned_note(source))
    assert read.source == source
    assert read.eligible.text == "# Workshop\nRóisín leads Marlow."
    assert read.seeds.mentions() == [("Róisín", "person"), ("Marlow", "project")]
    assert read.seeds.mentions(lambda label: "person" if label == "Person" else None) == [("Róisín", "person")]
    assert read.fragments[0]["anchor"] == "mdfy-v3-0-f1"
    lo, hi = read.seeds.title.passage.byte_range
    assert read.source[lo:hi] == b"Workshop"


def test_versioned_note_with_tampered_source_is_refused():
    published = versioned_note(b"# Workshop\nMarlow.\n")
    with pytest.raises(note_mod.ReaderRefused) as failure:
        note_mod.read_note_bytes(published.replace(b"Marlow.\n<!--", b"Milton.\n<!--"))
    assert str(failure.value.__cause__) == "harness_source_digest"


def test_versioned_crlf_source_excludes_front_matter_even_if_runs_cover_it():
    source = "---\r\nprivate: Hidden\r\n---\r\n# Workshop\r\nRóisín leads Marlow.\r\n".encode()
    published = versioned_note(source).replace(b"kind: text\n", f"kind: pdf\neligible_runs: [[0, {len(source)}]]\n".encode())
    read = note_mod.read_note_bytes(published)
    assert read.source == source
    assert read.eligible.text == "# Workshop\r\nRóisín leads Marlow.\r\n"
    assert read.seeds.mentions() == [("Róisín", "person"), ("Marlow", "project")]


def test_versioned_nontext_requires_trusted_eligible_runs():
    published = versioned_note(b"# Workshop\nMarlow.\n").replace(b"kind: text\n", b"kind: pdf\n")
    with pytest.raises(note_mod.ReaderRefused):
        note_mod.read_note_bytes(published)


def test_versioned_header_at_the_reader_limit_selects_the_same_reader():
    reader = note_mod.load_reader(format_name="harness")
    published = versioned_note(b"# Workshop\nMarlow.\n")
    first, body = published[4:].split(b"\n---\n\n", 1)
    padded = b"\nextra: " + b"x" * (reader.MAX_HEADER_BYTES - len(first) - len(b"\nextra: "))
    bounded = b"---\n" + first + padded + b"\n---\n\n" + body
    assert reader.has_version(bounded)
    assert reader.read_note(bounded)["source"] == b"# Workshop\nMarlow.\n"


def test_versioned_note_with_another_original_cannot_reach_extraction(tmp_path):
    from extraction_support import params
    from helpers import Env
    from kos_graph.extraction.run import process_note

    env = Env(tmp_path)
    published = versioned_note(b"# Workshop\nMarlow.\n").replace(
        b"kind: text\n", b"kind: text\nsha256: " + b"a" * 64 + b"\n")
    result = process_note(params(env.store, registry=env.reg), content_id="sha256:" + "b" * 64,
                          note=published, epoch=0)
    assert (result.result, result.reason) == ("skipped", "source_content_mismatch")
