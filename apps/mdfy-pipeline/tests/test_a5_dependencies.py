"""SPEC-324, Amendment 1, C1: the worker asks the dependency itself. Doubles behave like the real tools: `docker image inspect`
prints `[]` and exits 1 both for a daemon that cannot be reached and for an absent image."""

import pytest

from memory_os import container_runtime, harness_worker
from test_harness_amendment11 import scripted_docker


@pytest.mark.parametrize("daemon, image, expected", [
    ("down", "missing", "docker_unavailable"),   # prints `[]` and exits 1, and the daemon does not answer
    ("up", "missing", "image_missing"),          # prints `[]` and exits 1, and the daemon answers
])
def test_the_same_empty_inspect_is_an_outage_or_a_missing_image_by_what_the_daemon_says(tmp_path, monkeypatch, daemon, image, expected):
    scripted_docker(tmp_path, monkeypatch, image=image, daemon=daemon)
    with pytest.raises(harness_worker.SandboxRefused) as refused:
        harness_worker._verify_sandbox()
    assert refused.value.check == expected


def test_a_daemon_that_prints_no_version_does_not_answer():
    assert container_runtime.daemon_answers(lambda args: (0, b"")) == container_runtime.UNAVAILABLE
    assert container_runtime.daemon_answers(lambda args: (0, b"27.0.0\n")) == container_runtime.PRESENT


def test_a_daemon_that_came_back_between_the_two_inspects_is_not_a_missing_image():
    calls = []

    def run(args):
        calls.append(args[0])
        if args[0] == "version":
            return 0, b"27.0.0\n"
        return (1, b"[]\n") if calls.count("image") == 1 else (0, b"[{}]")

    assert container_runtime.image_state(run, "x")[0] == container_runtime.PRESENT
    assert calls == ["image", "version", "image"]


# --- the worker (rules 1 to 7) -------------------------------------------------------------------------------------------------

import hashlib
import json
import sqlite3
import threading
from contextlib import closing
from time import monotonic, sleep

from memory_os import dependencies, door_steps
from memory_os.door_store import DATABASE_NAME, DoorStore
from test_door import running


def text_file(root, name, content):
    path = root / name
    path.write_bytes(content.encode())
    return str(path), hashlib.sha256(content.encode()).hexdigest()


def submit(service, path, digest):
    return service.submit(path, 0, "submit", format="text", expected_sha256=digest)


def db(instance, sql, params=()):
    with closing(sqlite3.connect(f"file:{instance / DATABASE_NAME}?mode=ro", uri=True)) as connection:
        return connection.execute(sql, params).fetchall()


def attempts(instance, step="describe"):
    return [row[0] for row in db(instance, "SELECT released FROM attempts WHERE step = ? ORDER BY rowid", (step,))]


def kinds(instance):
    return [row[0] for row in db(instance, "SELECT change FROM events ORDER BY seq")]


class Outage:
    """A dependency whose state a test sets; `checks` counts the checks that were made, `hang` makes a check wait."""

    def __init__(self, name="container_runtime", down=False, code="docker_unavailable", scope="step", steps=("describe",)):
        self.down, self.code, self.checks, self.hang, self.entered = down, code, 0, threading.Event(), threading.Event()
        self.row = dependencies.Dependency(name, frozenset(steps), scope, self.check, lambda: True,
                                           lambda step, result: step in steps)

    def check(self, trace):
        self.checks += 1
        if self.hang.is_set():
            self.entered.set()
            sleep(2)
        return dependencies.Verdict("down", self.code) if self.down else dependencies.UP


@pytest.fixture
def instance(tmp_path):
    path = tmp_path / "instance"
    path.mkdir()
    return path


def arrange(monkeypatch, *outages):
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [o.row for o in outages])


def describing(monkeypatch, outcome):
    """`outcome(item, calls)` gives the result of a description; the real `convert` runs."""
    calls = []

    def describe(item, *args, **kwargs):
        calls.append(item["sha256"])
        return outcome(item, len(calls))

    monkeypatch.setattr(door_steps, "describe", describe)
    return calls


def done():
    return door_steps.StepResult("done", "described", {"sha256": "1" * 64, "markdown": "x"}, model="m")


def wait_for(condition, seconds=10):
    end = monotonic() + seconds
    while not condition() and monotonic() < end:
        sleep(0.02)
    assert condition()


def test_3_a_bad_answer_while_the_runtime_is_down_is_held_with_its_start_released_and_no_retry(monkeypatch, tmp_path, instance):
    runtime = Outage(down=False)
    arrange(monkeypatch, runtime)

    def outcome(item, number):
        if number == 1:
            runtime.down = True     # the runtime went down while the unit ran
            return door_steps.StepResult("failed", "model_answer_invalid")
        return done()

    calls = describing(monkeypatch, outcome)
    path, digest = text_file(tmp_path, "a.txt", "Fictional text.\n")
    with running(instance) as service:
        submit(service, path, digest)
        wait_for(lambda: len(calls) == 1)
        sleep(0.5)
        assert len(calls) == 1 and attempts(instance) == [2]
        assert "retry_scheduled" not in kinds(instance)
        runtime.down = False
        assert service.get(digest, 10, "back")["final"]
    assert attempts(instance) == [2, 0] and len(calls) == 2


def test_5_a_code_of_the_runtime_with_every_check_passing_stops_after_three_starts(monkeypatch, tmp_path, instance):
    arrange(monkeypatch, Outage(down=False))
    calls = describing(monkeypatch, lambda item, n: door_steps.StepResult("failed", "harness_sandbox_setup"))
    path, digest = text_file(tmp_path, "b.txt", "Fictional text.\n")
    with running(instance) as service:
        submit(service, path, digest)
        final = service.get(digest, 10, "end")
    assert final["stages"]["describe"]["reason"] == "attempts_exhausted"
    assert len(calls) == 3 and attempts(instance) == [0, 0, 0]


def test_6_a_restart_with_the_runtime_down_starts_nothing_and_checks_once_per_interval(monkeypatch, tmp_path, instance):
    runtime = Outage(down=True)
    arrange(monkeypatch, runtime)
    calls = describing(monkeypatch, lambda item, n: done())
    # 200 conversions finish and wait for their descriptions while a restart is under way
    with running(instance) as service:
        runtime.down = False
        for number in range(200):
            path, digest = text_file(tmp_path, f"f{number}.txt", f"Fictional text {number}.\n")
            submit(service, path, digest)
        wait_for(lambda: len(calls) == 200, 60)
    runtime.down, runtime.checks = True, 0
    # the restart: 200 descriptions are due again and the runtime is down
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as connection:
        connection.execute("UPDATE items SET describe = 'waiting', describe_reason = NULL")
        connection.execute("DELETE FROM attempts")
        connection.commit()
    calls.clear()
    with running(instance) as service:
        wait_for(lambda: runtime.checks >= 1)
        sleep(0.45)                                   # the interval is 100 ms in the tests
        assert not calls and attempts(instance) == []
        assert 3 <= runtime.checks <= 7
        # a conversion still completes while 200 descriptions are held
        path, digest = text_file(tmp_path, "new.txt", "A new fictional text.\n")
        submit(service, path, digest)
        wait_for(lambda: service.get(digest, 0, "c")["stages"]["convert"]["state"] == "done")
        # a status read answers while the check hangs
        runtime.hang.set()
        runtime.entered.clear()
        wait_for(lambda: runtime.entered.is_set())         # a check is now really inside its two seconds
        began = monotonic()
        service.status("read")
        assert monotonic() - began < 0.5
        assert runtime.entered.is_set() and monotonic() - began < 1.5
        runtime.hang.clear()
        runtime.down = False
        wait_for(lambda: len(calls) == 201, 60)


def test_14_a_file_that_takes_the_dependency_down_is_released_once_then_counted_across_a_restart_and_the_others_finish(
        monkeypatch, tmp_path, instance):
    runtime = Outage(down=False)
    arrange(monkeypatch, runtime)
    bad_path, bad = text_file(tmp_path, "bad.txt", "The file that takes the runtime down.\n")

    def outcome(item, number):
        if item["sha256"] == bad:
            runtime.down = True
            return door_steps.StepResult("failed", "model_answer_invalid")
        return done()

    calls = describing(monkeypatch, outcome)
    good = [text_file(tmp_path, f"g{n}.txt", f"A healthy file {n}.\n") for n in range(2)]
    bad_item = None
    with running(instance) as service:
        submit(service, bad_path, bad)
        for path, digest in good:
            submit(service, path, digest)
        wait_for(lambda: runtime.down and calls.count(bad) == 1)
        bad_item = db(instance, "SELECT item_id FROM items WHERE sha256 = ?", (bad,))[0][0]
        assert [row[0] for row in db(instance, "SELECT released FROM attempts WHERE item_id = ? AND step = 'describe'", (bad_item,))] == [2]
    # the service restarts while the dependency is down: the held start is kept, not forgotten
    runtime.down = False
    with running(instance) as service:
        for _ in range(12):
            if service.get(bad, 0, "x")["final"]:
                break
            wait_for(lambda: runtime.down or service.get(bad, 0, "x")["final"], 10)
            sleep(0.15)
            runtime.down = False
            sleep(0.3)
        for _path, digest in good:
            assert service.get(digest, 10, "good")["final"]
        final = service.get(bad, 10, "bad")
    assert final["stages"]["describe"]["reason"] == "attempts_exhausted"
    marks = [row[0] for row in db(instance, "SELECT released FROM attempts WHERE item_id = ? AND step = 'describe' ORDER BY rowid", (bad_item,))]
    assert marks == [2, 0, 0, 0]
    for _path, digest in good:
        item = db(instance, "SELECT item_id FROM items WHERE sha256 = ?", (digest,))[0][0]
        assert db(instance, "SELECT describe FROM items WHERE item_id = ?", (item,)) == [("done",)]


# --- the model endpoint row, against a real listener -------------------------------------------------------------------------------

import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Responder:
    """A model server that lists its models (or answers `status`); it can be closed and opened again on the same port."""

    def __init__(self, status=200):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        self.port = probe.getsockname()[1]
        probe.close()
        self.status, self.hits, self.server = status, 0, None
        self.posts, self.post_status = 0, 500

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/v1"

    def open(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.hits += 1
                self.send_response(outer.status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.posts += 1
                self.send_response(outer.post_status)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *args):
                pass

        ThreadingHTTPServer.allow_reuse_address = True
        self.server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def test_4_an_endpoint_closed_for_longer_than_both_delays_uses_no_attempt_and_everything_finishes(monkeypatch, tmp_path, instance):
    responder = Responder()
    monkeypatch.setattr(dependencies, "register",
                        lambda roles, environ=None, opener=None: [dependencies.endpoint_row("harness_generate", responder.url)])
    responder.open()

    def outcome(item, number):
        if number == 1:
            responder.close()       # the model server stops while the description runs
            return door_steps.StepResult("failed", "model_unreachable")
        return done()

    calls = describing(monkeypatch, outcome)
    path, digest = text_file(tmp_path, "e.txt", "Fictional text.\n")
    with running(instance) as service:
        submit(service, path, digest)
        wait_for(lambda: len(calls) == 1)
        sleep(0.6)                                    # longer than both retry delays (20 ms) and several rechecks
        assert len(calls) == 1 and attempts(instance) == [2]
        responder.open()
        try:
            assert service.get(digest, 10, "back")["final"]
        finally:
            responder.close()
    assert attempts(instance) == [2, 0]
    observed = json.loads((instance / "dependencies.json").read_text())
    assert observed["model_endpoint_harness_generate"]["state"] == "up"


@pytest.mark.parametrize("status", [200, 404])
def test_4_an_endpoint_that_lists_models_but_whose_completions_answer_500_is_not_down(monkeypatch, tmp_path, instance, status):
    import urllib.error
    import urllib.request

    responder = Responder(status)
    responder.open()
    monkeypatch.setattr(dependencies, "register",
                        lambda roles, environ=None, opener=None: [dependencies.endpoint_row("harness_generate", responder.url)])

    def outcome(item, number):
        try:       # the description's own call: a real request to the server's completions, which answers 500
            urllib.request.urlopen(urllib.request.Request(responder.url + "/chat/completions", data=b"{}", method="POST"), timeout=5)
        except urllib.error.HTTPError:
            return door_steps.StepResult("failed", "model_unreachable")
        return done()

    calls = describing(monkeypatch, outcome)
    path, digest = text_file(tmp_path, "f.txt", "Fictional text.\n")
    try:
        with running(instance) as service:
            submit(service, path, digest)
            final = service.get(digest, 10, "end")
        posts = responder.posts
    finally:
        responder.close()
    assert final["stages"]["describe"]["reason"] == "attempts_exhausted" and len(calls) == 3 and posts == 3
    assert attempts(instance) == [0, 0, 0]


def test_a_server_that_answers_500_at_its_model_list_is_down_and_a_timeout_or_a_closed_port_has_its_own_code():
    for status, expected in ((500, "endpoint_error"), (503, "endpoint_error")):
        responder = Responder(status)
        responder.open()
        try:
            verdict = dependencies.endpoint_row("harness_generate", responder.url).check(None)
        finally:
            responder.close()
        assert (verdict.state, verdict.code) == ("down", expected)
    closed = Responder()
    assert dependencies.endpoint_row("harness_generate", closed.url).check(None).code == "endpoint_unreachable"
    import urllib.error
    slow = dependencies.endpoint_row("harness_generate", "http://127.0.0.1:1", opener=lambda url, timeout: (_ for _ in ()).throw(TimeoutError()))
    assert slow.check(None).code == "endpoint_timeout"


def test_the_register_has_a_row_only_for_a_local_recipient_and_none_in_a_private_offline_run(tmp_path):
    from types import SimpleNamespace

    def provider(locality):
        return SimpleNamespace(locality=locality, http=True, base_url="http://127.0.0.1:9/v1")

    jobs = {name: SimpleNamespace(state="configured", provider=name + "_p") for name in dependencies.HARNESS_JOBS}
    for cloud in (False, True):
        providers = {name + "_p": provider("cloud" if cloud else "local") for name in dependencies.HARNESS_JOBS}
        roles = SimpleNamespace(effective=SimpleNamespace(jobs=jobs, providers=providers, key_state={}, offline=False, text_only=False))
        environ = {"MEMORY_OS_DSH_PROFILE": "synthetic"}
        names = [row.name for row in dependencies.register(roles, environ)]
        assert ("model_endpoint_harness_generate" in names) is (not cloud)
        offline = [row.name for row in dependencies.register(roles, {**environ, dependencies.OFFLINE: "1"})]
        assert "model_endpoint_harness_generate" not in offline


# --- Docling (test 7) ------------------------------------------------------------------------------------------------------------

def test_7_docling_marked_unavailable_is_judged_again_by_the_recheck(monkeypatch, tmp_path):
    from memory_os.converters import docling_route

    python, tokenizer, sandbox = tmp_path / "python", tmp_path / "tokenizer", tmp_path / "sandbox"
    for file in (python, sandbox):
        file.write_text("#!/bin/sh\n")
        file.chmod(0o755)
    tokenizer.write_text("{}")
    monkeypatch.setenv(docling_route.PYTHON_SETTING, str(python))
    monkeypatch.setenv(docling_route.TOKENIZER_SETTING, str(tokenizer))
    monkeypatch.setattr(docling_route, "SANDBOX", str(sandbox))
    monkeypatch.setattr(docling_route, "probe_interpreter", lambda: None)
    docling_route.configure(tmp_path)
    assert docling_route.mark_unavailable() and docling_route.runtime() == ("unavailable", "runtime_unavailable")
    assert docling_route.recheck() == ("available", "-")      # the memory of the earlier failure is cleared first
    tokenizer.unlink()
    assert docling_route.recheck() == ("unavailable", "tokenizer_missing")
    docling_route.configure(None)


def test_7_a_unit_held_on_docling_is_released_by_the_recheck_without_a_restart(monkeypatch, tmp_path, instance):
    from memory_os.converters import docling_route

    state = {"available": False}
    row = dependencies.docling_row()
    probes = []

    def check(trace):
        probes.append(1)
        return dependencies.UP if state["available"] else dependencies.Verdict("down", "docling_unavailable")

    import dataclasses
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [dataclasses.replace(row, check=check)])
    calls = []

    def convert(item, *args, **kwargs):
        calls.append(item["sha256"])
        if not state["available"]:
            return door_steps.StepResult("failed", "docling_unavailable")
        return door_steps.StepResult("done", None, route="docling", note={"sha256": "0" * 64, "markdown": "x"})

    monkeypatch.setattr(door_steps, "convert", convert)
    path, digest = text_file(tmp_path, "h.txt", "Fictional text again.\n")
    with running(instance) as service:
        submit(service, path, digest)
        wait_for(lambda: len(calls) == 1)
        sleep(0.5)
        assert len(calls) == 1 and len(probes) >= 3 and attempts(instance, "convert") == [2]
        state["available"] = True
        wait_for(lambda: len(calls) == 2)
    assert json.loads((instance / "dependencies.json").read_text())["docling_runtime"]["state"] == "up"


# --- C5: work stored wrongly by c3cb007 (test 12) -----------------------------------------------------------------------------------

from memory_os.door import Door
from memory_os.model_roles import ModelRoles

LOCAL = {"harness_generate": {"free": True}, "harness_review": {"free": True}}
CLOUD = {"harness_generate": {"free": False}, "harness_review": {"free": False}}
NOTE = {"sha256": "n" * 64, "markdown": "# x\n"}


def stored_as_c3cb007(instance, check, daemon=False, marker=0):
    """A unit that an earlier release ended `skipped / model_not_configured` with this check; the mark that the daemon answered is
    what this release writes beside a verified missing image, so it is removed unless asked for."""
    store = DoorStore(instance)
    try:
        _, item_id, _, _ = store.receive("/x", hashlib.sha256((check + str(marker)).encode()).hexdigest(), "text")
        item = store.item(item_id)
        store.finish(item, "u1", "done", None, "text", NOTE, 1, describe_due=True,
                     provenance={"note_sha256": NOTE["sha256"], "epoch": item["epoch"]})
        store.finish_description(store.item(item_id), "u2", "skipped", "model_not_configured", None, None, 1, check=check)
        if not daemon:
            store.db.execute("UPDATE events SET fields = json_remove(fields, '$.daemon') WHERE change = 'description_skipped'")
            store.db.commit()
    finally:
        store.close()
    return item_id


def run_recovery(monkeypatch, instance, recipients, runtime):
    arrange(monkeypatch, runtime)
    calls = describing(monkeypatch, lambda item, n: done())
    door = Door(instance, roles=ModelRoles(harness_recipients=recipients))
    door.start()
    try:
        sleep(0.8)
    finally:
        door.close()
    return calls


def recovered(caplog):
    return caplog.text.count("[UNIT_RECOVERED]")


def test_12_a_unit_stored_by_the_earlier_release_is_reopened_once_after_a_passed_check_and_not_again(monkeypatch, instance, caplog):
    caplog.set_level("INFO")
    item_id = stored_as_c3cb007(instance, "image_missing")
    calls = run_recovery(monkeypatch, instance, LOCAL, Outage(down=False))
    assert len(calls) == 1 and recovered(caplog) == 1       # also when nothing else waits
    assert db(instance, "SELECT describe FROM items WHERE item_id = ?", (item_id,)) == [("done",)]
    run_recovery(monkeypatch, instance, LOCAL, Outage(down=False))
    assert recovered(caplog) == 1                            # the second start adds no work


def test_12_the_unit_waits_for_a_passed_check(monkeypatch, instance, caplog):
    caplog.set_level("INFO")
    stored_as_c3cb007(instance, "image_missing")
    runtime = Outage(down=True)
    arrange(monkeypatch, runtime)
    calls = describing(monkeypatch, lambda item, n: done())
    door = Door(instance, roles=ModelRoles(harness_recipients=LOCAL))
    door.start()
    try:
        sleep(0.4)
        assert not calls and recovered(caplog) == 0
        runtime.down = False
        wait_for(lambda: len(calls) == 1)
    finally:
        door.close()
    assert recovered(caplog) == 1


@pytest.mark.parametrize("check, daemon, recipients", [
    ("image_missing", True, LOCAL),        # the daemon answered: the image is really missing
    ("image_missing", False, CLOUD),       # a cloud recipient: the start would spend money
    ("image_mismatch", False, LOCAL), ("docker_missing", False, LOCAL), ("context_not_local", False, LOCAL),
])
def test_12_the_other_units_are_left_alone(monkeypatch, instance, caplog, check, daemon, recipients):
    caplog.set_level("INFO")
    item_id = stored_as_c3cb007(instance, check, daemon)
    calls = run_recovery(monkeypatch, instance, recipients, Outage(down=False))
    assert not calls and recovered(caplog) == 0
    assert db(instance, "SELECT describe FROM items WHERE item_id = ?", (item_id,)) == [("skipped",)]


# --- H2 (test 2): a run whose passes end on the runtime ends with the runtime's code ---------------------------------------------------

from test_harness_spec095 import clean  # noqa: E402,F401  (autouse: the environment the passes need)


@pytest.mark.parametrize("code", ["harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable"])
def test_2_a_pass_that_ends_on_the_runtime_stops_the_run_with_that_code(monkeypatch, code):
    from harness_support import fake_generate, good_worker_rows
    from test_harness_spec095 import BASE, HEADER, KEYS, clean  # noqa: F401
    from memory_os import harness_enrich, harness_worker

    def generate(*args, **kwargs):
        raise harness_worker.HarnessWorkerFailure(code) if hasattr(harness_worker, "HarnessWorkerFailure") else RuntimeError(code)

    events = []
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    trace = lambda importance, name, **facts: events.append((name, facts))  # noqa: E731
    fake_generate(monkeypatch, good_worker_rows(), [], returncode=1)
    monkeypatch.setattr(harness_enrich, "generate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError(code)))
    with pytest.raises(harness_enrich.HarnessFailure) as failure:
        harness_enrich.run(BASE, spans, dict(HEADER), KEYS, trace, 10**12, None, lambda: None, reader="text")
    assert failure.value.reason == code
    assert [n for n, _ in events].count("HARNESS_PASS_STARTED") == 1
