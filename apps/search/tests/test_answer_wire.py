"""SPEC-091 Amendment 2 (B1 to B3, B5): the answer job reads its provider's three keys, names its client, carries a session per
answer, and settles on the declared figure. A loopback server shows what was sent; nothing leaves this machine."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from kos_search import jobs
from kos_search.answer import answer_validator, parse_answer_job
from kos_search.jobs import CloudJob, Job, Secret, Timing
from test_answer import description

ANSWER = {"answerable": False, "statements": [], "missing_parts": [], "missing": ""}


class Provider:
    def __init__(self, usage):
        self.seen, self.usage = [], usage
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                outer.seen.append({k.lower(): v for k, v in self.headers.items()})
                data = json.dumps({"choices": [{"message": {"content": json.dumps(ANSWER)}}], "usage": outer.usage}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def run(usage, **fields):
    provider = Provider(usage)
    try:
        job = Job("go", "chat-completions", provider.base, "m", None, None, "cloud", None, {}, **fields)
        cloud = CloudJob("answer", job, lambda: (Secret("invented-key"), None), Timing())
        outcome = cloud.call("op", "query", "/chat/completions", {"model": "m", "messages": []}, answer_validator(), 1,
                             hedge_after=None, deadline=10)
        return outcome, provider.seen
    finally:
        provider.close()


# B1 · the description -------------------------------------------------------------------------------------------------------

def test_the_three_keys_are_read_and_default_when_absent():
    kind, spec = parse_answer_job(description(session_header="x-opencode-session", settled_cost="usage.opencode.list_cost",
                                              drawn_allowance="usage.opencode.allowance"))
    assert kind == "configured" and spec.job.session_header == "x-opencode-session"
    assert (spec.job.settled_cost, spec.job.drawn_allowance) == ("usage.opencode.list_cost", "usage.opencode.allowance")
    plain = parse_answer_job(description())[1].job
    assert (plain.session_header, plain.settled_cost, plain.drawn_allowance) == (None, "usage.cost", None)


@pytest.mark.parametrize("bad", [{"session_header": "X-S"}, {"session_header": 3}, {"settled_cost": "cost"}, {"settled_cost": 1},
                                 {"settled_cost": "usage.a.b.c.d"}, {"drawn_allowance": 3}, {"drawn_allowance": "usage"}])
def test_a_key_out_of_form_makes_the_job_malformed(bad):
    assert parse_answer_job(description(**bad)) == ("malformed_job", None)


# B2 · the wire ---------------------------------------------------------------------------------------------------------------

def test_the_answer_names_its_client_and_the_session_header_carries_one_uuid_per_answer():
    _, seen = run({"cost": 0}, session_header="x-opencode-session")
    assert seen[0]["user-agent"] == "knowledge-os/1.0"
    first = seen[0]["x-opencode-session"]
    _, again = run({"cost": 0}, session_header="x-opencode-session")
    assert len(first) == 36 and first == first.lower() and again[0]["x-opencode-session"] != first


def test_no_session_header_is_sent_when_none_is_declared_and_other_jobs_keep_their_agent():
    _, seen = run({"cost": 0})
    assert not any(name.startswith("x-opencode") for name in seen[0])
    assert jobs.USER_AGENT == "kos-search/1" and jobs.ANSWER_USER_AGENT == "knowledge-os/1.0"     # embed and rerank keep theirs


# B3 · the settlement ---------------------------------------------------------------------------------------------------------

def test_the_declared_figure_settles_and_the_allowance_is_carried():
    outcome, _ = run({"cost": 0, "completion_tokens": 4, "opencode": {"list_cost": 0.003, "allowance": 0.001}},
                     settled_cost="usage.opencode.list_cost", drawn_allowance="usage.opencode.allowance")
    assert outcome.cost == 0.003 and outcome.allowance == 0.001


def test_a_declared_zero_with_output_tokens_is_unknown_not_free():
    outcome, _ = run({"cost": 0, "completion_tokens": 4, "opencode": {"list_cost": 0}}, settled_cost="usage.opencode.list_cost")
    assert outcome.cost is None
    free, _ = run({"cost": 0, "completion_tokens": 0, "opencode": {"list_cost": 0}}, settled_cost="usage.opencode.list_cost")
    assert free.cost == 0
    default, _ = run({"cost": 0, "completion_tokens": 4})
    assert default.cost == 0                                  # the default path keeps today's reading
