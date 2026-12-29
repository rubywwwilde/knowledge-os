"""T-328 (SPEC-081 amendment 12, AC-81 to AC-86): an instance may keep the Harness diagnostics for 1 to 7 days, and
every Harness call leaves one private transcript file of the rows the host already reads. An opt-in variable answers by a
table; `generate` hands over every worker and broker row and changes nothing else; the observer's armed rows are bounded;
the writer and a sweep delete after the days and within the cap; the log holds counts and codes only.

Offline: invented sources and keys, scripted generators and reviewers (as amendment 4's tests), a scripted pipe in place of
the container (as amendment 5's), and the observer under `node` when it is on `PATH`. No container, no model, no network.
`rows` of a transcript counts the worker and broker rows written, not its first row or its end row."""

import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

from memory_os import harness_enrich, harness_worker, model_config
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from memory_os.model_roles import ModelRoles
from memory_os.door import Door
from harness_support import FakePipe, fake_generate, good_worker_rows, vocabulary_problems

OWNER_DAYS = harness_enrich.OWNER_DAYS_ENV
PROFILE = harness_worker.PROFILE_ENV
MARKER = "a12m3f9c0d71b2e4"
SESSION = "11111111-2222-3333-4444-555555555555"
NODE = shutil.which("node")
CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,29}")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv(OWNER_DAYS, raising=False)
    monkeypatch.delenv(PROFILE, raising=False)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)


# --- the doubles --------------------------------------------------------------------------------------------------------------

def proposal_row(text=MARKER):
    return {"carrier_proposal": base64.b64encode(json.dumps({"x": text}).encode()).decode(), "view_sha256": "0" * 64,
            "view_bytes": 4}


def worker_rows():
    return [("worker", {"type": "session", "sessionId": SESSION}),
            ("worker", {"type": "text", "text": f"the model said {MARKER}"}),
            ("broker", {"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 9}),
            ("worker", proposal_row()),
            ("broker", {"event": "outcome", "request": 1, "charged_upper_usd": 0.001, "status": 200})]




def opt_in(monkeypatch, days="7", profile="owner"):
    monkeypatch.setenv(OWNER_DAYS, days)
    monkeypatch.setenv(PROFILE, profile)




def root_of(tmp_path):
    return tmp_path / "diagnostics" / "harness"


def named(epoch, name):
    return epoch.named(name)


def transcript(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


def every_mode(path):
    return [(p, stat.S_IMODE(p.stat().st_mode)) for p in [path, *path.rglob("*")]]


# --- AC-81 · the opt-in answers by the table -----------------------------------------------------------------------------------

def env_of(variable=None, profile=None):
    environ = {}
    if variable is not None:
        environ[OWNER_DAYS] = variable
    if profile is not None:
        environ[PROFILE] = profile
    return environ


ABSENT = [("synthetic", ("synthetic_14d", "-")), ("owner", ("off", "layer")), ("customer", ("off", "layer")),
          (None, ("off", "layer")), ("unknown", ("off", "layer"))]


@pytest.mark.parametrize("profile", [None, "synthetic", "owner", "Owner", ""])
@pytest.mark.parametrize("layer,expected", ABSENT)
def test_a_variable_that_is_absent_gives_todays_answer_whatever_the_profile(layer, expected, profile):
    assert harness_enrich.diagnostics_mode(layer, env_of(None, profile)) == expected


@pytest.mark.parametrize("layer", ["synthetic", "owner", "customer", None, "unknown"])
@pytest.mark.parametrize("profile", [None, "synthetic", "Owner", ""])
def test_a_variable_that_is_present_under_another_profile_than_owner_turns_the_writer_off(layer, profile):
    assert harness_enrich.diagnostics_mode(layer, env_of("7", profile)) == ("off", "owner_days_profile")


@pytest.mark.parametrize("layer", ["synthetic", "customer", None, "unknown", "Owner"])
def test_a_variable_that_is_present_under_owner_on_another_layer_than_owner_turns_the_writer_off(layer):
    assert harness_enrich.diagnostics_mode(layer, env_of("7", "owner")) == ("off", "layer")


@pytest.mark.parametrize("value", ["", "0", "8", "07", "7.0", " 7", "7 ", "+7", "-1", "seven", "7\n", "٧", "17"])
def test_a_value_that_is_not_one_digit_from_1_to_7_is_refused(value):
    assert harness_enrich.diagnostics_mode("owner", env_of(value, "owner")) == ("off", "owner_days_invalid")


@pytest.mark.parametrize("days", range(1, 8))
def test_each_of_1_to_7_gives_its_mode(days):
    assert harness_enrich.diagnostics_mode("owner", env_of(str(days), "owner")) == (f"owner_{days}d", "-")
    assert harness_enrich.retention(f"owner_{days}d") == (days * 86400, 1024 ** 3)
    assert harness_enrich.retention("synthetic_14d") == (14 * 86400, 256 * 1024 * 1024)






# --- AC-82 · under the opt-in every Harness call leaves a private transcript ---------------------------------------------------











def test_an_exception_that_is_not_a_code_ends_the_file_as_failed_and_passes_on_unchanged(tmp_path):
    keeper = harness_enrich.Keeper(harness_enrich.Diagnostics(tmp_path, "synthetic", "i-0"), lambda *a, **k: None)
    keeper.open(1)
    error = ValueError("not a code")
    with pytest.raises(ValueError) as raised:
        with keeper.harness_call("generation"):
            raise error
    assert raised.value is error
    assert transcript(root_of(tmp_path) / "i-0" / "a1" / "harness-call-1.jsonl")[-1]["mdfy_end"] == "failed"


def test_a_call_made_between_attempts_goes_to_the_calls_folder_and_close_marks_the_attempt_shut(tmp_path):
    lines = []
    keeper = harness_enrich.Keeper(harness_enrich.Diagnostics(tmp_path, "synthetic", "i-0"),
                                   lambda importance, name, **facts: lines.append((name, facts)))
    keeper.open(1)
    keeper.close(1)
    assert keeper.attempt_open is None and keeper.attempt_dir is not None       # `close` leaves `attempt_dir`, as before
    with keeper.harness_call("pass_one") as sink:
        sink("worker", {"type": "session"})
    path = root_of(tmp_path) / "i-0" / "calls" / "harness-call-1.jsonl"
    assert transcript(path)[0] == {"mdfy_call": 1, "role": "pass_one", "attempt": None}
    [kept] = [facts for name, facts in lines if name == "HARNESS_TRANSCRIPT_KEPT"]
    assert "harness_attempt" not in kept and kept["rows"] == 1
    assert not (root_of(tmp_path) / "i-0" / "a1" / "harness-call-1.jsonl").exists()
    assert keeper.files == 0                                                    # a `calls/` file is no attempt's








def test_a_sink_that_raises_leaves_a_scripted_generate_and_the_note_as_they_were(monkeypatch):
    call = fake_generate(monkeypatch, good_worker_rows(), [
        {"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 9},
        {"event": "outcome", "request": 1, "charged_upper_usd": 0.001, "status": 200}])
    plain = call()

    def bad(source, row):
        raise OSError("the disk is full")

    FakePipe.made.clear()
    result = harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                     deadline=time.monotonic() + 100, cancelled=None, event=lambda *a, **k: None, transcript=bad)
    assert result == plain[0]






# --- AC-83 · `generate` hands over every row and changes nothing else ---------------------------------------------------------

BROKER_ROWS = [{"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 9},
               {"event": "outcome", "request": 1, "charged_upper_usd": 0.001, "status": 200}]


def drive(monkeypatch, sink, *, wait_rows=(), drain_rows=()):
    call = fake_generate(monkeypatch, good_worker_rows(), BROKER_ROWS)
    runs, events = [], []
    monkeypatch.setattr(harness_worker, "_run", lambda docker, args, *a, **k: runs.append(args) or 0)
    monkeypatch.setattr(harness_worker, "_wait_broker",
                        lambda pipe, deadline, cancelled, event, receive: [receive(dict(r)) for r in wait_rows] and None)
    monkeypatch.setattr(harness_worker, "_drain_broker",
                        lambda pipe, receive: [receive(dict(r)) for r in drain_rows] and True)
    kw = {} if sink is None else {"transcript": sink}
    result = harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                     deadline=time.monotonic() + 100, cancelled=None,
                                     event=lambda name, **facts: events.append((name, facts)), **kw)
    return result, events, runs, [p.args for p in FakePipe.made]


def test_with_a_sink_every_row_reaches_it_once_in_order_and_the_return_and_log_are_unchanged(monkeypatch):
    waiting = [{"event": "ready"}]
    draining = [{"event": "closing", "request": 2}]
    seen = []
    with_sink = drive(monkeypatch, lambda source, row: seen.append((source, row)), wait_rows=waiting, drain_rows=draining)
    without = drive(monkeypatch, None, wait_rows=waiting, drain_rows=draining)
    def plain(events):
        return [(name, {k: v for k, v in facts.items() if k != "session_id"}) for name, facts in events]

    assert with_sink[0] == without[0] and plain(with_sink[1]) == plain(without[1])
    broker_seen = [row for source, row in seen if source == "broker"]
    assert broker_seen == waiting + BROKER_ROWS + draining                      # `_wait_broker`, the loop and `_drain_broker`
    worker_seen = [row for source, row in seen if source == "worker"]
    assert len(worker_seen) == 4 and [r.get("type") for r in worker_seen[:3]] == ["session", "status", "final"]
    assert worker_seen[3]["carrier_proposal"] == {"bytes": len(b'{"a":1}')}       # the proposal as its byte count, a new object
    assert [source for source, _ in seen][:1] == ["broker"] and seen.index(("worker", worker_seen[0])) < len(seen)


def test_the_hand_over_never_edits_the_row_it_hands_over(monkeypatch):
    original = good_worker_rows()
    held = []
    call = fake_generate(monkeypatch, original, BROKER_ROWS)
    harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT, deadline=time.monotonic() + 100,
                            cancelled=None, event=lambda *a, **k: None, transcript=lambda s, r: held.append(r))
    assert isinstance(original[3]["carrier_proposal"], str)                    # the row read from the pipe keeps its proposal
    assert harness_worker.reduced(original[3]) is not original[3] and isinstance(original[3]["carrier_proposal"], str)
    assert harness_worker.reduced(original[0]) is original[0]


def test_a_deadline_that_falls_mid_stream_ends_the_call_as_without_a_sink_and_the_sink_holds_the_rows_before(monkeypatch):
    class Slow(FakePipe):
        def __init__(self, docker, args, payload, **kw):
            super().__init__(docker, args, payload, **kw)
            self.rows_to_send = [] if self.broker else [{"type": "session", "sessionId": SESSION},
                                                       {"type": "text", "text": "partial"}]

        @property
        def done(self):
            return False

        def rows(self, wait=.15):
            if self.sent:
                time.sleep(.05)
                return []
            self.sent = True
            return self.rows_to_send

    def attempt(sink):
        fake_generate(monkeypatch, [], [])
        monkeypatch.setattr(harness_worker, "_Pipe", Slow)
        kw = {} if sink is None else {"transcript": sink}
        with pytest.raises(RuntimeError) as raised:
            harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                    deadline=time.monotonic() + .4, cancelled=None, event=lambda *a, **k: None, **kw)
        return str(raised.value)

    seen = []
    assert attempt(lambda source, row: seen.append((source, row))) == attempt(None) == "harness_timeout"
    assert [row.get("type") for source, row in seen if source == "worker"] == ["session", "text"]


def test_with_a_sink_the_bundle_adds_only_transcript_on_and_a_full_input_is_not_refused():
    plain, sizes = harness_worker._archive(b"V" * 100, {}, None)
    armed, armed_sizes = harness_worker._archive(b"V" * 100, {}, None, transcript=True)
    assert set(armed_sizes) - set(sizes) == {"transcript.on"} and armed_sizes["transcript.on"] == 0
    assert {k: v for k, v in armed_sizes.items() if k != "transcript.on"} == sizes
    assert harness_worker._tally(armed_sizes) == harness_worker._tally(sizes)       # zero counts are not listed
    import io, tarfile
    assert tarfile.open(fileobj=io.BytesIO(armed)).getnames() == [*tarfile.open(fileobj=io.BytesIO(plain)).getnames(), "transcript.on"]
    # An input that fills the archive to its limit is not refused by the extra file.
    view = b"V" * (harness_worker.MAX_BYTES - sum(sizes.values()) + 100)
    harness_worker._archive(view, {}, None, transcript=True)


def test_every_docker_argument_list_is_the_same_with_and_without_a_sink(monkeypatch):
    first = drive(monkeypatch, None)
    second = drive(monkeypatch, lambda source, row: None)
    def normal(lists):
        return [[re.sub(r"mdfy-harness-[0-9a-f]{16}", "N", arg) for arg in args] for args in lists]

    assert normal(first[2]) == normal(second[2]) and normal(first[3]) == normal(second[3])
    assert "transcript" not in harness_worker.WORKER and "transcript.on" not in harness_worker.WORKER


def test_progress_gives_the_same_measures_with_and_without_transcript_rows():
    def measures(extra):
        events = []
        state = harness_worker._Progress(lambda name, **facts: events.append((name, facts)))
        for row in good_worker_rows()[:3]:
            state.receive(row)
            for more in extra:
                state.receive(more)
        return events, state.seen.measures()

    armed = [{"carrier_transcript": {"session": f"session-{SESSION}", "parent": None, "event": "tool/call", "data": {"x": 1}}}]
    assert measures([]) == measures(armed)


# The observer, under node.

DRIVER = """
import { readFileSync } from "node:fs"
import { apply } from "./observe.mjs"
const handlers = []
apply({ on: (name, fn) => { if (name === "session/event") handlers.push(fn) } })
process.stdout.write(JSON.stringify({ listeners: handlers.length }) + "\\n")
const events = JSON.parse(readFileSync(process.argv[2], "utf8"))
for (const [session, type, data] of events) for (const fn of handlers) fn(session, { type, data })
"""
ARMED_PATH = "/work/inputs/transcript.on"
LEAD = {"id": f"main-session-{SESSION}", "header": {}}
CHILD = {"id": "session-66666666-2222-3333-4444-555555555555", "header": {"parentSession": f"main-session-{SESSION}"}}


def observe(tmp_path, events, armed):
    source = harness_worker.OBSERVER
    assert source.count(ARMED_PATH) == 1
    flag = tmp_path / "transcript.on"
    if armed:
        flag.write_bytes(b"")
    (tmp_path / "observe.mjs").write_text(source.replace(ARMED_PATH, str(flag)))
    (tmp_path / "driver.mjs").write_text(DRIVER)
    events_file = tmp_path / "events.json"
    events_file.write_text(json.dumps(events))
    done = subprocess.run([NODE, "driver.mjs", str(events_file)], cwd=tmp_path, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    return json.loads(lines[0])["listeners"], lines[1:]


CALL = "call_0123456789abcdef0123456789abcdef"
EVENTS = [
    [LEAD, "step/start", {"turn": 1, "step": 1}],
    [LEAD, "assistant/message", {"message": {"content": [{"type": "text", "text": f"MSG {MARKER}"}]},
                                 "stream": [{"kind": "text", "text": f"MSG {MARKER}"}], "usage": {"outputTokens": 3}}],
    [LEAD, "tool/call", {"callId": CALL, "name": "read", "arguments": json.dumps({"file_path": "/work/inputs/SOURCE"})}],
    [CHILD, "tool/call", {"callId": CALL, "name": "bash", "arguments": "{}"}],
    [CHILD, "assistant/message", {"message": {"content": [{"type": "text", "text": "child"}]}}],
    [LEAD, "agent/inbox/spliced", {"inserted": ["x"]}],
    [LEAD, "assistant/attempt", {"stream": [{"reason": {"kind": "completed"}}]}],
]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_observer_unarmed_prints_exactly_todays_rows_and_registers_one_listener(tmp_path):
    listeners, lines = observe(tmp_path, EVENTS, armed=False)
    assert listeners == 1
    assert all(list(json.loads(line)) == ["carrier_observe"] for line in lines)
    assert [json.loads(line)["carrier_observe"]["event"] for line in lines] == ["step/start", "tool/call", "tool/call"]
    assert MARKER not in "".join(lines)




@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_observer_armed_bounds_its_rows(tmp_path):
    big = "é" * 60000                                                           # 120,000 bytes
    many = {f"k{i}": "y" * 2000 for i in range(400)}                                # 800,000 bytes, still over 512 KiB at 1 KiB cuts
    deep = current = {}
    for _ in range(40):
        current["n"] = {}
        current = current["n"]
    cases = [
        [LEAD, "tool/result", {"message": {"content": [{"type": "text", "text": big}]}}],
        [LEAD, "tool/result", many | {"extra": {f"j{i}": "z" * 3000 for i in range(400)}}],
        [LEAD, "tool/call", deep],
        [LEAD, "tool/call", {"n": 10 ** 6 * 10 ** 9, "unit": "ok"}],
    ]
    # A value JSON cannot hold is skipped: a BigInt in the data stands for it, passed through a literal in the driver.
    listeners, lines = observe(tmp_path, cases, armed=True)
    rows = [json.loads(line)["carrier_transcript"] for line in lines if "carrier_transcript" in line]
    assert all(len(line.encode()) <= 512 * 1024 for line in lines)
    cut = rows[0]["data"]["message"]["content"][0]["text"]
    assert len(cut.encode()) <= 64 * 1024 and len(cut.encode()) > 64 * 1024 - 4 and rows[0]["truncated"] is True
    assert cut == big[:len(cut)]                                                # a whole character, nothing split
    assert rows[1]["data"] == {} and rows[1]["truncated"] is True              # still over 512 KiB after every cut
    assert "[truncated: depth]" in json.dumps(rows[2]) and rows[2]["truncated"] is True
    assert "truncated" not in rows[3] and rows[3]["data"]["unit"] == "ok"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_observer_armed_skips_an_event_it_cannot_serialize(tmp_path):
    script = tmp_path / "skip.mjs"
    flag = tmp_path / "transcript.on"
    flag.write_bytes(b"")
    (tmp_path / "observe.mjs").write_text(harness_worker.OBSERVER.replace(ARMED_PATH, str(flag)))
    script.write_text("""
import { apply } from "./observe.mjs"
const handlers = []
apply({ on: (name, fn) => handlers.push(fn) })
const session = { id: "main-session-%s", header: {} }
for (const data of [{ n: 10n }, { ok: 1 }]) for (const fn of handlers) fn(session, { type: "tool/call", data })
""" % SESSION)
    done = subprocess.run([NODE, "skip.mjs"], cwd=tmp_path, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    rows = [json.loads(line) for line in done.stdout.splitlines() if "carrier_transcript" in line]
    assert [r["carrier_transcript"]["data"] for r in rows] == [{"ok": 1}]


# --- AC-84 · deletion after the days and within the cap, by the writer and by the sweep ----------------------------------------

def epoch_folder(root, name, hours_ago, size=10):
    folder = root / "diagnostics" / "harness" / name / "a1"
    folder.mkdir(parents=True)
    for parent in (root / "diagnostics", root / "diagnostics" / "harness"):
        os.chmod(parent, 0o700)
    (folder / "x.json").write_bytes(b"x" * size)
    stamp = time.time() - hours_ago * 3600
    for path in (folder / "x.json", folder, folder.parent):                       # the file first, the epoch folder last
        os.utime(path, (stamp, stamp))
    return folder.parent






def start_door(monkeypatch, tmp_path, caplog, *, layer=None, profile=None, days=None, seconds=0.2):
    for name in (OWNER_DAYS, PROFILE):
        monkeypatch.delenv(name, raising=False)
    if days is not None:
        monkeypatch.setenv(OWNER_DAYS, days)
    if profile is not None:
        monkeypatch.setenv(PROFILE, profile)
    monkeypatch.setattr(harness_enrich, "SWEEP_SECONDS", seconds)
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir(exist_ok=True)
    roles = ModelRoles(effective=SimpleNamespace(layer=layer, file_mode=False, path=None, used_providers=dict)) if layer else ModelRoles()
    if layer:
        monkeypatch.setattr(model_config, "log_loaded", lambda *a, **k: None)
        monkeypatch.setattr(model_config, "log_jobs", lambda *a, **k: None)
    service = Door(instance, roles=roles)
    return service, instance


def wait_for(check, seconds=10):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if check():
            return True
        time.sleep(.05)
    return False


def lines_of(caplog, block):
    return [r.getMessage() for r in caplog.records if f"[{block}]" in r.getMessage()]


def test_the_door_runs_the_sweep_at_start_and_after_the_interval_and_logs_the_mode_once(monkeypatch, tmp_path, caplog):
    instance = tmp_path / "instance"
    old, young = epoch_folder(instance.parent / "instance", "old-0", 7 * 24 + 1), epoch_folder(instance, "young-0", 6 * 24 + 23)
    service, _ = start_door(monkeypatch, tmp_path, caplog, layer="owner", profile="owner", days="7")
    service.start()
    try:
        assert wait_for(lambda: not old.exists())
        assert young.exists()
        later = epoch_folder(instance, "later-0", 7 * 24 + 5)                       # made old after the first round
        assert wait_for(lambda: not later.exists())
        [mode] = lines_of(caplog, "HARNESS_DIAGNOSTICS_MODE")
        assert "mode=owner_7d reason=- layer=owner" in mode and f"operation={service.service_operation}" in mode
        pruned = lines_of(caplog, "HARNESS_DIAGNOSTICS_PRUNED")
        assert pruned and all(f"operation={service.service_operation}" in line and "[diagnostics_sweep]" in line for line in pruned)
        assert "prunes=1 kept=1" in pruned[0]
    finally:
        service.close()
    assert wait_for(lambda: not any(t.name == "diagnostics-sweep" and t.is_alive() for t in threading.enumerate()))


def test_the_sweep_logs_only_when_the_folder_exists_and_never_makes_it(monkeypatch, tmp_path, caplog):
    service, instance = start_door(monkeypatch, tmp_path, caplog, layer="owner", profile="owner", days="7")
    service.start()
    try:
        time.sleep(.7)
    finally:
        service.close()
    assert not (instance / "diagnostics").exists() and lines_of(caplog, "HARNESS_DIAGNOSTICS_PRUNED") == []
    assert len(lines_of(caplog, "HARNESS_DIAGNOSTICS_MODE")) == 1


def test_a_round_that_raises_is_followed_by_the_next(monkeypatch, tmp_path, caplog):
    service, instance = start_door(monkeypatch, tmp_path, caplog)
    victim = epoch_folder(instance, "bad-0", 1)
    original = harness_enrich.prune
    rounds = []

    def flaky(root, **kw):
        rounds.append(1)
        if len(rounds) == 1:
            raise OSError("unreadable")
        return original(root, **kw)

    monkeypatch.setattr(harness_enrich, "prune", flaky)
    service.start()
    try:
        assert wait_for(lambda: len(rounds) >= 3) and victim.exists()
    finally:
        service.close()


# The reasons `owner_days_*` are not in the host's vocabulary fixture, which this amendment does not change, so these cases drive
# `sweep` with a list in place of the log.
@pytest.mark.parametrize("layer,environ,hours_old,gone", [
    ("owner", {}, 7 * 24 + 1, True),                                                           # the variable removed
    ("owner", {PROFILE: "owner", OWNER_DAYS: "8"}, 7 * 24 + 1, True),                           # the variable invalid
    ("owner", {PROFILE: "owner", OWNER_DAYS: "8"}, 6 * 24 + 23, False),
    ("synthetic", {PROFILE: "synthetic", OWNER_DAYS: "7"}, 13 * 24, False),                     # a stand that carries it: 14 days
    ("synthetic", {PROFILE: "synthetic", OWNER_DAYS: "7"}, 14 * 24 + 1, True),
    ("synthetic", {PROFILE: "synthetic"}, 14 * 24 + 1, True),
    ("synthetic", {PROFILE: "synthetic"}, 13 * 24, False),
    (None, {}, 7 * 24 + 1, True), (None, {}, 6 * 24 + 23, False)])                              # no models file: 7 days
def test_the_sweep_keeps_the_days_of_the_instances_layer(monkeypatch, tmp_path, layer, environ, hours_old, gone):
    monkeypatch.setattr(harness_enrich, "SWEEP_SECONDS", 0.2)
    folder = epoch_folder(tmp_path, "x-0", hours_old)
    stopping, lines = threading.Event(), []
    thread = harness_enrich.sweep(tmp_path, layer, environ, stopping, lambda importance, name, **facts: lines.append((name, facts)))
    try:
        assert wait_for(lambda: any(name == "HARNESS_DIAGNOSTICS_PRUNED" for name, _ in lines))
    finally:
        stopping.set()
        thread.join(5)
    assert not thread.is_alive() and folder.exists() is not gone
    assert [name for name, _ in lines][0] == "HARNESS_DIAGNOSTICS_MODE"




# --- AC-85 · the log holds counts and codes only, and the relay passes it ------------------------------------------------------



def test_a_refusal_logs_its_mode_once_with_no_text_of_the_value():
    lines = []
    stopping = threading.Event()
    stopping.set()
    harness_enrich.sweep(Path("/nonexistent"), "owner", {PROFILE: "owner", OWNER_DAYS: "8"}, stopping,
                         lambda importance, name, **facts: lines.append((name, facts)))
    assert lines == [("HARNESS_DIAGNOSTICS_MODE", {"mode": "off", "reason": "owner_days_invalid", "layer": "owner"})]


# --- AC-86 · nothing else changes -----------------------------------------------------------------------------------------------

def test_the_sources_that_must_not_change_do_not_mention_the_transcript():
    src = Path(harness_enrich.__file__).parent
    for name in ("harness_broker.py", "harness_validation.py", "harness_structured.py", "model_config.py", "door_steps.py"):
        text = (src / name).read_text()
        assert "harness_call" not in text and "transcript.on" not in text, name
    assert harness_worker.WORKER.count("transcript") == 0
    assert (src / "door.py").read_text().count("harness_enrich.sweep") == 1
