"""The shared description of an assembled Word note, with its source boundary intact."""

import hashlib
import json
from dataclasses import replace

import pytest

import docx_fixtures
from compact_note_reader import read_note
from test_docx_pictures import fake_visual
from test_text_route import TEXT_ROLE, decoded_rows, describe, discovered, synthesized

from memory_os import door_steps
from memory_os.converters import docx
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA


def converted(tmp_path, monkeypatch, *, only=False, table=False, blank_caption=False):
    path = tmp_path / "orchard.docx"
    if table:
        drawing = docx_fixtures.drawing(docx_fixtures.blip("rIdChart"), "An orchard chart", 1)
        body = f"<w:tbl><w:tr><w:tc>{drawing}</w:tc></w:tr></w:tbl>"
        if blank_caption:
            body += "<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>\u00a0</w:t></w:r></w:p>"
        path.write_bytes(docx_fixtures.package(
            body, parts={"word/media/chart.png": docx_fixtures.bar_chart_png()},
            doc_rels=[("rIdChart", docx_fixtures.REL + "image", "media/chart.png", False)],
        ))
    else:
        docx_fixtures.pictures(path, only=only)
    item = {"kind": "docx", "source": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "epoch": 4}
    read_host_docx = docx.read_host_docx
    visual, calls = fake_visual()
    monkeypatch.setattr(docx, "read_host_docx",
                        lambda *args, **kwargs: read_host_docx(*args, visual=visual, **kwargs))
    base = door_steps.convert(item, TEXT_ROLE, lambda *args, **kwargs: None)
    assert base.outcome == "done" and base.provenance["epoch"] == 4
    item.update(note=json.dumps(base.note), provenance=json.dumps(base.provenance))
    return item, base, calls


@pytest.mark.parametrize("legacy_epoch", [False, True])
def test_compact_note_keeps_word_body_but_sends_only_native_ranges(tmp_path, monkeypatch, legacy_epoch):
    item, base, visual_calls = converted(tmp_path, monkeypatch)
    if legacy_epoch:
        item["provenance"] = json.dumps({**base.provenance, "epoch": 0})
    before = visual_calls[:]
    base_header, base_body = split_note(base.note["markdown"])
    raw = base_body.encode()
    spans = [[span["start_byte"], span["end_byte"]] for span in base.provenance["spans"] if span["eligible"]]
    expected = b"\n\n".join(raw[start:end] for start, end in spans).decode()
    requests = []
    streams = []

    def ask(role, system, user, schema, timeout, **_):
        assert role.name == "text-fixture"
        for omitted in ("4172", "[Picture", "Invented chart", "docx_census", "docx_properties", "orchard.docx"):
            assert omitted not in user
        requests.append(schema)
        rows = decoded_rows(user)
        if schema == FINAL_SCHEMA:
            return synthesized(rows, narrative="The orchard has pictures.")
        if schema != FRAGMENT_SCHEMA:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        streams.append("".join(row["text"] for row in rows))
        return discovered("Orchard pictures", "The orchard has pictures.", "Between pictures")

    monkeypatch.setattr(Role, "ask", ask)
    result = describe(item, TEXT_ROLE)
    assert result.outcome == "done", result.reason
    assert result.model == "text-fixture" and FINAL_SCHEMA in requests
    assert "".join(streams) == expected
    assert visual_calls == before
    markdown = result.note["markdown"]
    header = result.note["header"]
    assert all(header[key] == value for key, value in base_header.items())
    assert header["section_map_version"] == 6 and header["eligible_runs"] == spans
    assert "## Brief" not in markdown and "## Contents" in markdown and header["summary_points"] and "The bar is labelled 4172." in markdown
    assert read_note(markdown)["source"] == raw


@pytest.mark.parametrize(("case", "reason", "outcome"), [
    ("only_pictures", "no_eligible_text", "skipped"),
    ("only_picture_in_table", "no_eligible_text", "skipped"),
    ("only_picture_with_blank_caption", "no_eligible_text", "skipped"),
    ("no_role", "model_not_configured", "skipped"),
    ("tampered_reading", "docx_note_invalid", "failed"),
    ("malformed_base_note", "docx_note_invalid", "failed"),
    ("changed_source", "source_changed", "failed"),
    ("wrong_epoch", "docx_note_invalid", "failed"),
    ("wrong_digest", "source_not_authorized", "failed"),
])
def test_word_refusals_leave_the_converted_note_and_make_no_text_request(tmp_path, monkeypatch,
                                                                       case, reason, outcome):
    item, base, _ = converted(tmp_path, monkeypatch, only=case == "only_pictures",
                              table=case in {"only_picture_in_table", "only_picture_with_blank_caption"},
                              blank_caption=case == "only_picture_with_blank_caption")
    roles = TEXT_ROLE
    if case == "no_role":
        roles = ModelRoles()
    elif case == "tampered_reading":
        provenance = json.loads(item["provenance"])
        provenance["visual_answers"]["1"] = "A different label."
        item["provenance"] = json.dumps(provenance)
    elif case == "malformed_base_note":
        item["note"] = json.dumps({**base.note, "markdown": None})
    elif case == "changed_source":
        with open(item["source"], "ab") as source:
            source.write(b"changed")
    elif case == "wrong_epoch":
        item["provenance"] = json.dumps({**base.provenance, "epoch": 3})
    elif case == "wrong_digest":
        roles = replace(TEXT_ROLE, allowed_digest="0" * 64, allowed_pages=frozenset({1}))
    saved_note = item["note"]
    monkeypatch.setattr(Role, "ask", lambda *args, **_: pytest.fail("unexpected text-model request"))
    result = describe(item, roles)
    assert (result.outcome, result.reason, result.note) == (outcome, reason, None)
    assert item["note"] == saved_note
