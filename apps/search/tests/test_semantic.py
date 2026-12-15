from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
from types import SimpleNamespace

import pytest
import yaml

from kos_search.cut import LIMIT, SourceContentMismatch, cut_note
from kos_search.embed import VectorEngine
from kos_search.rank import by_exact, search, unit_answer
from kos_search.rerank import Reranked
from kos_search.store import Index


CONTENT = "sha256:" + "1" * 64
PREFIX = "mdfy-v3-17-"


def anchor(number):
    return f"{PREFIX}f{number}"


def digest(data):
    return "sha256:" + sha256(data).hexdigest()


def published(fragments, **header):
    source = b"".join(fragments)
    fields = {"kind": "pdf", "doc_type": "document", "summary": "Fictional source.",
              "sha256": CONTENT.removeprefix("sha256:"), "enrich_format_version": 1,
              "source_bytes": len(source), "source_sha256": digest(source), **header}
    front = "---\n" + yaml.safe_dump(fields, allow_unicode=True) + "---\n\n"
    guide = [f"<!--{PREFIX}guide-->\n## Contents\n"]
    for topic in fields.get("topics", []):
        links = " ".join(f"[§{name.removeprefix(PREFIX + 'f')}](#{name})" for name in topic["anchors"])
        guide.append(f"- {topic['title']} {links} <!--{PREFIX}{topic['id']}-->\n")
    guide.append(f"<!--{PREFIX}guide-end-->\n")
    note = bytearray(front.encode() + "".join(guide).encode())
    for number, payload in enumerate(fragments, 1):
        opening = f'<!--{PREFIX}open-f{number}--><a id="{anchor(number)}"></a>\n'
        closing = f"<!--{PREFIX}close-f{number}-->\n"
        note.extend(opening.encode() + payload + (b"" if payload.endswith(b"\n") else b"\n") + closing.encode())
    return bytes(note)


def extent(start, stop):
    return {"start_byte": start, "end_byte": stop}


def pack_metadata(value):
    encoded = json.dumps(value, ensure_ascii=False)
    return {"version": 1, "sha256": digest(encoded.encode()), "json": encoded}


def metadata_for(note, source, rows):
    return {"content_id": CONTENT, "note_content_id": digest(note), "source_sha256": digest(source), "fragments": rows}


def test_one_linked_entry_adds_no_candidate_beyond_its_units(tmp_path, monkeypatch):
    source = [b"First bench card.\n\n", b"Second bench card.\n\n", b"Third bench card.\n\n", b"Matched fuse value is 614.\n"]
    note = published(source, topics=[{"id": "t1", "title": "Bench procedure",
                   "description": "One shared description", "anchors": [anchor(n) for n in range(1, 5)]}])
    index = Index(tmp_path).open()
    try:
        index.replace_note(CONTENT, digest(note), 0, len(note), cut_note(note))
        docs = {(row["kind"], row["unit_id"]): row["doc"] for row in index.reader().execute(
            "SELECT doc, kind, unit_id FROM docs WHERE unit_id IS NOT NULL")}
        # A topic with four links is four cards; it is still one piece of retrieval evidence.
        assert len(docs) == 8
        ranking = [(docs["card", anchor(n)], 1.0) for n in range(1, 5)]
        ranking.extend((docs["unit", anchor(n)], value) for n, value in ((4, 0.98), (1, 0.79), (2, 0.78), (3, 0.77)))
        vectors = VectorEngine(index, None)
        monkeypatch.setattr(vectors, "precheck", lambda: None)
        monkeypatch.setattr(vectors, "query_vector", lambda *_: SimpleNamespace(
            embed_ms=0, requests=0, costs=[], status=None, vector=None))
        monkeypatch.setattr(vectors, "rank", lambda *_: ranking)
        seen = []

        def rerank(_query, documents, _operation):
            seen.extend(documents)
            return Reranked(scores=[float("614" in item) for item in documents], requests=1)

        answer = search(index, vectors, {"query": "unrelated", "versions": "all", "units_per_note": 3}, "test",
                        SimpleNamespace(precheck=lambda: None, rerank=rerank))
        # SPEC-068 Amendment 1: the candidates are the note's reached units, taken before the per-note cap (4 here); the four
        # cards of the one linked entry add no document of their own
        assert len(seen) == 4 and any("614" in item for item in seen)
        assert [unit["anchor"] for unit in answer["notes"][0]["units"]] == [anchor(4), anchor(1), anchor(2)]
        # the repeated-cards rule: with no reranker the four cards of the one entry count once, so the passage order holds
        plain = search(index, vectors, {"query": "unrelated", "versions": "all", "units_per_note": 3}, "test")
        units = plain["notes"][0]["units"]
        assert [unit["anchor"] for unit in units] == [anchor(4), anchor(1), anchor(2)]
        assert units[0]["score"] > units[1]["score"]
    finally:
        index.close()


def test_copied_card_does_not_make_a_literal_name_common(tmp_path):
    source = [f"Bench section {number}.\n\n".encode() for number in range(1, 6)]
    source.append("Амина checked the last marker.\n".encode())
    note = published(source, topics=[{"id": "t1", "title": "Shared contact details", "description": "Contact Амина",
                     "anchors": [anchor(number) for number in range(1, 7)]}])
    index = Index(tmp_path).open()
    try:
        index.replace_note(CONTENT, digest(note), 0, len(note), cut_note(note))
        ranking, reason = by_exact(index, "Кто такая Амина?", None)
        matching = index.doc_rows([doc for doc, _ in ranking])
        assert reason is None
        assert any(row["kind"] == "unit" and row["unit_id"] == anchor(6) for row in matching.values())
    finally:
        index.close()


@pytest.mark.parametrize(("lexical", "chosen"), [(0.37, 4), (0.40, 3)])
def test_a_near_tied_last_slot_uses_the_fragment_vector(tmp_path, monkeypatch, lexical, chosen):
    source = [f"Bench section {number}.\n\n".encode() for number in range(1, 6)]
    note = published(source)
    index = Index(tmp_path).open()
    try:
        index.replace_note(CONTENT, digest(note), 0, len(note), cut_note(note))
        docs = dict(index.reader().execute("SELECT unit_id, doc FROM docs WHERE kind = 'unit'"))
        passage = lambda number: docs[anchor(number)]
        monkeypatch.setattr(index, "by_words", lambda *_: [(passage(1), 1), (passage(3), lexical), (passage(5), 0)])
        monkeypatch.setattr("kos_search.rank.by_exact", lambda *_: ([(passage(n), 1) for n in range(1, 6)], None))
        vectors = VectorEngine(index, None)
        monkeypatch.setattr(vectors, "precheck", lambda: None)
        monkeypatch.setattr(vectors, "query_vector", lambda *_: SimpleNamespace(
            embed_ms=0, requests=0, costs=[], status=None, vector=None))
        monkeypatch.setattr(vectors, "rank", lambda *_: [
            (passage(n), score) for n, score in ((1, 1), (2, 0.9), (4, 0.65), (3, 0.47), (5, 0))])
        answer = search(index, vectors, {"query": "bench", "versions": "all", "units_per_note": 3}, "test")
        assert {unit["anchor"] for unit in answer["notes"][0]["units"]} == {anchor(1), anchor(2), anchor(chosen)}
    finally:
        index.close()


def test_rerank_context_uses_the_source_title_and_first_linked_topic():
    first = '---\r\ntitle: "Élodie’s inspection"\r\n---\r\n\r\nOpening notes.\r\n'.encode()
    second = b"Recorded fuse value 614.\n"
    topics = [{"id": "t1", "title": "Electrical readings", "anchors": [anchor(2)]},
              {"id": "t2", "title": "Other procedures", "anchors": [anchor(2)]}]
    with_source_title = cut_note(published([first, second], topics=topics))
    assert with_source_title.meta.topic is None
    assert with_source_title.units[-1].context == "Electrical readings · Other procedures"
    projection = json.loads(with_source_title.units[-1].semantic)
    assert projection["rerankContext"] == "Élodie’s inspection · Electrical readings"
    assert with_source_title.units[-1].text.encode() == second
    explicit_title = cut_note(published([first, second], title="Verified publication title"))
    assert explicit_title.meta.topic == "Verified publication title"


def test_rerank_context_uses_only_a_valid_authored_date():
    source = b"---\r\ntitle: Inspection\r\ndate: 2026-03-28\r\n---\r\n\r\nA reading.\r\n"
    note = published([source], date="2030-12-31")
    unit = cut_note(note).units[0]
    assert json.loads(unit.semantic)["rerankContext"] == "Inspection\nSource date: 2026-03-28"
    assert unit.text.encode() == source
    assert "2026-03-28" not in unit.context
    invalid = source.replace(b"2026-03-28", b'"2026-02-30"')
    assert json.loads(cut_note(published([invalid])).units[0].semantic)["rerankContext"] == "Inspection"


def test_exact_fragments_restore_crlf_and_unterminated_line_with_semantic_context():
    first = b"---\r\nfixture: value\r\n---\r\n# Inspection\r\n\r\nAda verifies Valve.\r\n\r\n"
    second = "## Masqué\r\n\r\nBéla tags Probe".encode()
    note = published([first, second], title="Source title", summary="Fictional inspection.", tags=["must not index"],
                     topics=[{"id": "t1", "title": "Valves", "description": "Context for inspection",
                              "keywords": ["valve care", "valve care"], "anchors": [anchor(1), anchor(8)]},
                             {"id": "t2", "title": "Markers", "keywords": ["marker paint"], "anchors": [anchor(2)]}],
                     summary_points=[{"id": "b1", "statement": "Check the valve", "anchors": [anchor(1), anchor(1)]}],
                     outcomes=[{"id": "o1", "statement": "Probe tagged", "anchors": [anchor(2)]}],
                     mentions=[{"id": "m1", "type": "Person", "name": "Ada", "anchors": [anchor(1)]},
                               {"id": "m2", "type": "Product", "name": "Probe", "anchors": [anchor(2)]},
                               {"id": "m3", "type": "Person", "name": "Unknown", "anchors": [anchor(2)]}])
    cut = cut_note(note, content_id=CONTENT, note_content_id=digest(note))
    assert cut.reader == "semantic"
    assert cut.meta.terms == [("people", "ada")]
    assert cut.meta.tags == []
    assert cut.meta.topic == "Source title"
    assert [unit.text.encode() for unit in cut.units] == [first, second]
    assert [note[unit.note_start:unit.note_end] for unit in cut.units] == [first, second]
    assert [(unit.source_start, unit.source_end) for unit in cut.units] == [(0, len(first)), (len(first), len(first + second))]
    assert [unit.anchor for unit in cut.units] == [anchor(1), anchor(2)]
    left, right = [unit_answer(asdict(unit), 1, {"words"}, {"unit"}, 1) for unit in cut.units]
    assert left["fragment"]["metadata"] == {"headingPath": [], "topicIds": ["t1"], "mentionIds": ["m1"],
                                             "keywords": ["valve care"], "locations": []}
    assert right["fragment"]["metadata"]["headingPath"] == ["Inspection", "Masqué"]
    assert right["fragment"]["metadata"]["mentionIds"] == ["m2"]
    assert right["sourceRange"] == {"offset": len(first), "bytes": len(second)}
    assert right["fragment"]["sourceSha256"] == digest(first + second)
    assert {card.card_id: card.type for card in cut.cards} == {
        f"b1.{anchor(1)}": "brief", f"t1.{anchor(1)}": "contents", f"t2.{anchor(2)}": "contents",
        f"o1.{anchor(2)}": "outcome", "note": "note"}
    assert "valve care" in cut.units[0].context
    assert "valve care" not in cut.units[1].context
    assert "Valves" in cut.units[0].context and "Valves" not in cut.units[1].context
    assert "Markers" in cut.units[1].context and "Markers" not in cut.units[0].context
    assert "title" not in right["fragment"]["metadata"]
    assert cut.units[0].page_first is None


def test_trusted_content_mismatch_and_versioned_refusals_leave_legacy_reader_selection():
    source = "## Slide 2\n\nPressure is stable.\n".encode()
    note = published([source])
    with pytest.raises(SourceContentMismatch, match="source_content_mismatch"):
        cut_note(note, content_id="sha256:" + "2" * 64)
    missing_separator = note.replace(b"\n---\n\n", b"\n---\n", 1)
    changed_body = note.replace(b"Pressure is stable.", b"Pressure is rising.")
    wrong_version = published([source], enrich_format_version=3)
    for raw, reason in ((missing_separator, "harness_header_framing"),
                        (changed_body, "harness_source_digest"), (wrong_version, "harness_version_unsupported")):
        cut = cut_note(raw, content_id=CONTENT, fragment_metadata={"version": 1})
        assert (cut.reader, cut.attempted, cut.refusal) == ("fallback", "semantic", reason)
        assert cut.metadata_reason == "metadata_reader_refused"
        assert all(unit.semantic is None for unit in cut.units)
    legacy = note.replace(b"enrich_format_version: 1\n", b"", 1)
    assert cut_note(legacy).reader == "fallback"


def test_long_html_table_keeps_rows_parent_span_and_verified_subunit_pages():
    rows = [f"<tr>\n<td>{number}</td>\n<td>{'évaluation ' * 32}</td>\n</tr>\n" for number in range(1, 12)]
    heading = "# Pressure table\n\n<table>\n<tr>\n<th>Row</th>\n<th>Reading</th>\n</tr>\n"
    first_page = (heading + "".join(rows[:5])).encode()
    second_page = ("".join(rows[5:]) + "</table>\n").encode()
    source = first_page + second_page
    note = published([source])
    locations = [{"kind": "page", "number": 1, "source_range": extent(0, len(first_page))},
                 {"kind": "page", "number": 2, "source_range": extent(len(first_page), len(source)),
                  "bbox": {"origin": "top_left", "unit": "pt", "left": 1, "top": 2, "right": 3, "bottom": 4,
                           "page_width": 300, "page_height": 400}}]
    value = metadata_for(note, source, [{"anchor": anchor(1), "source_range": extent(0, len(source)),
                                        "title": "Verified pressure measured", "locations": locations}])
    envelope = pack_metadata(value)
    bare = cut_note(note, content_id=CONTENT)
    cut = cut_note(note, content_id=CONTENT, fragment_metadata=envelope)
    assert cut.metadata_sha256 == envelope["sha256"]
    assert cut.metadata_reason is None
    assert len(cut.units) > 1
    assert [(unit.unit_id, unit.note_start, unit.note_end) for unit in cut.units] == [
        (unit.unit_id, unit.note_start, unit.note_end) for unit in bare.units]
    # The note is a PDF (SPEC-106 Part 2): its table reads as plain cells, its byte ranges stay the raw source's.
    assert b"".join(source[unit.source_start:unit.source_end] for unit in cut.units) == source
    text = "\n".join(unit.text for unit in cut.units)
    assert not any(mark in text for mark in ("<table", "<tr", "<td", "<th", "</t"))
    assert text.count("évaluation") == 11 * 32 and all(f"\n{number} | " in text for number in range(2, 12))
    assert all(len(unit.text) <= LIMIT for unit in cut.units)
    for unit in cut.units[1:]:
        assert source[unit.source_start:unit.source_end].startswith(b"<tr>")
        assert unit.lead_in == "Row | Reading"
        assert unit.anchor == anchor(1)
    final = unit_answer(asdict(cut.units[-1]), 1, {"words"}, {"unit"}, 1)
    assert [location["number"] for location in final["locations"]] == [2]
    assert final["locations"][0]["sourceRange"] == final["sourceRange"]
    assert final["locations"][0]["bbox"]["pageWidth"] == 300
    assert [location["number"] for location in final["fragment"]["metadata"]["locations"]] == [1, 2]
    assert final["fragment"]["sourceRange"] == {"offset": 0, "bytes": len(source)}


def test_bad_metadata_is_refused_without_losing_verified_fragments():
    source = "évidence\n".encode()
    note = published([source])
    correct = metadata_for(note, source, [{"anchor": anchor(1), "source_range": extent(0, len(source)),
                                           "locations": [{"kind": "page", "number": 1,
                                                          "source_range": extent(0, len(source))}]}])
    wrong_range = deepcopy(correct)
    wrong_range["fragments"][0]["locations"][0]["source_range"]["start_byte"] = 1
    wrong_identity = {**correct, "note_content_id": CONTENT}
    duplicate = {**correct, "fragments": correct["fragments"] * 2}
    bad_address = deepcopy(correct)
    bad_address["fragments"][0]["locations"][0]["number"] = -1
    for value, reason in ((wrong_range, "metadata_location_range"), (wrong_identity, "metadata_identity_mismatch"),
                          (duplicate, "metadata_anchor_order"), (bad_address, "metadata_location_invalid")):
        cut = cut_note(note, content_id=CONTENT, fragment_metadata=pack_metadata(value))
        assert cut.reader == "semantic"
        assert (cut.metadata_sha256, cut.metadata_reason) == (None, reason)
        assert json.loads(cut.units[0].semantic)["locations"] == []
    envelope = pack_metadata(correct)
    assert cut_note(note, content_id=CONTENT, fragment_metadata={**envelope, "sha256": CONTENT}).metadata_reason == "metadata_digest_mismatch"
    omitted = {"version": 1, "sha256": envelope["sha256"], "omitted": "too_large"}
    assert cut_note(note, content_id=CONTENT, fragment_metadata=omitted).metadata_reason == "metadata_request_too_large"


def test_verified_sheet_and_timeline_metadata_keep_existing_address_projections():
    first, second = b"The spreadsheet entry.\n\n", b"The recording transcript.\n"
    note = published([first, second])
    first_span, second_span = extent(0, len(first)), extent(len(first), len(first + second))
    rows = [{"anchor": anchor(1), "source_range": first_span,
             "locations": [{"kind": "sheet", "number": 1, "name": "Intake", "from_cell": "D8", "to_cell": "J30",
                            "source_range": first_span}]},
            {"anchor": anchor(2), "source_range": second_span,
             "locations": [{"kind": "time", "start_ms": 17_000, "end_ms": 22_500, "source_range": second_span}]}]
    cut = cut_note(note, content_id=CONTENT, fragment_metadata=pack_metadata(metadata_for(note, first + second, rows)))
    assert cut.metadata_reason is None
    left, right = [unit_answer(asdict(unit), 1, {"words"}, {"unit"}, 1) for unit in cut.units]
    assert left["sheet"] == {"number": 1, "name": "Intake"}
    assert left["columns"] == "D-J"
    assert left["rows"] == {"first": 8, "last": 30}
    assert left["locations"][0]["fromCell"] == "D8"
    assert left["locations"][0]["toCell"] == "J30"
    assert right["time"] == {"startMs": 17_000, "endMs": 22_500}
    assert right["locations"][0]["sourceRange"] == right["sourceRange"]
