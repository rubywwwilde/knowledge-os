"""The cloud jobs against a stub provider on loopback: probes, the filler, hedging, deadlines, the state machine, reranking.

In-process with shortened timing (the constants of SPEC-063 are in `jobs.Timing`); invented keys and texts only.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import time

import pytest

from kos_search.cut import cut_note
from kos_search.embed import VectorEngine
from kos_search.jobs import INSTRUCTION, CloudJob, Timing, parse_job
from kos_search.models import Models
from kos_search.rank import search
from kos_search.rerank import Reranker
from kos_search.store import Index
from stub import Stub
from support import content_id, note_id, plain_note, stub_models

KEY_NAME = "SEARCH_TEST_KEY"
OP = "00000000-0000-0000-0000-000000000001"
FAST = dict(embed_hedge=0.25, embed_deadline=0.6, rerank_hedge=0.25, rerank_deadline=0.6, batch_deadline=2.0, probe_deadline=1.0,
            cooldown=0.6, backoff_start=0.05, backoff_cap=0.2, failed_probe=0.3)
ALLOWED_HEADERS = {"Authorization", "Content-Type", "User-Agent", "Host", "Content-Length", "Connection", "Accept-Encoding"}


def until(predicate, timeout: float = 8.0, step: float = 0.02):
    end = time.time() + timeout
    while time.time() < end:
        value = predicate()
        if value:
            return value
        time.sleep(step)
    raise AssertionError("condition not reached")


def put(index, name: str, raw: bytes) -> str:
    cid = content_id(name)
    index.replace_note(cid, note_id(raw), 1, len(raw), cut_note(raw))
    return cid


class Rig:
    def __init__(self, tmp_path, stub: Stub, *, embed: bool = True, rerank: bool = True, dimensions: int | None = None,
                 key_mode: int = 0o600, model: str | None = None, index: Index | None = None, base_url: str | None = None,
                 start: bool = True, routing=None, timing: Timing | None = None) -> None:
        self.stub = stub
        self.key_path = tmp_path / "keys.env"
        self.key_path.write_text(f"OTHER_KEY=wrong-first-line-value\n{KEY_NAME}={stub.key}\n")
        os.chmod(self.key_path, key_mode)
        self.index = index or Index(tmp_path / "search").open()
        self.owns_index = index is None
        timing = timing or Timing(**FAST)
        self.routing = routing          # given to the job as its answer's routing: a file cannot carry every shape (see `cloud`)
        embed_request = {"dimensions": dimensions} if dimensions else {}
        self.models = Models(stub_models(tmp_path, base_url or stub.url, self.key_path, KEY_NAME, embed=embed, rerank=rerank,
                                         embed_model=model or "qwen/qwen3-embedding-8b", embed_request=embed_request))
        self.embed_job = self.rerank_job = None
        if embed:
            self.embed_job = self.cloud("embed", "embeddings", timing)
        if rerank:
            self.rerank_job = self.cloud("rerank", "rerank", timing)
        self.vectors = VectorEngine(self.index, None, cloud=self.embed_job)
        self.reranker = Reranker(self.rerank_job)
        if start:
            self.vectors.start()
            self.reranker.start()

    def cloud(self, role: str, protocol: str, timing: Timing) -> CloudJob:
        """The job as the child builds it: the module's answer, parsed, with the module's key for it."""
        answer = self.models.answer(role)
        shown = answer if self.routing is None else {**answer, "request": {**(answer.get("request") or {}), "provider": self.routing}}
        kind, job = parse_job(shown, protocol)       # a routing a valid file cannot carry (a bad `order`) is set on the answer
        assert kind == "configured", (kind, job, answer)
        return CloudJob(role, job, lambda: self.models.resolve(answer), timing)

    def ask(self, query: str, **body):
        return search(self.index, self.vectors, {"query": query, "versions": "all", **body}, OP, self.reranker)

    def filled(self):
        until(lambda: self.vectors.state == "ready" and self.index.counts(True)["pending_vectors"] == 0)

    def close(self) -> None:
        self.reranker.stop()
        self.vectors.stop()
        if self.owns_index:
            self.index.close()


@pytest.fixture
def stub():
    server = Stub()
    yield server
    server.close()


@pytest.fixture
def rig(tmp_path, stub):
    made = []

    def make(**kwargs):
        instance = Rig(tmp_path, stub, **kwargs)
        made.append(instance)
        return instance

    yield make
    for instance in made:
        instance.close()


def lantern_note(name: str = "n", count: int = 4):
    body = "\n\n".join(f"# Part {k}\n\n" + "lantern " * (count - k) + f"harbour word{k}" for k in range(count))
    return plain_note("text", body)


# -- probes, headers, the key ----------------------------------------------------------------------------------------


def test_the_probes_are_constant_texts_and_the_job_learns_its_dimension_and_the_index_its_model(rig, stub):
    r = rig()
    until(lambda: r.vectors.state == "ready" and r.reranker.state == "ready")
    assert r.vectors.dims == 8 and r.index.meta("dims") == "8"
    assert r.index.meta("model_id") == "cloud:openrouter:127.0.0.1:qwen/qwen3-embedding-8b"
    embed = stub.of("/embeddings")[0]["body"]
    assert embed == {"model": "qwen/qwen3-embedding-8b", "input": ["probe"]}            # no instruction, no dimensions
    assert stub.of("/rerank")[0]["body"] == {"model": "qwen/qwen3-reranker-8b", "query": "probe", "documents": ["probe"],
                                             "top_n": 1, "return_documents": False}
    assert all(request["auth_ok"] for request in stub.requests)                          # the named variable's value, not line one
    assert all(set(request["headers"]) <= ALLOWED_HEADERS for request in stub.requests)
    assert r.vectors.status()["provider"] == "openrouter" and r.vectors.status()["locality"] == "cloud"


def test_an_unsafe_key_file_fails_the_job_without_a_call_and_a_fixed_file_recovers_it(rig, stub, tmp_path, capsys):
    r = rig(key_mode=0o644, rerank=False)
    until(lambda: r.vectors.state == "failed")
    assert r.vectors.reason == "key_file_unsafe" and stub.requests == []
    os.chmod(r.key_path, 0o600)                       # the next probe reads the key again
    until(lambda: r.vectors.state == "ready")
    err = capsys.readouterr().err
    assert "MODEL_FAILED" in err and "reason=key_file_unsafe" in err and "purpose=key" in err and "MODEL_READY" in err


def test_a_key_file_swapped_after_the_start_is_seen_as_the_modules_refusal_with_purpose_key(rig, stub, tmp_path, capsys):
    stub.mode = {"status": 401}                       # the job is failed (unauthorized); each later probe asks the module again
    r = rig(rerank=False)
    until(lambda: r.vectors.state == "failed" and r.vectors.reason == "unauthorized")
    os.chmod(r.key_path, 0o644)                       # the file the module resolves is now unsafe
    until(lambda: r.vectors.reason == "key_file_unsafe")
    r.key_path.unlink()
    until(lambda: r.vectors.reason == "key_missing")
    err = capsys.readouterr().err
    assert "purpose=key" in err and "reason=key_missing" in err
    assert str(r.key_path) not in err and KEY_NAME not in err and stub.key not in err


def test_a_key_the_module_gives_in_any_other_shape_is_key_missing(tmp_path):
    from kos_search.models import Models

    class Module:
        def __init__(self, got):
            self.got = got

        def embed_job(self, environ):
            return {}

        rerank_job = embed_job

        def resolve_key(self, job, environ):
            if isinstance(self.got, Exception):
                raise self.got
            return self.got

    class Held:
        def value(self):
            return "sk-invented-held"

        def __repr__(self):
            return "<key>"

    for got, expected in (({"refused": "key_file_unsafe"}, "key_file_unsafe"), ({"refused": "Bad Code"}, "key_missing"),
                          ({"other": 1}, "key_missing"), ("a string", "key_missing"), (None, "key_missing"),
                          (RuntimeError("x"), "config_unreadable")):
        assert Models({}, module=Module(got)).resolve({"provider": "p"}) == (None, expected)
    secret, reason = Models({}, module=Module(Held())).resolve({"provider": "p"})
    assert reason is None and secret.reveal() == "sk-invented-held" and "sk-invented" not in f"{secret!r}{secret}"


def test_the_models_environment_holds_the_three_names_only_and_only_when_not_empty():
    from kos_search.models import module_environment

    given = {"KOS_MODELS_CONFIG": "/a", "SEARCH_EMBEDDING_MODEL": "/w", "SEARCH_RERANKER_MODEL": "", "MEMORY_OS_RESTRICT_MODEL_ACCESS": "1",
             "OPENAI_API_KEY": "x", "SEARCH_KEY_FILE": "/k"}
    assert module_environment(given) == {"KOS_MODELS_CONFIG": "/a", "SEARCH_EMBEDDING_MODEL": "/w"}


@pytest.mark.parametrize("mode,state,reason", [({"status": 429, "retry_after": 1}, "unavailable", "rate_limited"),
                                               ({"status": 500}, "unavailable", "server_error"),
                                               ({"status": 401}, "failed", "unauthorized"),
                                               ({"status": 403}, "failed", "unauthorized"),
                                               ({"status": 400}, "failed", "bad_answer"),
                                               ({"status": 302}, "failed", "bad_answer"),
                                               ({"wrong": "short"}, "failed", "bad_answer")])
def test_each_result_of_the_probe_moves_the_state_as_the_table_says(rig, stub, mode, state, reason):
    stub.mode = mode
    r = rig(rerank=False)
    until(lambda: r.vectors.state == state and r.vectors.reason == reason)
    assert all(request["path"].endswith("/embeddings") for request in stub.requests)   # a redirect is never followed


def test_a_closed_port_is_unreachable_and_the_probe_is_retried_with_no_query(rig, stub):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed = probe.getsockname()[1]
    r = rig(rerank=False, base_url=f"http://127.0.0.1:{closed}")
    until(lambda: r.vectors.state == "unavailable" and r.vectors.reason == "unreachable")
    first = r.embed_job.next_probe_at
    until(lambda: r.embed_job.next_probe_at != first)          # another probe was sent, later
    assert r.ask("lantern")["engines"]["vectors"] == "unavailable"


# -- the filler ------------------------------------------------------------------------------------------------------


def test_the_filler_sends_sixteen_documents_a_request_four_in_flight_and_unprefixed(rig, stub):
    stub.mode = {"delay": 0.05}
    r = rig(rerank=False)
    put(r.index, "big", plain_note("text", "\n\n".join(f"# H{k}\n\nHarbour text number {k} about cranes." for k in range(70))))
    r.vectors.wake.set()
    r.filled()
    batches = [req["body"]["input"] for req in stub.of("/embeddings") if req["body"]["input"] != ["probe"]]
    assert batches and all(len(b) <= 16 for b in batches) and max(len(b) for b in batches) == 16
    assert 2 <= stub.max_active <= 4
    assert sum(len(b) for b in batches) >= r.index.counts(True)["units"]
    assert not any(text.startswith("Instruct:") for b in batches for text in b)
    assert r.index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0] == r.index.reader().execute("SELECT count(*) FROM docs").fetchone()[0]


def test_a_changed_dimension_or_model_empties_the_vectors_and_they_are_filled_again(rig, stub, tmp_path):
    first = rig(rerank=False)
    put(first.index, "a", lantern_note())
    first.vectors.wake.set()
    first.filled()
    index = first.index
    first.vectors.stop()
    assert index.meta("dims") == "8"
    second = rig(rerank=False, index=index, dimensions=4)
    until(lambda: index.meta("dims") == "4")
    second.filled()
    assert {len(row[0]) for row in index.reader().execute("SELECT vector FROM vectors")} == {16}          # 4 float32
    second.vectors.stop()
    third = rig(rerank=False, index=index, dimensions=4, model="qwen/other-model")
    until(lambda: index.meta("model_id") == "cloud:openrouter:127.0.0.1:qwen/other-model")
    third.filled()
    assert index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0] == index.counts(True)["units"] + index.counts(True)["cards"]


def test_the_query_carries_the_instruction_and_the_job_dimension_and_documents_do_not(rig, stub):
    r = rig(rerank=False, dimensions=6)
    put(r.index, "q", lantern_note())
    r.vectors.wake.set()
    r.filled()
    got = r.ask("where is the lantern")
    assert got["engines"]["vectors"] == "used"
    last = stub.of("/embeddings")[-1]["body"]
    assert last["input"] == [INSTRUCTION + "where is the lantern"] and last["dimensions"] == 6
    docs = [b for req in stub.of("/embeddings") for b in req["body"]["input"] if "Part" in b or "harbour" in b]
    assert docs and not any(text.startswith("Instruct") for text in docs)


# -- query-time calls: hedge, deadline, cool-down ---------------------------------------------------------------------------


def test_a_slow_first_answer_is_beaten_by_the_hedge_and_the_loser_is_abandoned(rig, stub, capsys):
    r = rig(rerank=False)
    put(r.index, "h", lantern_note())
    r.vectors.wake.set()
    r.filled()
    capsys.readouterr()
    stub.script = [{"delay": 0.5}, {}]
    started = time.monotonic()
    got = r.ask("lantern")
    elapsed = time.monotonic() - started
    assert got["engines"]["vectors"] == "used" and elapsed < 0.45          # the hedge went at 0.25 s and answered at once
    err = capsys.readouterr().err
    assert "attempt=2" in err and "status=abandoned" in err and "embed_requests=2" in err
    assert r.vectors.state == "ready"


def test_a_failure_before_the_hedge_delay_is_not_hedged_and_not_retried(rig, stub):
    r = rig(rerank=False)
    r.filled()
    before = len(stub.of("/embeddings"))
    stub.script = [{"status": 500}]
    got = r.ask("lantern")
    assert got["engines"]["vectors"] == "unavailable" and len(stub.of("/embeddings")) == before + 1


def test_a_call_past_its_deadline_says_timed_out_and_three_in_a_row_make_the_job_unavailable(rig, stub):
    r = rig(rerank=False)
    put(r.index, "t", lantern_note())
    r.vectors.wake.set()
    r.filled()
    stub.mode = {"hang": 5}
    for _ in range(2):
        got = r.ask("lantern")
        assert got["engines"]["vectors"] == "timed_out" and got["notes"]            # words still answer
        assert r.vectors.state == "ready"                                           # a single spike moves nothing
    assert r.ask("lantern")["engines"]["vectors"] == "timed_out"
    assert r.vectors.state == "unavailable" and r.vectors.reason == "timeout"
    stub.mode = {}
    until(lambda: r.vectors.state == "ready")                                       # the probe recovers it with no query


def test_a_query_that_answers_in_time_resets_the_count_of_deadlines(rig, stub):
    r = rig(rerank=False)
    put(r.index, "t2", lantern_note())
    r.vectors.wake.set()
    r.filled()
    stub.mode = {"hang": 5}
    r.ask("lantern")
    r.ask("lantern")
    stub.mode = {}
    assert r.ask("lantern")["engines"]["vectors"] == "used"
    stub.mode = {"hang": 5}
    r.ask("lantern")
    r.ask("lantern")
    assert r.vectors.state == "ready"


def test_the_cool_down_keeps_queries_off_the_job_and_a_valid_probe_ends_it_without_a_query(rig, stub):
    r = rig(rerank=False)
    put(r.index, "c", lantern_note())
    r.vectors.wake.set()
    r.filled()
    stub.mode = {"status": 429, "retry_after": 1}
    assert r.ask("lantern")["engines"]["vectors"] == "unavailable"
    assert r.vectors.status()["reason"] == "rate_limited" and r.vectors.status()["retry_after_ms"] > 0
    seen = len(stub.requests)
    for _ in range(3):
        got = r.ask("lantern")
        assert got["engines"]["vectors"] == "unavailable" and got["notes"]
    assert len(stub.requests) == seen                           # no call inside the cool-down
    stub.mode = {}
    until(lambda: r.vectors.state == "ready", 6)                # recovery: the probe, after the Retry-After
    assert r.ask("lantern")["engines"]["vectors"] == "used"


def test_a_failed_job_calls_again_after_its_cool_down_and_the_answer_moves_the_state(rig, stub):
    r = rig(rerank=False)
    r.filled()
    stub.mode = {"status": 401}
    assert r.ask("lantern")["engines"]["vectors"] == "failed" and r.vectors.reason == "unauthorized"
    stub.mode = {}
    until(lambda: r.vectors.state == "ready")


# -- reranking --------------------------------------------------------------------------------------------------------


def amber_scores(query, document):
    return 0.9 if "amber" in document else 0.2


def two_notes(index):
    put(index, "a", plain_note("text", "# Strong\n\n" + "lantern " * 6 + "\n\n# Weaker\n\n" + "lantern " * 3 + "harbour harbour"))
    put(index, "b", plain_note("text", "# Amber\n\nlantern amber harbour harbour harbour harbour"))


def test_the_reranker_orders_the_first_twenty_by_relevance_and_notes_by_their_smallest_rank(rig, stub):
    stub.score_fn = amber_scores
    r = rig(embed=False)
    two_notes(r.index)
    until(lambda: r.reranker.state == "ready")
    plain = Reranker()
    fused = search(r.index, r.vectors, {"query": "lantern", "versions": "all"}, OP, plain)
    assert fused["engines"]["reranker"] == "not_configured" and "relevance" not in json.dumps(fused)
    got = r.ask("lantern")
    assert got["engines"]["reranker"] == "used"
    units = [(n["contentId"], u) for n in got["notes"] for u in n["units"]]
    assert sorted(u["rank"] for _, u in units) == list(range(1, len(units) + 1))
    best = min(units, key=lambda item: item[1]["rank"])[1]
    assert best["relevance"] == 0.9 and "amber" in best["text"]
    assert [n["contentId"] for n in got["notes"]][0] == content_id("b")           # the amber note's smallest rank is 1
    assert got["notes"][0]["score"] == max(u["score"] for u in got["notes"][0]["units"])
    for note in got["notes"]:
        assert [u["rank"] for u in note["units"]] == sorted(u["rank"] for u in note["units"])
    ordered = sorted((u for _, u in units), key=lambda u: u["rank"])
    assert [u["relevance"] for u in ordered] == sorted((u["relevance"] for u in ordered), reverse=True)
    unranked = [u for u in ordered if u["relevance"] == 0.2]
    assert [u["score"] for u in unranked] == sorted((u["score"] for u in unranked), reverse=True)     # equal: fused order
    sent = stub.of("/rerank")[-1]["body"]
    assert sent["query"] == "lantern" and sent["top_n"] == len(sent["documents"]) == len(units) and sent["return_documents"] is False


def test_only_the_first_twenty_units_of_the_fused_order_are_reranked_and_the_other_kept_units_follow_in_capped_order(rig, stub):
    stub.score_fn = lambda q, d: 0.5
    r = rig(embed=False)
    body = "\n\n".join(f"# Part {k}\n\n" + "lantern " * (30 - k) + f"filler{k}" for k in range(25))
    put(r.index, "many", plain_note("text", body))
    until(lambda: r.reranker.state == "ready")
    got = r.ask("lantern", limit=50, units_per_note=10)
    assert len(got["notes"][0]["units"]) == 10
    got = r.ask("lantern", limit=50, units_per_note=10)
    r2 = [u for n in got["notes"] for u in n["units"]]
    # SPEC-068 Amendment 1: the 20 first units of the fused order go to the reranker before the note is cut to 10
    assert len(r2) == 10 and sum("relevance" in u for u in r2) == 10 and len(stub.of("/rerank")[-1]["body"]["documents"]) == 20
    for k in range(3):
        put(r.index, f"more{k}", plain_note("text", "\n\n".join(f"# P{j}\n\n" + "lantern " * (9 - j) + f"x{k}{j}" for j in range(9))))
    got = r.ask("lantern", limit=50, units_per_note=10)
    units = sorted((u for n in got["notes"] for u in n["units"]), key=lambda u: u["rank"])
    # Amendment 4: the fused first 20, and the best units of the 3 notes beyond them (added units)
    assert len(units) > 20 and len(stub.of("/rerank")[-1]["body"]["documents"]) == 23
    sent = stub.of("/rerank")[-1]["body"]["documents"]
    candidate = [any(u["text"] in doc for doc in sent) for u in units]
    # `relevance` is on exactly the returned units that were candidates (a candidate cut by its note's cap is not returned)
    assert [("relevance" in u) for u in units] == candidate
    with_relevance = sum(candidate)
    assert 0 < with_relevance <= 20
    assert all("relevance" in u for u in units[:with_relevance]) and all("relevance" not in u for u in units[with_relevance:])
    tail = [u["score"] for u in units[with_relevance:]]
    assert tail == sorted(tail, reverse=True)


def test_one_unit_needs_no_reranker_and_makes_no_call(rig, stub):
    r = rig(embed=False)
    put(r.index, "one", plain_note("text", "# Only\n\nA single zebrawort unit."))
    until(lambda: r.reranker.state == "ready")
    before = len(stub.of("/rerank"))
    got = r.ask("zebrawort")
    assert got["engines"]["reranker"] == "not_needed" and "relevance" not in json.dumps(got) and len(stub.of("/rerank")) == before
    assert got["notes"][0]["units"][0]["rank"] == 1


def test_without_a_reranker_rank_is_the_place_in_the_fused_order_across_notes(rig, stub):
    r = rig(embed=False, rerank=False)
    two_notes(r.index)
    put(r.index, "c", plain_note("text", "# One\n\nlantern harbour\n\n# Two\n\nlantern lantern lantern lantern"))
    got = r.ask("lantern harbour")
    assert got["engines"]["reranker"] == "not_configured"
    units = sorted((u for n in got["notes"] for u in n["units"]), key=lambda u: u["rank"])
    assert [u["rank"] for u in units] == list(range(1, len(units) + 1))
    assert [u["score"] for u in units] == sorted((u["score"] for u in units), reverse=True)       # rank never rises as score falls
    firsts = [min(u["rank"] for u in n["units"]) for n in got["notes"]]
    assert firsts == sorted(firsts)


def test_a_rerank_past_its_deadline_leaves_the_fused_order_and_the_state(rig, stub):
    stub.score_fn = amber_scores
    r = rig(embed=False)
    two_notes(r.index)
    until(lambda: r.reranker.state == "ready")
    fused = search(r.index, r.vectors, {"query": "lantern", "versions": "all"}, OP, Reranker())
    stub.mode = {"hang": 5}
    got = r.ask("lantern")
    assert got["engines"]["reranker"] == "timed_out" and r.reranker.state == "ready"
    assert [[(u["unitId"], u["rank"]) for u in n["units"]] for n in got["notes"]] == \
           [[(u["unitId"], u["rank"]) for u in n["units"]] for n in fused["notes"]]


# -- the default timing (product decision 366): the tests above run on the short `FAST` figures ----------------------------


def test_the_default_timing_holds_the_figures_of_product_decision_366():
    t = Timing()
    assert (t.embed_hedge, t.embed_deadline, t.rerank_hedge, t.rerank_deadline) == (5.0, 15.0, 5.0, 10.0)
    assert (t.batch_deadline, t.probe_deadline) == (30.0, 30.0)


def test_with_the_default_timing_an_embedding_that_answers_at_nine_seconds_is_used_and_the_hedge_goes_at_five(rig, stub):
    r = rig(rerank=False, timing=Timing())
    put(r.index, "d9", lantern_note())
    r.vectors.wake.set()
    r.filled()
    before = len(stub.of("/embeddings"))
    stub.script = [{"delay": 9.0}, {"hang": 20}]              # the first request answers at 9 s, the hedge never
    started = time.monotonic()
    got = r.ask("lantern")
    elapsed = time.monotonic() - started
    assert got["engines"]["vectors"] == "used" and 9.0 <= elapsed < 9.6
    first, hedge = stub.of("/embeddings")[before:before + 2]
    assert 5.0 <= hedge["time"] - first["time"] < 5.3


def test_with_the_default_timing_a_stalled_embedding_gives_words_at_fifteen_seconds_and_the_state_stays(rig, stub):
    r = rig(rerank=False, timing=Timing())
    put(r.index, "d15", lantern_note())
    r.vectors.wake.set()
    r.filled()
    stub.mode = {"hang": 20}
    started = time.monotonic()
    got = r.ask("lantern")
    elapsed = time.monotonic() - started
    assert got["engines"]["vectors"] == "timed_out" and got["notes"] and 15.0 <= elapsed < 16.0
    assert r.vectors.state == "ready"


def test_with_the_default_timing_a_stalled_rerank_keeps_the_fused_order_at_ten_seconds(rig, stub):
    stub.score_fn = amber_scores
    r = rig(embed=False, timing=Timing())
    two_notes(r.index)
    until(lambda: r.reranker.state == "ready")
    stub.mode = {"hang": 20}
    started = time.monotonic()
    got = r.ask("lantern")
    elapsed = time.monotonic() - started
    assert got["engines"]["reranker"] == "timed_out" and 10.0 <= elapsed < 11.0
    assert r.reranker.state == "ready"


def test_a_rate_limited_reranker_is_unavailable_and_a_bad_answer_is_failed_and_the_order_is_fused(rig, stub):
    r = rig(embed=False)
    two_notes(r.index)
    until(lambda: r.reranker.state == "ready")
    stub.mode = {"status": 429, "retry_after": 1}
    assert r.ask("lantern")["engines"]["reranker"] == "unavailable"
    assert r.ask("lantern")["engines"]["reranker"] == "unavailable"          # in the cool-down: no call
    stub.mode = {}
    until(lambda: r.reranker.state == "ready", 6)
    stub.mode = {"wrong": "short"}
    got = r.ask("lantern")
    assert got["engines"]["reranker"] == "failed" and r.reranker.reason == "bad_answer" and got["notes"]


def test_code_that_raises_while_reranking_leaves_the_fused_order_and_is_logged_once(rig, stub, capsys):
    r = rig(embed=False)
    two_notes(r.index)
    until(lambda: r.reranker.state == "ready")
    fused = search(r.index, r.vectors, {"query": "lantern", "versions": "all"}, OP, Reranker())

    def boom(*args, **kwargs):
        raise RuntimeError("invented failure with the text lantern")

    r.reranker.rerank = boom
    capsys.readouterr()
    got = r.ask("lantern")
    assert got["engines"]["reranker"] == "failed" and [n["contentId"] for n in got["notes"]] == [n["contentId"] for n in fused["notes"]]
    err = capsys.readouterr().err
    assert err.count("QUERY_FAILED") == 1 and "reason=rerank_failed" in err and "error_class=RuntimeError" in err
    assert "invented failure" not in err


# -- what the log and the answers never hold ------------------------------------------------------------------------------


def test_the_key_its_file_its_variable_and_the_query_never_appear_in_the_log_or_the_status(rig, stub, capsys):
    stub.score_fn = amber_scores
    r = rig()
    two_notes(r.index)
    r.vectors.wake.set()
    r.filled()
    until(lambda: r.reranker.state == "ready")
    r.ask("quokkaberry lantern amber")
    stub.mode = {"status": 401}
    r.ask("quokkaberry lantern amber")
    status = json.dumps([r.vectors.status(), r.reranker.status()])
    err = capsys.readouterr().err
    for text in (err, status):
        assert stub.key not in text and "wrong-first-line-value" not in text
        assert str(r.key_path) not in text and KEY_NAME not in text and "quokkaberry" not in text and "/embeddings" not in text
    expected = hashlib.sha256(stub.upstream.encode()).hexdigest()[:32]
    assert "PROVIDER_CALL" in err and "host=127.0.0.1" in err and f"upstream={expected}" in err and "cost=4.8e-07" in err
    assert stub.upstream not in err
    assert not any(stub.key in repr(value) for value in vars(r.embed_job).values())


# -- the hedge goes to the next provider ---------------------------------------------------------------------------------------


def hedged_embed(rig, stub, routing):
    r = rig(rerank=False, routing=routing)
    put(r.index, "h", lantern_note())
    r.vectors.wake.set()
    r.filled()
    mark = len(stub.of("/embeddings"))
    stub.script = [{"delay": 0.5}, {}]
    r.ask("lantern")
    return r, [req["body"] for req in stub.of("/embeddings")[mark:]]


@pytest.mark.parametrize(("routing", "hedge"), [
    ({"order": ["StubA", "StubB"], "allow_fallbacks": True}, {"order": ["StubB", "StubA"], "allow_fallbacks": True}),
    ({"order": ["A", "B", "C"], "x": [1]}, {"order": ["B", "C", "A"], "x": [1]}),
])
def test_the_embed_hedge_sends_the_order_rotated_by_one_and_the_first_request_as_given(rig, stub, routing, hedge):
    original = json.loads(json.dumps(routing))
    r, bodies = hedged_embed(rig, stub, routing)
    assert len(bodies) == 2 and bodies[0]["provider"] == original and bodies[1]["provider"] == hedge
    assert {k: v for k, v in bodies[0].items() if k != "provider"} == {k: v for k, v in bodies[1].items() if k != "provider"}
    assert r.embed_job.job.routing == original          # the description is never changed


@pytest.mark.parametrize("routing", [{"order": ["Only"]}, {"allow_fallbacks": True}, {"order": "StubA"}, {"order": []}, {}])
def test_a_hedge_without_two_ordered_entries_sends_the_first_requests_body(rig, stub, routing):
    r, bodies = hedged_embed(rig, stub, routing)
    assert len(bodies) == 2 and bodies[0] == bodies[1]


def test_a_hedge_without_any_routing_is_unchanged(rig, stub):
    r, bodies = hedged_embed(rig, stub, None)
    assert len(bodies) == 2 and bodies[0] == bodies[1] and "provider" not in bodies[0]


def test_the_rerank_hedge_rotates_like_the_embed_hedge(rig, stub):
    routing = {"order": ["StubA", "StubB"], "allow_fallbacks": True}
    r = rig(embed=False, routing=routing)
    put(r.index, "rr", lantern_note())
    until(lambda: r.reranker.state == "ready")
    mark = len(stub.of("/rerank"))
    stub.script = [{"delay": 0.5}, {}]
    got = r.ask("lantern")
    bodies = [req["body"] for req in stub.of("/rerank")[mark:]]
    assert got["engines"]["reranker"] == "used" and len(bodies) == 2
    assert bodies[0]["provider"] == routing and bodies[1]["provider"] == {"order": ["StubB", "StubA"], "allow_fallbacks": True}


def test_the_probe_and_the_filler_send_the_order_as_given(rig, stub):
    routing = {"order": ["StubA", "StubB"], "allow_fallbacks": True}
    r = rig(routing=routing)
    put(r.index, "pf", lantern_note())
    r.vectors.wake.set()
    r.filled()
    until(lambda: r.reranker.state == "ready")
    sent = [req["body"] for req in stub.requests]
    assert sent and all(body["provider"] == routing for body in sent)


# -- the reranker's start-up event and its failure by description ------------------------------------------------------------------


def test_reranker_not_configured_is_logged_once_at_start_with_its_reason(capsys):
    Reranker().start()
    Reranker(start_state=("not_configured", "model_not_configured")).start()
    err = capsys.readouterr().err
    assert err.count("RERANKER_NOT_CONFIGURED") == 2 and "reason=model_not_configured" in err


def test_a_reranker_failed_by_its_description_logs_once_with_purpose_config_and_states_failed(capsys):
    reranker = Reranker(start_state=("failed", "job_not_run"))
    reranker.start()
    assert reranker.precheck() == "failed" and reranker.status() == {"state": "failed", "reason": "job_not_run"}
    err = capsys.readouterr().err
    assert err.count("RERANKER_FAILED") == 1 and "reason=job_not_run" in err and "purpose=config" in err
