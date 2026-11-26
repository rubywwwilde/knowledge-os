"""The optional Docling trial stays scoped and puts data in the right body spans."""

import base64
import hashlib
import io
import json
import subprocess
from subprocess import CompletedProcess

import pytest
from PIL import Image

import docx_fixtures
from test_door import make_source
from memory_os import door_steps
from memory_os.converters import docling_dev
from memory_os.model_roles import ModelRoles
from memory_os.section_windows import SectionSource


def quiet_trace(*_args, **_kwargs):
    pass


def test_enabled_digest_uses_trial_and_other_sources_use_normal_reader(tmp_path, monkeypatch):
    first = tmp_path / "first.docx"
    docx_fixtures.structure(first)
    second = tmp_path / "second.docx"
    docx_fixtures.structure(second)
    first_bytes = first.read_bytes()
    second.write_bytes(first_bytes + b"\n")
    first_digest = hashlib.sha256(first_bytes).hexdigest()
    second_digest = hashlib.sha256(second.read_bytes()).hexdigest()
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", first_digest)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", str(tmp_path / "missing-python"))

    def convert(path, digest):
        return door_steps.convert({"kind": "docx", "source": str(path), "sha256": digest, "epoch": 0},
                                  ModelRoles(), quiet_trace)

    assert convert(second, second_digest).route == "docx"
    failure = convert(first, first_digest)
    assert (failure.route, failure.outcome, failure.reason, failure.note) == ("docling", "failed", "unexpected", None)
    monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    assert convert(first, first_digest).route == "docx"


def test_restricted_pdf_with_the_configured_digest_uses_the_regular_reader(tmp_path, monkeypatch):
    path, digest = make_source(tmp_path, "input.pdf")
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", digest)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", "/unused/python")
    roles = ModelRoles(allowed_digest=digest, allowed_pages=frozenset({1}))
    item = {"kind": "pdf", "source": str(path), "sha256": digest, "epoch": 0}

    result = door_steps.convert(item, roles, quiet_trace)

    assert result.outcome == "done"
    assert result.note["header"]["converter"] == "pdfium"


@pytest.mark.parametrize("defect", ["empty_bbox", "extra_location_key", "truncated_second_png"])
def test_invalid_extractor_reply_cannot_reach_the_picture_model(tmp_path, monkeypatch, defect):
    path = tmp_path / "input.pdf"
    data = b"%PDF-synthetic"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", digest)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", "/unused/python")
    bitmap = io.BytesIO()
    Image.new("RGB", (32, 32)).save(bitmap, format="PNG")
    png = base64.b64encode(bitmap.getvalue()).decode("ascii")
    box = dict(l=0, t=32, r=32, b=0, coord_origin="BOTTOMLEFT")
    position = {"page": 2, "bbox": box}
    if defect == "empty_bbox":
        position = {"page": 2, "bbox": {}}
    if defect == "extra_location_key":
        position = {**position, "picture": 99}
    extra_picture = png if defect != "truncated_second_png" else base64.b64encode(bitmap.getvalue()[:8]).decode("ascii")
    reply = [{"png": png, "location": {"page": 1, "bbox": box}}, {"png": extra_picture, "location": position}]
    run = subprocess.run

    def child(args, **options):
        if args[0] != "/unused/python":
            return run(args, **options)
        assert options["input"] == data
        assert "OPENAI_API_KEY" not in options["env"]
        assert options["env"]["HF_HUB_OFFLINE"] == "1"
        return CompletedProcess(args, 0, stdout=json.dumps(reply).encode())

    def unexpected_call(*_args):
        raise AssertionError("invalid reply reached the picture model")

    monkeypatch.setattr(docling_dev.subprocess, "run", child)
    monkeypatch.setattr(docling_dev, "read_pictures", unexpected_call)
    item = {"kind": "pdf", "source": str(path), "sha256": digest, "epoch": 0}
    result = door_steps.convert(item, ModelRoles(), quiet_trace)
    assert (result.route, result.outcome, result.reason, result.note) == ("docling", "failed", "unexpected", None)


def test_unread_picture_keeps_a_marker_in_an_image_only_base():
    blocks = [{"png": b"unused", "location": {}}]
    note, body, spans, count = docling_dev.assemble(blocks, [{"reason": "model_not_configured"}], "a" * 64,
                                                  "docx", 10)
    assert "**Picture 1 not read: model_not_configured.**" in note
    assert "[Picture 1]" in body
    assert not any(span["eligible"] for span in spans)
    assert count == 0
    with pytest.raises(ValueError, match="incomplete readings"):
        docling_dev.assemble(blocks, [{"reason": "model_not_configured"}, None], "a" * 64, "docx", 10)


@pytest.mark.parametrize("kind", ["docx", "pdf"])
def test_reverify_keeps_escaped_readings_at_their_blocks_without_enriching_them(kind, tmp_path, monkeypatch):
    path = tmp_path / f"input.{kind}"
    path.write_bytes(b"source")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    location = {"page": 2, "bbox": dict(l=0, t=4, r=4, b=0, coord_origin="BOTTOMLEFT")} if kind == "pdf" else {}
    blocks = [{"text": "До рису́нка", "heading": False}, {"png": b"unused", "location": location},
              {"text": "После рисунка", "heading": False}]
    identity = (1, 2, path.stat().st_size, 4, 5)
    monkeypatch.setenv("MEMORY_OS_DOCLING_ALLOWED_SHA256", digest)
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", "/unused/python")
    monkeypatch.setattr(docling_dev, "extract", lambda *_: (blocks, identity))
    monkeypatch.setattr(door_steps, "check_source_identity", lambda *_: None)
    reading = {"text": "# ИНЕЙ-46"}
    monkeypatch.setattr(docling_dev, "read_pictures", lambda *_: [reading])
    item = {"source": str(path), "kind": kind, "sha256": digest, "epoch": 5}
    result = door_steps.convert(item, ModelRoles(), quiet_trace)
    assert result.outcome == "done" and result.note is not None
    assert result.note["header"]["kind"] == kind
    assert result.note["header"]["picture_locations"] == [{"picture": 1, "block": 2, **location}]
    assert result.provenance["readings"] == [reading]

    def unexpected_call(*_args):
        raise AssertionError("picture model called again")

    monkeypatch.setattr(docling_dev, "read_pictures", unexpected_call)
    item.update(note=json.dumps(result.note), provenance=json.dumps(result.provenance))
    _, _, body, spans = door_steps._docling_base(item, quiet_trace)
    source = SectionSource(body, spans, paginated=False)
    assert body.index("До рису́нка") < body.index(r"\# ИНЕЙ-46") < body.index("После рисунка")
    assert all("ИНЕЙ-46" not in span.text for span in source.slices)

    monkeypatch.setattr(docling_dev, "extract", unexpected_call)
    roles = ModelRoles(allowed_digest=digest, allowed_pages=frozenset({1}))
    refused = door_steps.describe(item, roles, quiet_trace, deadline=0)
    assert (refused.outcome, refused.reason, refused.note) == ("failed", "source_not_authorized", None)
