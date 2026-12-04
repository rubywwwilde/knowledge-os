"""Describe scanned PDFs through the Door and inspect the actual role inputs."""

import json
import sqlite3
from contextlib import closing
from dataclasses import replace

import pytest

from memory_os import door_steps, section_map, section_models
from memory_os.facts import READ_ORDER
from memory_os.model_roles import OPENAI_BASE, ModelError, ModelRoles, Role
from memory_os.notes import split_note
from memory_os.visual_evidence import PAGE_SCHEMA
from pdf_note_reader import read_note
from test_door import make_source
from test_door_models import describe_hold, running
from test_pdf_routes import HIDDEN, IMAGE, fixture_pdf, text


ROLE = Role("fictional.transport", OPENAI_BASE, "")
OCR = "Title: Glacier Observatory\n\nÉchelle de glace : 683.\n\nEncore une mesure."
OTHER_OCR = "Второй отчёт хранит код 914."
NATIVE = "Native sentence about a fictional spring."
MIXED_VISUAL = "The drawing contains identifier 479."


def claim(quote):
    return {"subject": "Sensor", "relation": "records", "object": "Test reading",
            "attribution": "Printed observation", "quote": quote}


def reading(transcription, quotes=(), credits=()):
    return {"text": transcription, "claims": [claim(quote) for quote in quotes], "credits": list(credits)}


class Transport:
    def __init__(self, monkeypatch, readings):
        self.readings = iter(readings)
        self.page_requests = []
        self.discovery = []
        self.reductions = []
        self.starts = (1,)
        self.failure = None
        monkeypatch.setattr(Role, "ask", self.ask)

    def ask(self, system, user, schema, timeout, **_):
        if schema is PAGE_SCHEMA:
            self.page_requests.append(user)
            assert user[-1]["image_url"]["url"].startswith("data:image/png;base64,")
            result = next(self.readings)
            if isinstance(result, ModelError):
                raise result
            return result
        rows = [json.loads(line) for line in user.splitlines()]
        if schema is section_models.SECTION_SCHEMA:
            self.discovery.append(rows)
            if self.failure:
                raise ModelError(self.failure)
            return self.discover(rows)
        self.reductions.append(rows)
        return {"doc_type": "note", "topic": "A fictional report",
                "summary": "The report summarizes the scanned measurements.",
                "tags": ["fixture"], "people": [], "organizations": [], "places": []}

    def discover(self, rows):
        facts = {key: [] for key in READ_ORDER}
        sent = "".join(row["text"] for row in rows)
        quote = sent.split("\n\n")[0]
        credit = {"role": "title", "value": "Glacier Observatory", "quote": quote}
        facts["identity"] = [{"field": "title", "value": credit["value"], "role": "", "quote": quote}]
        return {"sections": [
            {"start": start, "title": rows[start - 1]["text"].split()[0],
             "summary": "A fictional report.", "keywords": [rows[start - 1]["text"].split()[0]],
             "credits": [credit], "claims": [claim(quote)]}
            for start in self.starts
        ], "facts": facts}

    def discovered_text(self):
        return ["".join(row["text"] for row in request) for request in self.discovery]


def source_pdf(tmp_path, pages):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=fixture_pdf(pages))
    return instance, source, digest


def saved_conversion(instance, source, digest):
    hold, hooks = describe_hold()
    with running(instance, ModelRoles(page_role=ROLE), hooks) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(3)
        pending = door.get(digest, 0, "pending")
        assert not pending["final"] and pending["stages"]["convert"]["state"] == "done"
    return pending


def restricted(digest, *pages, role=ROLE, model=ROLE.name):
    return ModelRoles(page_role=ROLE, text_role=role, allowed_digest=digest,
                      allowed_pages=frozenset(pages), allowed_model=model)


def test_resumed_scan_reuses_only_approved_utf8_ranges_and_keeps_page_evidence(tmp_path, monkeypatch, caplog):
    instance, source, digest = source_pdf(tmp_path, [text(HIDDEN, mode=3) + b" " + IMAGE, IMAGE, IMAGE])
    credit = {"role": "title", "value": "Glacier Observatory", "quote": "Title: Glacier Observatory"}
    first_quote = "Échelle de glace : 683."
    crossing = first_quote + "\n\nEncore une mesure."
    transport = Transport(monkeypatch, [
        reading(OCR.replace("\n", "\r\n"), (first_quote, crossing), [credit]),
        ModelError("model_refused"),
        reading(OTHER_OCR, (OTHER_OCR,)),
    ])
    transport.starts = (1, 3)
    base = saved_conversion(instance, source, digest)
    base_header, base_body = split_note(base["note"]["markdown"])
    assert base_body == OCR + "\n\n" + OTHER_OCR + "\n"
    caplog.set_level("INFO")
    with running(instance, restricted(digest, 1)) as door:
        final = door.get(digest, 3, "resumed")
        assert final["final"] and final["reason"] == "described" and final["epoch"] == base["epoch"]
        events = door.changes(0, 200, digest, "feed")["items"]
        assert sum(event["change"] == "note_written" for event in events) == 2
        assert events[-2]["note_sha256"] == final["note"]["sha256"]
    assert len(transport.page_requests) == 3
    assert transport.discovered_text() == [OCR]
    assert len(transport.reductions) == 1
    assert [entry["title"] for entry in transport.reductions[0]] == ["Title:", "Encore"]
    assert all(entry.keys() == {"id", "title", "summary", "keywords", "eligible_bytes", "local_bytes"}
               for entry in transport.reductions[0])
    assert base["stages"]["convert"]["pages"] == final["stages"]["convert"]["pages"]
    assert final["stages"]["convert"]["pages"]["visual_unread"] == 1
    result = read_note(final["note"]["markdown"])
    header = result["header"]
    assert result["body"] == base_body.encode()
    assert header["page_evidence"] == base_header["page_evidence"]
    assert header["document_credits"] == base_header["document_credits"]
    assert header["document_credits"]["title"]["evidence"]["source"] == "page_model"
    sections = list(header["section_toc"].values())
    assert len(sections) == 2 and sum(section["eligible_bytes"] for section in sections) == len(OCR.encode())
    assert all("facts" not in section for section in sections) and result["identity"] == []
    assert [record["evidence"]["quote"] for record in sections[0]["claims"]] == [first_quote]
    assert sections[0]["claims"][0]["evidence"]["source"] == "page_model"
    assert sections[1]["claims"] == []
    assert crossing in [record["evidence"]["quote"] for record in header["page_evidence"][0]["claims"]]
    assert any("[PROVENANCE_VERIFIED]" in line and "route=scan" in line
               and f"eligible_bytes={len(OCR.encode())}" in line for line in caplog.messages)
    assert any("[SECTION_BODY_VERIFIED]" in line and f"eligible_bytes={len(OCR.encode())}" in line
               for line in caplog.messages)


def test_pending_scan_from_original_conversion_wire_keeps_ocr_page_order(tmp_path, monkeypatch):
    instance, source, digest = source_pdf(tmp_path, [IMAGE, b"", IMAGE])
    transport = Transport(monkeypatch, [reading(OCR), reading(OTHER_OCR)])
    base = saved_conversion(instance, source, digest)
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        saved = json.loads(db.execute("SELECT provenance FROM items").fetchone()[0])
        del saved["visual_evidence"]
        db.execute("UPDATE items SET provenance = ?", (json.dumps(saved),))

    with running(instance, ModelRoles(text_role=ROLE, page_role=ROLE)) as door:
        final = door.get(digest, 3, "resumed")
    assert final["reason"] == "described"
    assert len(transport.page_requests) == 2
    assert transport.discovered_text() == [OCR + "\n\n" + OTHER_OCR]
    note = read_note(final["note"]["markdown"])
    assert note["body"] == split_note(base["note"]["markdown"])[1].encode()
    section, = note["header"]["section_toc"].values()
    assert (section["first_page"], section["last_page"]) == (1, 3)
    assert section["eligible_bytes"] == len((OCR + OTHER_OCR).encode())
    assert section["local_bytes"] == 3


def test_cross_page_fence_keeps_ocr_words_separate_without_grounding_the_gap(tmp_path, monkeypatch):
    instance, source, _ = source_pdf(tmp_path, [IMAGE, IMAGE])
    first, second = '```' + "text\nalpha", "beta\n" + '```'
    transport = Transport(monkeypatch, [reading(first), reading(second)])
    with running(instance, ModelRoles(page_role=ROLE, text_role=ROLE)) as door:
        final = door.submit(str(source), 3, "submit")
    assert final["reason"] == "described"
    request, = transport.discovery
    assert [candidate["text"] for candidate in request] == [first + "\n\n" + second]
    note = read_note(final["note"]["markdown"])
    section, = note["header"]["section_toc"].values()
    assert section["eligible_bytes"] == len((first + second).encode())
    assert section["local_bytes"] == 3
    assert section["claims"] == [] and "facts" not in section


@pytest.mark.parametrize(("mode", "reason"), [
    ("wrong_digest", "source_not_authorized"),
    ("wrong_model", "invalid_model_config"),
    ("wrong_recipient", "invalid_model_config"),
    ("other_file", "source_changed"),
    ("tampered_spans", "section_map_invalid"),
    ("tampered_answer", "section_map_invalid"),
    ("tampered_epoch", "section_map_invalid"),
    ("no_approved_ocr", "no_eligible_text"),
    ("disabled", "model_not_configured"),
])
def test_saved_scan_sends_no_text_when_verification_or_access_fails(tmp_path, monkeypatch, mode, reason):
    instance, source, digest = source_pdf(tmp_path, [IMAGE, IMAGE])
    transport = Transport(monkeypatch, [reading(OCR), ModelError("model_refused")])
    base = saved_conversion(instance, source, digest)
    roles = restricted(digest, 1)
    if mode == "wrong_digest":
        roles = replace(roles, allowed_digest="0" * 64)
    elif mode == "wrong_model":
        roles = replace(roles, allowed_model="different-model")
    elif mode == "wrong_recipient":
        roles = replace(roles, text_role=Role(ROLE.name, "https://elsewhere.invalid/v1", ""))
    elif mode == "other_file":
        source.write_bytes(fixture_pdf([IMAGE, IMAGE, IMAGE]))
    elif mode.startswith("tampered_"):
        with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
            saved = json.loads(db.execute("SELECT provenance FROM items").fetchone()[0])
            if mode == "tampered_spans":
                saved["spans"][0]["eligible"] = True
            elif mode == "tampered_answer":
                saved["visual_answers"]["1"] = OTHER_OCR
            else:
                saved["epoch"] += 1
            db.execute("UPDATE items SET provenance = ?", (json.dumps(saved),))
    elif mode == "no_approved_ocr":
        roles = restricted(digest, 2)
    elif mode == "disabled":
        roles = ModelRoles(page_role=ROLE)

    with running(instance, roles) as door:
        final = door.get(digest, 3, "resumed")
    assert final["final"] and final["reason"] == reason
    assert final["note"] == base["note"]
    assert final["stages"]["convert"]["pages"] == base["stages"]["convert"]["pages"]
    assert final["stages"]["describe"]["state"] == ("skipped" if mode in {"disabled", "no_approved_ocr"} else "failed")
    assert len(transport.page_requests) == 2
    assert transport.discovery == transport.reductions == []


def test_wholly_unread_scan_keeps_the_existing_conversion_failure(tmp_path, monkeypatch):
    instance, source, _ = source_pdf(tmp_path, [IMAGE])
    transport = Transport(monkeypatch, [ModelError("model_refused")])
    with running(instance, ModelRoles(page_role=ROLE, text_role=ROLE)) as door:
        final = door.submit(str(source), 3, "submit")
    assert final["final"] and final["stage"] == "convert" and final["reason"] == "visual_unread"
    assert final["note"] is None and len(transport.page_requests) == 1
    assert not transport.discovery and not transport.reductions


@pytest.mark.parametrize("mixed", [False, True])
def test_native_and_mixed_pdfs_keep_existing_discovery_and_local_visuals(tmp_path, monkeypatch, mixed):
    native = text(NATIVE.encode(), y=250)
    pages = [native + b" " + IMAGE] if mixed else [native]
    instance, source, _ = source_pdf(tmp_path, pages)
    transport = Transport(monkeypatch, [reading(MIXED_VISUAL)] if mixed else [])
    with running(instance, ModelRoles(page_role=ROLE, text_role=ROLE)) as door:
        final = door.submit(str(source), 3, "submit")
    assert final["reason"] == "described"
    assert transport.discovered_text() == [NATIVE] and len(transport.reductions) == 1
    assert len(transport.page_requests) == int(mixed)
    note = read_note(final["note"]["markdown"])
    expected = NATIVE + "\n"
    if mixed:
        expected = f"{NATIVE}\n\n### Visual content (page 1)\n\n{MIXED_VISUAL}\n"
    assert note["body"] == expected.encode()


@pytest.mark.parametrize(("mode", "reason"), [
    ("refusal", "model_refused"),
    ("timeout", "model_timeout"),
    ("discovery_limit", "section_map_limit"),
    ("call_limit", "model_budget"),
    ("publication", "source_changed"),
])
@pytest.mark.parametrize("hybrid", [False, True])
def test_failed_scan_description_retains_the_complete_conversion(tmp_path, monkeypatch, caplog, mode, reason, hybrid):
    pages = [IMAGE, text(NATIVE.encode()), IMAGE] if hybrid else [IMAGE, IMAGE]
    instance, source, digest = source_pdf(tmp_path, pages)
    transport = Transport(monkeypatch, [reading(OCR), ModelError("model_refused")])
    base = saved_conversion(instance, source, digest)
    if mode in {"refusal", "timeout"}:
        transport.failure = reason
    elif mode == "discovery_limit":
        monkeypatch.setattr(section_map, "MAX_PDF_SECTIONS", 0)
    elif mode == "call_limit":
        monkeypatch.setattr(section_models, "TEXT_CALLS", 1)
        monkeypatch.setattr(door_steps, "BUDGET_TERMS", {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS})  # C is the floor
    else:
        execute = door_steps.describe

        def replace_after_describe(*args):
            result = execute(*args)
            assert result.outcome == "done", result.reason
            replacement = source.with_suffix(".replacement")
            replacement.write_bytes(fixture_pdf([IMAGE]))
            replacement.replace(source)
            return result

        monkeypatch.setattr(door_steps, "describe", replace_after_describe)

    caplog.set_level("INFO")
    with running(instance, ModelRoles(page_role=ROLE, text_role=ROLE)) as door:
        final = door.get(digest, 3, "resumed")
        writes = [event for event in door.changes(0, 200, digest, "feed")["items"] if event["change"] == "note_written"]
    assert final["final"] and final["stages"]["describe"]["state"] == "failed" and final["reason"] == reason
    assert final["note"] == base["note"] and final["stages"]["convert"]["pages"]["visual_unread"] == 1
    assert [event["note_sha256"] for event in writes] == [base["note"]["sha256"]]
    assert len(transport.page_requests) == 2
    attempted = transport.discovered_text()
    assert attempted[0] == (f"{OCR}\n\n{NATIVE}" if hybrid else OCR)
    if mode == "timeout":
        assert len(attempted) == 2 and attempted[0] == attempted[1]  # asked again at the same size, not split (SPEC-072)
    else:
        assert len(attempted) == 1
    assert len(transport.reductions) == (1 if mode == "publication" else 0)
    event = "PUBLICATION_REFUSED" if mode == "publication" else "DESCRIPTION_FAILED"
    assert any(f"[{event}]" in line and f"reason={reason}" in line for line in caplog.messages)
