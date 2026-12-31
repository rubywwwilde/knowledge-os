"""Independent local adapter witnesses, relayed Door events and stored synthetic notes."""

import base64
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
import http.client
import io
import json
import logging
import shutil
import subprocess
from uuid import UUID, uuid4

import pytest

from memory_os import door, harness_broker, harness_enrich, harness_worker, model_roles, model_transport, vision_trace
from memory_os.converters import docling_comparison
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.visual_evidence import read_picture
from test_docling_default import isolated_route, runtime  # noqa: F401
from test_docling_image_trial import worker_reply
from test_door_models import running
from test_harness_amendment10 import VERSIONS
from test_harness_tool_stream import START, STOP, TOOL, Stand, Upstream, finish, start
from test_model_transport import completion, stub
from test_scan_merge import original
from test_tool_trace import SERVER, capture, relay


needs_server = pytest.mark.skipif(not shutil.which("node") or not (SERVER / "node_modules").exists(),
                                  reason="needs server dependencies")
ANSWER = dict(text="Invented crossing 27", lines=[], claims=[], credits=[])


def witness_child(monkeypatch, tmp_path):
    """Wrap the actual send inside the isolated child, without adding headers or body fields."""
    receipts = tmp_path / "receipts"
    script = tmp_path / "adapter.py"
    script.write_text(f"""
import importlib.util, http.client
spec = importlib.util.spec_from_file_location("transport", {model_transport.__file__!r})
transport = importlib.util.module_from_spec(spec)
spec.loader.exec_module(transport)
send = http.client.HTTPConnection.request
def observe(self, method, path, body, headers):
    identity = transport.current_attempt_id()
    assert identity and identity.encode() not in body and identity not in str(headers)
    with open({str(receipts)!r}, "a") as receipt:
        print(identity, file=receipt)
    return send(self, method, path, body, headers)
http.client.HTTPConnection.request = observe
transport.main()
assert transport.current_attempt_id() is None
""")
    monkeypatch.setattr(model_roles, "TRANSPORT", str(script))
    return receipts


@needs_server
@pytest.mark.parametrize("kind", ["image", "pdf"])
def test_scan_through_door_and_real_child(tmp_path, monkeypatch, caplog, kind, runtime):
    png, data = original(kind, [ANSWER["text"]])
    digest = sha256(data).hexdigest()
    source = tmp_path / ("sensitive." + ("png" if kind == "image" else "pdf"))
    source.write_bytes(data)
    instance = tmp_path / "instance"
    instance.mkdir()
    receipts = witness_child(monkeypatch, tmp_path)

    def worker(trial, form, raw, **options):
        if kind == "image":
            return worker_reply(raw)
        row = dict(id="full-page-scan:1", kind="picture", supplement=True,
                   image=base64.b64encode(png).decode(), location=dict(
                       page=1, bbox=dict(l=0, r=595, t=0, b=842, coord_origin="TOPLEFT")))
        return dict(versions=VERSIONS, metrics=dict(transport_sha256=sha256(raw).hexdigest()),
                    items=[row], chunks=[[row["id"]]])

    monkeypatch.setattr(docling_comparison, "read_worker", worker)
    with stub(completion(content=json.dumps(ANSWER))) as endpoint, caplog.at_level(logging.INFO, logger=door.logger.name):
        roles = ModelRoles(page_role=Role("fixture", endpoint, "sensitive"))
        with running(instance, roles) as service:
            options = dict(format=kind, expected_sha256=digest) if kind == "image" else {}
            result = service.submit(str(source), 12, str(uuid4()), **options)
            stored = service.get(digest, 0, str(uuid4()))
    assert result["note"] == stored["note"] and ANSWER["text"] in str(result["note"])
    blocks = ("[PROVIDER_", "[START_COMMITTED]", "[RESULT_COMMITTED]", "[CONVERT_ROUTE_SELECTED]")
    lines = "".join(logging.Formatter("%(asctime)s %(message)s").format(r) + "\n"
                    for r in caplog.records if any(b in r.getMessage() for b in blocks))
    assert ANSWER["text"] not in lines and "sensitive" not in lines and endpoint not in lines
    delivered = relay(lines)
    assert any(e.get("route") == "docling" for e in delivered)
    events = [e for e in delivered if e["block"].startswith("PROVIDER_")]
    sends = [e for e in events if e["block"] == "PROVIDER_DISPATCHED"]
    assert [e["attempt_id"] for e in sends] == receipts.read_text().splitlines()
    assert [e["vision_mode"] for e in sends] == (["scan"] if kind == "pdf" else ["scan", "describe"])
    if kind == "pdf":
        assert sends[0]["page"] == sends[0]["picture"] == sends[0]["occurrence"] == 1
    for number, send in enumerate(sends, 1):
        assert send["vision_call"] == number and send["sha256"] == digest
        rows = [e for e in events if e["request_id"] == send["request_id"]]
        assert [e["block"] for e in rows] == ["PROVIDER_REQUESTED", "PROVIDER_DISPATCHED",
                                              "PROVIDER_FINISHED", "PROVIDER_CLOSED"]
        assert rows[2]["attempt_id"] == send["attempt_id"] and rows[2]["http_status"] == 200
        assert rows[2]["provider_outcome"] == "ok"
        if number == 1:
            assert rows[3]["winner_id"] == send["attempt_id"]
        else:
            # The second image job requires a different schema. No change to the provider reply.
            assert rows[3]["provider_reason"] == "model_answer_invalid"
        assert any(r["block"] == "RESULT_COMMITTED" and r["unit"] == send["unit"] and
                   r["operation"] == send["operation"] for r in delivered)


@pytest.mark.parametrize("fault", ["wrong", "lost", "extra", "missing", "denied", "cut", "timeout"])
def test_receipt_gaps_cannot_create_dispatches_or_change_results(monkeypatch, fault):
    calls, rows = [], []
    role = Role("fixture", "http://127.0.0.1", "sensitive")
    roles = ModelRoles(page_role=role, allowed_digest="other" if fault == "denied" else None)

    def run(*args, **kw):
        identity = json.loads(kw["input"])["attempt_id"]
        calls.append(identity)
        if fault == "timeout":
            raise subprocess.TimeoutExpired("sensitive", 1)
        result = dict(content=json.dumps(ANSWER), attempt_id=identity, dispatched=True, http_status=200)
        if fault == "wrong":
            result["attempt_id"] = str(uuid4())
        if fault == "extra":
            result["unknown"] = "sensitive"
        if fault == "missing":
            result.pop("dispatched")
        if fault == "cut":
            del result["content"]
            result["error"] = "model_answer_truncated"
        return subprocess.CompletedProcess([], -9 if fault == "lost" else 0, json.dumps(result).encode())

    monkeypatch.setattr(subprocess, "run", run)
    with vision_trace.unit(lambda level, name, **facts: rows.append(dict(block=name, **facts))):
        def ask():
            return read_picture(roles.page_reader("source", unit="picture"), 1, b"pixels",
                                lambda *a, **kw: None, mode="scan")
        if fault in ("wrong", "extra", "missing"):
            assert ask() == ANSWER
        else:
            with pytest.raises(ModelError):
                ask()
    assert vision_trace.current.get() is None and "sensitive" not in str(rows)
    assert len(calls) == (0 if fault == "denied" else 1)
    if calls:      # the file's figure follows its calls: one whose cost nobody named, whatever became of the receipt
        assert rows.pop() == dict(block="PICTURE_CALLS_COUNTED", count=1, cost_usd="0.020000", uncertain=1)
    assert rows[-1]["dispatch_count"] == (1 if fault == "cut" else 0)
    if fault in ("denied", "cut"):
        assert rows[-1]["provider_outcome"] == ("cut" if fault == "cut" else "refused")
    else:
        assert rows[-1]["provider_outcome"] == "unknown" and rows[-1]["pending_attempt_id"] == calls[0]


@needs_server
def test_enrich_relay_draft_review_resend_and_native_budget(monkeypatch):
    sends, calls = [], []
    original_send = http.client.HTTPConnection.request
    original_post = Upstream.do_POST
    original_request = harness_broker._request
    record = harness_broker._record

    def send(connection, method, path, body, headers):
        identity = calls[-1].attempt_id
        assert identity.encode() not in body and identity not in str(headers)
        sends.append((identity, body))
        return original_send(connection, method, path, body, headers)

    def post(server):
        if len(sends) == 1:
            server.rfile.read(int(server.headers["Content-Length"]))
            server.send_response(429)
            server.send_header("Retry-After", "90")
            server.end_headers()
            return
        original_post(server)

    def request(*args, **kwargs):
        assert calls[-1].attempt_id
        return original_request(*args, **kwargs)

    original_open = harness_broker.Call.open

    def open_call(call):
        calls.append(call)
        return original_open(call)

    with ExitStack() as stack:
        stand = Stand(harness_broker, monkeypatch, stack)
        monkeypatch.setattr(harness_broker, "_record", record)
        monkeypatch.setattr(harness_broker.Call, "open", open_call)
        monkeypatch.setattr(harness_broker, "_request", request)
        monkeypatch.setattr(harness_broker, "ALLOWANCE_RETRY_SECONDS", 0)
        monkeypatch.setattr(http.client.HTTPConnection, "request", send)
        monkeypatch.setattr(Upstream, "do_POST", post)
        # The declared route supports an allowance. The adapter remains on loopback.
        recipient = harness_broker._recipient
        monkeypatch.setattr(harness_broker, "_recipient",
                            lambda settings: dict(recipient(settings), drawn_allowance=["allowance"]))
        stand.start("unpinned", cap=2)

        class BrokerRows:
            def __iter__(self):
                with redirect_stdout(io.StringIO()) as output:
                    stand.post([START, STOP], status=400 if stand.budget.requests >= 2 else 200)
                rows = [json.loads(line) for line in output.getvalue().splitlines()]
                return iter(rows)

        _, events = capture(monkeypatch, [], BrokerRows())
    requested = [e for e in events if e["block"] == "PROVIDER_REQUESTED"]
    assert [e["pass_role"] for e in requested[:2]] == ["draft", "review"]
    assert len(sends) == 3 and sends[0][1] == sends[1][1]
    outcomes = [e for e in events if e["block"] == "PROVIDER_FINISHED"]
    assert [(e["http_status"], e["provider_outcome"]) for e in outcomes] == [(429, "refused"), (200, "ok"), (200, "ok")]
    assert len(requested) == 3
    dispatched = [e for e in events if e["block"] == "PROVIDER_DISPATCHED"]
    assert [e["attempt_id"] for e in dispatched] == [i for i, _ in sends]
    assert len({UUID(i) for i, _ in sends}) == 3
    assert dispatched[1]["parent_attempt_id"] == dispatched[0]["attempt_id"]
    assert len({e["request_id"] for e in requested}) == len(requested)
    for number, request in enumerate(requested):
        rows = [e for e in events if e.get("request_id") == request["request_id"]]
        assert all(e["harness_attempt"] == number+1 and e["workspace"] == "alpha" for e in rows)
        closed, = [e for e in rows if e["block"] == "PROVIDER_CLOSED"]
        assert closed["dispatch_count"] == (2 if number == 0 else 1 if number == 1 else 0)
        if number < 2:
            assert closed["winner_id"] == [e for e in rows if e["block"] == "PROVIDER_FINISHED"][-1]["attempt_id"]
            native = [e for e in rows if e["block"] in ("HARNESS_MODEL_REQUEST", "HARNESS_MODEL_OUTCOME")]
            assert len(native) == 2 and native[0]["request"] == native[1]["request"]
        else:
            assert closed["provider_reason"] == "requests"


@pytest.mark.parametrize("events,outcome", [
    ([START], "cut"),
    ([START, finish("max_tokens"), STOP], "cut"),
    ([START, finish("refusal"), STOP], "refused"),
    ([START, start(dict(TOOL, input=False)), STOP], "failed"),
    ([START, dict(type="error", message="sensitive"), STOP], "failed"),
    ([START, STOP], "ok"),
])
def test_local_stream_status_and_content_are_distinct(monkeypatch, events, outcome):
    with ExitStack() as stack:
        stand = Stand(harness_broker, monkeypatch, stack)
        stand.start()
        assert stand.post(events) == events
        finished, closed = [row for row in stand.rows if row["event"] in ("provider_finished", "provider_closed")]
        assert "sensitive" not in str(stand.rows)
        assert finished["http_status"] == 200
        assert finished["provider_outcome"] == closed["provider_outcome"] == outcome
        assert ("winner_id" in closed) == (outcome == "ok")


def test_a_broken_observer_cannot_resend_or_withhold_the_response(monkeypatch):
    with ExitStack() as stack:
        stand = Stand(harness_broker, monkeypatch, stack)
        stand.start()
        record = harness_broker._record

        def broken(event, **facts):
            if event.startswith("provider_"):
                raise OSError("sensitive")
            record(event, **facts)

        monkeypatch.setattr(harness_broker, "_record", broken)
        assert stand.post([START, STOP]) == [START, STOP]
        stand.outcomes(0)
    assert harness_broker._cause(io.BytesIO(b'{"error":{"code":"private_marker"}}')) == "-"


def test_relay_fields_never_expand_the_private_transcript(tmp_path):
    keeper = harness_enrich.Keeper(harness_enrich.Diagnostics(tmp_path, "synthetic", "i-0"), lambda *a, **k: None)
    keeper.open(1)
    identity = str(uuid4())
    with keeper.harness_call("draft") as sink:
        sink("broker", {"event": "provider_requested", "request_id": identity})
        sink("broker", {"event": "request", "request_id": identity, "request": 1})
    path, = tmp_path.rglob("harness-call-*.jsonl")
    rows = list(map(json.loads, path.read_text().splitlines()))
    assert rows[1:-1] == [{"broker": {"event": "request", "request": 1}}]
    assert rows[-1]["rows"] == 1


def test_malformed_broker_evidence_does_not_enter_the_unit_log():
    budget = harness_worker._PilotBudget(0.5)
    events = []
    for row in [
        dict(event="provider_requested", raw="sensitive"),
        dict(event="provider_dispatched", attempt_id="sensitive", attempt_kind="initial"),
        dict(event="provider_dispatched", attempt_id=str(uuid4()), attempt_kind="retry"),
        dict(event="provider_finished", attempt_id=str(uuid4()), provider_outcome="unknown"),
        dict(event="provider_closed", dispatch_count=True, provider_outcome="ok"),
        dict(event="provider_closed", dispatch_count=0, provider_outcome="failed", provider_reason="sensitive"),
    ]:
        budget.receive(dict(row, request_id=str(uuid4())),
                       lambda name, **facts: events.append((name, facts)), "generation")
    assert not events and budget.charge() == 0
