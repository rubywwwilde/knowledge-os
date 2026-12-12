import hashlib
import json

import pytest

from memory_os import door_steps
from memory_os.converters import docling_comparison as comparison
from memory_os.converters.docling_text_trial import raw_boundaries
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _reply(items, proposals):
    return {
        "items": items, "chunks": proposals, "versions": {"docling": "2.99.0", "docling-core": "2.82.0"},
        "metrics": {
            "parse_status": "success", "parse_item_count": len(items),
            "docling_item_count": sum(len(item["docling_refs"]) for item in items),
            "losses": [], "handoff_reason": None,
            "resource_fetch": {"local": False, "remote": False, "images": False},
        },
    }


def _item(start, payload, ref, kind="paragraph", **fields):
    return {"start_byte": start, "end_byte": start + len(payload), "kind": kind,
            "docling_refs": [ref], "docling_optional_refs": [ref] if kind == "heading" else [],
            "supplement": kind == "heading", **fields}


def _case(tmp_path, monkeypatch, raw, mode):
    source = tmp_path / "extensionless"
    source.write_bytes(raw)
    tokenizer = tmp_path / "tokenizer.json"
    tokenizer.touch()
    digest = _sha(raw)
    (tmp_path / "allow.json").write_text(json.dumps({digest: {"kind": "text", "mode": mode}}))
    monkeypatch.setenv("MEMORY_OS_T325_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("MEMORY_OS_T325_PYTHON", "/isolated/bin/python")
    monkeypatch.setenv("MEMORY_OS_T325_TOKENIZER", str(tokenizer))
    return {"sha256": digest, "source": str(source), "kind": "text", "epoch": 3}, tmp_path / f"{digest}.3.json"


@pytest.mark.parametrize(("encoding", "codec", "bom", "word"), [
    ("utf-8", "utf-8", b"", "Ю😀"),
    ("utf-8-bom", "utf-8", b"\xef\xbb\xbf", "Ю😀"),
    ("utf-16-le", "utf-16-le", b"\xff\xfe", "Ю😀"),
    ("utf-16-be", "utf-16-be", b"\xfe\xff", "Ю😀"),
    ("windows-1251", "cp1251", b"", "Юлия"),
    ("windows-1252", "cp1252", b"", "éü"),
])
def test_raw_boundaries_across_mixed_line_ends(encoding, codec, bom, word):
    lines = [f"# {word}\r\n", f"{word}\r", f"{word}\n", word]
    original = [line.encode(codec) for line in lines]
    normalized = [line.replace("\r\n", "\n").replace("\r", "\n").encode() for line in lines]
    offsets = {}
    for position in range(len(lines) + 1):
        offsets[sum(map(len, normalized[:position]))] = len(bom) + sum(map(len, original[:position]))
    assert raw_boundaries(bom + b"".join(original), encoding, set(offsets)) == offsets


def test_text_trial_projects_each_duplicate_occurrence_and_keeps_base(tmp_path, monkeypatch):
    section = ("# Étage\r\n\r\nЗапись 😀.  \r\n", "# Étage\r\n\r\nЗапись 😀.  ")
    raw = b"\xff\xfe" + "\r\n".join(section).encode("utf-16-le")
    item, receipt = _case(tmp_path, monkeypatch, raw, "markdown")
    heading, paragraph = "# Étage\n".encode(), "Запись 😀.  ".encode()
    source = heading + b"\n" + paragraph + b"\n\n" + heading + b"\n" + paragraph
    second = len(heading) + len(paragraph) + 3
    items = [
        _item(0, heading, "#/texts/0", "heading", level=1, title="Étage"),
        _item(len(heading) + 1, paragraph + b"\n", "#/texts/1"),
        _item(second, heading, "#/texts/2", "heading", level=1, title="Étage"),
        _item(second + len(heading) + 1, paragraph, "#/texts/3"),
    ]
    proposals = [["#/texts/1"], ["#/texts/3"]]
    trace = []

    def read_worker(trial, kind, body, **kw):
        assert trial.mode == "markdown" and kind == "text" and body == source and kw["eligible"] == 0
        return _reply(items, proposals)

    monkeypatch.setattr(comparison, "read_worker", read_worker)
    result = door_steps.convert(item, ModelRoles(), lambda _, event, **facts: trace.append((event, facts)))
    assert result.outcome == "done" and result.route == comparison.READER
    metadata, body = split_note(result.note["markdown"])
    assert body.encode() == source
    assert metadata["sha256"] == item["sha256"] and metadata["size_bytes"] == len(raw)
    assert metadata["source_encoding"] == "utf-16-le"
    assert metadata["source_encoding_basis"] == "byte_order_mark"
    report = json.loads(receipt.read_text())
    assert report["status"] == "ready"
    assert report["metrics"]["docling_proposals"] == proposals
    assert report["text"]["bom_bytes"] == 2 and report["markdown_sha256"] == _sha(source)
    assert [chunk["headings"] for chunk in report["chunks"]] == [["Étage"], ["Étage [2]"]]
    assert [chunk["start_byte"] for chunk in report["chunks"]] == [0, second]
    assert report["items"][0]["raw_start_byte"] == 2
    for block in report["items"]:
        recovered = raw[block["raw_start_byte"]:block["raw_end_byte"]].decode("utf-16-le")
        assert recovered.replace("\r\n", "\n").encode() == source[block["start_byte"]:block["end_byte"]]
    assert any(event == "DOCLING_COMPARISON_HANDOFF" and facts["outcome"] == "ready"
               for event, facts in trace)

    items[3]["docling_refs"] = ["#/texts/1"]
    outcome = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert outcome.outcome == "done"
    assert outcome.note["markdown"] == result.note["markdown"]
    report = json.loads(receipt.read_text())
    assert report["status"] == "failed" and report["reason"] == "comparison_text_ownership_invalid"
    assert report["chunks"] is None


def test_partial_item_coverage_in_one_block_refuses_handoff(tmp_path, monkeypatch):
    raw = b"- one\n- two"
    item, receipt = _case(tmp_path, monkeypatch, raw, "markdown")
    block = _item(0, raw, "#/texts/0", "list")
    block["docling_refs"].append("#/texts/1")
    monkeypatch.setattr(comparison, "read_worker", lambda *args, **kw: _reply([block], [["#/texts/0"]]))
    result = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert result.outcome == "done"
    assert json.loads(receipt.read_text())["reason"] == "comparison_chunk_coverage_invalid"


@pytest.mark.parametrize(("raw", "reason"), [
    (b"---\nprivate_title: Fixture\n---\n# Stay literal  \n\nNo newline", None),
    (b"Existing [label](#MDFY-v3-7-f1) reference", "comparison_reserved_marker"),
    (b"Existing inline <!-- /MDFY-v3-7-guide--> text", "comparison_reserved_marker"),
])
def test_literal_receipt_never_exports_chunks(tmp_path, monkeypatch, raw, reason):
    item, receipt = _case(tmp_path, monkeypatch, raw, "literal")
    monkeypatch.setattr(comparison, "read_worker", lambda *args, **kw: _reply([], []))
    result = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert result.outcome == "done"
    assert split_note(result.note["markdown"])[1].encode() == raw
    report = json.loads(receipt.read_text())
    assert report["chunks"] is None and report["reason"] == reason
    if reason is None:
        assert report["text"]["local_only"]
        assert report["items"][0]["kind"] == "frontmatter"


@pytest.mark.parametrize(("raw", "outcome", "reason"), [
    (b"\xff\xfeA", "failed", "invalid_text_encoding"),
    (b"  \r\n", "unsupported", "empty_source"),
    (b"<!doctype html><html><body>x</body></html>", "unsupported", "unsupported_format"),
])
def test_refusal_stops_before_candidate_and_removes_retry_receipt(tmp_path, monkeypatch, raw, outcome, reason):
    item, receipt = _case(tmp_path, monkeypatch, raw, "literal")
    receipt.write_text("stale")
    monkeypatch.setattr(comparison, "read_worker", lambda *args, **kw: pytest.fail("unexpected worker"))
    result = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert (result.outcome, result.reason) == (outcome, reason)
    assert not receipt.exists()


def test_explicit_manifest_mode_and_reference_size_refusal(tmp_path, monkeypatch):
    raw = b"document"
    item, receipt = _case(tmp_path, monkeypatch, raw, "literal")
    digest = item["sha256"]
    assert comparison.select("text", digest).mode == "literal"
    assert comparison.select("pdf", digest) is None
    (tmp_path / "allow.json").write_text(json.dumps({digest: "text"}))
    assert comparison.select("text", digest) is None
    (tmp_path / "allow.json").write_text(json.dumps({digest: {"kind": "text", "mode": "literal"}}))
    monkeypatch.setattr(comparison, "MAX_SOURCE_BYTES", len(raw) - 1)
    result = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert (result.outcome, result.reason) == ("failed", "source_limit")
    assert not receipt.exists()


@pytest.mark.parametrize("exists", [False, True])
def test_unavailable_interpreter_has_stable_worker_failure(tmp_path, monkeypatch, exists):
    item, receipt = _case(tmp_path, monkeypatch, b"Fictional correspondence.", "literal")
    interpreter = tmp_path / "worker"
    if exists:
        interpreter.touch(mode=0o600)
    sandbox = tmp_path / "sandbox"
    sandbox.touch()
    monkeypatch.setattr(comparison, "SANDBOX", str(sandbox))
    monkeypatch.setenv("MEMORY_OS_T325_PYTHON", str(interpreter))
    monkeypatch.setattr(comparison.subprocess, "run", lambda *args, **kw: pytest.fail("unexpected worker"))
    result = door_steps.convert(item, ModelRoles(), lambda *args, **kw: None)
    assert (result.outcome, result.reason) == ("failed", "comparison_runtime_unavailable")
    assert not receipt.exists()
