"""SPEC-096 AC-3/AC-6, the runner's own paths without Docker: the carrier rows of an exported answer (single and in parts), a broker line that is not a
JSON object (a lost row), and the exporter script run against a folder in place of `/work`."""

import base64
import json
import subprocess
import sys

import pytest

from kos_graph.harness import pins, runner
from kos_graph.harness.runner import AttemptState

DIGEST = "d" * 64


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def taken(row) -> list:
    state = AttemptState(DIGEST)
    state.receive_worker(row)
    return state.answers


def test_a_carrier_parts_row_gives_its_parts_in_order_with_the_attestation():
    row = {"carrier_parts": [b64(b'{"items":[1]}'), b64(b'{"items":[2]}')], "bundle_sha256": DIGEST, "bundle_bytes": 7}
    assert taken(row) == [([b'{"items":[1]}', b'{"items":[2]}'], (DIGEST, 7))]


@pytest.mark.parametrize("row", [
    {"carrier_parts": [b64(b"x")] * (pins.ANSWER_PARTS + 1)},          # 9 parts
    {"carrier_parts": []},
    {"carrier_parts": [b64(b"x"), ""]},                                 # a part of 0 bytes
    {"carrier_parts": [b64(b"x" * (pins.ANSWER_MAX_BYTES // 2 + 1))] * 2},   # together over 1 MiB
    {"carrier_parts": "not a list"},
    {"carrier_parts": ["!!not base64!!"]},
    {"carrier_answer": b64(b"x" * (pins.ANSWER_MAX_BYTES + 1))},
    {"carrier_answer": ""},
])
def test_a_carrier_row_that_breaks_a_bound_is_an_answer_that_cannot_be_read(row):
    assert taken(row) == [(None, None)]


def test_a_broker_line_that_is_not_a_json_object_is_counted_as_a_lost_row():
    pipe = runner._Pipe("/bin/sh", ["-c", "printf 'garbage\\n{\"event\":\"stop\"}\\n[1]\\n'"], b"")
    try:
        got = []
        for _ in range(40):
            got += pipe.rows(wait=.05)
            if pipe.done:
                break
    finally:
        pipe.close()
    assert got == [{"event": "stop"}] and pipe.dropped == 2


def export(tmp_path, files: dict):
    scratch, inputs = tmp_path / "scratch", tmp_path / "inputs"
    scratch.mkdir()
    inputs.mkdir()
    (inputs / "NOTE.md").write_text("note")
    for name, data in files.items():
        (scratch / name).write_bytes(data)
    script = runner.EXPORT.replace("/work/", f"{tmp_path}/")
    return subprocess.run([sys.executable, "-I", "-c", script], capture_output=True, text=True)


def test_the_exporter_prints_one_row_for_a_single_answer_and_one_for_parts_and_a_single_wins(tmp_path):
    done = export(tmp_path, {"answer.part1.json": b'{"items":[]}', "answer.part2.json": b'{"items":[]}'})
    row = json.loads(done.stdout)
    assert done.returncode == 0 and len(row["carrier_parts"]) == 2 and row["bundle_bytes"] == 4 and len(row["bundle_sha256"]) == 64
    (tmp_path / "scratch" / "answer.json").write_bytes(b'{"items":[]}')
    row = json.loads(subprocess.run([sys.executable, "-I", "-c", runner.EXPORT.replace("/work/", f"{tmp_path}/")],
                                    capture_output=True, text=True).stdout)
    assert "carrier_answer" in row and "carrier_parts" not in row


def test_the_exporter_refuses_no_answer_an_empty_part_and_an_answer_over_the_bound(tmp_path):
    assert export(tmp_path, {}).returncode == 1
    for n, files in enumerate(({"answer.json": b""}, {"answer.part1.json": b"x", "answer.part2.json": b""},
                               {"answer.json": b"x" * (pins.ANSWER_MAX_BYTES + 1)})):
        folder = tmp_path / f"c{n}"
        folder.mkdir()
        assert export(folder, files).returncode == 1
