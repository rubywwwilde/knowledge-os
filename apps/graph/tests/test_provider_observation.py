"""Synthetic generation observations at the actual transport boundaries."""

from concurrent.futures import ThreadPoolExecutor
import http.server
import json
import threading
import uuid

import pytest

from c12_support import cut_reply, refusal, short_reply, turn_request
from harness_support import events
from kos_graph import log
from kos_graph.extraction import model
from kos_graph.harness import broker, runner
from kos_graph.harness.route import HarnessRoute
from test_extraction_model import env, local_models, ok, source
from test_schedule import scheduled  # noqa: F401
from test_amendment34 import stand  # noqa: F401
from test_spec104_c12_broker import made  # noqa: F401


@pytest.fixture(autouse=True)
def command():
    log.setup(str(uuid.uuid7()), 6, "process", str(uuid.uuid4()))


def ids(rows):
    return [row["attempt_id"] for row in rows]


def test_direct_send_seen_on_both_threads_and_each_retry(monkeypatch, tmp_path, capsys):
    caller, sender, bodies = [], [], []
    actual_post = model.HttpTransport.post
    actual_write = model._Connection.request

    def post(self, url, headers, body):
        caller.append(model.current_attempt_id())
        return actual_post(self, url, headers, body)

    def write(self, *args, **kwargs):
        sender.append(model.current_attempt_id())
        return actual_write(self, *args, **kwargs)

    monkeypatch.setattr(model.HttpTransport, "post", post)
    monkeypatch.setattr(model._Connection, "request", write)

    class Receiver(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            bodies.append((self.headers.as_string(), self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(503 if len(bodies) == 1 else 200)
            self.end_headers()
            self.wfile.write(ok("private_reply").body)

        def log_message(self, *args):
            pass

    with http.server.HTTPServer(("127.0.0.1", 0), Receiver) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{server.server_port}/v1"
            setup = model.configure(env(tmp_path, local_models(tmp_path, url), key=None))
            src = model.ModelSource(setup, sleep=lambda _: None, run=str(uuid.uuid7()))
            answer = model.ask_once(src, 4, "private_prompt", stage="second_look", system_line="test")
        finally:
            server.shutdown()
    assert answer.answer_text == "private_reply" and model.current_attempt_id() is None
    err = capsys.readouterr().err
    sends, finishes = events(err, "PROVIDER_DISPATCHED"), events(err, "PROVIDER_FINISHED")
    request, = events(err, "PROVIDER_REQUESTED")
    closed, = events(err, "PROVIDER_CLOSED")
    assert request["stage"] == "second_look" and request["attempt"] == "4"
    assert {r["request_id"] for r in [*sends, *finishes, closed]} == {request["request_id"]}
    assert caller == sender == ids(sends) == ids(finishes)
    assert len(set(caller)) == len(bodies) == 2 and bodies[0] == bodies[1]
    assert all(uuid.UUID(a).version == 4 and a not in str(bodies) for a in caller)
    assert sends[1]["parent_attempt_id"] == caller[0]
    assert [r["provider_outcome"] for r in finishes] == ["failed", "ok"]
    assert closed["winner_id"] == caller[1] and closed["dispatch_count"] == "2"
    assert "private_" not in err


def test_scheduled_admission_refused_before_second_look(scheduled, capsys):
    setup = model.configure({model.CONFIG_VARIABLE: str(scheduled.config)}, scheduled=True)
    scheduled.config.write_text(scheduled.local.replace("9009", "9010"))
    with pytest.raises(model.ScheduledRouteRefused):
        model.ask_once(model.ModelSource(setup), 3, "private_prompt", stage="second_look", system_line="test")
    err = capsys.readouterr().err
    closed, = events(err, "PROVIDER_CLOSED")
    assert not scheduled.sent and not events(err, "PROVIDER_DISPATCHED")
    assert closed["dispatch_count"] == "0" and closed["provider_outcome"] == "refused"


def test_no_dispatch_before_connect(tmp_path, monkeypatch, capsys):
    src, _, _ = source(tmp_path)
    src.transport = model.HttpTransport()
    def failed(*args):
        raise ConnectionError("private_connect_failure")
    monkeypatch.setattr(src.transport, "_connect", failed)
    with pytest.raises(model.ModelUnavailable):
        src.get(1, "private_prompt")
    err = capsys.readouterr().err
    closed, = events(err, "PROVIDER_CLOSED")
    assert not events(err, "PROVIDER_DISPATCHED") and "private_" not in err
    assert closed["dispatch_count"] == "0" and closed["provider_outcome"] == "failed"


def test_concurrent_direct_jobs_keep_their_own_attempts(tmp_path, capsys):
    src, transport, _ = source(tmp_path)
    barrier = threading.Barrier(2)
    seen = {}

    def post(url, headers, body):
        barrier.wait(3)
        seen[json.loads(body)["messages"][-1]["content"]] = model.current_attempt_id()
        return ok("{}")

    transport.post = post
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda n: src.get(n, str(n)), (1, 2)))
    err = capsys.readouterr().err
    assert len(set(seen.values())) == 2
    for closed in events(err, "PROVIDER_CLOSED"):
        assert closed["winner_id"] == seen[closed["attempt"]]


@pytest.mark.parametrize("retry", ["cut", "allowance"])
def test_broker_resends_are_distinct_and_reservations_keep_their_scope(made, monkeypatch, capsys, retry):
    first = cut_reply() if retry == "cut" else refusal(429, b'{"error":{"code":"insufficient_quota"}}')
    server = made([first, short_reply()], go=True)
    server.recipient["drawn_allowance"] = ["allowance"]
    monkeypatch.setattr(broker, "ALLOWANCE_RETRY_SECONDS", 0)
    observed = []
    actual = broker._request

    def upstream(call):
        observed.append(call.attempt_id)
        return actual(call)

    monkeypatch.setattr(broker, "_request", upstream)
    server.start()
    assert server.post(turn_request()).events() == short_reply()["events"]
    assert len(set(observed)) == len(server.upstream.seen) == 2
    assert all(uuid.UUID(a).version == 4 and a not in str(server.upstream.raw) for a in observed)
    run = str(uuid.uuid7())
    state = runner.AttemptState("digest", lambda kind, **fields: HarnessRoute._emit(None, run, "extract", 2, kind, **fields),
                                pinned=False)
    for row in server.rows:
        state.receive_broker(row)
    err = capsys.readouterr().err
    requested, = events(err, "PROVIDER_REQUESTED")
    closed, = events(err, "PROVIDER_CLOSED")
    sent, finished = events(err, "PROVIDER_DISPATCHED"), events(err, "PROVIDER_FINISHED")
    assert ids(sent) == observed == ids(finished)
    assert sent[1]["parent_attempt_id"] == observed[0] and sent[1]["attempt_kind"] == "retry"
    assert finished[0]["provider_outcome"] == ("cut" if retry == "cut" else "refused")
    assert finished[0]["http_status"] == ("200" if retry == "cut" else "429")
    assert closed["winner_id"] == observed[1] and closed["dispatch_count"] == "2"
    held, settled = events(err, "HARNESS_MODEL_REQUEST"), events(err, "HARNESS_MODEL_OUTCOME")
    assert len(held) == len(settled) == server.budget.requests == (2 if retry == "cut" else 1)
    assert all(float(row["reserved_usd"]) > 0 for row in held)
    for event in [*held, *settled, *sent, *finished, closed]:
        assert event["request_id"] == requested["request_id"] and event["pass"] == "2" and event["run"] == run
    assert state.result(returncode=0).charged == pytest.approx(server.budget.charged)


@pytest.mark.parametrize("mode", ["truncated", "error", "invalid_input", "preflight"])
def test_200_does_not_hide_a_broken_stream_and_denial_does_not_claim_a_send(made, mode):
    reply = short_reply()
    body = turn_request()
    if mode == "truncated":
        reply["events"].pop()
    elif mode == "error":
        reply["events"].insert(-1, {"type": "error", "error": {"message": "private_message"}})
    elif mode == "invalid_input":
        reply["events"][1]["content_block"]["input"] = "private_input"
    else:
        body["model"] = "private_model"
    server = made([reply]).start()
    response = server.post(body)
    closed, = server.rows_of("provider_closed")
    assert "winner_id" not in closed and "private_" not in json.dumps(server.rows)
    if mode == "preflight":
        assert response.status == 403 and closed["dispatch_count"] == 0 and closed["provider_outcome"] == "refused"
        assert not server.upstream.seen
    else:
        assert response.status == 200 and response.events() == reply["events"]
        finished, = server.rows_of("provider_finished")
        assert finished["http_status"] == 200 and finished["provider_outcome"] == ("cut" if mode == "truncated" else "failed")


def test_rejected_observer_rows_and_overflow_are_gaps_only(monkeypatch):
    emitted = []
    state = runner.AttemptState("digest", lambda event, **fields: emitted.append((event, fields)))
    monkeypatch.setattr(runner, "MAX_PASS_LINES", 1)
    for _ in range(3):
        state.receive_broker(dict(event="provider_requested", request_id=str(uuid.uuid4()), private_marker=42))
    assert emitted == [("provider_gap", {"reason": "malformed"}), ("provider_gap", {"reason": "overflow"})]
    assert not state.overflow and not state.rows_lost and state.requests == {}


def test_provider_labels_do_not_leak_as_codes(made):
    data = b'{"error":{"code":"private_error"}}'
    assert broker._cause(data) == model._cause(data) == "-"
    first = short_reply()
    first["events"][1]["content_block"]["name"] = "private_tool"
    first["events"][-2]["delta"]["stop_reason"] = "private_stop"
    server = made([first]).start()
    assert server.post(turn_request()).events() == first["events"]
    assert "private_" not in json.dumps(server.rows)


def test_broken_broker_observer_never_replays(made, monkeypatch):
    server = made([short_reply()]).start()
    actual = broker._record

    def fail(event, **fields):
        if event.startswith("provider_"):
            raise RuntimeError("capture unavailable")
        actual(event, **fields)

    monkeypatch.setattr(broker, "_record", fail)
    assert server.post(turn_request()).events() == short_reply()["events"]
    assert len(server.upstream.seen) == len(server.rows_of("outcome")) == 1


def test_deadline_closes_request_but_late_transport_has_its_own_finish(monkeypatch, tmp_path, capsys):
    from deadline_support import Stub, answer_after, wait_no_workers
    stub = Stub(lambda: answer_after(0, ok("private_reply").body))
    gate = threading.Event()
    received = threading.Event()
    actual = model.HttpTransport._request

    def held(self, *args):
        response = actual(self, *args)
        received.set()
        gate.wait(5)
        return response

    monkeypatch.setattr(model.HttpTransport, "_request", held)
    try:
        url = f"http://127.0.0.1:{stub.port}/v1"
        setup = model.configure(env(tmp_path, local_models(tmp_path, url), key=None))
        src = model.ModelSource(setup, model.HttpTransport(deadline=.5), run=str(uuid.uuid7()))
        with pytest.raises(model.ModelUnavailable):
            src.get(1, "private_prompt")
        before = capsys.readouterr().err
        assert received.is_set() and not events(before, "PROVIDER_FINISHED")
        attempt, = events(before, "PROVIDER_DISPATCHED")
        closed, = events(before, "PROVIDER_CLOSED")
        assert closed["provider_outcome"] == "timeout" and "winner_id" not in closed
    finally:
        gate.set()
        assert wait_no_workers(2)
        stub.close()
    after = capsys.readouterr().err
    late, = events(after, "PROVIDER_FINISHED")
    assert late["attempt_id"] == attempt["attempt_id"] and not events(after, "PROVIDER_CLOSED")
    assert late["provider_reason"] == "late_reply" and late["http_status"] == "200"
