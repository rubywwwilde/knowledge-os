"""SPEC-118: the default route's picture conversion as the Door runs it, with the pinned local Docling worker.

The worker is the pinned interpreter of `MEMORY_OS_T325_PYTHON` and `MEMORY_OS_T325_TOKENIZER` (read when this module is
imported, before the suite's settings fixture runs), in its sandbox; Granite is the runtime of `MEMORY_OS_GRANITE_PYTHON`
and `MEMORY_OS_GRANITE_WEIGHTS`. No page model is configured, so no model is called and nothing leaves the machine."""

import hashlib
import json
import os
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

import pytest

import test_docling_holds_a10 as a10
from memory_os import door_steps
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_route, granite_route
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note

UNIT = "00000000-0000-7000-8000-000000000001"
GRANITE_PYTHON, GRANITE_WEIGHTS = os.environ.get("MEMORY_OS_GRANITE_PYTHON", ""), os.environ.get("MEMORY_OS_GRANITE_WEIGHTS", "")
needs_worker = a10.needs_worker
needs_granite = pytest.mark.skipif(
    not (GRANITE_PYTHON and GRANITE_WEIGHTS and Path(GRANITE_PYTHON).is_file() and Path(GRANITE_WEIGHTS).is_dir()),
    reason="the Granite runtime (MEMORY_OS_GRANITE_PYTHON, MEMORY_OS_GRANITE_WEIGHTS) is not configured")


class Trace:
    def __init__(self):
        self.lines = []

    def __call__(self, importance, block, /, **facts):
        self.lines.append((block, facts))

    def of(self, block):
        return [facts for name, facts in self.lines if name == block]

    def blocks(self):
        return [name for name, _ in self.lines]


@pytest.fixture
def stand(tmp_path, monkeypatch):
    """The Docling route configured for the pinned runtime, in a folder of the test's own; Granite off."""
    monkeypatch.setenv("MEMORY_OS_DOCLING_PYTHON", a10.PYTHON)
    monkeypatch.setenv("MEMORY_OS_DOCLING_TOKENIZER", a10.TOKENIZER)
    folder = tmp_path / "docling"
    folder.mkdir(mode=0o700)
    docling_route.configure(folder)
    granite_route.reset()
    yield SimpleNamespace(tmp=tmp_path, monkeypatch=monkeypatch, replies=[])
    docling_route.configure(None)
    granite_route.reset()


def convert(stand, data, *, name="picture.png", profile=True, granite=False, deadline=None, roles=None, epoch=1):
    """One picture through `door_steps.convert`; returns the result, its trace, the note, the receipt and the replies
    of the workers (spied)."""
    monkeypatch = stand.monkeypatch
    if profile:
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    else:
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE", raising=False)
    trace = Trace()
    if granite:
        monkeypatch.setenv("MEMORY_OS_GRANITE_PYTHON", GRANITE_PYTHON)
        monkeypatch.setenv("MEMORY_OS_GRANITE_WEIGHTS", GRANITE_WEIGHTS)
        granite_route.start_check(trace)
        assert granite_route.active() is not None
    real = common.read_worker

    def spy(trial, kind, source, **kwargs):
        reply = real(trial, kind, source, **kwargs)
        stand.replies.append(reply)
        return reply

    monkeypatch.setattr(common, "read_worker", spy)
    path = stand.tmp / name
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    item = {"kind": "image", "source": str(path), "sha256": digest, "epoch": epoch}
    result = door_steps.convert(item, roles or ModelRoles(), trace, conversion_unit=UNIT,
                                deadline=deadline if deadline is not None else monotonic() + 900,
                                confirm_attempt=lambda: None, cancelled=lambda: False)
    markdown = (result.note or {}).get("markdown", "") if isinstance(result.note, dict) else ""
    receipt_path = docling_route.directory() / f"{digest}.{epoch}.json"
    receipt = json.loads(receipt_path.read_text()) if receipt_path.is_file() else None
    return SimpleNamespace(result=result, trace=trace, markdown=markdown, body=split_note(markdown)[1] if markdown else "",
                           receipt=receipt, replies=stand.replies, digest=digest,
                           not_run={(e["reason"]): e["units"] for e in (result.jobs_not_run or ())})
