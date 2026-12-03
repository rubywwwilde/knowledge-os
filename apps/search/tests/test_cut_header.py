"""The cut of the notes whose header holds the items (SPEC-073): compact 6, speech 5, PDF fact version 2.

The compact and speech cards come from the readers' entries, which the pipeline module's scenarios own. Tests here run on
the golden notes of those versions when the module has them; the PDF cut reads the header itself and is tested on a note
made from the fact-version-1 golden."""

from __future__ import annotations

import re

import pytest
import yaml

from kos_search import cut as cut_module
from kos_search import readers
from kos_search.cut import cut_note
from support import FIXTURES, check_units, compact_regions, plain_note

MODULE_FIXTURES = FIXTURES.parent.parent.parent / "mdfy-pipeline" / "tests" / "fixtures"
NEW_COMPACT = sorted(MODULE_FIXTURES.glob("text_v6*/*.md"))
NEW_SPEECH = sorted(MODULE_FIXTURES.glob("speech_v5*/*.md"))
NEW_PDF = sorted(MODULE_FIXTURES.glob("pdf_facts_v2*/*.md"))
VALUE_FIELDS = ("title", "force", "target", "value", "amount", "date", "author", "period", "party", "role")


def split(raw: bytes) -> tuple[dict, bytes]:
    end = raw.index(b"\n---\n\n", 3)
    return yaml.safe_load(raw[4:end]), raw[end + 6:]


def pdf_version_2() -> bytes:
    """The fact-version-1 golden moved to fact version 2 as SPEC-073 says: top-level `facts`, credit identity first."""
    header, body = split((FIXTURES.parent.parent.parent / "mdfy-pipeline" / "tests" / "fixtures" / "pdf_facts" / "facts.md").read_bytes())
    facts = [{"id": "k1", "kind": "identity", "source": "credit", "title": {"value": header["document_credits"]["title"]["value"],
                                                                           "evidence": header["document_credits"]["title"]["evidence"]},
              "anchors": ["mdfy-smap-0-1"]}]
    for key, entry in header["section_toc"].items():
        for fact in entry.pop("facts"):
            record = {**fact, "id": f"k{len(facts) + 1}", "topic": key, "anchors": [key]}
            facts.append(record)
    header["fact_version"] = 2
    header["facts"] = facts
    ordered = {}
    for name, value in header.items():
        if name == "document_credits":
            ordered["facts"] = facts
        if name != "facts":
            ordered[name] = value
    return b"---\n" + yaml.safe_dump(ordered, sort_keys=False, allow_unicode=True).encode() + b"---\n\n" + body


@pytest.fixture
def pdf_stub_reader(monkeypatch):
    """The PDF cut asks the module's reader to validate the note; the module's own reader tests cover that. Here only the
    cut's reading of the header is under test, so the reader accepts."""
    real = readers.load

    class Accept:
        @staticmethod
        def read_note(raw):
            return {}

    monkeypatch.setattr(readers, "load", lambda name: Accept if name == "pdf" else real(name))
    monkeypatch.setattr(cut_module.readers, "load", readers.load)


def test_a_fact_version_2_pdf_makes_one_fact_card_per_top_level_record_except_credit_records(pdf_stub_reader):
    raw = pdf_version_2()
    header, _ = split(raw)
    cut = cut_note(raw)
    assert cut.reader == "pdf" and cut.refusal is None, cut.refusal
    facts = [card for card in cut.cards if card.type == "fact"]
    expected = [r for r in header["facts"] if r.get("source") != "credit"]
    assert expected
    for record in expected:
        values = ([record["statement"]] if record.get("statement") else []) + [record[n]["value"] for n in VALUE_FIELDS if n in record]
        card = next((c for c in facts if c.card_id == record["id"]), None)
        # A card of at most three words is a bare value and is never indexed (DEC-065); the rest are indexed.
        if card is None:
            assert sum(1 for w in " · ".join(values).split() if any(ch.isalnum() for ch in w)) <= 3
        else:
            assert card.text == " · ".join(values) and card.unit_id == "s1"
    assert not any(c.card_id == "k1" for c in cut.cards)   # the credit-sourced identity record
    assert any(c.type == "section" for c in cut.cards)


def test_a_fact_version_2_pdf_card_cites_the_unit_of_its_first_evidence_byte(pdf_stub_reader):
    raw = pdf_version_2()
    header, _ = split(raw)
    record = next(r for r in header["facts"] if r.get("statement") and r.get("source") != "credit")
    cut = cut_note(raw)
    card = next(c for c in cut.cards if c.card_id == record["id"])
    unit = next(u for u in cut.units if u.unit_id == card.unit_id)
    assert unit.source_start <= record["evidence"][0]["start_byte"] < unit.source_end


def test_fact_version_1_and_an_unknown_fact_version_are_cut_as_before():
    golden = (MODULE_FIXTURES / "pdf_facts" / "facts.md").read_bytes()
    one = cut_note(golden)
    assert one.reader == "pdf" and one.refusal is None
    three = cut_note(golden.replace(b"fact_version: 1", b"fact_version: 3"))
    assert three.reader == "fallback" and three.refusal == "no_facts" and three.attempted == "pdf"


@pytest.mark.parametrize("version", [3, 4, 6])
def test_the_compact_versions_go_to_the_compact_reader_and_5_does_not(version):
    raw = plain_note("text", "# Title\n\nBody.\n", section_map_version=version, evidence_version=2)
    assert cut_note(raw).attempted == "compact"   # the reader refuses this bare note; the dispatch is what is tested
    five = cut_note(plain_note("text", "# Title\n\nBody.\n", section_map_version=5, evidence_version=2))
    assert five.reader == "fallback" and five.refusal == "unknown_section_map_version"   # DEC-075: 5 is an unknown version, named


@pytest.mark.parametrize("path", NEW_COMPACT, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_a_compact_version_6_golden_is_cut_by_fragment_with_cards_of_the_same_types(path):
    raw = path.read_bytes()
    cut = cut_note(raw)
    assert cut.reader == "compact" and cut.refusal is None, cut.refusal
    check_units(raw, cut, compact_regions(raw))
    assert {c.type for c in cut.cards} <= {"brief", "contents", "fact", "outcome", "credit", "note"}
    assert all(c.unit_id in {u.unit_id for u in cut.units} for c in cut.cards if c.type != "note")
    assert not any(re.fullmatch(r"d[0-9]+", c.card_id) for c in cut.cards)   # dates get no card


@pytest.mark.parametrize("path", NEW_SPEECH, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_a_speech_version_5_golden_is_cut_in_windows_with_cards_of_the_same_types(path):
    raw = path.read_bytes()
    cut = cut_note(raw)
    assert cut.reader == "speech" and cut.refusal is None, cut.refusal
    assert {c.type for c in cut.cards} <= {"brief", "contents", "fact", "outcome", "note"}
    assert all(c.unit_id in {u.unit_id for u in cut.units} for c in cut.cards if c.type != "note")


@pytest.mark.parametrize("path", NEW_PDF, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_a_pdf_fact_version_2_golden_is_cut_by_section_with_fact_cards(path):
    raw = path.read_bytes()
    cut = cut_note(raw)
    assert cut.reader == "pdf" and cut.refusal is None, cut.refusal
    assert all(c.unit_id for c in cut.cards if c.type != "note")


@pytest.mark.parametrize("version", [0, 5, 7, 99, "6", [6]])
def test_a_compact_note_of_an_unknown_section_map_version_is_cut_by_headings_with_the_refusal_named(version):
    raw = plain_note("text", "# Title\n\nBody.\n", section_map_version=version, evidence_version=2)
    cut = cut_note(raw)
    assert (cut.reader, cut.refusal, cut.attempted) == ("fallback", "unknown_section_map_version", "compact")
    assert cut.units   # cut by its headings, never raised


@pytest.mark.parametrize("version", [1, 2])
def test_an_earlier_marker_on_an_office_note_keeps_its_own_cut(version):
    raw = plain_note("xlsx", "# Title\n\nBody.\n", section_map_version=version)
    assert cut_note(raw).refusal != "unknown_section_map_version"
