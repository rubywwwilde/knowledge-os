import hashlib
import json
from types import SimpleNamespace

import pytest

from memory_os import door_steps
from memory_os.converters import docling_comparison as comparison
from memory_os.model_config import Decision
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note


def test_chunk_handoff_covers_utf8_and_preserves_atomic_blocks():
    items = [
        {"id": "first", "kind": "heading", "text": "Сводка"},
        {"id": "table", "kind": "table", "rows": [[{"text": "<α> & β\nγ", "colspan": 2}]]},
        {"id": "supplement", "kind": "paragraph", "text": "Caption", "supplement": True},
        {"id": "second", "kind": "heading", "text": "Сводка"},
        {"id": "code", "kind": "code", "text": "    ```\n    Ω"},
    ]
    body, records, _ = comparison.render(items, "assets")
    chunks = comparison.project(body, records, [["second", "table", "code"], ["first", "table"]])
    source = body.encode()
    recovered = b"".join(source[c["start_byte"]:c["end_byte"]] for c in chunks)
    assert recovered == source
    assert [chunk["headings"] for chunk in chunks] == [["Сводка"], ["Сводка [2]"]]
    assert chunks[0]["end_byte"] == records[3]["start_byte"]
    assert source[records[1]["start_byte"]:records[1]["end_byte"]].decode() == (
        '<table>\n<tr>\n<td colspan="2">&lt;α&gt; &amp; β<br>γ</td>\n</tr>\n</table>'
    )
    assert "````\n    ```\n    Ω\n````" in body


def test_missing_regular_item_refuses_handoff():
    body, records, _ = comparison.render([
        {"id": "first", "kind": "paragraph", "text": "First paragraph"},
        {"id": "second", "kind": "paragraph", "text": "Second paragraph"},
    ], "assets")
    with pytest.raises(comparison.ComparisonError, match="comparison_chunk_coverage_invalid"):
        comparison.project(body, records, [["first"]])


def test_occurrence_suffix_preserves_literal_heading_paths():
    titles = ["Checkpoint", "Checkpoint", "Checkpoint [2]"]
    items = [{"id": str(index), "kind": "heading", "text": title} for index, title in enumerate(titles)]
    body, records, _ = comparison.render(items, "assets")
    assert [record["headings"] for record in records] == [["Checkpoint"], ["Checkpoint [3]"], ["Checkpoint [2]"]]
    assert body.count("# Checkpoint\n") == 2


def test_comparison_requires_the_manifest_and_keeps_base_on_invalid_handoff(tmp_path, monkeypatch):
    source = tmp_path / "synthetic.pdf"
    source.write_bytes(b"%PDF-fictional")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    directory = tmp_path / "trial"
    directory.mkdir()
    (directory / "allow.json").write_text(json.dumps({digest: "pdf"}))
    tokenizer = tmp_path / "tokenizer.json"
    tokenizer.touch()
    monkeypatch.setenv("MEMORY_OS_T325_DIRECTORY", str(directory))
    monkeypatch.setenv("MEMORY_OS_T325_PYTHON", "/isolated/bin/python")
    monkeypatch.setenv("MEMORY_OS_T325_TOKENIZER", str(tokenizer))
    assert comparison.select("pdf", "0" * 64) is None
    assert comparison.select("text", digest) is None
    monkeypatch.setattr(comparison, "read_worker", lambda *args, **kwargs: {
        "items": [{"id": "one", "kind": "paragraph", "text": "Fictional paragraph"}],
        "chunks": [["missing"]], "versions": {}, "metrics": {},
    })
    item = {"source": str(source), "sha256": digest, "kind": "pdf", "epoch": 2}
    def trace(importance, event, **facts):
        assert not {"item_id", "sha256", "epoch", "unit"}.intersection(facts)

    result = door_steps.convert(item, ModelRoles(), trace)
    assert result.outcome == "done"
    assert result.route == comparison.READER
    _, body = split_note(result.note["markdown"])
    sidecar = json.loads((directory / f"{digest}.2.json").read_bytes())
    assert sidecar["markdown_sha256"] == hashlib.sha256(body.encode()).hexdigest()
    assert sidecar["status"] == "failed"
    assert sidecar["reason"] == "comparison_chunk_reference_invalid"
    assert sidecar["chunks"] is None
    assert door_steps._compare_docling(item, ModelRoles(allowed_digest=digest), lambda *args, **kw: None, None) is None
    limited = ModelRoles(page_role=SimpleNamespace(provider="page", name="model"), policy=SimpleNamespace(
        layer="synthetic", decide=lambda *args: Decision(True, frozenset({1})),
    ))
    assert door_steps._compare_docling(item, limited, lambda *args, **kw: None, None) is None
