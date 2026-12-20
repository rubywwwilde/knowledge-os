"""SPEC-118 AC-2: preserve every original note and receipt field and check the scan extensions separately.

The expected digests were taken from the code before SPEC-118 (a stubbed worker answering one invented OCR line, so
nothing here depends on a runtime or on fonts); the same files through the real worker are pinned in
`test_spec118_route.py`."""

import hashlib
import json

import pytest

import test_docling_image_trial as base
from memory_os import not_run
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_image_trial as trial
from memory_os.converters import granite_route as granite

# case: (sha256 of the note, sha256 of the receipt without worker_ms, the ledger)
GOLDEN = {
    "one": ("378b3bc27efc113b488e386293e4118cf22944ad7a4d76c228c168f53ed6fb6d", "2fb953d0a85695855f8471d4d4055b376b324a8761ff96aa20c3dfc8c09d9d20", {"model_not_configured": 1}),
    "two": ("7f08ec3ea5c3ad45d9d33b5d01b75532203b9cf85b1bafebeabdcdf22108395d", "94c1f11a0fb2ee7ff35c2e334dffbb444dada7d2ef2c799cf8e51853ac52a182", {"model_not_configured": 2}),
    "region": ("da286a9a50f116a37963d43f94e964169be2aa2b2b4ce2b7746fe4904ed20c34", "77f2a50c2a716eeb4e3b8ca010d78688e74597d61f4ba48130b3026db579337a", {"model_not_configured": 1}),
    "granite": ("7bd9e494f09afb43dba09974efc00007141e8d15500f9a1f04478ddd2de970a6", "5a42da2e273f3466be5fd32ef7c0cd40a4d01a9ff7ac114a4626460d4a992d71", {"model_not_configured": 1}),
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.mark.parametrize("case", list(GOLDEN))
def test_a_picture_within_the_old_limit_gets_the_same_note_and_receipt(tmp_path, monkeypatch, case):
    granite.reset()
    base.ocr_worker(monkeypatch, region=(case == "region"))
    # Capture the stub's chunks before rendering. A region outside those chunks is not a text proposal.
    worker = common.read_worker
    original = []

    def record_chunks(*args, **kwargs):
        reply = worker(*args, **kwargs)
        picture = len(original) + 1
        group, = reply["chunks"]
        assert group == [item["id"] for item in reply["items"] if item["kind"] == "paragraph"]
        original.append([f"picture-{picture}/{ref}" for ref in group])
        return reply

    monkeypatch.setattr(common, "read_worker", record_chunks)
    frames = 2 if case == "two" else 1
    lines = ("Granite reading", "second line")
    if case == "granite":
        base.granite_on(monkeypatch, texts=lines)
    data = base.source_image(frames, size=(200, 120))
    source = tmp_path / "blob"
    source.write_bytes(data)
    digest = trial.sha(data)
    cfg = common.Trial(tmp_path, tmp_path / "python", tmp_path / "tokenizer", trial.MODE, default=True)
    with not_run.collecting() as ledger:
        note, _, _ = trial.prepare(cfg, str(source), digest, 2, "unitA", base.ModelRoles(), base.unit_trace([]),
                                   confirm_attempt=lambda: None)
    receipt = json.loads((tmp_path / f"{digest}.2.json").read_bytes())
    # A successful Granite page replaces the OCR group with its ordered, one-based lines.
    assert len(original) == frames and receipt["metrics"]["docling_proposals"] == original
    expected = [[f"picture-1/granite/{n}" for n, _ in enumerate(lines, 1)]] if case == "granite" else original
    assert type(receipt["scan_merge"]) is int and receipt["scan_merge"] == 1
    assert receipt["metrics"]["projected_proposals"] == expected
    del receipt["scan_merge"], receipt["metrics"]["projected_proposals"]
    receipt["metrics"].pop("worker_ms", None)
    got = (sha(note.encode()), sha(json.dumps(receipt, sort_keys=True).encode()), dict(ledger))
    granite.reset()
    assert got == GOLDEN[case]
