"""Image enrichment is bound to the verified OCR ranges in the saved note."""

import hashlib
import json
from dataclasses import replace

import pytest

import image_fixtures
from compact_note_reader import read_note
from conftest import described, reading
from test_text_route import TEXT_ROLE, decoded_rows, describe, discovered, synthesized

from memory_os import door_steps
from memory_os.model_roles import OPENAI_BASE, Role
from memory_os.notes import split_note
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA


OCR = "Schedule for an invented workshop.\nThe lantern shed opens first.\n\nThe beacon test starts at seven."
VISUAL = "The border has distinct decorative flecks."


def converted(tmp_path, monkeypatch, *, scans=(OCR,)):
    picture = image_fixtures.gradient(96, 64)
    if len(scans) == 1:
        raw = image_fixtures.encode(picture, "PNG")
        path = tmp_path / "fixture.png"
    else:
        raw = image_fixtures.encode(picture, "TIFF", save_all=True,
                                    append_images=[image_fixtures.gradient(96, 64, 2)])
        path = tmp_path / "fixture.tif"
    path.write_bytes(raw)
    item = {"kind": "image", "source": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "epoch": 2}
    roles = replace(TEXT_ROLE, page_role=Role("page-fixture", "http://127.0.0.1", ""))
    transcriptions = iter(scans)

    def ask(role, system, user, schema, timeout, **_):
        assert role.name == "page-fixture"
        if user[0]["text"].startswith("Classify the picture"):
            return json.loads(described(VISUAL)[0])
        scan = next(transcriptions)
        claims = [{"subject": "Schedule", "relation": "opens first", "object": "lantern shed",
                   "attribution": "Printed workshop notice", "quote": "\n".join(OCR.splitlines()[:2])}]
        return json.loads(reading(scan, claims if scan == OCR else ())[0])

    monkeypatch.setattr(Role, "ask", ask)
    base = door_steps.convert(item, roles, lambda *args, **kwargs: None)
    assert base.outcome == "done" and base.provenance["epoch"] == 2
    item.update(note=json.dumps(base.note), provenance=json.dumps(base.provenance))
    return item, base


@pytest.mark.parametrize("restricted", [False, True])
def test_ocr_only_reaches_the_shared_section_guide(tmp_path, monkeypatch, restricted):
    withheld = "The unapproved second page contains a violet clock."
    item, base = converted(tmp_path, monkeypatch, scans=(OCR, withheld) if restricted else (OCR,))
    roles = TEXT_ROLE
    if restricted:
        roles = replace(TEXT_ROLE, text_role=Role("text-fixture", OPENAI_BASE, ""),
                        allowed_digest=item["sha256"], allowed_pages=frozenset({1}), allowed_model="text-fixture")
    requests = []

    def ask(role, system, user, schema, timeout, **_):
        assert role.name == "text-fixture" and VISUAL not in user and "fixture.png" not in user
        assert withheld not in user
        requests.append(schema)
        rows = decoded_rows(user)
        if schema == FINAL_SCHEMA:
            return synthesized(rows, narrative="The beacon test starts at seven.")
        if schema == FRAGMENT_SCHEMA:
            assert "".join(row["text"] for row in rows) == OCR
            return discovered("Beacon test", "The beacon test starts at seven.", "starts at seven")
        return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, roles)
    assert result.outcome == "done", result.reason
    assert FRAGMENT_SCHEMA in requests and FINAL_SCHEMA in requests
    markdown = result.note["markdown"]
    assert "## Brief" not in markdown and "## Contents" in markdown and VISUAL in markdown
    note = read_note(markdown)
    assert note["header"]["kind"] == "image"
    assert note["header"]["picture_evidence"] == base.note["header"]["picture_evidence"]
    assert note["source"] == split_note(base.note["markdown"])[1].encode()
    if restricted:
        assert withheld.encode() in note["source"]
    assert [note["source"][start:end].decode() for start, end in note["eligible_runs"]] == [OCR]


@pytest.mark.parametrize(("scenario", "reason"), [
    ("visual_only", "no_eligible_text"),
    ("invalid_ocr", "image_reading_invalid"),
    ("changed_image", "source_changed"),
])
def test_image_failures_make_no_text_request(tmp_path, monkeypatch, scenario, reason):
    item, base = converted(tmp_path, monkeypatch, scans=("" if scenario == "visual_only" else OCR,))
    if scenario == "invalid_ocr":
        base.provenance["readings"]["1"]["transcription"] = "A tampered sentence."
        item["provenance"] = json.dumps(base.provenance)
    if scenario == "changed_image":
        with open(item["source"], "ab") as source:
            source.write(b"changed")
    monkeypatch.setattr(Role, "ask", lambda *args, **_: pytest.fail("unexpected text request"))
    result = describe(item, TEXT_ROLE)
    assert result.reason == reason and result.note is None
