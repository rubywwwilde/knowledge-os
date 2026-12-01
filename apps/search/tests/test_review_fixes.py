"""Fixes after the second review of the cloud jobs: log forms, adopting a model on any answer, own outcomes, counts, threads."""

from __future__ import annotations

import errno
import os
import random
import re
import threading
import time

import numpy as np
import pytest

from kos_search import jobs
from kos_search.embed import REJECTED_LIMIT, VectorEngine
from kos_search.jobs import Outcome, _retry_after, embeddings_validator, format_cost, read_key
from kos_search.rank import Malformed, check_request
from kos_search.store import Index
from test_providers import OP, KEY_NAME, lantern_note, put, rig, stub, until  # noqa: F401  (fixtures)

# The server's forms (`searchFields` in Search.ts): counters are digits or `-`; a cost is a short float, exponent allowed.
COUNTERS = {"port", "index_notes", "index_units", "dims", "load_ms", "count", "pending", "elapsed_ms", "units", "cards", "notes",
            "vector_ms", "tokens", "documents", "attempt", "retry_after_ms", "embed_ms", "rerank_ms", "embed_requests",
            "rerank_requests", "requests", "retries", "reranked", "query_chars", "query_terms", "allowed_contents", "words",
            "exact", "vector", "attempts"}
COUNTER = re.compile(r"(?:\d{1,15}|-)")
COST = re.compile(r"(?:-|\d+(?:\.\d+)?(?:e[-+]?\d+)?)")


def fields(err: str):
    for line in err.splitlines():
        if "[IMP:" not in line:
            continue
        for key, value in re.findall(r"(\w+)=(\S+)", line.split("] ", 1)[-1]):
            yield line, key, value


def test_every_number_the_child_logs_has_a_form_the_server_accepts(rig, stub, capsys):
    stub.cost = 0.0016
    r = rig()
    put(r.index, "a", lantern_note())
    put(r.index, "b", lantern_note())
    r.vectors.wake.set()
    r.filled()
    r.ask("lantern harbour")                                               # embed cost + rerank cost: a sum
    stub.script = [{"delay": 0.5}, {}]
    r.ask("lantern")                                                       # a hedge: an abandoned call
    stub.script = [{"status": 500}]
    r.ask("lantern")                                                       # a failed call: no tokens
    err = capsys.readouterr().err
    seen = set()
    for line, key, value in fields(err):
        if key in COUNTERS:
            assert COUNTER.fullmatch(value), line
        if key == "cost":
            assert COST.fullmatch(value) and len(value) <= 24, line
        seen.add(key)
    assert {"cost", "tokens"} <= seen and "tokens=-" in err and "status=abandoned" in err


def test_a_sum_of_costs_is_bounded():
    assert format_cost([0.0016, 0.0016, 4.8e-7]) == "0.00320048"
    assert format_cost([]) == "-"
    rng = random.Random(1)
    for _ in range(2000):
        text = format_cost([rng.uniform(0.001, 0.006), rng.uniform(1e-7, 9e-7), rng.uniform(1e-7, 9e-7)])
        assert COST.fullmatch(text) and len(text) <= 24, text


def test_a_single_cost_keeps_its_exponent_form():
    assert format_cost([1e-7]) == "1e-07" and COST.fullmatch("1e-07")


# -- B2: the model is adopted on the first valid answer of any purpose ---------------------------------------------------


def test_a_query_that_makes_the_job_ready_first_empties_the_vectors_of_another_width(rig, stub, tmp_path):
    index = Index(tmp_path / "other").open()
    cid = put(index, "w", lantern_note())
    index.store_vectors([(doc, np.ones(4, dtype=np.float32).tobytes()) for doc, _ in index.pending_batch(100)])
    index.set_meta("model_id", "cloud:other:host:model")
    index.set_meta("dims", "4")
    assert index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0] > 0
    r = rig(rerank=False, index=index, key_mode=0o644, start=False)
    r.embed_job.timing.failed_probe = 60.0                                 # the probe will not beat the query
    r.vectors.start()
    until(lambda: r.vectors.state == "failed")
    assert r.vectors.reason == "key_file_unsafe"
    os.chmod(r.key_path, 0o600)
    time.sleep(0.7)                                                        # the cool-down (0.6 s) has ended; the probe waits
    got = r.ask("lantern")
    assert got["engines"]["vectors"] in ("used", "pending")                # ranked without error
    assert r.vectors.state == "ready" and index.meta("dims") == "8"
    assert index.meta("model_id") == "cloud:openrouter:127.0.0.1:qwen/qwen3-embedding-8b"
    r.filled()
    assert {len(row[0]) for row in index.reader().execute("SELECT vector FROM vectors")} == {32}     # none of 4 floats is left
    assert cid


# -- the engine state is the call's own outcome ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind,status", [("timeout", "timed_out"), ("unreachable", "unavailable"), ("rate_limited", "unavailable"),
                                         ("server_error", "unavailable"), ("unauthorized", "failed"), ("bad_answer", "failed"),
                                         ("key_missing", "failed"), ("key_file_unsafe", "failed")])
def test_a_failed_call_states_its_own_outcome_never_ready(kind, status):
    assert Outcome(kind).engine_status == status


def test_the_answer_of_a_failed_call_is_not_ready_when_another_thread_made_the_job_ready(rig, stub, monkeypatch):
    r = rig(rerank=False)
    r.filled()
    original = r.embed_job.observe

    def observe_then_recover(outcome, purpose, op):
        original(outcome, purpose, op)
        original(Outcome("ok"), "probe", op)                               # a probe on another thread answers meanwhile

    monkeypatch.setattr(r.embed_job, "observe", observe_then_recover)
    stub.script = [{"status": 500}]
    assert r.ask("lantern")["engines"]["vectors"] == "unavailable"


# -- the count of deadlines in a row and the cool-down ------------------------------------------------------------------


def test_another_failure_ends_a_run_of_deadlines_and_a_query_deadline_after_the_cool_down_restarts_it(rig, stub):
    r = rig(rerank=False, start=False)
    job = r.embed_job
    job.timing.cooldown = 0.2
    job.observe(Outcome("server_error"), "probe", OP)
    assert job.state == "unavailable" and job.reason == "server_error"
    time.sleep(0.25)
    assert job.gate() is None                                              # the cool-down has ended
    job.observe(Outcome("timeout"), "query", OP)
    assert job.gate() == "unavailable"                                     # the deadline started the cool-down again
    job.observe(Outcome("server_error"), "query", OP)                      # another failure: the run starts again
    job.observe(Outcome("timeout"), "query", OP)
    job.observe(Outcome("timeout"), "query", OP)
    assert job.reason == "server_error"                                    # two in a row, not three
    job.observe(Outcome("timeout"), "query", OP)
    assert job.reason == "timeout"


def test_retry_after_of_zero_or_less_is_one_second():
    assert _retry_after({"Retry-After": "0"}) == 1.0
    assert _retry_after({"Retry-After": "-5"}) == 1.0
    assert _retry_after({"Retry-After": "7"}) == 7.0
    assert _retry_after({"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}) == 30.0


# -- the query -----------------------------------------------------------------------------------------------------------


def test_the_child_trims_the_query_as_str_strip_does_and_the_reranker_gets_the_same_trimmed_query(rig, stub):
    for text in ("\x1c", "\x85", "\x1f"):
        with pytest.raises(Malformed):
            check_request({"query": text})                                 # str.strip() strips them: nothing is left
    assert check_request({"query": "\x1c lantern \x85"})["query"] == "lantern"
    assert "raw_query" not in check_request({"query": "  lantern "})
    r = rig()
    put(r.index, "t1", lantern_note())
    r.vectors.wake.set()
    r.filled()
    r.ask("  lantern ")
    assert stub.of("/rerank")[-1]["body"]["query"] == "lantern"


# -- the key -------------------------------------------------------------------------------------------------------------


def test_a_link_swapped_in_after_the_check_is_missing_as_resolve_key_says(tmp_path, monkeypatch):
    real = tmp_path / "real.env"
    real.write_text("K=sk-invented-e\n")
    os.chmod(real, 0o600)
    link = tmp_path / "link.env"
    link.symlink_to(real)
    assert read_key(str(link), "K") == (None, "key_file_unsafe")           # a real link, seen by lstat
    genuine = os.lstat
    monkeypatch.setattr(jobs.os, "lstat", lambda path: genuine(real))      # the link was swapped in after the check
    try:
        os.open(link, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        assert error.errno == errno.ELOOP
    assert read_key(str(link), "K") == (None, "key_missing")               # `_key_file_value`: an open that fails is `missing`


def test_the_key_line_after_64_kib_is_found_up_to_one_mib(tmp_path):
    path = tmp_path / "big.env"
    path.write_text("# " + "x" * 200_000 + "\nK=sk-invented-late\n")
    os.chmod(path, 0o600)
    assert read_key(str(path), "K")[0].reveal() == "sk-invented-late"
    path.write_text("# " + "x" * (1024 * 1024 + 10) + "\nK=sk-invented-late\n")
    assert read_key(str(path), "K") == (None, "key_missing")


# -- the filler and the threads ------------------------------------------------------------------------------------------


def test_the_filler_retries_its_batch_while_the_job_is_unavailable_and_the_probe_waits(rig, stub):
    r = rig(rerank=False)
    r.filled()
    stub.mode = {"status": 500}
    put(r.index, "f", lantern_note())
    r.vectors.wake.set()
    until(lambda: r.vectors.state == "unavailable")
    until(lambda: len([q for q in stub.of("/embeddings") if q["body"]["input"] != ["probe"]]) >= 3)
    mark = len(stub.requests)
    after = stub.requests[mark - 1:]
    assert all(q["body"]["input"] != ["probe"] for q in after)
    probes_before = len([q for q in stub.of("/embeddings") if q["body"]["input"] == ["probe"]])
    time.sleep(0.5)
    assert len([q for q in stub.of("/embeddings") if q["body"]["input"] == ["probe"]]) == probes_before   # no probe with a batch
    stub.mode = {}
    r.filled()


def test_a_batch_the_provider_always_refuses_stops_the_filler_once(rig, stub, capsys):
    r = rig(rerank=False)
    r.filled()
    stub.mode = {"reject_documents": True}
    put(r.index, "rej", lantern_note())
    r.vectors.wake.set()
    seen = ""

    def stopped():
        nonlocal seen
        seen += capsys.readouterr().err
        return "FILL_STOPPED" in seen

    until(stopped, timeout=20)
    assert "reason=batch_rejected" in seen
    sent = len([q for q in stub.of("/embeddings") if q["body"]["input"] != ["probe"]])
    assert sent == REJECTED_LIMIT
    time.sleep(1.0)
    assert len([q for q in stub.of("/embeddings") if q["body"]["input"] != ["probe"]]) == sent


def test_after_the_filler_stopped_the_job_is_probed_and_recovers_without_a_query(rig, stub, capsys):
    r = rig(rerank=False)
    r.filled()
    stub.mode = {"reject_documents": True}
    put(r.index, "rej", lantern_note())
    r.vectors.wake.set()
    seen = ""

    def stopped():
        nonlocal seen
        seen += capsys.readouterr().err
        return "FILL_STOPPED" in seen

    until(stopped, timeout=20)
    until(lambda: r.vectors.state == "ready")
    stub.mode = {}
    stub.script = [{"status": 500}]
    r.ask("lantern")                                                       # a query's call fails: unavailable
    assert r.vectors.state == "unavailable" and not r.vectors._has_batch()   # the stopped filler has no batch to retry
    probes = lambda: len([q for q in stub.of("/embeddings") if q["body"]["input"] == ["probe"]])
    before = probes()
    until(lambda: r.vectors.state == "ready", timeout=10)                  # the job's own probe, no query
    assert probes() > before


def test_a_call_that_gets_no_slot_logs_its_timeout(rig, stub, capsys):
    stub.mode = {"hang": 2}
    r = rig(rerank=False, start=False)
    job = r.embed_job
    job.slots = threading.BoundedSemaphore(1)
    payload = r.vectors._payload(["x"], None)
    hung = threading.Thread(target=lambda: job.call(OP, "query", "/embeddings", payload, embeddings_validator(1, None), 1,
                                                    hedge_after=None, deadline=1.5))
    hung.start()
    time.sleep(0.2)
    capsys.readouterr()
    outcome = job.call("00000000-0000-0000-0000-0000000000aa", "query", "/embeddings", payload, embeddings_validator(1, None), 1,
                       hedge_after=None, deadline=0.3)
    assert outcome.kind == "timeout" and outcome.requests == 0
    err = capsys.readouterr().err
    assert "PROVIDER_CALL" in err and "status=timeout" in err and "0000000000aa" in err
    hung.join()


def test_a_vector_of_another_width_is_never_stored(tmp_path):
    index = Index(tmp_path / "w").open()
    put(index, "a", lantern_note())
    put(index, "b", lantern_note())
    index.set_meta("dims", "8")
    docs = [doc for doc, _ in index.pending_batch(100)]
    old = np.ones(4, dtype=np.float32).tobytes()
    new = np.ones(8, dtype=np.float32).tobytes()
    assert index.store_vectors([(doc, old) for doc in docs]) == 0           # a batch that finished after a width reset
    assert index.counts(True)["pending_vectors"] == len(docs)
    assert index.store_vectors([(doc, new) for doc in docs]) == len(docs)
    assert {len(row[0]) for row in index.reader().execute("SELECT vector FROM vectors")} == {32}


def test_request_threads_of_a_job_are_bounded_when_the_provider_hangs(rig, stub):
    stub.mode = {"hang": 3}
    r = rig(rerank=False, start=False)
    job = r.embed_job
    job.slots = threading.BoundedSemaphore(3)
    payload = r.vectors._payload(["x"], None)
    outcomes: list = []
    threads = [threading.Thread(target=lambda: outcomes.append(
        job.call(OP, "query", "/embeddings", payload, embeddings_validator(1, None), 1, hedge_after=None, deadline=0.6)))
        for _ in range(20)]
    for t in threads:
        t.start()
    peak = 0
    while any(t.is_alive() for t in threads):
        peak = max(peak, sum(t.name == "request-embed" for t in threading.enumerate()))
        time.sleep(0.01)
    assert len(outcomes) == 20 and {o.kind for o in outcomes} == {"timeout"}
    assert 1 <= peak <= 3


# -- the cache -----------------------------------------------------------------------------------------------------------


def test_the_cache_grows_without_restacking_and_ranking_masks_instead_of_copying(tmp_path):
    index = Index(tmp_path / "c").open()
    engine = VectorEngine(index, None)
    engine._refresh()
    rng = np.random.default_rng(2)
    block = rng.random((10, 4), dtype=np.float32)
    engine._append(list(range(10)), [d % 3 for d in range(10)], block)
    held = engine.matrix
    engine._append([10, 11], [0, 1], rng.random((2, 4), dtype=np.float32))
    assert engine.matrix is held and engine.cache_count == 12                # room was left: no re-stack
    query = np.ones(4, dtype=np.float32)
    got = engine.rank(query, [0], lambda docs: {})
    owners = engine.nids[:12]
    expected = sorted((float(engine.matrix[i] @ query), int(engine.docs[i])) for i in range(12) if owners[i] == 0)
    assert [doc for doc, _ in got] == [doc for _, doc in sorted(expected, key=lambda x: -x[0])]
    assert engine.rank(query, [99], lambda docs: {}) == []
    index.close()


# -- the gaps ------------------------------------------------------------------------------------------------------------


def test_a_body_that_trickles_ends_at_the_deadline(rig, stub):
    r = rig(rerank=False, start=False)
    stub.mode = {"trickle": 3.0}
    started = time.monotonic()
    outcome = r.embed_job.call(OP, "query", "/embeddings", r.vectors._payload(["x"], None), embeddings_validator(1, None), 1,
                               hedge_after=None, deadline=0.6)
    assert outcome.kind == "timeout" and time.monotonic() - started < 1.3


def test_a_redirect_on_a_query_is_a_bad_answer_and_is_not_followed(rig, stub):
    r = rig(rerank=False)
    r.filled()
    stub.script = [{"status": 302}]
    assert r.ask("lantern")["engines"]["vectors"] == "failed"
    assert r.vectors.reason == "bad_answer" and not any("elsewhere" in q["path"] for q in stub.requests)


def test_a_wrong_number_of_vectors_is_a_bad_answer(rig, stub):
    r = rig(rerank=False)
    r.filled()
    stub.script = [{"wrong": "short"}]
    assert r.ask("lantern")["engines"]["vectors"] == "failed" and r.vectors.reason == "bad_answer"


# -- the third round: adopting a model is one transaction; the filler's end always frees the probes ---------------------


def test_adopting_a_model_names_it_and_empties_the_vectors_in_one_transaction(tmp_path):
    index = Index(tmp_path / "adopt").open()
    put(index, "w", lantern_note())
    index.store_vectors([(doc, np.ones(4, dtype=np.float32).tobytes()) for doc, _ in index.pending_batch(100)])
    index.set_meta("model_id", "old")
    index.set_meta("dims", "4")
    generation = index.generation
    index.adopt_model("new", 8)
    assert (index.meta("model_id"), index.meta("dims")) == ("new", "8")
    assert index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0] == 0
    assert index.reader().execute("SELECT count(*) FROM docs WHERE vec <> 0").fetchone()[0] == 0
    assert index.generation == generation + 1
    # A failure inside the transaction leaves the old name, width and vectors together.
    index.store_vectors([(doc, np.ones(8, dtype=np.float32).tobytes()) for doc, _ in index.pending_batch(100)])
    real = index.w

    class Failing:
        def execute(self, sql, *args):
            if sql.startswith("DELETE FROM vectors"):
                raise RuntimeError("dies here")
            return real.execute(sql, *args)
    index.w = Failing()
    with pytest.raises(RuntimeError):
        index.adopt_model("other", 16)
    index.w = real
    assert not real.in_transaction                                        # rolled back by adopt_model itself
    assert (index.meta("model_id"), index.meta("dims")) == ("new", "8")
    assert index.reader().execute("SELECT count(*) FROM vectors").fetchone()[0] > 0
    # The writer is usable afterwards: a later note is indexed and a later adoption commits.
    put(index, "later", lantern_note("later"))
    index.adopt_model("other", 16)
    assert (index.meta("model_id"), index.meta("dims")) == ("other", "16")
    index.close()


def test_a_filler_that_ends_by_an_error_still_frees_the_probes(rig, stub):
    r = rig(rerank=False, start=False)

    def broken():
        raise RuntimeError("the filler dies")
    r.vectors._fill_cloud_batches = broken
    with pytest.raises(RuntimeError):
        r.vectors._fill_cloud()
    assert r.vectors.filler_stopped.is_set()
    assert r.vectors._has_batch() is False
