"""A long recording keeps its description: a draft stopped by its time is handed over and marked unless a review follows,
and a quote of a recording is found over neighbouring lines. Invented talks; the stopped draft runs in the real container
with a loopback model that writes one file and then never ends (skipped without the container runtime)."""
import dataclasses
import json
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from memory_os import harness_enrich, harness_passes as hp, harness_worker
from memory_os.harness_enrich import HarnessFailure
from memory_os.speech.timeline import APPENDIX
from types import SimpleNamespace
from harness_support import HEADER, fake_generate, good_worker_rows, plan_for
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from test_harness_provider_door import REQUEST
from test_harness_spec095_part_i import RU, KK, chat, described_in, with_changed
from test_harness_spec095_size import spend
from memory_os import harness_validation as hv
from test_harness_spec095 import BASE, Run, clean, good  # noqa: F401  (`clean` is the pilot cap and the profile of the passes tests)

ENGLISH = ["Hi, this is Nora.", "Hi Nora, Omar here.", "I booked the van.", "Omar, who brings the keys?", "I will, on Friday."]
RUSSIAN = ["Ну что, давайте начинать,", "а то уже поздно,", "ключи принесёт Иван."]
KAZAKH = ["Бүгін жиналыс басталады,", "ал кілттерді Айсұлу әкеледі."]


def recording(rows, gaps=None):
    """A plan over invented lines with the timeline appendix the base note carries; `gaps` are the milliseconds between lines."""
    gaps = gaps or [0] * (len(rows) - 1)
    text, spans, at = b"", [], 0
    for row in rows:       # each line follows an anchor the view masks, as in a base note
        spans.append({"start_byte": at, "end_byte": at + 2, "eligible": False})
        spans.append({"start_byte": at + 2, "end_byte": at + 3 + len(row.encode()), "eligible": True})
        text += b"- " + row.encode() + b"\n"
        at += len(row.encode()) + 3
    clock, table = 0, []
    for number, row in enumerate(rows, 1):
        table.append(f"s{number} {clock} {clock + 1000} 0 0\n")
        clock += 1000 + (gaps[number - 1] if number <= len(gaps) else 0)
    tail = ("\n" + APPENDIX + "".join(table) + "-->\n").encode()
    spans.append({"start_byte": at, "end_byte": at + len(tail), "eligible": False})
    return plan_for(text + tail, spans, {**HEADER, "kind": "media"})


def across(plan, quote):
    return hp.Quotes(plan, joined=True).across(quote)


def spoken(plan, ranges):
    return [plan.source[a:b].decode() for a, b in ranges]


def test_a_quote_runs_over_neighbouring_lines_one_range_for_each_and_never_a_lines_end():
    for rows, quote, expect in ((ENGLISH, "Omar, who brings the keys? I will, on Friday", ["Omar, who brings the keys?", "I will, on Friday"]),
                                (RUSSIAN, "а то уже поздно, ключи принесёт Иван", ["а то уже поздно,", "ключи принесёт Иван"]),
                                (KAZAKH, "жиналыс басталады, ал кілттерді Айсұлу", ["жиналыс басталады,", "ал кілттерді Айсұлу"])):
        assert spoken(recording(rows), across(recording(rows), quote)) == expect
    assert across(recording(ENGLISH), "I booked the keys") == []
    assert hp.Quotes(recording(ENGLISH)).across("I will, on Friday") == []        # not a recording's check: nothing is joined


def test_a_silence_of_two_seconds_is_bridged_and_one_millisecond_more_is_not():
    quote = "Omar, who brings the keys? I will, on Friday"
    assert across(recording(ENGLISH, [0, 0, 0, 2000]), quote)
    assert across(recording(ENGLISH, [0, 0, 0, 2001]), quote) == []
    assert across(recording(["one two", "three four"], [5000]), "two three") == []


def test_a_timeline_that_does_not_fit_joins_nothing():
    plan = recording(ENGLISH)
    plan = dataclasses.replace(plan, source=plan.source[:plan.source.index(b"s5 ")] + b"-->\n")
    assert across(plan, "Omar, who brings the keys? I will, on Friday") == []


def values(plan, quote, review=False):
    answer = {"fields": {"doc_type": {"value": "meeting_notes", "evidence": [ENGLISH[0]]}, "summary": {"value": "A call.", "evidence": [ENGLISH[0]]},
                         "summary_points": [{"statement": {"value": "The keys come on Friday.", "evidence": [quote]}}]}}
    checked = hp.check(plan, answer, review=review, latest=None, sections=False, quotes=hp.Quotes(plan, joined=True), language=None)
    return checked, checked.fields.get("summary_points")


def test_the_check_counts_a_quote_found_only_over_lines_and_keeps_a_quote_inside_one_line_where_it_is():
    plan = recording(ENGLISH)
    checked, kept = values(plan, "Omar, who brings the keys? I will, on Friday")
    assert checked.across == 1 and len(kept) == 1
    plan = recording(["Omar, who brings", "the keys? I will", "Omar, who brings the keys? I will, on Friday"])
    checked, kept = values(plan, "Omar, who brings the keys? I will, on Friday")
    assert checked.across == 0 and len(kept) == 1


def test_only_the_review_of_a_recording_says_that_a_quote_may_cross_a_long_silence():
    old, new = "no quote of it occurs in the file", "no quote of it occurs in the file, or only across a long silence between two lines"
    for names in (False, True):
        text = hp.review_prompt(b"x", (), False, None, None, names)
        assert text.count(new) == 2 and text.replace(new, old) == text.replace(new, old)
        assert hp.review_prompt(b"x", (), True, None, None, names).count(new) == 0
        assert hp.draft_prompt(b"x", (), False, None, None, names).count(new) == 0


# --- C: a draft stopped by its time ---------------------------------------------------------------------------------------------


def stopped(clock, seconds, answer=None):
    def step(kw):
        clock[0] += seconds
        kw["report"]["stopped"] = True
        return answer or good()
    return step


def after(clock, seconds, answer=None):
    def step(kw):
        clock[0] += seconds
        if answer == "timeout":
            raise RuntimeError("harness_timeout")
        return answer or {**good(), "changed": True}
    return step


def described(monkeypatch, first, second, deadline=1800):
    clock = [0.]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    run = Run(monkeypatch, BASE, [first(clock), second(clock), second(clock)], media=True, deadline=deadline)
    return run, run.run()


def test_a_stopped_draft_with_no_time_for_a_review_is_published_with_the_mark_and_a_review_unmarks_it(monkeypatch):
    run, note = described(monkeypatch, lambda c: stopped(c, 1620), lambda c: after(c, 10))
    assert note.reason == "described_unreviewed" and len(run.calls) == 1
    assert run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "no_time"
    assert run.named("HARNESS_PASS_ENDED")[0]["outcome"] == "described" and run.named("HARNESS_PASS_ENDED")[0]["reason"] == "harness_timeout"
    run, note = described(monkeypatch, lambda c: stopped(c, 400), lambda c: after(c, 10))          # a review changes it
    assert note.reason == "described" and len(run.calls) >= 2 and run.calls[1]["collect"] is False and run.calls[0]["collect"] is True
    run, note = described(monkeypatch, lambda c: stopped(c, 400), lambda c: after(c, 10, {**good(), "changed": False}))
    assert note.reason == "described"


def test_a_review_that_is_stopped_or_refused_leaves_the_mark_and_a_normal_draft_is_never_marked(monkeypatch):
    for second in (lambda c: after(c, 10, "timeout"), lambda c: after(c, 10, {"fields": "not an object"})):
        run, note = described(monkeypatch, lambda c: stopped(c, 400), second)
        assert note.reason == "described_unreviewed"
    run, note = described(monkeypatch, lambda c: after(c, 400, good()), lambda c: after(c, 10, "timeout"))
    assert note.reason == "described"


def test_a_stopped_draft_the_check_refuses_gives_nothing_and_ends_harness_timeout(monkeypatch):
    clock = [0.]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    nothing = {"fields": {"doc_type": {"value": "document", "evidence": ["x"]}}}
    run = Run(monkeypatch, BASE, [stopped(clock, 400, nothing)] * 3, media=True, deadline=1800)
    with pytest.raises(HarnessFailure):
        run.run()
    ended = run.named("HARNESS_PASS_ENDED")
    assert ended and all(row["outcome"] == "no_output" and row["reason"] == "harness_timeout" for row in ended)


# --- C in the real container --------------------------------------------------------------------------------------------------


def sse(name, data):
    return f"event: {name}\ndata: {json.dumps(data)}\n\n".encode()


class Model:
    """A loopback model: its first answer writes `name` with `text`, every later one holds the connection open."""

    def __init__(self, name, text, streaming=False):
        self.count = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
                outer.count += 1
                if outer.count > 1 and streaming:       # the second answer has begun: small chunks of thinking, no end
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    head = {"type": "message_start", "message": {"id": "m2", "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None, "usage": {"input_tokens": 10, "output_tokens": 0}}}
                    start = {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}}
                    try:
                        self.wfile.write(sse("message_start", head) + sse("content_block_start", start))
                        self.wfile.flush()
                        for _ in range(2000):
                            self.wfile.write(sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "word "}}))
                            self.wfile.flush()
                            time.sleep(.03)
                    except OSError:
                        pass
                    return
                if outer.count > 1:
                    end = time.time() + 120
                    while time.time() < end:
                        time.sleep(.2)
                        try:
                            self.connection.setblocking(False)
                            if self.connection.recv(1, 2) == b"":
                                return
                        except BlockingIOError:
                            pass
                        except OSError:
                            return
                    return
                props = next(t for t in body["tools"] if t["name"] == "write")["input_schema"].get("properties", {})
                key = next((k for k in ("file_path", "filePath", "path") if k in props), "file_path")
                events = [sse("message_start", {"type": "message_start", "message": {"id": "m1", "type": "message", "role": "assistant", "model": body.get("model"), "content": [], "stop_reason": None, "usage": {"input_tokens": 10, "output_tokens": 0}}}),
                          sse("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t1", "name": "write", "input": {}}}),
                          sse("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": json.dumps({key: "/work/scratch/" + name, "content": text})}}),
                          sse("content_block_stop", {"type": "content_block_stop", "index": 0}),
                          sse("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use", "stop_sequence": None}, "usage": {"output_tokens": 5}}),
                          sse("message_stop", {"type": "message_stop"})]
                data = b"".join(events)
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def port(self):
        return self.server.server_address[1]

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def leftovers(mark):
    """The containers and volumes this test started: they carry its own label, so other runs on the same host do not count."""
    docker, label = shutil.which("docker"), f"label={harness_worker.START_LABEL}={mark}"
    names = subprocess.run([docker, "ps", "-a", "--filter", label, "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split()
    volumes = subprocess.run([docker, "volume", "ls", "-q", "--filter", label], capture_output=True, text=True).stdout.split()
    return {*names, *volumes}


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs the container runtime of the passes route")
@pytest.mark.parametrize("name, cut, outcome, check", [
    ("assembly.json", None, "whole", "-"),
    ("assembly.json", "streaming", "whole", "-"),
    ("assembly.json", 40, "none", "json_invalid"),
    ("assembly.part1.json", None, "none", "parts"),
])
def test_a_draft_stopped_by_its_time_is_taken_whole_only_in_the_real_container(monkeypatch, name, cut, outcome, check):
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", None)       # the suite invents one; this test checks the real runtime
    harness_worker.sandbox_checked(lambda *args, **facts: None)
    sentence = "Anna will bring the keys on Friday."
    text = json.dumps({"changed": False, "fields": {"doc_type": {"value": "note", "evidence": [sentence]}, "summary": {"value": "Keys.", "evidence": [sentence]}}})
    model = Model(name, text[:cut] if isinstance(cut, int) else text, streaming=cut == "streaming")
    recipient = {"provider": "mac_model", "scheme": "http", "host": "127.0.0.1", "port": model.port, "path": "/v1/messages", "model": "local-flash-model",
                 "upstream_pin": False, "session_header": None, "settled_cost": ["cost"], "drawn_allowance": None, "free": True}
    mark = f"test-{time.time_ns()}"
    monkeypatch.setattr(harness_worker, "LABELS", ("0" * 16, mark))
    events, report, began = [], {}, time.monotonic()
    call = dict(view=f"# Meeting\n\n{sentence}\n".encode(), prompt="Describe the file.", boundaries=None, key="k" * 8, deadline=time.monotonic() + 600,
                cancelled=None, event=lambda event, **facts: events.append((event, facts)), seconds=15, report=report, passes_runtime=True,
                request_max_bytes=hp.PASSES_REQUEST_MAX_BYTES, max_requests=hp.PASSES_MAX_REQUESTS, max_steps=hp.PASSES_MAX_STEPS,
                max_messages=hp.PASSES_MAX_MESSAGES, recipient=recipient)
    try:
        if outcome == "whole":
            assert json.loads(json.dumps(harness_worker.generate(**call, collect=True))) == json.loads(text) and report["stopped"] is True
        else:
            with pytest.raises(RuntimeError, match="harness_timeout"):
                harness_worker.generate(**call, collect=True)
    finally:
        model.close()
    taken = dict(events)["harness_draft_collected"]
    assert (taken["outcome"], taken["check"]) == (outcome, check) and ("harness_stop", {"reason": "timeout"}) in events
    assert time.monotonic() - began < 15 + harness_worker.COLLECT_SECONDS + 15      # the stop took seconds, not minutes
    assert leftovers(mark) == set()


# --- the mark's order, and a review refused at the render -------------------------------------------------------------------------


def draft_of(monkeypatch, answer, amount=.02):
    def step(kw):
        kw["report"]["stopped"] = True
        return spend(monkeypatch, amount, answer)(kw)
    return step


def test_the_cap_beats_the_mark_and_the_mark_beats_the_language_remark(monkeypatch):
    source = chat(RU)
    kazakh = described_in(KK, source)
    run = Run(monkeypatch, source, [draft_of(monkeypatch, kazakh), spend(monkeypatch, .43, with_changed(kazakh, True))], media=True)
    assert run.run().reason == "described_capped"
    clock = [0.]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    stop = draft_of(monkeypatch, kazakh)
    run = Run(monkeypatch, source, [lambda kw: (clock.__setitem__(0, 1700.), stop(kw))[1]], media=True, deadline=1800)
    note = run.run()
    assert run.named("HARNESS_PASSES_DECIDED")[0]["language_remark"] == 1 and note.reason == "described_unreviewed"


def test_a_review_whose_note_does_not_render_leaves_the_mark(monkeypatch):
    source = chat(RU)
    answer = described_in(RU, source)
    real, calls = hv.render_note, []

    def render(*args, **kwargs):
        calls.append(1)
        if len(calls) > 1:
            raise hv.ValidationError("harness_summary")
        return real(*args, **kwargs)
    monkeypatch.setattr(hv, "render_note", render)
    run = Run(monkeypatch, source, [draft_of(monkeypatch, answer), with_changed(answer, True), with_changed(answer, True)], media=True)
    note = run.run()
    assert note.reason == "described_unreviewed" and len(calls) >= 2 and run.named("HARNESS_PASS_ENDED")[1]["reason"] == "render_failed"


# --- what the broker says after the deadline decides nothing for a stopped draft ---------------------------------------------------


class Phased:
    """The worker and the broker of `generate` scripted by phase: the broker says `before` while the pass runs and `after` once the
    agent is stopped; the worker ends, with the status of a killed agent, only when the stop command has run."""
    stopped, before, after = False, [], []

    def __init__(self, docker, args, payload, hold_stdin=False):
        self.broker = self.eof = "generation" in args
        self.process, self.sent = SimpleNamespace(returncode=137, poll=lambda: None), False

    @property
    def done(self):
        return False if self.broker else Phased.stopped

    def rows(self, wait=.15):
        if self.broker:
            rows, Phased.before, Phased.after = (Phased.after, Phased.before, []) if Phased.stopped else (Phased.before, [], Phased.after)
            return rows
        if self.sent or not Phased.stopped:
            time.sleep(.01)
            return []
        self.sent = self.eof = True
        return good_worker_rows()

    def close(self):
        pass


def phased(monkeypatch, before, after):
    Phased.stopped, Phased.before, Phased.after = False, list(before), list(after)
    fake_generate(monkeypatch, [])
    monkeypatch.setattr(harness_worker, "_Pipe", Phased)
    monkeypatch.setattr(harness_worker, "_cleanup", lambda *a, **k: setattr(Phased, "stopped", True) or True)
    events, report = [], {}
    try:
        out = harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT, collect=True, report=report,
                                      deadline=time.monotonic() + .3, cancelled=None, event=lambda n, **f: events.append((n, f)))
    except RuntimeError as error:
        out = str(error)
    return out, report, events


def said(cause, permanent=False):
    return {"event": "denied", "request": 1, "reason": cause, "permanent": permanent}


CAUSES = (*harness_worker.BROKER_CAUSES, "tools")


@pytest.mark.parametrize("cause", CAUSES)
def test_a_refusal_the_broker_gives_only_after_the_deadline_leaves_the_draft_whole(monkeypatch, cause):
    out, report, events = phased(monkeypatch, [REQUEST], [said(cause, permanent=True)])
    assert out == {"a": 1} and report["stopped"] is True and dict(events)["harness_draft_collected"]["outcome"] == "whole"


@pytest.mark.parametrize("cause", harness_worker.PASSING_CAUSES)
def test_an_upstream_fault_that_was_being_retried_at_the_deadline_leaves_the_draft_whole(monkeypatch, cause):
    out, report, _ = phased(monkeypatch, [REQUEST, said(cause)], [])
    assert out == {"a": 1} and report["stopped"] is True


@pytest.mark.parametrize("cause", ["budget", "requests", "provider_refused", "key_refused"])
def test_a_refusal_the_broker_gave_before_the_deadline_still_ends_the_pass(monkeypatch, cause):
    out, report, _ = phased(monkeypatch, [REQUEST, said(cause, permanent=True)], [])
    assert out in ({"budget": "harness_attempt_budget", "requests": "harness_attempt_requests"}.get(cause, "harness_" + cause),) and "stopped" not in report
