"""SPEC-121 AC-7 on pictures, with a stubbed worker (no Docling runtime): describe takes a picture note whose receipt is
`ready` with no chunk as it took it before, and search (apps/search, loaded by its path in its own interpreter) cuts it and
finds the words a page model read from a photo the OCR read nothing of."""

import json
from pathlib import Path

import pytest

import spec121_support as support
import test_docling_image_trial as base
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_image_trial as trial
from memory_os.model_roles import Role
from memory_os.notes import split_note
from test_harness_amendment10 import EPOCH, PAGE, UNIT, harness_roles, stub_page_job  # noqa: F401
from test_harness_amendment10_kinds import reached, receipts, row_of, written

WORD = "Almatyberry"


def heading_worker(cfg, kind, png, **kwargs):
    reply = base.worker_reply(png)
    reply["items"] = [{"id": "#/texts/0", "kind": "paragraph", "label": "title", "text": "Alzhanov Bakery weekly order",
                       "supplement": True, "location": reply["items"][0]["location"]}]
    reply["chunks"] = []
    return reply


def nothing_worker(cfg, kind, png, **kwargs):
    reply = base.worker_reply(png)
    reply["items"], reply["chunks"], reply["metrics"]["ocr_cells"] = [], [], 0
    return reply


def prepared(tmp_path, monkeypatch, worker, roles=None, data=None):
    folder = receipts(tmp_path)
    monkeypatch.setattr(cmp, "read_worker", worker)
    path, digest = written(tmp_path, "source.png", data or base.source_image())
    config = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), trial.MODE, default=True)
    markdown, _, provenance = trial.prepare(config, path, digest, EPOCH, UNIT, roles or PAGE, lambda *a, **k: None,
                                            confirm_attempt=lambda: None)
    report = json.loads((folder / f"{digest}.{EPOCH}.json").read_text())
    return row_of("image", path, digest, markdown, provenance), markdown, report


def test_a_heading_only_picture_with_a_ready_receipt_and_no_chunk_is_described_like_any_other(
        tmp_path, monkeypatch, harness_roles, stub_page_job):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    row, markdown, report = prepared(tmp_path, monkeypatch, heading_worker)
    assert (report["status"], report["reason"], report["chunks"]) == ("ready", None, [])
    call, body, eligible, events = reached(row, harness_roles, monkeypatch, tmp_path)
    assert call["body"] == split_note(markdown)[1] and "Alzhanov Bakery weekly order" in call["body"]
    assert not any(facts.get("harness_reason") == "section_map_unavailable" for facts in events.of("HARNESS_NOT_PUBLISHED"))


@support.needs_search
def test_search_finds_the_words_a_page_model_read_from_a_photo_the_ocr_read_nothing_of(tmp_path, monkeypatch):
    def ask(self, system, user, schema, timeout, **kwargs):
        if "kind" in json.dumps(schema):
            return {"kind": "scene", "summary": "", "prose": f"A tray of {WORD} rolls.", "nodes": [], "edges": [],
                    "callouts": [], "chart": {"unit": "", "categories": [], "series": []}}
        return {"text": f"Dauren Alzhanov orders {WORD} rolls", "claims": [], "credits": []}

    monkeypatch.setattr(Role, "ask", ask)
    row, markdown, report = prepared(tmp_path, monkeypatch, nothing_worker, base.recorded_roles())
    assert (report["status"], report["reason"], report["chunks"]) == ("ready", None, [])
    assert WORD in markdown
    found = support.search_finds(markdown, WORD, tmp_path)
    assert found["units"] >= 1
    assert any(WORD in text for text in found["found"]), found


@support.needs_search
@pytest.mark.parametrize("frames,worker,word", [(1, nothing_worker, None), (2, nothing_worker, None),
                                                (1, heading_worker, "Alzhanov")])
def test_search_cuts_a_ready_note_with_no_chunk_into_a_unit_a_picture(tmp_path, monkeypatch, frames, worker, word):
    row, markdown, report = prepared(tmp_path, monkeypatch, worker, data=base.source_image(frames))
    assert (report["status"], report["chunks"]) == ("ready", [])
    found = support.search_finds(markdown, word or "picture", tmp_path)
    assert found["units"] >= frames and found["refusal"] is None, found
    if word:
        assert any(word in text for text in found["found"]), found
