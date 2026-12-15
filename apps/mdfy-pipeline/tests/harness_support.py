"""Helpers the kept Harness tests share (SPEC-099): a plan over an invented text, and a scripted stand-in for the broker and
worker processes of `generate`. They lived in the test files of the checked route, which SPEC-099 removed."""

import base64
import io
import os
from hashlib import sha256
import time
from types import SimpleNamespace
import uuid

from host_vocabulary import check_line, load
from memory_os import harness_enrich, harness_validation as hv, harness_worker
from memory_os.harness_broker import OPENROUTER_RECIPIENT

HEADER = {"kind": "text", "sha256": "a" * 64, "media_type": "text/markdown", "size_bytes": 1, "converter": "t"}
SESSION = "session-" + str(uuid.uuid4())


def make_plan(text, sidecar=None):
    raw = text.encode()
    return hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), sidecar)


def plan_for(raw, spans=None, header=HEADER):
    spans = spans or [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    view, eligible = harness_enrich.source_view(raw, spans)
    return hv.prepare(raw, view, eligible, dict(header), None)


def vocabulary_problems(events, names):
    """The trace lines of the named events checked against the host's vocabulary (keys and value forms)."""
    data, forms = load()
    problems = []
    for name, facts in events:
        if name in names:
            line = f"[IMP:9][harness][{name}] operation_id={'a' * 32} " + " ".join(f"{k}={v}" for k, v in facts.items())
            problems += [(name, *p) for p in check_line(line, data["keys"], forms)]
    return problems


class FakePipe:
    """A scripted stand-in for the broker and worker processes of `generate`."""

    made = []

    def __init__(self, docker, args, payload, hold_stdin=False):
        self.args, self.payload, self.hold_stdin = args, bytes(payload), hold_stdin
        self.broker = "generation" in args
        self.process = SimpleNamespace(returncode=0, poll=lambda: None)
        self.sent = False
        self.eof = self.broker
        self.rows_to_send = []
        FakePipe.made.append(self)

    @property
    def done(self):
        return False if self.broker else self.sent

    def rows(self, wait=.15):
        if self.sent:
            return []
        self.sent = True
        return self.rows_to_send

    def close(self):
        pass


def fake_generate(monkeypatch, worker_rows, broker_rows=(), returncode=0):
    FakePipe.made = []
    original = FakePipe.__init__

    def init(self, docker, args, payload, hold_stdin=False):
        original(self, docker, args, payload, hold_stdin)
        if self.broker:
            self.rows_to_send = list(broker_rows)
        else:
            self.rows_to_send = list(worker_rows)
            self.process.returncode = returncode

    monkeypatch.setattr(FakePipe, "__init__", init)
    monkeypatch.setattr(harness_worker, "_Pipe", FakePipe)
    monkeypatch.setattr(harness_worker, "_docker", lambda: "docker")
    monkeypatch.setattr(harness_worker, "_run", lambda *a, **k: 0)
    monkeypatch.setattr(harness_worker, "_wait_broker", lambda *a, **k: None)
    monkeypatch.setattr(harness_worker, "_cleanup", lambda *a, **k: True)
    monkeypatch.setattr(harness_worker, "_remove_container", lambda *a, **k: None)

    def call(view=b"VIEW"):
        events = []
        result = harness_worker.generate(view=view, prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                         deadline=time.monotonic() + 100, cancelled=None,
                                         event=lambda name, **facts: events.append((name, facts)))
        return result, events

    return call


def good_worker_rows(view=b"VIEW"):
    return [{"type": "session", "sessionId": SESSION}, {"type": "status", "phase": "step_start", "step": 1},
            {"type": "final", "sessionId": SESSION, "reason": {"kind": "completed"}},
            {"carrier_proposal": base64.b64encode(b'{"a":1}').decode(), "view_sha256": sha256(view).hexdigest(),
             "view_bytes": len(view)}]


class HeldStdin(io.BytesIO):
    """A broker's stdin as the host now gives it (SPEC-109, C1): the control line, then held open, never at its end.

    The control line is read from the buffer; the watch of the host reads the descriptor (T-153), here a pipe whose
    write end stays open, so the watch blocks as it does under a living host."""

    def __init__(self, data):
        super().__init__(data)
        self.pipe = os.pipe()

    def fileno(self):
        return self.pipe[0]
