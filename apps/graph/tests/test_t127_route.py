"""SPEC-096 amendment (m), T-127: the route's side of a refused key (AC-44's lines, AC-45 (b) and (c)), the command's start (AC-49: the sweep, the
labels) and the watch of the server's pipe (AC-50's unit). A fake runner for the route, the fake `docker` for the sweep; no container, no model,
no key."""

import hashlib
import json
import os
import re
import signal
import threading
import time
from pathlib import Path

import pytest

from harness_support import events
from test_amendment4 import CIDS, entries, inbox, preview as preview_all, release_one, sql, stand3, three_notes  # noqa: F401
from test_extraction_cli import URL, last, run
from test_harness_backfill import models  # noqa: F401
from test_harness_budget import DRAFT, SAME, decided, stand  # noqa: F401
from test_harness_cut import Steps, reviewed
from test_t127_runner import sweep_docker  # noqa: F401
from test_types_backfill import BY

from kos_graph.extraction import commands
from kos_graph.harness import pins, route as route_mod, runner
from kos_graph.harness.runner import AttemptState
from kos_graph.inbox import types_commands
from kos_graph.store import Store

DIGEST = "d" * 64


def refused(pinned=True, reservation=0.025):
    """A pass whose first request was answered 401: the rows the broker writes, fed to an `AttemptState` that logs as the route's `emit` does."""
    def step(spec):
        state = AttemptState(DIGEST, spec.emit, pinned=pinned)
        for row in [{"event": "ready"},
                    {"event": "request", "request": 1, "request_bytes": 100, "charged_upper_usd": reservation},
                    {"event": "denied", "reason": "key_refused", "status": 401, "permanent": True, "cause": "authentication_error"},
                    {"event": "outcome", "request": 1, "status": 401, "provider": None, "cost_usd": 0.0, "charged_upper_usd": 0.0, "reserved_usd": reservation}]:
            state.receive_broker(row)
        result = state.result(returncode=1, seconds=3.0)
        result.limit = spec.limit
        return result
    return step


def command(lake, data, capsys, monkeypatch, script, *cids, tweak=None, cap="0.5"):
    """`process --route harness` over `cids` with `script` as the pass runner (the route's own runtime check and sweeper stood in)."""
    original = commands._harness_route

    def stood_in(*args):
        harness, refusal = original(*args)
        harness.runtime_check = lambda: None
        harness.attempt_runner, harness.clock = script, script.clock
        if tweak:
            tweak(harness)
        return harness, refusal
    monkeypatch.setattr(commands, "_harness_route", stood_in)
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    args = [x for cid in cids for x in ("--content-id", cid)]
    return run(["process", "--data", data, "--mcp", URL, "--test-lake", "--route", "harness", "--spend-cap", cap, *args, "--today", "2027-02-01"],
               lake, capsys)


def line(err, name):
    return [row for row in err.splitlines() if f"[{name}]" in row]


# ---- AC-44: the route's lines for a pass whose key was refused

@pytest.mark.parametrize("pinned", [True, False], ids=["pinned_recipient", "declared_recipient"])
def test_44_the_route_books_the_refused_request_at_zero_and_names_the_refusal(stand, capsys, monkeypatch, pinned):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = command(lake, data, capsys, monkeypatch, Steps(refused(pinned)), CIDS[0])
    outcome = events(err, "HARNESS_MODEL_OUTCOME")
    assert len(outcome) == 1 and outcome[0]["status"] == "401" and outcome[0]["charged"] == "0.00000000"
    ended = events(err, "HARNESS_PASS_ENDED")[0]
    assert ended["cost"] == "0.00000000" and ended["reason"] == "harness_key_refused" and ended["outcome"] == "no_output"
    refusal = events(err, "HARNESS_BROKER_REFUSED")
    assert len(refusal) == 1 and (refusal[0]["reason"], refusal[0]["status"], refusal[0]["permanent"], refusal[0]["cause"]) == (
        "key_refused", "401", "true", "authentication_error")
    assert last(out)["harness_cost_usd"] == 0 and "invented-key" not in err


# ---- AC-45 (b): the note's passes end, nothing is published, no further note starts

def check_note_end(code, out, err, passes):
    assert code == 7 and len(events(err, "HARNESS_PASS_STARTED")) == passes
    assert [(d["passes"], d["published"], d["items"], d["reason"]) for d in decided(err)] == [(str(passes), "0", "0", "harness_key_refused")]
    assert [(e["result"], e["reason"]) for e in events(err, "NOTE_RUN_FINISHED")] == [("not_done", "harness_key_refused")]
    refusals = events(err, "HARNESS_REFUSED")
    assert [(r["reason"], r["error_class"]) for r in refusals] == [("harness_key_refused", "KeyRefused")]
    assert "[IMP:10][harness][HARNESS_REFUSED]" in err
    summary = last(out)
    assert summary["stopped"] == "harness_key_refused" and summary["not_started"] == 1 and summary["not_done"] == 1 and summary["done"] == 0


def test_45_b_a_refused_first_pass_ends_the_note_and_the_command_starts_no_further_note(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(refused())
    code, out, err = command(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1])
    check_note_end(code, out, err, 1)
    assert len(script.specs) == 1
    rows = Store.open(data, write=False).q("SELECT attempt, kind, outcome, reason FROM run_harness_attempts")
    assert [(r["attempt"], r["kind"], r["outcome"], r["reason"]) for r in rows] == [(1, "draft", "no_output", "harness_key_refused")]


def test_45_b_a_refused_review_after_a_kept_draft_publishes_nothing_and_stops_the_command(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(DRAFT), refused())
    code, out, err = command(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1])
    check_note_end(code, out, err, 2)
    rows = Store.open(data, write=False).q("SELECT attempt, kind, outcome, reason FROM run_harness_attempts ORDER BY attempt")
    assert [(r["attempt"], r["outcome"], r["reason"]) for r in rows] == [(1, "described", None), (2, "no_output", "harness_key_refused")]


# ---- AC-45 (c): a backfill

def test_45_c_a_refused_backfill_starts_no_further_backfill(stand3, capsys, models, monkeypatch):  # noqa: F811
    lake, data, tmp = three_notes(stand3, capsys)
    release_one(lake, data, capsys, tmp)
    by_name = entries(lake, data, capsys)
    inbox(lake, data, capsys, "merge", "--entry", by_name["Wrote"], "--into", "authored_by", "--inverse", *BY)
    digest = preview_all(lake, data, capsys)["digest"]
    script = Steps(refused())
    original = types_commands._harness_route

    def stood_in(*args, **kwargs):
        harness, refusal = original(*args, **kwargs)
        harness.runtime_check = lambda: None
        harness.attempt_runner, harness.clock = script, script.clock
        return harness, refusal
    monkeypatch.setattr(types_commands, "_harness_route", stood_in)
    monkeypatch.delenv("KOS_GRAPH_CHECKING", raising=False)
    monkeypatch.setenv("INVENTED_KEY_VAR", "invented-key")
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", "2027-02-01",
                          "--route", "harness", "--spend-cap", "0.5"], lake, capsys)
    summary = last(out)
    assert code == 7 and len(script.specs) == 1 and len(events(err, "HARNESS_PASS_STARTED")) == 1
    assert summary["stopped"] == "harness_key_refused" and summary["not_started"] == 2 and summary["backfills"]["not_done"] == 1
    assert [(e["result"], e["reason"]) for e in events(err, "NOTE_RUN_FINISHED")][-1] == ("not_done", "harness_key_refused")      # the fill's own runs come first


# ---- AC-49: the command's first pass sweeps what an earlier process left, once, and labels what it makes

def instance_of(data):
    """The first 16 hex digits of the SHA-256 of the store's resolved folder (never the path itself)."""
    return hashlib.sha256(str(Path(data).resolve()).encode()).hexdigest()[:16]


def tracked(order, step):
    return lambda spec: (order.append("pass"), step(spec))[1]


def test_49_the_route_sweeps_once_after_the_runtime_check_and_before_pass_1_and_labels_every_pass(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    order, swept = [], []

    def tweak(harness):
        harness.runtime_check = lambda: order.append("check")

        def sweeper(instance, start):
            order.append("sweep")
            swept.append((instance, start))
            return {"containers": 2, "volumes": 3, "failed": 1, "reason": "-"}
        harness.sweeper = sweeper
    script = Steps(*[tracked(order, reviewed(t)) for t in (DRAFT, SAME, DRAFT, SAME)])
    code, out, err = command(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1], tweak=tweak)
    assert code == 0 and order[:3] == ["check", "sweep", "pass"] and order.count("sweep") == 1       # once per command, not once per note
    instance, start = swept[0]
    assert instance == instance_of(data) and re.fullmatch(r"[0-9a-f]{16}", start)
    assert len(script.specs) == 4 and {(s.instance, s.start) for s in script.specs} == {(instance, start)}     # every pass of every note, the same two labels
    rows = events(err, "HARNESS_LEFTOVERS_SWEPT")
    assert len(rows) == 1 and (rows[0]["containers"], rows[0]["volumes"], rows[0]["failed"], rows[0]["reason"]) == ("2", "3", "1", "-")
    assert rows[0]["run"] == events(err, "HARNESS_PASS_STARTED")[0]["run_id"]                          # the command's run id
    assert err.index("HARNESS_LEFTOVERS_SWEPT") < err.index("HARNESS_PASS_STARTED")
    assert instance not in err and start not in err                                                    # no label value is logged


def test_49_a_failed_runtime_check_ends_the_note_run_as_today_with_no_sweep(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    order = []

    def tweak(harness):
        def check():
            order.append("check")
            raise runner.InfraError("harness_runtime_unavailable")
        harness.runtime_check = check
        harness.sweeper = lambda instance, start: order.append("sweep") or {"containers": 0, "volumes": 0, "failed": 0, "reason": "-"}
    code, out, err = command(lake, data, capsys, monkeypatch, Steps(), CIDS[0], tweak=tweak)
    assert code == 7 and order == ["check"] and not events(err, "HARNESS_LEFTOVERS_SWEPT")


def test_49_both_listings_failing_is_logged_and_the_pass_still_starts(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    tweak = lambda harness: setattr(harness, "sweeper",                                                  # noqa: E731
                                    lambda instance, start: {"containers": 0, "volumes": 0, "failed": 2, "reason": "listing_failed"})
    code, out, err = command(lake, data, capsys, monkeypatch, Steps(reviewed(DRAFT), reviewed(SAME)), CIDS[0], tweak=tweak)
    assert code == 0 and last(out)["done"] == 1
    row = events(err, "HARNESS_LEFTOVERS_SWEPT")[0]
    assert (row["failed"], row["reason"], row["containers"], row["volumes"]) == ("2", "listing_failed", "0", "0")


def test_49_a_checking_run_does_no_sweep_adds_no_label_and_logs_nothing(stand, capsys):  # noqa: F811
    import conftest
    from harness_support import process
    lake, data, tmp = stand
    before = len(conftest.SWEEP_CALLS)
    code, out, err = process(lake, data, capsys, tmp, {1: DRAFT, 2: SAME})
    assert code == 0 and len(conftest.SWEEP_CALLS) == before and not events(err, "HARNESS_LEFTOVERS_SWEPT")
    checking = route_mod.HarnessRoute(setup=None, cap=.5, checking=True)
    checking._begin_command(type("P", (), {"store": type("S", (), {"path": data + "/graph.sqlite"})(), "run_id": "r"})())
    assert checking.instance is None and checking.start is None                                          # a checking run's passes carry no label


def test_49_with_the_fake_docker_the_route_removes_this_stores_leftovers_of_another_start_containers_first(stand, capsys, monkeypatch, sweep_docker):  # noqa: F811
    lake, data, tmp = stand
    feed, calls = sweep_docker
    from conftest import REAL_SWEEPER
    a, b, c = ("graph-harness-" + d * 16 for d in "123")
    feed([(a + "-broker", "old"), (a, "old"), (b + "-broker", "older"), ("mdfy-harness-" + "1" * 16 + "-broker", "old"), (c + "-nope", "old")],
         [(a + "-input", "old"), (a + "-socket", "old"), (b + "-input", "older")])
    tweak = lambda harness: setattr(harness, "sweeper", REAL_SWEEPER)                                    # noqa: E731
    code, out, err = command(lake, data, capsys, monkeypatch, Steps(reviewed(DRAFT), reviewed(SAME)), CIDS[0], tweak=tweak)
    assert code == 0
    row = events(err, "HARNESS_LEFTOVERS_SWEPT")[0]
    assert (row["containers"], row["volumes"], row["failed"], row["reason"]) == ("3", "3", "0", "-")
    removed = [x[-1] for x in calls() if x[0] == "rm" or x[:2] == ["volume", "rm"]]
    assert removed == [a + "-broker", a, b + "-broker", a + "-input", a + "-socket", b + "-input"]


# ---- AC-50 (unit): the watch of the server's pipe

def test_50_the_end_of_the_servers_pipe_logs_host_gone_and_sends_sigterm_to_the_process(capsys):
    read, write = os.pipe()
    sent = []
    route = route_mod.HarnessRoute(setup=None, cap=.5, kill=lambda pid, number: sent.append((pid, number)))
    thread = route.watch_host("run-1", read)
    time.sleep(.3)
    assert sent == [] and thread.is_alive()                                       # the pipe is open: nothing happens
    os.close(write)
    thread.join(5)
    assert sent == [(os.getpid(), signal.SIGTERM)]
    assert "HARNESS_HOST_GONE" in capsys.readouterr().err
    os.close(read)


def test_50_the_route_reads_the_pipe_only_when_the_variable_is_1(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    started = []
    monkeypatch.setattr(route_mod.HarnessRoute, "watch_host", lambda self, run_id, descriptor: started.append(descriptor))
    command(lake, data, capsys, monkeypatch, Steps(reviewed(DRAFT), reviewed(SAME)), CIDS[0])
    assert started == []                                                           # nothing reads stdin without the variable
    monkeypatch.setenv(route_mod.HOST_PIPE_ENV, "1")
    command(lake, data, capsys, monkeypatch, Steps(reviewed(DRAFT), reviewed(SAME)), CIDS[1])
    assert started == [0]                                                          # once, on stdin's descriptor
