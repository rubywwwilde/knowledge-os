"""SPEC-324, Amendment 1, the corrections of the reviews: the worker does not spin in an outage, Docling is asked before the first start
and its restarts use no attempt, and the other points that the worker owns."""
import dataclasses
import json
import time
from time import monotonic, sleep

import pytest

from memory_os import dependencies, door_steps
from memory_os.door import Door
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from test_a5_dependencies import (Outage, arrange, attempts, db, describing, done, kinds, submit, text_file, wait_for)
from test_door import running


@pytest.fixture
def instance(tmp_path):
    path = tmp_path / "instance"
    path.mkdir()
    return path


@pytest.fixture
def turns(monkeypatch):
    """The number of times the worker looked for something to start."""
    count = [0]
    original = DoorStore.due

    def due(self, *args, **kwargs):
        count[0] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DoorStore, "due", due)
    return count


def test_1_a_retry_time_that_passes_while_its_step_is_held_does_not_spin_the_worker(monkeypatch, tmp_path, instance, turns):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "300")
    runtime = Outage(down=False)
    arrange(monkeypatch, runtime)

    def outcome(item, number):
        if item["sha256"] == bad:
            runtime.down = True                       # this file's failure finds the runtime down
        return door_steps.StepResult("failed", "model_answer_invalid")

    calls = describing(monkeypatch, outcome)
    first_path, first = text_file(tmp_path, "a.txt", "First fictional text.\n")
    bad_path, bad = text_file(tmp_path, "b.txt", "Second fictional text.\n")
    with running(instance) as service:
        submit(service, first_path, first)
        wait_for(lambda: len(calls) == 1)             # its retry is scheduled 300 ms ahead
        submit(service, bad_path, bad)
        wait_for(lambda: runtime.down and len(calls) == 2)
        sleep(0.5)                                    # the first file's retry time has passed, its step is held
        before = turns[0]
        sleep(1.5)
        assert turns[0] - before < 60, turns[0] - before
        assert len(calls) == 2


def test_1_docling_down_with_a_held_unit_and_after_a_failed_recheck_does_not_spin(monkeypatch, tmp_path, instance, turns):
    probes = []

    def check(trace):
        probes.append(1)
        return dependencies.Verdict("down", "docling_unavailable")

    row = dataclasses.replace(dependencies.docling_row(), check=check, active=lambda: True)
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [row])
    monkeypatch.setattr(door_steps, "convert", lambda item, *a, **k: door_steps.StepResult("failed", "docling_unavailable"))
    path, digest = text_file(tmp_path, "c.txt", "Fictional text again.\n")
    with running(instance) as service:
        submit(service, path, digest)
        wait_for(lambda: len(probes) >= 3)
        before = turns[0]
        sleep(1.0)
        assert turns[0] - before < 60, turns[0] - before


def test_1_a_down_row_with_nothing_held_on_it_wakes_nothing(monkeypatch, instance):
    row = dataclasses.replace(dependencies.docling_row(), active=lambda: True)
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [row])
    door = Door(instance)
    door._rows = [row]
    door._dep = {row.name: type("S", (), {"checked": True, "down": True, "code": "docling_unavailable", "next": monotonic() - 5})()}
    assert door._held_deps == {} and door._next_wake(False, False) is None
    door._held_deps["x"] = (0, "convert", monotonic() - 5, row.name)       # a unit is held on it: its recheck is due, not "ahead"
    assert door._next_wake(False, False) is None
    door._dep[row.name].next = monotonic() + 30
    assert 29 < door._next_wake(False, False) <= 30


def test_4_docling_down_over_several_restarts_uses_no_attempt(monkeypatch, tmp_path, instance):
    state = {"up": False}

    def check(trace):
        return dependencies.UP if state["up"] else dependencies.Verdict("down", "docling_unavailable")

    row = dataclasses.replace(dependencies.docling_row(), check=check, active=lambda: True)
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [row])
    calls = []

    def convert(item, *a, **k):
        calls.append(1)
        if not state["up"]:
            return door_steps.StepResult("failed", "docling_unavailable")
        return door_steps.StepResult("done", None, route="docling", note={"sha256": "0" * 64, "markdown": "x"})

    monkeypatch.setattr(door_steps, "convert", convert)
    path, digest = text_file(tmp_path, "d.txt", "Fictional text once more.\n")
    for restart in range(5):                           # five starts of the service during one outage
        with running(instance) as service:
            if restart == 0:
                submit(service, path, digest)
            if restart == 0:
                wait_for(lambda: len(calls) == 1)      # the first start cannot know; it is given back
            sleep(0.4)
            assert len(calls) == 1                     # later starts of the service hold the file before any start
    assert attempts(instance, "convert") == [2]        # one start, given back; none counted, however many starts of the service
    state["up"] = True
    with running(instance) as service:
        assert service.get(digest, 10, "back")["stages"]["convert"]["state"] == "done"


def test_4_a_file_that_reports_docling_down_while_the_check_passes_ends_after_three_counted_starts(monkeypatch, tmp_path, instance):
    row = dataclasses.replace(dependencies.docling_row(), check=lambda trace: dependencies.UP, active=lambda: True)
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [row])
    calls = []

    def convert(item, *a, **k):
        calls.append(1)
        return door_steps.StepResult("failed", "docling_unavailable")

    monkeypatch.setattr(door_steps, "convert", convert)
    path, digest = text_file(tmp_path, "e.txt", "A fictional file whose conversion blames Docling.\n")
    with running(instance) as service:
        submit(service, path, digest)
        final = service.get(digest, 15, "end")
    assert final["stages"]["convert"]["reason"] == "attempts_exhausted" and len(calls) == 3
    assert attempts(instance, "convert") == [0, 0, 0]


def test_3_the_endpoint_request_never_goes_through_a_proxy(monkeypatch):
    """A web proxy in the environment, or in the system settings, answers for `127.0.0.1`: the request must not meet it."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from memory_os import model_endpoint

    hits = {"proxy": 0, "model": 0}

    def serve(key, status):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits[key] += 1
                self.send_response(status)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        return server

    proxy, model = serve("proxy", 502), serve("model", 200)
    try:
        # The proxy settings are read when the module is imported: a fresh interpreter, as the worker's own start is.
        import os
        import subprocess
        import sys

        env = {"PATH": os.environ.get("PATH", ""), "http_proxy": f"http://127.0.0.1:{proxy.server_address[1]}", "HTTP_PROXY": f"http://127.0.0.1:{proxy.server_address[1]}",
               "PYTHONPATH": os.path.dirname(os.path.dirname(model_endpoint.__file__))}
        code = "import sys\nfrom memory_os import model_endpoint\nprint(model_endpoint.check(sys.argv[1]))"
        answer = subprocess.run([sys.executable, "-B", "-c", code, f"http://127.0.0.1:{model.server_address[1]}/v1"],
                                env=env, capture_output=True, text=True, timeout=30)
        assert answer.stdout.strip() == "None", answer
        assert hits == {"proxy": 0, "model": 1}
    finally:
        proxy.shutdown()
        model.shutdown()


def test_3_the_labels_request_is_the_shared_one():
    from memory_os import model_endpoint, model_versions

    assert model_versions._open is model_endpoint._open


def test_10_queue_positions_follow_the_order_due_takes(tmp_path):
    """A unit that failed twice waits behind the fresh ones, as `due()` takes them (rule 6), in the queue too."""
    store = DoorStore(tmp_path)
    try:
        ids = [store.receive("/x", str(n) * 64, "text")[1] for n in range(1, 4)]
        from uuid import uuid7
        for _ in range(2):
            store.started(store.item(ids[0]), str(uuid7()))
        order = [row[1] for row in store.due_rows()]
        assert order == [ids[1], ids[2], ids[0]]
        assert store.due()["item_id"] == order[0]
    finally:
        store.close()


def test_9_a_unit_that_begins_to_wait_during_an_outage_is_traced_held_and_released_once(monkeypatch, tmp_path, instance, caplog):
    caplog.set_level("INFO")
    runtime = Outage(down=True)
    arrange(monkeypatch, runtime)
    calls = describing(monkeypatch, lambda item, n: done())
    files = [text_file(tmp_path, f"w{n}.txt", f"Fictional text {n}.\n") for n in range(3)]
    with running(instance) as service:
        for path, digest in files:                  # each one arrives while the runtime is down
            submit(service, path, digest)
            wait_for(lambda: service.get(digest, 0, "x")["stages"]["convert"]["state"] == "done")
        wait_for(lambda: caplog.text.count("[UNITS_HELD]") == 3)
        sleep(0.3)                                  # a recheck while all three wait names all three
        assert "held=3" in caplog.text or runtime.checks < 2
        sleep(0.4)
        assert caplog.text.count("[UNITS_HELD]") == 3 and not calls
        runtime.down = False
        for _path, digest in files:
            assert service.get(digest, 10, "back")["final"]
    assert caplog.text.count("[UNITS_RELEASED]") == 3


def test_11_c5_reopens_in_batches_so_that_a_status_read_does_not_wait_for_all(monkeypatch, instance, caplog):
    from test_a5_dependencies import LOCAL, stored_as_c3cb007

    caplog.set_level("INFO")
    store = DoorStore(instance)
    store.close()
    for number in range(60):
        stored_as_c3cb007(instance, "image_missing", marker=number)
    batches = []
    original = Door._recover_batch

    def batch(self):
        batches.append(len(self.store.recoverable_descriptions()))
        return original(self)

    monkeypatch.setattr(Door, "_recover_batch", batch)
    arrange(monkeypatch, Outage(down=False))
    calls = describing(monkeypatch, lambda item, n: done())
    door = Door(instance, roles=ModelRoles(harness_recipients=LOCAL))
    door.start()
    try:
        wait_for(lambda: len(calls) == 60, 60)
    finally:
        door.close()
    assert caplog.text.count("[UNIT_RECOVERED]") == 60
    assert batches[0] == 60 and len([b for b in batches if b]) >= 3        # a batch is 25 units: three turns for sixty


def test_12_an_endpoint_row_of_a_job_without_a_local_recipient_is_removed_at_start(monkeypatch, instance):
    (instance / "dependencies.json").write_text(json.dumps({
        "model_endpoint_harness_generate": {"state": "down", "check": "endpoint_unreachable", "observed_at": "2026-12-22T10:00:00+00:00"},
        "container_runtime": {"state": "up", "check": "-", "observed_at": "2026-12-22T10:00:00+00:00"}}))
    arrange(monkeypatch, Outage(down=False))
    with running(instance):
        pass
    kept = json.loads((instance / "dependencies.json").read_text())
    assert "model_endpoint_harness_generate" not in kept and "container_runtime" in kept


# ---- rule 7: a lost host is not a requested stop -------------------------------------------------------------------------------------

DRIVER = '''
import os, sys, time
from memory_os import door_steps, dependencies, cli
dependencies.register = lambda roles, environ=None, opener=None: []
real = door_steps.convert
def convert(item, *args, **kwargs):
    if item["sha256"] == os.environ["FICTIONAL_BAD"]:
        time.sleep(60)
    return real(item, *args, **kwargs)
door_steps.convert = convert
if os.environ.get("FICTIONAL_SLOW_DRAIN"):
    from memory_os.door import Door
    real_close = Door.close
    def close(self):
        time.sleep(4)                  # a drain that takes long enough for an order to come inside it
        real_close(self)
    Door.close = close
raise SystemExit(cli.main())
'''


def _boot(tmp_path, instance, bad, slow_drain=False):
    import json
    import select
    import subprocess
    import sys

    from scenarios.service_env import clean_environment

    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER)
    process = subprocess.Popen([sys.executable, "-B", str(driver), "serve", "--instance", str(instance)], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                               env=clean_environment(MEMORY_OS_DOOR_TOKEN="fictional-test-token-01234567890123",
                                                     MEMORY_OS_EXIT_WITH_HOST="1", FICTIONAL_BAD=bad,
                                                     **({"FICTIONAL_SLOW_DRAIN": "1"} if slow_drain else {})))
    assert select.select([process.stdout], [], [], 15)[0]
    assert json.loads(process.stdout.readline())["ready"] is True
    return process


def _receive(tmp_path, instance, name, content):
    store = DoorStore(instance)
    path, digest = text_file(tmp_path, name, content)
    store.receive(path, digest, "text")
    store.close()
    return digest


def _starts(instance, digest=None):
    return [row[0] for row in db(instance, "SELECT a.released FROM attempts a JOIN items i ON i.item_id = a.item_id "
                                 "WHERE a.step = 'convert' ORDER BY a.rowid")]


def _gone(process):
    process.kill()
    process.wait()
    process.stdout.close(), process.stderr.close()


def test_7_a_host_that_dies_inside_a_start_leaves_the_start_counted(tmp_path, instance):
    bad = _receive(tmp_path, instance, "f.txt", "A fictional unit that takes the server down.\n")
    process = _boot(tmp_path, instance, bad)
    try:
        wait_for(lambda: _starts(instance) == [0], 15)
        process.stdin.close()                      # the host is gone: the pipe closes and no signal is sent
        try:
            process.wait(timeout=20)
        except Exception:
            pass
    finally:
        _gone(process)
    assert _starts(instance) == [0]                # counted, not given back


def test_7_an_orderly_stop_inside_a_start_gives_it_back_even_when_the_pipe_closes_after(tmp_path, instance):
    import signal

    bad = _receive(tmp_path, instance, "g.txt", "Another fictional unit.\n")
    process = _boot(tmp_path, instance, bad)
    try:
        wait_for(lambda: _starts(instance) == [0], 15)
        process.send_signal(signal.SIGTERM)        # the host's order: SIGTERM first
        process.stdin.close()                      # then its end closes the pipe: nothing changes
        try:
            process.wait(timeout=20)
        except Exception:
            pass
    finally:
        _gone(process)
    assert _starts(instance) == [1]


def test_7_three_lost_hosts_in_the_same_unit_end_it_and_the_unit_behind_it_runs(tmp_path, instance):
    bad = _receive(tmp_path, instance, "h.txt", "The unit that takes the server down each time.\n")
    for number in (1, 2, 3):
        process = _boot(tmp_path, instance, bad)
        try:
            wait_for(lambda: len(_starts(instance)) == number, 15)
        finally:
            _gone(process)                         # SIGKILL: no stop of any kind
    behind = _receive(tmp_path, instance, "i.txt", "The unit behind it.\n")
    process = _boot(tmp_path, instance, bad)
    try:
        wait_for(lambda: db(instance, "SELECT convert FROM items WHERE sha256 = ?", (behind,)) == [("done",)], 20)
        # The end of the unit behind is read from the store, not from the time: the worker may take the unit behind before it reads
        # that the first has used its three starts, and both are ended within the turns that follow.
        wait_for(lambda: db(instance, "SELECT convert FROM items WHERE sha256 = ?", (bad,))[0][0] in ("failed", "exhausted"), 20)
    finally:
        _gone(process)
    assert _starts(instance)[:3] == [0, 0, 0] and len(_starts(instance)) == 3 + 1   # the fourth start is the unit behind
