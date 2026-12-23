"""T-419, SPEC-335 part 2: a worker that gives no sign of life (no row of its own, no request seen by the broker) within
`WORKER_SILENT_SECONDS` of its start ends the pass as `harness_worker_silent`, no further pass runs, and the description ends
`model_timeout`, which the retry takes up. After the first sign the limit no longer exists. Invented rows only."""

import time

import pytest

from harness_support import FakePipe, fake_generate, good_worker_rows, vocabulary_problems
from memory_os import failure_classes, harness_enrich, harness_worker
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from test_harness_provider_door import BASE, HEADER, KEYS, REQUEST
from test_harness_spec095 import clean  # noqa: F401  (autouse: the pilot cap and a clean environment)


def silent(monkeypatch, worker_rows=(), broker_rows=(), seconds=0.4):
    """A worker container that stands still: it never ends, and says what it is scripted to say once."""
    monkeypatch.setattr(FakePipe, "done", property(lambda self: False))
    monkeypatch.setattr(harness_worker, "WORKER_SILENT_SECONDS", seconds)
    removed = []
    call = fake_generate(monkeypatch, list(worker_rows), list(broker_rows))
    monkeypatch.setattr(harness_worker, "_remove_container", lambda docker, name: removed.append(name))
    return removed


def generate(seconds_to_deadline):
    events = []
    started = time.monotonic()
    try:
        harness_worker.generate(view=b"V", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT,
                                deadline=started + seconds_to_deadline, cancelled=None,
                                event=lambda name, **facts: events.append((name, facts)))
    except RuntimeError as error:
        return str(error), time.monotonic() - started, events
    return None, time.monotonic() - started, events


def test_the_limit_is_180_seconds():
    assert harness_worker.WORKER_SILENT_SECONDS == 180


def test_a_worker_with_no_row_and_no_request_ends_the_pass_and_its_container_is_removed(monkeypatch):
    removed = silent(monkeypatch)
    code, took, events = generate(30)
    assert code == "harness_worker_silent" and 0.4 <= took < 5
    named = [facts for name, facts in events if name == "harness_worker_silent"]
    assert len(named) == 1 and named[0]["elapsed_ms"] >= 400
    assert removed[0].startswith("mdfy-harness-") and not removed[0].endswith("-broker") and removed[1] == removed[0] + "-broker"
    assert not any(name == "harness_model_request" for name, _ in events)       # no request was made


def test_the_event_is_in_the_vocabulary_the_host_relays():
    assert vocabulary_problems([("HARNESS_WORKER_SILENT", {"elapsed_ms": 180012})], {"HARNESS_WORKER_SILENT"}) == []


@pytest.mark.parametrize("scripted", ["worker_row", "broker_request"])
def test_after_the_first_sign_the_limit_does_not_exist(monkeypatch, scripted):
    rows = good_worker_rows()[:1] if scripted == "worker_row" else []
    removed = silent(monkeypatch, worker_rows=rows, broker_rows=[REQUEST] if scripted == "broker_request" else [], seconds=0.3)
    code, took, events = generate(1.5)           # stands still for longer than the limit, until the pass's own time ends
    assert code == "harness_timeout" and took >= 1.4
    assert not any(name == "harness_worker_silent" for name, _ in events)
    assert removed and not removed[0].endswith("-broker")


def test_a_silent_worker_ends_the_description_as_model_timeout_after_one_pass(monkeypatch):
    silent(monkeypatch, seconds=0.3)
    events = []
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    with pytest.raises(harness_enrich.HarnessFailure) as failure:
        harness_enrich.run(BASE, spans, dict(HEADER), KEYS, lambda importance, name, **facts: events.append((name, facts)),
                           10**12, None, lambda: None, reader="text")
    assert (failure.value.reason, failure.value.detail) == ("model_timeout", "harness_no_description")
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1               # no further pass in this attempt
    assert [f["reason"] for n, f in events if n == "HARNESS_PASS_ENDED"] == ["harness_worker_silent"]
    assert [f["reason"] for n, f in events if n == "HARNESS_PASSES_DECIDED"] == ["worker_silent"]


def test_the_code_is_reversible_so_the_retry_takes_it_up():
    assert "harness_worker_silent" in failure_classes.REVERSIBLE
    assert failure_classes.class_of("model_timeout", "harness_no_description") == "reversible"
