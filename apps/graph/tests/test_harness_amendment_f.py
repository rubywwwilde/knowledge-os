"""SPEC-096 Amendment 2026-12-09 (f), AC-20 to AC-23, offline: the graph's Harness gets the task and the format, and only money, time and the answer
check bound a pass. The real broker runs in process against a scripted upstream (no network, no key), a scripted worker posts to it, and the runner's
`AttemptState` reads its lines; the route runs on the shared stand with that scripted worker as its attempt runner, or with a fake one. AC-24 is live and is
not here."""

import base64
import hashlib
import http.client
import io
import json
import re
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace

import pytest

from extraction_support import link, obj
from harness_support import events, items
from test_amendment4 import CIDS
from test_extraction_cli import QUOTE, last
from test_harness_broker import Stand, message
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import Steps

from kos_graph.extraction import prompt as prompt_mod
from kos_graph.harness import broker, inputs, passes, pins, route, runner
from kos_graph.harness.runner import AttemptState

SRC = Path(__file__).resolve().parents[1] / "src"
MIB = 1024 * 1024
SESSION = "session-" + "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
FILE_SET = {inputs.SOURCE_FILE, inputs.FACTS_FILE, inputs.HEADER_FILE, inputs.REGISTRY_FILE, inputs.CANDIDATES_FILE, inputs.KNOWN_FILE}
REVIEW_SET = {*FILE_SET, inputs.PREVIOUS_FILE, inputs.REMARKS_FILE}


# ---- the items and the fake runner of the route -------------------------------------------------------------------------------------


def company(n, aliases=()):
    return obj(f"o{n}", "organization", f"Company {n}", QUOTE, aliases=list(aliases))


def draft(roots, links=0, aliases=()):
    """A recorded draft: `roots` objects and `links` links of them to the note."""
    return [*[company(n, aliases) for n in range(1, roots + 1)],
            *[link(f"lk{n}", "mentioned_in", f"o{n}", "C-NOTE", QUOTE) for n in range(1, links + 1)]]


def answered(text):
    """A worker that exports `text` (a string, or a function of the spec giving one) after one request."""
    def step(spec):
        rows = [{"n": 1, "bytes": 1000, "status": 200, "provider": "wafer", "tokens_in": 1, "tokens_out": 1, "cost": 0.01, "charged": 0.01}]
        return runner.Result(outcome="answered", answer=(text(spec) if callable(text) else text).encode(), requests=rows, limit=spec.limit)
    return step


def padded(monkeypatch, *, source=0, header_rows=0, extra_candidates=0):
    """Makes the note's files larger than the stand's small note: `source` bytes more in SOURCE.md, `header_rows` more rows in HEADER_DRAFT.json and
    `extra_candidates` bytes more in CANDIDATES.md. Only the pass files grow; the note run's own read (the quotes) is the stand's."""
    original = inputs.build_base

    def build(read, *, header, candidates: str, **more):
        text = read.eligible.text
        proxy = SimpleNamespace(eligible=SimpleNamespace(text=text + "\n" + "x" * source, segments=read.eligible.segments),
                                fragments=read.fragments, header=read.header, source=getattr(read, "source", b""))
        rows = [*header["rows"], *[{"id": f"pad{n}", "kind": "summary_point", "fields": {"statement": "s" * 1000}, "ranges": []}
                                   for n in range(header_rows)]]
        return original(proxy, header={**header, "rows": rows}, candidates=candidates + "c" * extra_candidates, **more)
    monkeypatch.setattr(inputs, "build_base", build)


def started(err, number):
    return next(e for e in events(err, "HARNESS_PASS_STARTED") if e["pass"] == str(number))


def ended(err):
    return [(e["pass"], e["outcome"], e["reason"]) for e in events(err, "HARNESS_PASS_ENDED")]


# ---- AC-20: a large dense note is never refused, sliced or planned by the host --------------------------------------------------------


@pytest.mark.parametrize("name, source, header_rows, roots, links", [
    ("dense_48kb", 48_676, 25, 200, 109),                  # AC-17's dense note: SOURCE.md 48,676 bytes or more, HEADER_DRAFT.json 19,110 or more, 309 items
    ("note_200kb", 200_000, 25, 300, 300),
    ("note_1mib", MIB, 25, 300, 300)])
def test_20_i_ii_every_review_is_whole_and_no_pass_is_refused_sliced_or_planned(stand, capsys, monkeypatch, name, source, header_rows, roots, links):
    lake, data, tmp = stand
    padded(monkeypatch, source=source, header_rows=header_rows)
    monkeypatch.setattr("kos_graph.harness.route.REVIEW_TWO_MAX_CHARS", 10**9)      # SPEC-103 F2 would end a kept pass 2 of a large note: this test is about three whole reviews
    answer = draft(roots, links)
    script = Steps(answered(items(*answer)), answered(items(*answer, changed=True)), answered(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err) == [("1", "described", "-"), ("2", "described", "-"), ("3", "unchanged", "-")]
    one, two = script.specs[0].files, script.specs[1].files
    assert len(one[inputs.SOURCE_FILE]) >= source and len(one[inputs.HEADER_FILE]) >= 19_110 and set(one) == FILE_SET
    assert set(two) == REVIEW_SET and "OTHERS.tsv" not in two                          # the same files as part 2 lists, no OTHERS.tsv
    assert [i["id"] for i in json.loads(two[inputs.PREVIOUS_FILE])["items"]] == [i["id"] for i in answer]          # the whole kept answer
    assert [i["id"] for i in json.loads(script.specs[2].files[inputs.PREVIOUS_FILE])["items"]] == [i["id"] for i in answer]
    for e in events(err, "HARNESS_PASS_ENDED"):
        assert e["reason"] not in ("harness_input_limit", "harness_request_limit", "harness_attempt_requests")
    for number in (1, 2, 3):
        row = started(err, number)
        assert not {"planned_bytes", "slice_items", "slice_start"} & set(row)
        assert row["answer_items"] == ("0" if number == 1 else str(len(answer)))                # a draft 0; a review the kept answer's items
    assert decided(err)[0]["published"] == "2"


def test_20_i_pass_3_does_not_run_after_an_unchanged_pass_2(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    padded(monkeypatch, source=48_676, header_rows=25)
    script = Steps(answered(items(*draft(200, 109))), answered(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err) == [("1", "described", "-"), ("2", "unchanged", "-")] and len(script.specs) == 2 and decided(err)[0]["reason"] == "unchanged"


def test_20_vii_the_whole_review_of_60_items_publishes_the_same_answer_as_3_10_4(stand, capsys, monkeypatch):
    """AC-17 (iii): the same recorded answers give the same published draft items on 3.10.4 (the scratch copy of the earlier code runs this test too)."""
    from kos_graph.store import Store
    lake, data, tmp = stand
    first = [company(n) for n in range(1, 61)]
    second = [{**company(n), "name": f"Company {n} corrected"} for n in range(1, 61)]
    script = Steps(answered(items(*first)), answered(items(*second, changed=True)), answered(items(changed=False)))
    process(lake, data, capsys, monkeypatch, script, CIDS[0])
    published = json.loads(Store.open(data, write=False).one("SELECT draft_json FROM draft_drafts")["draft_json"])["items"]
    assert [(i["id"], i["name"]) for i in published if i["kind"] == "object"] == [(i["id"], i["name"]) for i in second]


def test_20_v_the_bundle_bound_is_24_mib_so_a_20_mib_bundle_runs_and_a_25_mib_one_is_refused_before_any_request(tmp_path):
    from test_harness_inputs import fake_read, index_with, view
    store, index, ids = index_with(tmp_path, ["Alpha Ltd"])
    mapped = inputs.build_label_map(index, {}, {}, None)
    header = {"from": "none", "rows": []}
    base = inputs.build_base(fake_read("x" * (16 * MIB)), header=header, registry="r", candidates="c" * (4 * MIB), label_map=mapped, view=view(),
                             candidate_count=0)
    assert sum(len(c) for c in base.files.values()) >= 20 * MIB and pins.BUNDLE_MAX_BYTES == 24 * MIB
    with pytest.raises(inputs.InputLimit):
        inputs.build_base(fake_read("x" * (16 * MIB)), header=header, registry="r", candidates="c" * (9 * MIB), label_map=mapped, view=view(),
                          candidate_count=0)


def test_20_v_a_note_run_with_a_20_mib_bundle_runs_and_one_with_a_25_mib_bundle_is_not_done_before_any_request(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    padded(monkeypatch, source=16 * MIB, extra_candidates=4 * MIB)
    script = Steps(answered(items(*draft(3))), answered(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert sum(len(c) for c in script.specs[0].files.values()) >= 20 * MIB and ended(err)[0] == ("1", "described", "-")
    padded(monkeypatch, source=20 * MIB, extra_candidates=5 * MIB)
    script = Steps(answered(items(*draft(3))))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[1])
    assert script.specs == [] and last(out)["not_done"] == 1 and "reason=harness_input_limit" in err and "HARNESS_PASS_STARTED" not in err


def test_20_vi_a_review_whose_previous_file_is_past_a_mebibyte_ends_input_limit_with_no_request_and_no_later_review(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    answer = draft(300, 0, aliases=["a" * 4000])
    script = Steps(answered(items(*answer)), answered(items(changed=False)), answered(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert len(json.dumps(answer)) > MIB
    assert ended(err) == [("1", "described", "-"), ("2", "no_output", "harness_input_limit")] and len(script.specs) == 1
    assert [e["requests"] for e in events(err, "HARNESS_PASS_ENDED")][1] == "0" and decided(err)[0]["published"] == "1"


def test_20_viii_a_backfill_review_of_a_300_item_answer_is_a_whole_review(tmp_path, capsys, monkeypatch):
    from conftest import write_stand_models
    from harness_support import HARNESS_MODELS
    import test_harness_backfill as tb
    from test_extraction_cli import NoteLake, run
    from test_types_backfill import preview, prepared

    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", write_stand_models(tmp_path, HARNESS_MODELS, "harness-models.toml"))
    lake, data = NoteLake(), str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", tb.URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    lake, data, tmp = prepared((lake, data, None, tmp_path), capsys)
    long = [obj(f"s{n}", "supplier", f"Supply Desk Number {n}", QUOTE) for n in range(1, 301)]
    bundles = tmp / "bundles"
    out, err = tb.apply(lake, data, capsys, preview(lake, data, capsys)["digest"], "--bundle-dir", str(bundles),
                        "--answer-dir", tb.answers(tmp, p1=items(*long), p2=items(changed=False), p3=items(changed=False)))
    assert out["backfills"]["done"] == 1
    two = started(err, 2)
    assert two["answer_items"] == "300" and "OTHERS.tsv" not in two["files"] and not {"planned_bytes", "slice_items", "slice_start"} & set(two)
    folder = next(bundles.iterdir()) / "backfill" / "2"
    assert len(json.loads((folder / "PREVIOUS.json").read_text())["items"]) == 300 and not (folder / "OTHERS.tsv").exists()
    assert [e["outcome"] for e in events(err, "HARNESS_PASS_ENDED")] == ["described", "unchanged"]


def test_20_no_source_file_names_the_removed_plan_and_the_slice_and_kept_pass_has_no_own():
    banned = re.compile(r"\b(PLAN_BYTES|READ_FACTOR|WRITE_FACTOR|FIRST_REQUEST_BYTES|SLACK_BYTES|MIN_SLICE_ITEMS|plan_bytes|plan_window|Window|OTHERS|"
                        r"SLICE_PARAGRAPH)\b")
    for path in sorted((SRC / "kos_graph").rglob("*.py")):
        assert not banned.findall(path.read_text()), path
    assert "own" not in route.KeptPass.__dataclass_fields__
    assert not hasattr(inputs, "plan_bytes") and not hasattr(inputs, "others_file") and not hasattr(route, "Window") and not hasattr(route, "plan_window")


# ---- the real broker, a scripted upstream and a scripted worker ----------------------------------------------------------------------


class Entry:
    """What the upstream does with one request, in arrival order: wait for `gate`, then answer `status`, or stream `stream` bytes and a cost."""

    def __init__(self, gate=None, status=200, stream=0, cost=0.0001, body=b"{}", line=1000):
        self.gate, self.status, self.stream, self.cost, self.body, self.line = gate, status, stream, cost, body, line


class ScriptedHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        size = int(self.headers["Content-Length"])
        self.rfile.read(size)
        with self.server.lock:
            self.server.seen.append(size)
            entry = self.server.script.pop(0) if self.server.script else Entry()
        if entry.gate is not None:
            entry.gate.wait(30)
        if entry.status != 200:
            self.send_response(entry.status)
            self.end_headers()
            self.wfile.write(entry.body)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        sse = lambda event: b"data: " + json.dumps(event).encode() + b"\n\n"
        self.wfile.write(sse({"type": "message_start", "message": {"provider": "wafer", "usage": {"input_tokens": 10}}}))
        sent, line = 0, sse({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "t" * entry.line}})
        try:
            while sent < entry.stream:
                self.wfile.write(line)
                sent += len(line)
            self.wfile.write(sse({"type": "message_delta", "usage": {"output_tokens": 5, "cost": entry.cost}}))
            self.wfile.write(sse({"type": "message_stop"}))
        except OSError:
            pass


class Scripted(Stand):
    """The in-process broker with a scripted upstream: `script` is the list of `Entry` for the requests in arrival order."""

    def __init__(self, monkeypatch, script=()):
        super().__init__(monkeypatch)
        self.upstream.RequestHandlerClass = ScriptedHandler
        self.upstream.script, self.upstream.lock = list(script), threading.Lock()

    def rows_of(self, event, **match):
        return [r for r in list(self.rows) if r["event"] == event and all(r.get(k) == v for k, v in match.items())]

    def wait_for(self, event, count=1, **match):
        end = time.monotonic() + 20
        while len(self.rows_of(event, **match)) < count:
            assert time.monotonic() < end, f"no {event} row"
            time.sleep(.01)

    def raw(self, length, body=None):
        """One POST with `Content-Length: length` and `body` (none: the headers only, as a client that is refused before it sends the rest)."""
        s = socket.socket(socket.AF_UNIX)
        s.connect(self.path)
        s.settimeout(30)
        s.sendall(f"POST /v1/messages HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode())
        if body is not None:
            s.sendall(body)
        data = b""
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
        s.close()
        return int(data.split(b" ", 2)[1]), data


def finish(scripted, spec_files=None, *, answer=None, returncode=0, emit=None, seconds=1.0):
    """What the runner makes of the attempt: the broker's rows and a worker that exported `answer` (or none) and exited with `returncode`."""
    digest = inputs.bundle_digest(spec_files) if spec_files is not None else "d" * 64
    state = AttemptState(digest, emit)
    for row in list(scripted.rows):
        state.receive_broker(row)
    state.receive_worker({"type": "session", "sessionId": SESSION})
    if answer is not None:
        state.receive_worker({"type": "final", "sessionId": SESSION, "reason": {"kind": "completed"}})
        state.receive_worker({"carrier_answer": base64.b64encode(answer.encode()).decode(), "bundle_sha256": digest, "bundle_bytes": 1})
    return state, state.result(returncode=returncode, seconds=seconds)


class BrokerRunner:
    """The route's fake attempt runner with the real broker in it: each pass starts a broker (its limit from `limits`, in pass order, the last one
    repeating) and a scripted upstream, and the pass's `work(stand, spec)` posts as the worker would and returns `(answer or None, exit code)`."""

    def __init__(self, monkeypatch, works, limits):
        self.monkeypatch, self.works, self.limits, self.specs, self.now, self.stands = monkeypatch, list(works), list(limits), [], 1000.0, []

    def clock(self):
        return self.now

    def __call__(self, spec):
        number = len(self.specs)
        self.specs.append(spec)
        scripted = Scripted(self.monkeypatch)
        self.stands.append(scripted)
        scripted.start(broker.Budget(self.limits[min(number, len(self.limits) - 1)], spec.requests))
        try:
            work = self.works[min(number, len(self.works) - 1)]
            answer, code = work(scripted, spec)
            _, result = finish(scripted, spec.files, answer=answer, returncode=code, emit=spec.emit)
        finally:
            scripted.stop()
        result.limit = spec.limit
        self.now += 10
        return result


DRAFT = items(*draft(2))


def post_ok(scripted, size=0):
    status, _ = scripted.post(message("x" * size))
    return status


# ---- AC-20 (iii) and (iv): no request bound but 16 MiB ---------------------------------------------------------------------------


def test_20_iii_requests_that_grow_past_393216_bytes_to_a_mebibyte_are_all_forwarded_and_the_pass_is_described(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    sizes = [100_000, 250_000, 393_216, 500_000, 800_000, 1_100_000]

    def grow(scripted, spec):
        scripted.log = [post_ok(scripted, size) for size in sizes]
        return DRAFT, 0
    run_ = BrokerRunner(monkeypatch, [grow], [1.00])                                      # a broker limit of 1.00
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    scripted = run_.stands[0]
    assert scripted.log == [200] * 6 and ended(err)[0] == ("1", "described", "-")
    real = [r["request_bytes"] for r in scripted.rows_of("request")]
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert max(real) >= 1_048_576 and int(end["largest_request_bytes"]) == max(real) and int(end["requests"]) == 6
    mine = lambda name: [e for e in events(err, name) if e["pass"] == "1"]
    assert len(mine("HARNESS_MODEL_REQUEST")) == len(mine("HARNESS_MODEL_OUTCOME")) == 6
    assert [int(e["bytes"]) for e in mine("HARNESS_MODEL_REQUEST")] == real and any(b > 393_216 for b in real)
    costs = [float(e["cost"]) for e in mine("HARNESS_MODEL_OUTCOME")]
    assert abs(sum(costs) - float(end["cost"])) < 1e-6 and end["budget_waits"] == "0"
    assert not events(err, "HARNESS_CAP_REACHED") and not events(err, "HARNESS_BROKER_REFUSED")


def test_20_iv_a_request_of_16_mib_plus_one_is_refused_size_and_one_of_16_mib_is_forwarded(monkeypatch):
    scripted = Scripted(monkeypatch)
    try:
        scripted.start(broker.Budget(10.0, 4000))                                         # a stub reservation that admits a request of 16 MiB
        status, data = scripted.raw(16 * MIB + 1)                                         # `Content-Length` is judged before the body and before any reservation
        assert status == 400 and b'"message":"size"' in data
        assert [r["reason"] for r in scripted.rows_of("stop")] == ["size"] and scripted.rows_of("request") == []
        _, result = finish(scripted, None, returncode=1)
        assert result.reason == "harness_request_limit"
    finally:
        scripted.stop()
    scripted = Scripted(monkeypatch)
    try:
        scripted.start(broker.Budget(10.0, 4000))
        core = json.dumps(message("x" * 10), separators=(",", ":"))
        body = json.dumps(message("x" * (16 * MIB - 4000 - len(core) + 10)), separators=(",", ":")).encode()
        body += b" " * (16 * MIB - len(body))                                             # exactly 16 MiB, with the whitespace JSON allows
        assert len(body) == 16 * MIB
        status, _ = scripted.raw(len(body), body)
        assert status == 200 and scripted.upstream.seen and scripted.rows_of("stop") == []
        assert scripted.rows_of("request")[0]["request_bytes"] <= 16 * MIB
    finally:
        scripted.stop()


def test_20_iv_a_rebuilt_request_over_16_mib_is_refused_size_too(monkeypatch):
    scripted = Scripted(monkeypatch)
    try:
        scripted.start(broker.Budget(10.0, 4000))
        body = json.dumps(message("x" * (16 * MIB - 100)), separators=(",", ":")).encode()    # within 16 MiB as sent; the rebuilt request adds the pins
        status, _ = scripted.raw(len(body), body)
        assert status == 400 and [r["reason"] for r in scripted.rows_of("stop")] == ["size"] and scripted.upstream.seen == []
    finally:
        scripted.stop()


# ---- AC-21: the runtime stops a pass only for money, time or the answer -------------------------------------------------------------


def feed(monkeypatch, control):
    raw = (json.dumps({"key": "k", "seconds": 60, "recipient": broker.OPENROUTER_RECIPIENT,
                            "session": "11111111-2222-3333-4444-555555555555", "repeats": 8, "repeat_cycles": 3, "repeat_periods": 4, **control}) + "\n").encode()
    monkeypatch.setattr(sys, "stdin", type("In", (), {"buffer": io.BytesIO(raw)})())


class Reached(Exception):
    pass


def test_21_i_the_real_broker_starts_with_limit_0_49_and_4000_requests_and_refuses_4001(monkeypatch):
    def server(*args, **kwargs):
        assert args[2].limit == pytest.approx(0.49) and args[2].max_requests == 4000 and args[2].share == pytest.approx(0.17)   # (h): the share
        raise Reached()
    monkeypatch.setattr(broker, "UnixServer", server)
    feed(monkeypatch, {"limit": 0.49, "share": 0.17, "requests": 4000})
    with pytest.raises(Reached):
        broker._bootstrap(["generation"])
    feed(monkeypatch, {"limit": 0.49, "share": 0.17, "requests": 4001})
    with pytest.raises(RuntimeError, match="input"):
        broker._bootstrap(["generation"])
    assert (broker.PASSES_MAX_REQUESTS, broker.REQUESTS_CEILING, pins.PASS_REQUESTS) == (4000, 4000, 4000)


def test_21_ii_requests_81_and_4000_are_forwarded_and_4001_is_refused_with_400_and_a_stop_row(monkeypatch):
    scripted = Scripted(monkeypatch)
    try:
        budget = broker.Budget(1.0, 4000)
        scripted.start(budget)
        budget.requests = 80                                                              # the counter as it stands after 80 requests
        assert post_ok(scripted) == 200 and scripted.rows_of("request")[-1]["request"] == 81
        budget.requests = 3999
        assert post_ok(scripted) == 200 and scripted.rows_of("request")[-1]["request"] == 4000
        scripted.wait_for("outcome", 2)
        assert post_ok(scripted) == 400 and scripted.rows_of("stop") == [{"event": "stop", "reason": "requests"}]
        assert scripted.rows_of("denied", reason="requests")[0]["permanent"] is True
        _, result = finish(scripted, None, returncode=1)
        assert result.reason == "harness_attempt_requests" and len(scripted.upstream.seen) == 2
    finally:
        scripted.stop()


def test_21_ii_a_real_run_of_4001_small_requests_ends_at_the_4001st(monkeypatch):
    scripted = Scripted(monkeypatch, [Entry(cost=0.000001)] * 4000)
    try:
        scripted.start(broker.Budget(1.0, 4000))
        statuses = [post_ok(scripted) for _ in range(4001)]
        assert statuses[:4000] == [200] * 4000 and statuses[4000] == 400 and len(scripted.upstream.seen) == 4000
    finally:
        scripted.stop()


def test_21_ii_b_a_request_of_257_and_one_of_8002_messages_are_forwarded_and_8003_is_refused_messages(monkeypatch):
    scripted = Scripted(monkeypatch)
    try:
        scripted.start(broker.Budget(1.0, 4000))
        def many(count):
            return {"model": pins.MODEL, "max_tokens": 10,
                    "messages": [{"role": "user" if n % 2 == 0 else "assistant", "content": "m"} for n in range(count)]}
        assert [scripted.post(many(n))[0] for n in (257, 8002)] == [200, 200]
        assert scripted.post(many(8003))[0] == 403 and scripted.rows_of("denied", reason="messages")
        assert broker.PASSES_MAX_MESSAGES == 2 * broker.PASSES_MAX_REQUESTS + 2 == 8002
    finally:
        scripted.stop()


LIMIT_FOR_NOW = 0.0012           # one small request reserves about 0.0008: two in flight do not fit, one settled and one in flight do


def hold_first(scripted, gate):
    """The first request in flight (held upstream); returns its thread."""
    first = threading.Thread(target=scripted.post, args=(message(),))
    first.start()
    scripted.wait_for("request", 1)
    return first


def settle_first(scripted, gate, first):
    gate.set()
    first.join(20)
    scripted.wait_for("outcome", 1)


def test_21_iii_a_refusal_for_now_is_a_429_with_no_stop_and_its_retry_is_forwarded_once_the_first_settles(stand, capsys, monkeypatch):
    lake, data, tmp = stand

    def work(scripted, spec):
        gate = threading.Event()
        scripted.upstream.script = [Entry(gate=gate), Entry()]
        first = hold_first(scripted, gate)
        scripted.seen_status = [scripted.post(message())[0]]                              # reserved together they pass the limit; settled they do not
        settle_first(scripted, gate, first)
        scripted.seen_status.append(scripted.post(message())[0])
        return DRAFT, 0
    run_ = BrokerRunner(monkeypatch, [work, answered_work(), answered_work()], [LIMIT_FOR_NOW, 1.0])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    scripted = run_.stands[0]
    assert scripted.seen_status == [429, 200] and scripted.rows_of("stop") == []
    assert scripted.rows_of("denied", reason="budget") == [{"event": "denied", "reason": "budget", "status": 429, "permanent": False}]
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["budget_waits"]) == ("described", "-", "1")
    refused = events(err, "HARNESS_BROKER_REFUSED")
    assert [(r["reason"], r["status"], r["permanent"]) for r in refused] == [("budget", "429", "false")] and not events(err, "HARNESS_CAP_REACHED")


def answered_work():
    def work(scripted, spec):
        scripted.seen_status = [post_ok(scripted)]
        return items(changed=False) if len(scripted.upstream.seen) > 5 else DRAFT, 0
    return work


def test_21_iii_b_retries_that_run_out_while_the_first_is_in_flight_end_the_pass_harness_budget_with_no_stop_row(stand, capsys, monkeypatch):
    lake, data, tmp = stand

    def work(scripted, spec):
        gate = threading.Event()
        scripted.upstream.script = [Entry(gate=gate)]
        first = hold_first(scripted, gate)
        scripted.seen_status = []
        for _ in range(6):                                                                # the first try and the Harness's five retries (the pause between them is not kept)
            scripted.seen_status.append(scripted.post(message())[0])
            time.sleep(.02)
        settle_first(scripted, gate, first)                                               # the first settles after the worker gave up
        return None, 1                                                                    # the step fails, the worker ends with no answer
    run_ = BrokerRunner(monkeypatch, [work, answered_work(), answered_work()], [LIMIT_FOR_NOW, 1.0])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    scripted = run_.stands[0]
    assert scripted.seen_status == [429] * 6 and scripted.rows_of("stop") == []
    first_end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (first_end["outcome"], first_end["reason"]) == ("no_output", "harness_budget") and first_end["budget_waits"] == "6"
    assert len(scripted.rows_of("denied", reason="budget")) == 6 and len(events(err, "HARNESS_BROKER_REFUSED")) == 1     # all counted, the first logged
    assert not events(err, "HARNESS_CAP_REACHED")
    assert len(run_.specs) >= 2 and float(started(err, 2)["budget_usd"]) >= pins.MIN_PASS_USD          # the next pass starts: L is still at least 0.09
    assert events(err, "HARNESS_PASS_ENDED")[1]["outcome"] == "described"


def test_21_iii_c_a_retry_that_was_forwarded_and_then_failed_upstream_is_harness_upstream_not_harness_budget(stand, capsys, monkeypatch):
    lake, data, tmp = stand

    def work(scripted, spec):
        gate = threading.Event()
        scripted.upstream.script = [Entry(gate=gate), Entry(status=502)]
        first = hold_first(scripted, gate)
        scripted.seen_status = [scripted.post(message())[0]]                              # 429 budget, for now
        settle_first(scripted, gate, first)
        scripted.seen_status.append(scripted.post(message())[0])                         # the retry is forwarded; the provider answers 502
        return None, 1
    run_ = BrokerRunner(monkeypatch, [work, answered_work(), answered_work()], [LIMIT_FOR_NOW, 1.0])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    assert run_.stands[0].seen_status == [429, 502]
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["budget_waits"]) == ("no_output", "harness_upstream", "1")


def test_21_iv_a_request_that_does_not_fit_with_nothing_in_flight_is_a_permanent_400_and_the_next_pass_starts(stand, capsys, monkeypatch):
    lake, data, tmp = stand

    def work(scripted, spec):
        scripted.seen_status = [scripted.post(message())[0], scripted.post(message())[0]]
        return None, 1
    run_ = BrokerRunner(monkeypatch, [work, answered_work(), answered_work()], [0.0005, 1.0])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    scripted = run_.stands[0]
    assert scripted.seen_status == [400, 400] and [r["reason"] for r in scripted.rows_of("stop")] == ["budget"]
    assert scripted.rows_of("denied", reason="budget")[0]["permanent"] is True
    end = events(err, "HARNESS_PASS_ENDED")[0]
    assert (end["outcome"], end["reason"], end["budget_waits"]) == ("no_output", "harness_budget", "0")
    assert len(events(err, "HARNESS_CAP_REACHED")) == 1 and float(started(err, 2)["budget_usd"]) >= pins.MIN_PASS_USD
    assert [r["permanent"] for r in events(err, "HARNESS_BROKER_REFUSED")] == ["true"]          # the repeat after the latch is counted by the broker's rows, not logged again


def test_21_v_a_context_length_refusal_reaches_the_worker_as_400_context_length_exceeded_and_another_400_is_upstream(monkeypatch):
    for body in (b'{"error":{"code":"context_length_exceeded","message":"x"}}',
                 b'{"error":{"message":"This model\'s maximum context length is 1048576 tokens"}}',
                 b'{"type":"error","error":{"type":"invalid_request_error","message":"the context window is full"}}'):
        s = Scripted(monkeypatch, [Entry(status=400, body=body)])
        try:
            s.start()
            status, data = s.post(message())
            assert status == 400 and json.loads(data)["error"]["message"] == broker.CONTEXT_REFUSAL == "context_length_exceeded"
        finally:
            s.stop()
    s = Scripted(monkeypatch, [Entry(status=400, body=b'{"error":{"message":"tools are not allowed"}}')])
    try:
        s.start()
        status, data = s.post(message())
        assert status == 502 and json.loads(data)["error"]["message"] == "upstream"
    finally:
        s.stop()


def test_21_v_b_a_reply_of_600_kib_reaches_the_worker_whole_and_one_past_4_mib_is_cut_with_response_size(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    seen = {}

    def work(scripted, spec):
        scripted.upstream.script = [Entry(stream=640 * 1024), Entry(stream=4 * MIB + 200_000)]
        status, data_ = scripted.post(message())
        seen["whole"] = (status, len(data_), b"message_stop" in data_)
        status, data_ = scripted.post(message())
        seen["cut"] = (status, len(data_), b"message_stop" in data_)
        return None, 1
    run_ = BrokerRunner(monkeypatch, [work, answered_work(), answered_work()], [1.0])
    code, out, err = process(lake, data, capsys, monkeypatch, run_, CIDS[0], cap="1.0")
    assert seen["whole"][0] == 200 and seen["whole"][1] >= 600 * 1024 and seen["whole"][2]
    assert seen["cut"][2] is False and 3 * MIB < seen["cut"][1] <= 4 * MIB + 70_000
    assert run_.stands[0].rows_of("denied", reason="response_size") and not run_.stands[0].rows_of("denied", reason="upstream_stream")
    refused = events(err, "HARNESS_BROKER_REFUSED")
    assert [(r["reason"], r["permanent"]) for r in refused] == [("response_size", "-")]
    assert broker.MAX_RESPONSE == 512 * 1024 and broker.MAX_STREAM == 4 * MIB
    assert events(err, "HARNESS_PASS_ENDED")[0]["reason"] == "harness_upstream"            # a stream cut is a broken stream to the runner


def test_21_vi_4001_worker_lines_do_not_stop_a_pass_and_40001_end_it_harness_progress_limit():
    def lines(count):
        state = AttemptState("d" * 64)
        state.receive_worker({"type": "session", "sessionId": SESSION})
        for _ in range(count - 1):
            state.receive_worker({"type": "status", "phase": "step_start"})
        return state.result(returncode=1, seconds=1.0)
    assert lines(4001).reason != "harness_progress_limit"
    assert lines(40_000).reason != "harness_progress_limit" and lines(40_001).reason == "harness_progress_limit"
    assert runner.MAX_PASS_LINES == 40_000 and not hasattr(runner, "MAX_EVENTS")


def test_21_a_pass_that_only_waited_and_a_pass_that_was_refused_for_good_are_told_apart_by_the_state():
    state = AttemptState("d" * 64)
    for row in ({"event": "request", "request": 1, "request_bytes": 10}, {"event": "denied", "reason": "budget", "status": 429, "permanent": False},
                {"event": "denied", "reason": "budget", "status": 429, "permanent": False}):
        state.receive_broker(row)
    result = state.result(returncode=1, seconds=1.0)
    assert result.budget_waits == 2 and result.reason == "harness_budget" and result.stop is None
    state.receive_broker({"event": "request", "request": 2, "request_bytes": 10})              # a request forwarded after the last wait
    state.receive_broker({"event": "outcome", "request": 2, "status": 502})
    assert state.result(returncode=1, seconds=1.0).reason == "harness_upstream"
    stopped = AttemptState("d" * 64)
    stopped.receive_broker({"event": "denied", "reason": "budget", "status": 429, "permanent": False})
    stopped.receive_broker({"event": "stop", "reason": "budget"})
    assert stopped.result(returncode=1, seconds=1.0).reason == "harness_budget"
    quota = AttemptState("d" * 64)
    quota.receive_broker({"event": "denied", "reason": "budget", "status": 429, "permanent": False})
    quota.receive_broker({"event": "request", "request": 1, "request_bytes": 1})
    quota.receive_broker({"event": "outcome", "request": 1, "status": 402, "quota": True})
    assert quota.result(returncode=1, seconds=1.0).reason == "quota_exhausted"           # quota comes before the money of a wait


def test_21_the_overlay_is_byte_for_byte_the_one_before_the_amendment():
    assert hashlib.sha256(runner.OVERLAY.encode()).hexdigest() == "406e9f48663f07a88a5b68a629e9fb923f8f87c1eb0edcab6962a0170d3e59ce"


def test_21_the_settled_spend_beside_the_reservations_in_the_budget():
    budget = broker.Budget(LIMIT_FOR_NOW, 4000)
    n1, upper1 = budget.reserve(400, 100)
    with pytest.raises(broker.Capped) as wait:
        budget.reserve(400, 100)                                                          # charged + upper passes the limit; settled + upper does not
    assert wait.value.permanent is False and budget.stopped is None
    budget.settle(upper1, 0.0001)
    assert budget.settled == pytest.approx(0.0001) and budget.charged == pytest.approx(0.0001)
    budget.reserve(400, 100)
    with pytest.raises(broker.Capped) as gone:
        broker.Budget(0.0005, 4000).reserve(400, 100)
    assert gone.value.permanent is True and gone.value.reason == "budget"
    unknown = broker.Budget(LIMIT_FOR_NOW, 4000)
    _, upper = unknown.reserve(400, 100)
    unknown.settle(upper, None)                                                           # no known cost: stays committed at its reservation
    assert unknown.settled == pytest.approx(upper) == pytest.approx(unknown.charged)


# ---- AC-22: the prompts give the task and the format, and nothing on how to read -----------------------------------------------------

BARRED = re.compile(r"(?i)\b(read|reading|byte|bytes|offset|chunk|block|window|slice|grep|search|helper|helpers|subagent|workflow|conversation|"
                    r"request|requests|seconds)\b")
OLD_PASSES_DIGEST = "09a0ec25e301c1df18a89384974fc2215f3546d6af91b82065c872751982cb4b"


# SPEC-069 amendment 37 puts these sentences, word for word, into the Harness's Names paragraph and date lines; the barred-word rule of
# AC-22 is about how to read the files, and holds for the rest of every template
AMENDMENT_37 = (passes.TASK_NAME_SENTENCE, passes.DEADLINE_SENTENCE)


def without_37(text: str) -> str:
    for sentence in AMENDMENT_37:
        text = text.replace(sentence, "")
    return text.replace('"reading"', "").replace("`reading`", "")       # SPEC-326: `reading` is a field name of the answer, not an instruction


def rendered(review, backfill, runs):
    return passes.render(review=review, backfill=backfill, chars=1234, runs=runs, known_rows=80, known_cut=0, header_cut=0, previous_items=120)


@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("backfill", [False, True])
def test_22_the_four_templates_hold_none_of_the_barred_words_figures_or_placeholders(review, backfill):
    text = passes.template(review=review, backfill=backfill)
    assert not BARRED.findall(without_37(text)), BARRED.findall(without_37(text))
    assert not any(figure in text for figure in ("51,200", "393,216")) and not re.search(r"\b80\b", text)
    assert set(re.findall(r"\{[A-Z_]+\}", text)) == {"{CHARS}", "{RUNS}", "{KNOWN_ROWS}", "{KNOWN_CUT}", "{HEADER_CUT}",
                                                     *(["{PREVIOUS_ITEMS}"] if review else [])}
    assert "at most 40 items" in text and "One model reply is at most 16,384 tokens; a file of 40 items fits in one." in text
    assert " The note's text is /work/inputs/note/SOURCE.md, {CHARS} characters; your answer covers the whole note." in text
    assert "Shell and file tools work in /work/scratch." in text and "so that only the new one counts" in text
    assert "SOURCE.md is {" not in text and "{SOURCE_BYTES}" not in text and "{PASS_SECONDS}" not in text
    assert ("/work/inputs/PREVIOUS.json is the answer an earlier pass wrote, as the host kept it. /work/inputs/REMARKS.json lists" in text) == review
    assert ("part_invalid (one of its part files was not one JSON object with an items list, and was left out)" in text) == review
    assert "OTHERS" not in text and "This review covers only" not in text
    assert passes.NAMES in text and passes.SUBJECT in text and (passes.BACKFILL_TYPES in text) == backfill and (passes.BACKFILL_MATCH in text) == backfill


@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("backfill", [False, True])
@pytest.mark.parametrize("runs", [[0], [0, 500, 9000]], ids=["one_run", "several_runs"])
def test_22_a_rendered_prompt_has_no_placeholder_and_no_barred_word_but_the_count_of_known_rows(review, backfill, runs):
    text = rendered(review, backfill, runs)
    assert not re.findall(r"\{[A-Z_]+\}", text) and "1,234 characters" in text and "80 rows" in text
    assert not BARRED.findall(without_37(text).replace("80 rows", ""))
    assert ("the stretches start at the characters" in text) == (len(runs) > 1)


def test_22_the_digest_of_the_passes_changed_and_the_direct_routes_digests_did_not():
    from test_backfill_type_conflict import OLD
    assert passes.passes_digest() != OLD_PASSES_DIGEST and pins.INPUT_LAYOUT == "harness-passes-3"
    # SPEC-069 amendments 37 and 38 change the direct prompts too (task names, deadlines, `given`); test_amendment29 pins them
    assert prompt_mod.digest() != OLD["direct_full_digest"] and prompt_mod.staged_digest() != OLD["staged_digest"]
    assert not set(passes.template_digests()) & {*OLD["extract_templates"], *OLD["backfill_templates"]}
    # SPEC-069 amendments 37 and 38 and SPEC-074 Amendment 6 pin the Harness prompts again, literally (review R5-2): a silent change of
    # a pass's text fails here. Re-pinned with SPEC-097 part 9, whose DRAFT paragraph (summary points, sections, the ranges of quotes, no
    # "facts") is in all four templates; with the earlier DRAFT the digests are those of the amendments above
    assert passes.passes_digest() == "900d919eac8e4d2a34e869c33862a1a1b384794198d9d0dcad1a8281e928203c"
    assert passes.template_digests() == ["a88b4ee2a82253e919ecab571bf134127fe46e5f1242572b8d9f9cd233206ab0",
                                         "ecb74b7846cd68b012323256c017a86bc5abeb5d238cdf42535741b60b3e191b",
                                         "e2cace238c86edbe77bc75c7ae7da65baddcbad9f7ea98df53bbc57b53cc878f",
                                         "79a7f8c80c25aab669082feb5f4ce0ab6ce86ce2bc982357a04ce9fc80e6adc8"]


def test_22_the_prompt_start_event_carries_the_new_digest(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(answered(DRAFT), answered(items(changed=False))), CIDS[0])
    assert started(err, 1)["prompt_sha256"] == passes.passes_digest()[:16]


# ---- AC-23: the direct route and Enrich are unchanged ---------------------------------------------------------------------------------


def test_23_prompt_py_is_byte_for_byte_the_one_before_the_amendment():
    path = SRC / "kos_graph" / "extraction" / "prompt.py"
    # re-pinned with SPEC-069 amendments 37 and 38 (task names, deadlines, `given`), SPEC-074 Amendment 6 (the backfill's exception) and SPEC-103 (the Tasks and type-worth paragraphs)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == "50452c0d0c2404e70712587fc0155f8483701f1dac1d48f05526f151404b96a9"


def test_23_the_extractor_versions_are_3_10_5_on_the_harness_route_and_the_direct_ones_are_unchanged():
    from kos_graph.extraction import extractor_version
    assert (extractor_version(True, "harness"), extractor_version(True, "direct"), extractor_version(False, "direct")) == ("3.14.9", "3.14", "2.14")


# ---- Round 2 of the review: rows in the order of the decisions, one write a row, long lines, context refusals, early money ------------


def test_r1_a_request_row_is_written_before_a_later_refusal_for_now_even_when_its_write_is_slow(monkeypatch):
    """The request row and the for-now `denied` row are written under the budget's lock: a refusal decided after a reservation is logged after it."""
    rows, slow = [], threading.Event()

    def record(event, **fields):
        if event == "request":
            slow.set()
            time.sleep(.3)                                    # A's row is slow to write; B is refused meanwhile
        rows.append(event)
    monkeypatch.setattr(broker, "_record", record)
    budget = broker.Budget(LIMIT_FOR_NOW, 4000)
    first = threading.Thread(target=budget.reserve, args=(400, 100, {"request_bytes": 400}))
    first.start()
    assert slow.wait(5)
    with pytest.raises(broker.Capped) as wait:
        budget.reserve(400, 100, {"request_bytes": 400})
    first.join(5)
    assert wait.value.permanent is False and rows == ["request", "denied"]


def test_r1_the_runner_calls_a_pass_that_only_waited_harness_budget_when_the_request_row_was_slow(monkeypatch):
    rows = []
    monkeypatch.setattr(broker, "_record", lambda event, **f: (time.sleep(.2) if event == "request" else None, rows.append({"event": event, **f}))[1])
    budget = broker.Budget(LIMIT_FOR_NOW, 4000)
    first = threading.Thread(target=budget.reserve, args=(400, 100, {"request_bytes": 400}))
    first.start()
    time.sleep(.05)
    with pytest.raises(broker.Capped):
        budget.reserve(400, 100, {"request_bytes": 400})
    first.join(5)
    state = AttemptState("d" * 64, None)
    for row in rows:
        state.receive_broker(row)
    assert [r["event"] for r in rows] == ["request", "denied"] and state.budget_waits == 1 and state.forwarded_since_wait is False


def test_r2_a_row_is_one_write_so_threads_never_interleave_a_line(monkeypatch):
    writes = []

    class Out:
        def write(self, text):
            writes.append(text)
            time.sleep(0)                                      # a chance for another thread between two writes
            return len(text)

        def flush(self):
            pass
    monkeypatch.setattr(sys, "stdout", Out())
    threads = [threading.Thread(target=lambda: [broker._record("request", request=n, pad="p" * 50) for n in range(200)]) for _ in range(8)]
    [t.start() for t in threads]
    [t.join(30) for t in threads]
    assert len(writes) == 1600 and all(w.endswith("\n") and w.count("\n") == 1 and json.loads(w)["event"] == "request" for w in writes)


def test_r3_one_stream_line_of_70_kib_is_response_size_not_a_broken_stream(monkeypatch):
    s = Scripted(monkeypatch, [Entry(stream=1, line=70 * 1024)])
    try:
        s.start()
        s.post(message())
        s.wait_for("outcome", 1)
        assert s.rows_of("denied", reason="response_size") and not s.rows_of("denied", reason="upstream_stream")
        state, result = finish(s)
        assert result.reason == "harness_upstream"
    finally:
        s.stop()


def test_r4_a_context_refusal_writes_a_denied_row_with_no_permanent_field_and_the_next_request_is_forwarded(monkeypatch):
    s = Scripted(monkeypatch, [Entry(status=400, body=b'{"error":{"code":"context_length_exceeded"}}'), Entry()])
    try:
        s.start()
        assert s.post(message())[0] == 400
        assert s.rows_of("denied", reason="context_length") == [{"event": "denied", "reason": "context_length", "status": 400}]
        assert s.rows_of("stop") == [] and s.post(message())[0] == 200 and len(s.upstream.seen) == 2        # no latch
    finally:
        s.stop()


def test_s1_a_16_mib_body_the_money_cannot_cover_is_refused_before_it_is_read(monkeypatch):
    s = Scripted(monkeypatch)
    try:
        s.start(broker.Budget(0.49, 4000))
        status, data = s.raw(16 * MIB)                         # the headers only: the broker must answer without waiting for the body
        assert status == 400 and b'"budget"' in data and s.upstream.seen == [] and s.rows_of("stop") == [{"event": "stop", "reason": "budget"}]
    finally:
        s.stop()


def test_rr2_the_early_check_never_refuses_for_now_a_2_mib_body_through_a_tcp_relay_gets_its_429_whole(monkeypatch):
    """The pinned worker reaches the broker through a TCP relay (`runner.BRIDGE`); a refusal for now answered before the body is read would reach it as a reset."""
    gate = threading.Event()
    s = Scripted(monkeypatch, [Entry(gate=gate), Entry()])
    relay = socket.socket()
    relay.bind(("127.0.0.1", 0))
    relay.listen(4)
    try:
        s.start(broker.Budget(broker.Budget.upper_for(2 * MIB + 200, 100) + 0.0005, 4000))     # the 2 MiB request fits alone, not beside the first
        first = hold_first(s, gate)
        assert s.rows_of("denied") == []
        threading.Thread(target=_relay, args=(relay, s.path), daemon=True).start()
        client = http.client.HTTPConnection("127.0.0.1", relay.getsockname()[1], timeout=30)
        client.request("POST", "/v1/messages", json.dumps(message("x" * 2 * MIB)), {"Content-Type": "application/json"})
        reply = client.getresponse()
        assert reply.status == 429 and json.loads(reply.read())["error"]["message"] == "budget"
        assert len(s.rows_of("denied", reason="budget")) == 1 and s.rows_of("stop") == []
    finally:
        gate.set()
        relay.close()
        s.stop()


def _relay(listener, path):
    """`runner.BRIDGE` in miniature: TCP in, the broker's unix socket out, both ways with sendall."""
    import select
    try:
        conn, _ = listener.accept()
    except OSError:
        return
    with socket.socket(socket.AF_UNIX) as up:
        up.connect(path)
        peers = {conn: up, up: conn}
        while True:
            readable, _, _ = select.select(list(peers), [], [], 20)
            if not readable:
                return
            for peer in readable:
                data = peer.recv(65536)
                if not data:
                    return
                try:
                    peers[peer].sendall(data)
                except OSError:
                    return


def test_s1_the_early_check_in_the_for_now_case_returns_nothing_writes_nothing_and_counts_nothing(monkeypatch):
    rows = []
    monkeypatch.setattr(broker, "_record", lambda event, **f: rows.append({"event": event, **f}))
    budget = broker.Budget(LIMIT_FOR_NOW, 4000)
    budget.reserve(400, 100)
    rows.clear()
    assert budget.check(1000) is None and rows == [] and budget.requests == 1 and budget.stopped is None


def test_s2_1000_rapid_429s_write_a_row_each_in_the_broker_and_the_runner_counts_all_and_logs_the_first(monkeypatch):
    rows, logged = [], []
    monkeypatch.setattr(broker, "_record", lambda event, **f: rows.append({"event": event, **f}))
    budget = broker.Budget(LIMIT_FOR_NOW, 4000)
    _, upper = budget.reserve(400, 100)
    for _ in range(1000):
        with pytest.raises(broker.Capped) as wait:
            budget.reserve(400, 100)
        assert wait.value.permanent is False
    state = AttemptState("d" * 64, lambda kind, **f: logged.append((kind, f)))
    for row in rows:                                                                      # no end of the broker, no flush: the rows alone
        state.receive_broker(row)
    assert state.budget_waits == 1000 and state.forwarded_since_wait is False
    assert [k for k, _ in logged].count("refused") == 1                                  # the server's log gets the first refusal of the run
    budget.settle(upper, 0.0001)
    budget.reserve(400, 100)
    state.receive_broker(rows[-1])                                                        # a request row ends the run: the next refusal is logged again
    with pytest.raises(broker.Capped):
        budget.reserve(400, 100)
    state.receive_broker(rows[-1] if rows[-1]["event"] == "denied" else {"event": "denied", "reason": "budget", "status": 429, "permanent": False})
    assert [k for k, _ in logged].count("refused") == 2 and state.budget_waits == 1001


def test_rr1_a_latched_permanent_refusal_repeated_is_logged_once_by_the_runner():
    logged = []
    state = AttemptState("d" * 64, lambda kind, **f: logged.append(kind))
    for _ in range(50):
        state.receive_broker({"event": "denied", "reason": "budget", "status": 400, "permanent": True})
    assert logged.count("refused") == 1 and state.budget_waits == 0


def test_r5_the_runtime_sentence_starts_as_f6_gives_it():
    assert passes.RUNTIME.startswith("One model reply is at most 16,384 tokens;")


def test_rr3_the_decided_reason_is_none_kept_when_nothing_was_kept_whatever_the_stop():
    assert route.HarnessRoute._reason("no_time", ["no_output"], None) == "none_kept"
    assert route.HarnessRoute._reason("note_cap", ["described"], SimpleNamespace(number=1)) == "note_cap"
