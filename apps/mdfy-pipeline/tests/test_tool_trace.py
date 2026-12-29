"""Invented tool events through the actual unarmed observer, worker and server relay."""

import contextlib
import base64
import io
import json
import logging
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

from harness_support import SESSION, fake_generate, good_worker_rows, make_plan
from memory_os import door, door_steps, harness_enrich, harness_passes, harness_worker
from test_harness_amendment12 import observe
from test_harness_spec095 import BASE, KEYS, good


SERVER = Path(__file__).resolve().parents[2] / "server"
LEAD = {"id": "main-" + SESSION}
READ = "call_privateMarker"
WORK = "Я" * 64


def test_reuse_after_a_result_invalidates_the_first_pair_and_size():
    state = harness_worker._Progress(lambda *args, **facts: None)
    state.receive(dict(type="session", sessionId=SESSION))
    call = dict(type="tool_call", callId=READ, tool="read")
    state.receive(call)
    state.observe(dict(session=SESSION, event="tool/call", call=READ, tool="read"))
    state.observe(dict(session=SESSION, event="tool/result", call=READ, size=7))
    state.receive(dict(type="tool_result", callId=READ, status="completed"))
    assert state.seen.measures()["read_result_bytes"] == 7
    state.receive(call)
    assert state.seen.measures()["read_result_bytes"] == 0
    assert state.trace.inventory.counts()["gap_duplicate"] == 3


def test_no_eviction_and_no_coalescing_at_the_bound():
    state = harness_worker._Progress(lambda *args, **facts: None, 40000)
    state.receive(dict(type="session", sessionId=SESSION))
    for index in range(4097):
        state.receive(dict(type="tool_call", callId=str(index), tool="grep"))
        state.receive(dict(type="tool_result", callId=str(index), status="failed"))
    counts = state.trace.inventory.counts()
    assert counts["pairs_failed"] == 4096 and counts["gap_overflow"] == 2
    state.receive(dict(type="tool_call", callId="0", tool="grep"))
    assert state.trace.inventory.counts()["pairs_failed"] == 4095


def test_reparenting_revokes_the_descendants():
    state = harness_worker._Progress(lambda *args, **facts: None)
    state.receive(dict(type="session", sessionId=SESSION))
    first = "session-aaaaaaaa-1234-1234-1234-aaaaaaaaaaaa"
    second = "session-bbbbbbbb-1234-1234-1234-aaaaaaaaaaaa"
    sibling = "session-cccccccc-1234-1234-1234-aaaaaaaaaaaa"
    for child, parent in ((first, SESSION), (second, first), (sibling, SESSION)):
        state.observe(dict(session=child, parent=parent, event="turn/start"))
    state.observe(dict(session=second, parent=first, event="tool/call", call=READ, tool="read"))
    state.observe(dict(session=second, parent=first, event="tool/result", call=READ, size=3, status="completed"))
    assert state.seen.measures()["read_result_bytes"] == 3
    state.observe(dict(session=first, parent=sibling, event="turn/start"))
    assert state.seen.measures()["read_result_bytes"] == 0
    assert state.trace.inventory.counts()["gap_unverified"] == 2


def relay(lines):
    script = """
import {pipelineStderr, traceFor} from './src/PipelineProcess.ts'
import {readFileSync} from 'node:fs'
const send = pipelineStderr('synthetic-token', traceFor('alpha'), new Set(), {everyMs:0})
const data = readFileSync(0)
for (let i=0; i<data.length; i+=1357) send(data.subarray(i, i+1357))
"""
    proc = subprocess.run(["node", "--input-type=module", "-e", script], input=lines, cwd=SERVER,
                          capture_output=True, check=True, timeout=30, text=True)
    assert READ not in proc.stderr and "sensitive" not in proc.stderr
    result = [json.loads(line) for line in proc.stderr.splitlines()]
    assert len(result) == len(lines.splitlines())
    assert not any(row["block"].startswith("RELAY_") for row in result)
    return result


def capture(monkeypatch, rows, broker_rows=()):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "10")
    raw = BASE.encode()
    worker = good_worker_rows(raw)
    worker[-1]["carrier_proposal"] = base64.b64encode(json.dumps(good()).encode()).decode()
    fake_generate(monkeypatch, worker[:2] + rows + worker[2:], broker_rows)
    monkeypatch.setattr(harness_worker, "_drain_broker", lambda *a: True)
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    previous = door.logger.level
    door.logger.setLevel(logging.INFO)
    stopping = threading.Event()
    verdict = []

    def execute(item, step, unit, trace, *args):
        try:
            note = harness_passes.run(make_plan(BASE), raw, raw, KEYS, trace, time.monotonic() + 400,
                                      None, lambda: None, harness_enrich.Keeper(None, trace), 0, False)
            verdict.append(note)
            return door_steps.StepResult("done")
        finally:
            stopping.set()

    service = SimpleNamespace(stopping=stopping, hooks=door.DoorHooks(), changed=threading.Condition(),
                              _barrier=lambda *a: None, _inject=lambda *a: None, _execute=execute,
                              _reading=SimpleNamespace(gate=lambda step: contextlib.nullcontext()),
                              store=SimpleNamespace(described_before=lambda item: None, renewal=lambda item: False))
    item = dict(item_id="c" * 32, sha256="d" * 64, epoch=1, kind="text")
    door.logger.addHandler(handler)
    try:
        door.Door._run_step(service, item, "describe", "b" * 32, "a" * 32, time.monotonic())
    finally:
        door.logger.removeHandler(handler)
        door.logger.setLevel(previous)
    assert verdict and "sensitive" not in output.getvalue() and READ not in output.getvalue()
    return verdict, relay(output.getvalue())


def command(events, code):
    data = "".join(json.dumps(row) + "\n" for row in events)
    args = [sys.executable, "-B", "-m", "memory_os.tool_trace", "--workspace", "alpha", "--operation", "a" * 32,
            "--unit", "b" * 32, "--harness-attempt", "1"]
    proc = subprocess.run(args, input=data, capture_output=True, timeout=30, text=True)
    assert proc.returncode == code, proc.stderr
    assert "sensitive" not in proc.stdout + proc.stderr
    start, end = map(json.loads, proc.stderr.splitlines())
    assert start["operation"] == end["operation"]
    return json.loads(proc.stdout)


@pytest.mark.skipif(not shutil.which("node") or not (SERVER / "node_modules").exists(), reason="needs server dependencies")
def test_a_complete_pair_cannot_disappear_unnoticed(monkeypatch, tmp_path):
    direct = [dict(type="tool_call", tool="read", callId=READ), dict(type="tool_call", tool="workflow", callId=WORK),
              dict(type="tool_result", status="failed", callId=WORK), dict(type="tool_result", status="completed", callId=READ)]
    events = [(LEAD, "tool/call", dict(name="read", callId=READ, arguments='{"path":"/sensitive"}')),
              (LEAD, "tool/call", dict(name="workflow", callId=WORK)),
              (LEAD, "tool/result", dict(message=dict(toolCallId=WORK, content=[dict(text="sensitive")]))),
              (LEAD, "tool/result", dict(message=dict(toolCallId=READ, content=[dict(text="Я")]))) ]
    listeners, lines = observe(tmp_path, events, False)
    assert listeners == 1
    mixed = [row for pair in zip(direct, map(json.loads, lines)) for row in pair]
    with monkeypatch.context() as patch:
        verdict, delivered = capture(patch, mixed)
    result = command(delivered, 0)
    assert result["matched"] == dict(completed=1, failed=1, cancelled=0, unknown=0)
    assert result["sizes"] == dict(read_result_bytes=2, workflow_result_bytes=9)
    assert [(p["call"], p["result"]) for p in result["pairs"]] == [(3, 6), (4, 5)]
    handle = result["pairs"][0]["call_id"]
    command([r for r in delivered if r.get("call_id") != handle], 1)
    command([r for r in delivered if r["block"] != "HARNESS_TOOL_SUMMARY"], 1)
    command([dict(r, tool_calls="1") if r.get("phase") == "tool_call" else r for r in delivered], 2)
    with monkeypatch.context() as patch:
        unchanged, missing = capture(patch, [dict(r, callId="-") for r in direct])
    assert unchanged == verdict and command(missing, 1)["unresolved"]["missing_id"] == 4
