"""Capture the model inputs and saved note when PDF pages have different origins."""

import json
import sqlite3
from contextlib import closing

import pytest

from memory_os import section_models
from memory_os.converters import pdf_text
from memory_os.facts import READ_ORDER
from memory_os.model_roles import ModelError, ModelRoles
from memory_os.notes import split_note
from memory_os.section_windows import SectionSource
from pdf_note_reader import read_note
from test_door_models import running
from test_pdf_routes import HIDDEN, IMAGE, text
from test_pdf_scan_enrich import (
    MIXED_VISUAL, OTHER_OCR, ROLE, Transport, claim, reading, restricted, saved_conversion, source_pdf,
)


TITLE = "Native Ledger"
NATIVE = "The native gauge reads 55 cm."
SCAN = "Échelle bleue : 17 minutes."
SHARED = "Shared reading 447."
OCR = f"References\n\n{SCAN}\n\n{SHARED}"


class GroundingTransport(Transport):
    def discover(self, rows):
        answer = super().discover(rows)
        section = answer["sections"][0]
        section["claims"] = [claim(quote) for quote in (NATIVE, SCAN, SHARED)]
        section["credits"] = [{"role": "title", "value": TITLE, "quote": TITLE}]
        facts = {key: [] for key in READ_ORDER}
        facts["quantity"] = [
            {"statement": quote, "quote": quote, "amount": amount}
            for quote, amount in ((NATIVE, "55 cm"), (SCAN, "17 minutes"), (SHARED, "447"))
        ]
        answer["facts"] = facts
        return answer


@pytest.mark.parametrize("include_ocr", [True, False])
def test_hybrid_resume_checks_ocr_scope_and_preserves_native_evidence(tmp_path, monkeypatch, caplog, include_ocr):
    mixed = b" ".join((text(TITLE.encode(), y=330), text(NATIVE.encode(), y=310),
                      text(SHARED.encode(), y=290), text(HIDDEN, mode=3, y=270), IMAGE))
    instance, source, digest = source_pdf(tmp_path, [
        IMAGE, mixed, IMAGE, IMAGE, text(b"Closing ledger entry."),
    ])
    credit = {"role": "author", "value": "A. Example", "quote": "Author: A. Example"}
    ocr = OCR + "\n\n" + credit["quote"]
    crossing = SCAN + "\n\n" + SHARED
    transport = GroundingTransport(monkeypatch, [
        reading(ocr.replace("\n", "\r\n"), (SCAN, crossing), [credit]),
        reading(MIXED_VISUAL, (MIXED_VISUAL,)),
        ModelError("model_refused"),
        reading(OTHER_OCR, (OTHER_OCR,)),
    ])
    base = saved_conversion(instance, source, digest)
    base_header, base_body = split_note(base["note"]["markdown"])
    caplog.set_level("INFO")
    with running(instance, restricted(digest, 1 if include_ocr else 3)) as door:
        final = door.get(digest, 3, "resumed")
    assert final["final"] and final["reason"] == "described" and final["epoch"] == base["epoch"]
    assert len(transport.page_requests) == 4
    native = f"{TITLE}\n{NATIVE}\n{SHARED}\n\nClosing ledger entry."
    assert transport.discovered_text() == [f"{ocr}\n\n{native}" if include_ocr else native]
    reduction, = transport.reductions
    assert all(row.keys() == {"id", "title", "summary", "keywords", "eligible_bytes", "local_bytes"}
               for row in reduction)
    assert all(value not in json.dumps(reduction, ensure_ascii=False)
               for value in (MIXED_VISUAL, OTHER_OCR, HIDDEN.decode(), SCAN))
    result = read_note(final["note"]["markdown"])
    header = result["header"]
    assert result["body"] == base_body.encode()
    assert header["page_evidence"] == base_header["page_evidence"]
    assert header["document_credits"]["title"]["value"] == TITLE
    assert header["document_credits"]["title"]["evidence"]["source"] == "native"
    if include_ocr:
        assert header["document_credits"]["authors"] == base_header["document_credits"]["authors"]
    else:
        assert "authors" not in header["document_credits"]
    section, = header["section_toc"].values()
    claims = {(claim["evidence"]["quote"], claim["evidence"]["source"]) for claim in section["claims"]}
    existing_claims = {(NATIVE, "native"), (MIXED_VISUAL, "page_model")}
    assert claims == (existing_claims | {(SCAN, "page_model"), (crossing, "page_model")}
                      if include_ocr else existing_claims | {(SHARED, "native")})
    assert [fact["amount"]["value"] for fact in header["facts"] if "amount" in fact] == (["55 cm"] if include_ocr else ["55 cm", "447"])
    for record in section["claims"]:
        evidence = record["evidence"]
        assert result["body"][evidence["start_byte"]:evidence["end_byte"]] == evidence["quote"].encode()
    assert any("[PROVENANCE_VERIFIED]" in line and "route=hybrid" in line for line in caplog.messages)


@pytest.mark.parametrize("tampered", [False, True])
def test_hybrid_pending_original_wire_keeps_ocr_order(tmp_path, monkeypatch, tampered):
    instance, source, digest = source_pdf(tmp_path, [text(NATIVE.encode()), IMAGE, text(TITLE.encode())])
    transport = Transport(monkeypatch, [reading(SCAN)])
    base = saved_conversion(instance, source, digest)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        provenance = json.loads(db.execute("SELECT provenance FROM items").fetchone()[0])
        del provenance["visual_evidence"]
        if tampered:
            provenance["spans"][0]["end_byte"] += 1
        db.execute("UPDATE items SET provenance = ?", (json.dumps(provenance),))

    with running(instance, ModelRoles(text_role=ROLE, page_role=ROLE)) as door:
        final = door.get(digest, 3, "resumed")
    assert len(transport.page_requests) == 1
    if tampered:
        assert final["reason"] == "section_map_invalid" and final["note"] == base["note"]
        assert transport.discovered_text() == transport.reductions == []
        return
    assert final["reason"] == "described"
    assert transport.discovered_text() == [f"{NATIVE}\n\n{SCAN}\n\n{TITLE}"]
    assert read_note(final["note"]["markdown"])["body"] == split_note(base["note"]["markdown"])[1].encode()


def test_hybrid_discovery_and_reduction_cover_each_section_in_order(tmp_path, monkeypatch):
    class BoundaryTransport(Transport):
        def discover(self, rows):
            answer = super().discover(rows)
            answer["sections"][0]["summary"] = "Comparison of fictional readings. " * 9 + "End."
            return answer

    windows = SectionSource.windows
    monkeypatch.setattr(SectionSource, "windows", lambda self: windows(self, cap=38))
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 600)
    first, second = "Blue frame stays upright.", "Only then open the exhibit."
    ocr = first + "\n\n" + second
    instance, source, digest = source_pdf(tmp_path, [text(NATIVE.encode()), IMAGE, text(TITLE.encode())])
    transport = BoundaryTransport(monkeypatch, [reading(ocr, (first, ocr, second))])
    base = saved_conversion(instance, source, digest)

    with running(instance, ModelRoles(text_role=ROLE, page_role=ROLE)) as door:
        final = door.get(digest, 3, "resumed")
    assert final["reason"] == "described"
    # The windows are in flight together, so the order of the requests is not the order of the windows.
    assert sorted(transport.discovered_text()) == sorted([NATIVE + "\n\n", first + "\n\n", second + "\n\n", TITLE])
    result = read_note(final["note"]["markdown"])
    assert result["body"] == split_note(base["note"]["markdown"])[1].encode()
    header = result["header"]
    sections = header["section_toc"]
    leaves = [row["id"] for request in transport.reductions for row in request if "id" in row]
    assert sorted(leaves) == sorted(sections) and len(transport.reductions) > len(leaves)  # level 1 is in flight together
    final_coverage = transport.reductions[-1]
    assert final_coverage[0]["first"] == 1 and final_coverage[-1]["last"] == len(sections)
    assert [[row["evidence"]["quote"] for row in section["claims"] if row["evidence"]["source"] == "page_model"]
            for section in sections.values()] == [[], [first], [second], []]
    assert {row["evidence"]["quote"] for row in header["page_evidence"][0]["claims"]} == {first, second, ocr}


def test_hybrid_native_fact_quote_cannot_cross_a_section_boundary(tmp_path, monkeypatch):
    class FactTransport(Transport):
        def discover(self, rows):
            answer = super().discover(rows)
            answer["facts"]["quantity"] = [
                {"statement": NATIVE, "amount": "55 cm", "quote": NATIVE},
                {"statement": "The second gauge reads 55 cm.", "amount": "55 cm",
                 "quote": NATIVE + "\n# Second gauge"},
            ]
            return answer

    page = text(NATIVE.encode(), y=250) + b" " + text(b"# Second gauge", y=231)
    instance, source, _ = source_pdf(tmp_path, [page, IMAGE])
    transport = FactTransport(monkeypatch, [reading(SCAN)])
    transport.starts = (1, 2)

    with running(instance, ModelRoles(text_role=ROLE, page_role=ROLE)) as door:
        final = door.submit(str(source), 3, "submitted")
    assert final["reason"] == "described"
    note = read_note(final["note"]["markdown"])
    first, second = note["header"]["section_toc"].values()
    facts = note["header"]["facts"]
    assert facts[0]["evidence"][0]["quote"] == NATIVE and facts[0]["topic"] == next(iter(note["header"]["section_toc"]))
    assert len(facts) == 1 and "facts" not in first and "facts" not in second


@pytest.mark.parametrize("native_credit", [True, False])
def test_excluded_scan_credit_cannot_withhold_native_identity(tmp_path, monkeypatch, native_credit):
    class IdentityTransport(Transport):
        def discover(self, rows):
            answer = super().discover(rows)
            title = {"value": TITLE, "quote": TITLE}
            answer["sections"][0]["credits"] = [{"role": "title", **title}] if native_credit else []
            answer["facts"]["identity"] = [{"field": "title", "role": "", **title}]
            return answer

    instance, source, digest = source_pdf(tmp_path, [text(TITLE.encode()), IMAGE])
    scanned_title = {"role": "title", "value": "Scanned insert", "quote": "Title: Scanned insert"}
    transport = IdentityTransport(monkeypatch, [reading(scanned_title["quote"], (scanned_title["quote"],),
                                                       [scanned_title])])
    base = saved_conversion(instance, source, digest)
    assert base["note"]["header"]["document_credits"]["title"]["value"] == scanned_title["value"]

    with running(instance, restricted(digest, 1)) as door:
        final = door.get(digest, 3, "resumed")
        saved = json.loads(door.store.item(digest)["provenance"])
    assert final["reason"] == "described"
    assert len(transport.page_requests) == 1 and transport.discovered_text() == [TITLE]
    note = read_note(final["note"]["markdown"])
    identity, = note["identity"]
    assert identity["values"] == {"title": TITLE}
    if native_credit:
        assert note["header"]["document_credits"]["title"]["evidence"]["source"] == "native"
    else:
        assert "title" not in note["header"]["document_credits"]
        assert note["header"]["facts"][0]["title"]["evidence"][0]["source"] == "native"
    assert note["header"]["page_evidence"] == base["note"]["header"]["page_evidence"]
    assert saved["visual_evidence"]["2"]["credits"] == [scanned_title]


@pytest.mark.parametrize(("case", "marker"), [
    ("read_scan", "\x02"), ("read_scan", "\ufffe"), ("refused_scan", "\x02"), ("failed_describe", "\x02"),
])
def test_hybrid_legacy_hyphens_use_the_current_body_after_authentication(tmp_path, monkeypatch, case, marker):
    mixed = text(b"work-) Tj 0 -16 Td (shop", y=250) + b" " + IMAGE
    if marker == "\ufffe":
        # Exercise PDFium's three-byte marker on the glyph-by-glyph path, which shifts later evidence.
        get_unicode = pdf_text.raw.FPDFText_GetUnicode
        is_hyphen = pdf_text.raw.FPDFText_IsHyphen

        def get_wide_marker(page, index):
            char = get_unicode(page, index)
            return 0xfffe if char == 2 and is_hyphen(page, index) else char

        monkeypatch.setattr(pdf_text.raw, "FPDFText_GetUnicode", get_wide_marker)
        mixed += b" " + text(HIDDEN, mode=3, y=200)
    instance, source, digest = source_pdf(tmp_path, [mixed, IMAGE])
    scan_credit = {"role": "author", "value": "A. Example", "quote": "Author: A. Example"}
    ocr = f"{SCAN}\n\n{scan_credit['quote']}"
    scan_answer = (ModelError("model_refused") if case == "refused_scan"
                   else reading(ocr, (SCAN,), [scan_credit]))
    transport = Transport(monkeypatch, [reading(MIXED_VISUAL, (MIXED_VISUAL,)), scan_answer])
    with monkeypatch.context() as previous:
        previous.setattr(pdf_text.raw, "FPDFText_IsHyphen", lambda *args, **_: 0)
        base = saved_conversion(instance, source, digest)
    _, old_body = split_note(base["note"]["markdown"])
    assert old_body.startswith(f"work{marker}shop\n\n")
    if case == "failed_describe":
        transport.failure = "model_refused"

    with running(instance, ModelRoles(text_role=ROLE, page_role=ROLE)) as door:
        final = door.get(digest, 3, "resumed")
    assert final["epoch"] == base["epoch"] and len(transport.page_requests) == 2
    expected = "work-shop" if case == "refused_scan" else f"work-shop\n\n{ocr}"
    assert transport.discovered_text() == [expected]
    if case == "failed_describe":
        assert final["reason"] == "model_refused" and final["note"] == base["note"]
        return
    assert final["reason"] == "described"
    note = read_note(final["note"]["markdown"])
    assert note["body"] == old_body.replace(f"work{marker}shop", "work-shop", 1).encode()
    header = note["header"]
    evidence = [row["evidence"] for entry in header["page_evidence"] for row in entry["claims"]]
    if case == "read_scan":
        evidence.append(header["document_credits"]["authors"][0]["evidence"])
    assert {record["quote"] for record in evidence} == (
        {MIXED_VISUAL} if case == "refused_scan" else {MIXED_VISUAL, SCAN, scan_credit["quote"]}
    )
    for record in evidence:
        quote = record["quote"].encode()
        start = note["body"].index(quote)
        assert (record["start_byte"], record["end_byte"]) == (start, start + len(quote))
        assert old_body.encode().index(quote) - start == len(marker.encode()) - 1
        assert record["source"] == "page_model"
