"""SPEC-327 B0, the second half: the bridge and the agent wait 300 seconds for a local recipient (15 more than the broker's 285), a silent
local model ends the pass, the run and the description by one reason, and a cloud recipient is unchanged. Invented rows only."""

import pytest

from memory_os import harness_broker, harness_worker
from test_harness_provider_door import REQUEST, denied, door
from test_harness_spec095 import clean  # noqa: F401  (autouse: the pilot cap and a clean environment)


def archive_of(local):
    return harness_worker._archive(b"V" * 100, None, None, False, {}, False, True, local=local)[0]


def files_of(archive):
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        return {member.name: tar.extractfile(member).read().decode() for member in tar.getmembers() if member.isfile()}


def test_the_bridge_and_the_agents_idle_limit_are_300_seconds_for_a_local_recipient_and_45_for_a_cloud_one():
    local, cloud = files_of(archive_of(True)), files_of(archive_of(False))
    assert local["bridge.py"].count("300") == 2 and "45" not in local["bridge.py"]
    assert cloud["bridge.py"].count("45") == 2 and "300" not in cloud["bridge.py"]
    assert "streamIdleTimeoutMs: 300000" in local["overlay.yml"] and "streamIdleTimeoutMs: 45000" not in local["overlay.yml"]
    assert "streamIdleTimeoutMs: 45000" in cloud["overlay.yml"]


def test_the_bridge_and_the_agent_decide_after_the_broker_by_fifteen_seconds():
    assert harness_worker.LOCAL_BRIDGE_SECONDS == harness_broker.LOCAL_WAIT_SECONDS + 15 == 300


def test_the_silence_is_a_latched_cause_not_a_passing_one():
    assert "upstream_silent" in harness_worker.BROKER_CAUSES and "upstream_silent" in harness_worker.LATCHED_CAUSES
    assert "upstream_silent" not in harness_worker.PASSING_CAUSES


@pytest.mark.parametrize("code", [0, 1])
def test_a_silent_local_model_ends_the_description_after_one_pass_as_model_timeout(monkeypatch, code):
    failure, events = door(monkeypatch, [REQUEST, denied("upstream_silent", True, 504, "-")], code)
    assert (failure.reason, failure.detail) == ("model_timeout", "harness_no_description")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1               # no further pass
    ended = [f for n, f in events if n == "HARNESS_PASS_ENDED"]
    assert [f["reason"] for f in ended] == ["harness_upstream_silent"]


def test_an_ordinary_upstream_fault_still_runs_three_passes(monkeypatch):
    upstream = {"event": "denied", "role": "generation", "reason": "upstream", "permanent": False, "status": 502}
    failure, events = door(monkeypatch, [REQUEST, upstream], 1)
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 3 and failure.reason == "model_unreachable"


# ---- B1: the worker's second check ----

def call_generate(recipient):
    return harness_worker.generate(view=b"v", prompt="p", boundaries=None, key="k", deadline=10**12, cancelled=lambda: False,
                                   event=lambda *a, **k: None, recipient=recipient)


@pytest.mark.parametrize("recipient", [{"free": False, "provider": "cloudy"}, {"provider": "cloudy"}, None])
def test_with_the_setting_on_the_worker_starts_no_container_for_a_recipient_that_is_not_local(monkeypatch, recipient):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    monkeypatch.setattr(harness_worker.shutil, "which", lambda name: pytest.fail("docker must not be reached"))
    with pytest.raises(RuntimeError) as raised:
        call_generate(recipient)
    assert str(raised.value) == "harness_cloud_forbidden"


def test_a_value_other_than_one_refuses_even_a_local_recipient(monkeypatch):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "true")
    with pytest.raises(RuntimeError) as raised:
        call_generate({"free": True, "provider": "mac"})
    assert str(raised.value) == "harness_cloud_forbidden"


def test_the_refusal_ends_the_description_as_an_owner_matter_without_a_second_pass(monkeypatch):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    from test_harness_provider_door import REQUEST, door
    failure, events = door(monkeypatch, [REQUEST], 0)
    assert (failure.reason, failure.detail) == ("cloud_forbidden", "harness_cloud_forbidden")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1
    from memory_os import failure_classes
    assert failure_classes.class_of(failure.reason, failure.detail) == "owner"


def test_a_silent_model_ends_the_pass_when_the_broker_says_so_not_when_the_agent_gives_up(monkeypatch):
    """Measured on the stand: the broker's reason came at 285 s and the pass ended at 300 s, when the agent's own idle limit ran out. The worker
    now ends the attempt at the latch; here the agent never exits and the deadline is far away."""
    import time
    import harness_support
    from harness_support import FakePipe, fake_generate
    monkeypatch.setattr(FakePipe, "done", property(lambda self: False))
    call = fake_generate(monkeypatch, [], [REQUEST, denied("upstream_silent", True, 504, "-")])
    started = time.monotonic()
    with pytest.raises(RuntimeError) as raised:
        harness_worker.generate(view=b"V", prompt="p", boundaries={}, key="k", recipient=harness_support.OPENROUTER_RECIPIENT,
                                deadline=time.monotonic() + 20, cancelled=None, event=lambda *a, **k: None)
    assert str(raised.value) == "harness_upstream_silent" and time.monotonic() - started < 10


# ---- test 15: a pass of 12 requests that lasts more than 720 s as a whole ----

def pass_seconds_given(monkeypatch, recipient, deadline_in):
    """What the passes route gives `generate` as the pass's own time, for a description with `deadline_in` seconds left."""
    import time
    import test_harness_spec095 as spec
    keys = harness_enrich_keys(recipient)
    run = spec.Run(monkeypatch, spec.BASE, [spec.good(), {**spec.good(), "changed": False}], deadline=time.monotonic() + deadline_in)
    raw = run.body.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    from memory_os import harness_enrich
    harness_enrich.run(run.body, spans, dict(run.header), keys, lambda *a, **k: None, run.deadline, None, lambda: None, reader="text")
    return run.calls[0]["seconds"]


def harness_enrich_keys(recipient):
    from memory_os import harness_enrich
    keys = harness_enrich.Keys(("k1", "k2"))
    keys.recipient = recipient
    return keys


def test_a_local_recipients_pass_has_no_limit_of_its_own_and_a_cloud_ones_keeps_600(monkeypatch):
    local = pass_seconds_given(monkeypatch, {**harness_broker.OPENROUTER_RECIPIENT, "free": True}, 1700)
    cloud = pass_seconds_given(monkeypatch, dict(harness_broker.OPENROUTER_RECIPIENT), 1700)
    assert 1600 < local <= 1700 and cloud == 600


def test_twelve_requests_that_last_over_720_seconds_in_all_finish_for_a_local_recipient_and_are_cut_for_a_cloud_one(monkeypatch):
    import types
    import harness_support
    from harness_support import FakePipe

    def attempt(seconds):
        clock = [1000.0]
        monkeypatch.setattr(harness_worker, "time", types.SimpleNamespace(monotonic=lambda: clock[0], sleep=lambda s: None))
        beats = [0]

        class Slow(FakePipe):
            @property
            def done(self):
                return False if self.broker else beats[0] >= 12

            def rows(self, wait=.15):
                if self.broker:
                    return []
                beats[0] += 1
                clock[0] += 100.0          # twelve requests of 100 s: 1,200 s in all
                # a worker that works says so (T-419: a worker with no row at all for 180 s is silent): one status row a beat
                return self.rows_to_send if beats[0] == 12 else [{"type": "status", "phase": "step_start", "step": beats[0]}]

        monkeypatch.setattr(harness_worker, "_Pipe", Slow)
        monkeypatch.setattr(harness_worker, "_docker", lambda: "docker")
        monkeypatch.setattr(harness_worker, "_run", lambda *a, **k: 0)
        monkeypatch.setattr(harness_worker, "_wait_broker", lambda *a, **k: None)
        monkeypatch.setattr(harness_worker, "_cleanup", lambda *a, **k: True)
        monkeypatch.setattr(harness_worker, "_remove_container", lambda *a, **k: None)
        original = Slow.__init__

        def init(self, docker, args, payload, hold_stdin=False):
            original(self, docker, args, payload, hold_stdin)
            self.rows_to_send = [] if self.broker else harness_support.good_worker_rows()

        monkeypatch.setattr(Slow, "__init__", init)
        return harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", deadline=clock[0] + 1700, cancelled=None,
                                       event=lambda *a, **k: None, seconds=seconds, recipient=harness_support.OPENROUTER_RECIPIENT)

    assert attempt(1700) is not None                       # a local pass: the description's time, 1,700 s left
    with pytest.raises(RuntimeError) as raised:
        attempt(600)                                       # a cloud pass: its own 600 s
    assert str(raised.value) == "harness_timeout"
