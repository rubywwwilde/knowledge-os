"""SPEC-324, B2: each failure class behaves as its row says: bounded retries of a reversible failure at the configured
delays, no retry of the others, and a hold with no start for a dependency that is down."""

import hashlib
import sqlite3
from contextlib import closing
from time import monotonic, sleep

import pytest

from memory_os import door_steps, failure_classes, harness_worker
from memory_os.door_store import DATABASE_NAME, MAX_ATTEMPTS, DoorStore
from test_door import running


def text_file(root, name, content):
    path = root / name
    path.write_bytes(content.encode())
    return str(path), hashlib.sha256(content.encode()).hexdigest()


@pytest.fixture
def instance(tmp_path):
    path = tmp_path / "instance"
    path.mkdir()
    return path


def starts(instance, step):
    with closing(sqlite3.connect(f"file:{instance / DATABASE_NAME}?mode=ro", uri=True)) as db:
        rows = db.execute("SELECT at, fields FROM events WHERE change='step_started' ORDER BY seq").fetchall()
    return [at for at, fields in rows if f'"step": "{step}"' in fields]


def kinds(instance):
    with closing(sqlite3.connect(f"file:{instance / DATABASE_NAME}?mode=ro", uri=True)) as db:
        return [row[0] for row in db.execute("SELECT change FROM events ORDER BY seq")]


def submit(service, path, digest):
    return service.submit(path, 0, "submit", format="text", expected_sha256=digest)


def failing_convert(monkeypatch, reason, calls):
    def convert(item, *args, **kwargs):
        calls.append(item["sha256"])
        return door_steps.StepResult("failed", reason)

    monkeypatch.setattr(door_steps, "convert", convert)


def test_the_class_table_puts_every_code_in_one_class_and_an_unknown_code_is_permanent():
    seen = {}
    for name, codes in failure_classes.TABLE.items():
        for code in codes:
            assert code not in seen, (code, seen.get(code), name)
            seen[code] = name
    assert failure_classes.class_of("never_heard_of_it") == "permanent"
    assert failure_classes.class_of("model_timeout") == "reversible"
    assert failure_classes.class_of("model_not_configured", check="docker_unavailable") == "dependency"
    assert failure_classes.class_of("model_not_configured", check="image_missing") == "owner"
    assert failure_classes.class_of("model_not_configured", check="docker_timeout") == "dependency"


def test_a_reversible_failure_has_at_most_three_starts_at_the_delays_then_attempts_exhausted(monkeypatch, tmp_path, instance):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "300")
    monkeypatch.setenv("KWIZ_RETRY_SECOND_MS", "500")
    calls = []
    failing_convert(monkeypatch, "model_timeout", calls)
    path, digest = text_file(tmp_path, "a.txt", "Fictional text.\n")
    with running(instance) as service:
        began = monotonic()
        submit(service, path, digest)
        sleep(0.15)
        # Between the first failure and the retry time the unit is waiting, not started and not final.
        assert len(calls) == 1
        state = service.get(digest, 0, "early")
        assert not state["final"]
        health_before = service.worker_state
        done = service.get(digest, 10, "late")
        elapsed = monotonic() - began
    assert done["final"] and done["stages"]["convert"]["reason"] == "attempts_exhausted"
    assert len(calls) == MAX_ATTEMPTS == 3
    assert elapsed >= 0.75   # 0.3 s then 0.5 s were waited
    assert kinds(instance).count("retry_scheduled") == 2
    assert len(starts(instance, "convert")) == 3
    assert health_before["state"] in ("idle", "working")


@pytest.mark.parametrize("reason", ["unsupported_format", "model_budget", "egress_not_allowed", "docling_failed"])
def test_permanent_and_owner_failures_are_never_retried_automatically(monkeypatch, tmp_path, instance, reason):
    calls = []
    failing_convert(monkeypatch, reason, calls)
    path, digest = text_file(tmp_path, "b.txt", "Fictional text.\n")
    with running(instance) as service:
        submit(service, path, digest)
        done = service.get(digest, 5, "x")
        sleep(0.2)
    assert done["final"] and done["stages"]["convert"]["reason"] == reason
    assert len(calls) == 1
    assert "retry_scheduled" not in kinds(instance)


def test_a_retry_is_kept_across_a_restart_with_its_counted_starts(monkeypatch, tmp_path, instance):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "60000")
    calls = []
    failing_convert(monkeypatch, "model_timeout", calls)
    path, digest = text_file(tmp_path, "c.txt", "Fictional text.\n")
    with running(instance) as service:
        submit(service, path, digest)
        deadline = monotonic() + 5
        while not calls and monotonic() < deadline:
            sleep(0.02)
        sleep(0.2)
    assert len(calls) == 1
    store = DoorStore(instance)
    try:
        scheduled = store.scheduled_retries()
        assert len(scheduled) == 1 and next(iter(scheduled.values()))["used"] == 1
    finally:
        store.close()
    with running(instance) as service:
        sleep(0.3)
        assert len(calls) == 1   # the time left is kept: not started again at once
        assert not service.get(digest, 0, "y")["final"]
    assert len(starts(instance, "convert")) == 1


def test_a_unit_waiting_on_the_container_runtime_is_held_with_no_start_and_released_when_it_is_back(monkeypatch, tmp_path, instance):
    path, digest = text_file(tmp_path, "d.txt", "Fictional text.\n")
    outage = {"down": True}
    described = []

    def describe(item, *args, **kwargs):
        described.append(item["sha256"])
        if outage["down"]:
            return door_steps.StepResult("skipped", "model_not_configured", detail="sandbox_unverified", check="docker_unavailable")
        return door_steps.StepResult("skipped", "model_not_configured")

    def verify():
        if outage["down"]:
            raise harness_worker.SandboxRefused("docker_unavailable")
        return "unix:///fictional.sock"

    monkeypatch.setattr(door_steps, "describe", describe)
    monkeypatch.setattr(harness_worker, "_verify_sandbox", verify)
    with running(instance) as service:
        submit(service, path, digest)
        deadline = monotonic() + 5
        while not described and monotonic() < deadline:
            sleep(0.02)
        sleep(0.5)   # several rechecks (100 ms) while it is down
        assert len(described) == 1
        assert len(starts(instance, "describe")) == 1
        assert not service.get(digest, 0, "held")["final"]
        outage["down"] = False
        done = service.get(digest, 5, "released")
    assert done["final"]
    assert len(described) == 2
    with closing(sqlite3.connect(f"file:{instance / DATABASE_NAME}?mode=ro", uri=True)) as db:
        counted = db.execute("SELECT released FROM attempts WHERE step='describe' ORDER BY rowid").fetchall()
    assert counted == [(2,), (0,)]   # the held start was released for an outage (2, apart from the 1 of a stop): it used no attempt


def test_a_unit_waiting_on_docling_waits_on_docling_and_does_not_mark_the_container_runtime_down(monkeypatch, tmp_path, instance):
    from memory_os.converters import docling_route

    path, digest = text_file(tmp_path, "e.txt", "Fictional text again.\n")
    state = {"docling": "unavailable"}
    calls = []
    checked = []

    def convert(item, *args, **kwargs):
        calls.append(item["sha256"])
        if state["docling"] != "available":
            return door_steps.StepResult("failed", "docling_unavailable")
        return door_steps.StepResult("done", None, route="docling", note={"sha256": "0" * 64, "markdown": "x"})

    def runtime():
        checked.append("docling")
        return (state["docling"], None)

    def sandbox(*_args, **_kwargs):
        checked.append("sandbox")
        raise harness_worker.SandboxRefused("docker_unavailable")   # the container runtime is down all along; it is not what is waited for

    monkeypatch.setattr(door_steps, "convert", convert)
    monkeypatch.setattr(docling_route, "runtime", runtime)
    monkeypatch.setattr(harness_worker, "sandbox_checked", sandbox)
    with running(instance) as service:
        submit(service, path, digest)
        deadline = monotonic() + 5
        while not calls and monotonic() < deadline:
            sleep(0.02)
        sleep(0.5)   # rechecks at 100 ms
        assert len(calls) == 1 and checked and set(checked) == {"docling"}
        observed = __import__("json").loads((instance / "dependencies.json").read_text())
        assert "container_runtime" not in observed and observed["docling_runtime"]["state"] in ("failing", "down")
        state["docling"] = "available"
        sleep(0.5)
    assert len(calls) == 2
    observed = __import__("json").loads((instance / "dependencies.json").read_text())
    assert observed["docling_runtime"]["state"] == "up"
