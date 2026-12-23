"""SPEC-327 B0, the graph's half: the bridge and the agent wait 300 seconds for a local recipient and 45 for a cloud one, a pass of a local
recipient has no limit of its own, and a silent local model latches the pass and ends the note's passes. Invented rows only."""

import io
import tarfile

import pytest

from kos_graph.harness import pins, route, runner
from kos_graph.harness.runner import AttemptState

DIGEST = "d" * 64
SILENT = [{"event": "request", "request": 1, "request_bytes": 100, "charged_upper_usd": 0.0},
          {"event": "denied", "reason": "upstream_silent", "status": 504, "permanent": True, "cause": "-"},
          {"event": "outcome", "request": 1, "status": 504, "provider": None, "cost_usd": 0.0, "charged_upper_usd": 0.0, "reserved_usd": 0.0}]


def files_of(local):
    data = runner.archive({"SOURCE": b"x"}, None, local=local)
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        return {m.name: tar.extractfile(m).read().decode() for m in tar.getmembers() if m.isfile()}


def test_the_bridge_and_the_agents_idle_limit_are_300_seconds_for_a_local_recipient_and_45_for_a_cloud_one():
    local, cloud = files_of(True), files_of(False)
    assert local[".rt/bridge.py"].count("300") == 2 and "45" not in local[".rt/bridge.py"]
    assert cloud[".rt/bridge.py"].count("45") == 2
    assert "streamIdleTimeoutMs: 300000" in local[".rt/overlay.yml"] and "streamIdleTimeoutMs: 45000" in cloud[".rt/overlay.yml"]


def test_the_latched_silence_decides_the_pass_whatever_the_worker_did():
    for code in (0, 1):
        state = AttemptState(DIGEST)
        for row in SILENT:
            state.receive_broker(row)
        assert state.latched == "upstream_silent"
        assert state.result(returncode=code, seconds=3.0).reason == "harness_upstream_silent"


def test_a_silent_pass_is_an_upstream_fault_for_the_note_and_a_cloud_pass_has_its_limit():
    assert "harness_upstream_silent" in route.UPSTREAM
    assert pins.pass_seconds(False, 1700) == 600 and pins.pass_seconds(True, 1700) == 1700 and pins.pass_seconds(True, 100) == 100


def test_the_first_latch_of_the_pass_still_wins():
    state = AttemptState(DIGEST)
    state.receive_broker({"event": "denied", "reason": "key_refused", "status": 401, "permanent": True, "cause": "authentication_error"})
    for row in SILENT:
        state.receive_broker(row)
    assert state.latched == "key_refused"


# ---- B1: the second checks of the container starters ----

LOCAL = {"free": True, "provider": "mac", "host": "127.0.0.1", "upstream_pin": None}


def spec_of(recipient):
    return runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, recipient=recipient)


@pytest.mark.parametrize("recipient", [None, dict(pins.OPENROUTER_RECIPIENT), {**LOCAL, "free": False}])
def test_with_the_setting_on_the_runner_starts_no_container_for_a_recipient_that_is_not_local(monkeypatch, recipient):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    monkeypatch.setattr(runner, "docker_command", lambda: pytest.fail("docker must not be reached"))
    with pytest.raises(runner.InfraError) as raised:
        runner.run_attempt(spec_of(recipient))
    assert raised.value.reason == "cloud_forbidden"


def test_a_local_recipient_passes_the_second_check_and_a_value_other_than_one_refuses_even_it(monkeypatch):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    runner.require_local_recipient(LOCAL)
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "0")
    with pytest.raises(runner.InfraError):
        runner.require_local_recipient(LOCAL)           # a typing error must not open the cloud: the loader refuses it too
    monkeypatch.delenv("KOS_LOCAL_MODELS_ONLY")
    runner.require_local_recipient(None)                 # without the setting nothing changes


@pytest.mark.parametrize("host", ["tcp://203.0.113.5:2375", "ssh://user@203.0.113.5", "unix:///run/other.sock"])
def test_with_the_setting_on_a_remote_docker_context_or_host_is_refused_and_without_it_nothing_changes(monkeypatch, host):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    monkeypatch.setattr(runner, "_docker_context_host", lambda docker: "unix:///var/run/docker.sock")
    monkeypatch.setenv("DOCKER_HOST", host)
    with pytest.raises(runner.InfraError) as raised:
        runner.require_local_docker("docker")
    assert raised.value.reason == "context_not_local"
    monkeypatch.delenv("KOS_LOCAL_MODELS_ONLY")
    runner.require_local_docker("docker")


def test_a_context_that_is_not_a_unix_socket_is_refused_with_the_setting_on(monkeypatch):
    monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setattr(runner, "_docker_context_host", lambda docker: "tcp://203.0.113.5:2376")
    with pytest.raises(runner.InfraError):
        runner.require_local_docker("docker")
    monkeypatch.setattr(runner, "_docker_context_host", lambda docker: "unix:///var/run/docker.sock")
    runner.require_local_docker("docker")


# ---- B4 D7: a scheduled run with a local server that takes no key ----

def keyless(tmp_path, url="http://127.0.0.1:9009/v1"):
    from test_extraction_model import local_models
    from conftest import write_stand_models
    return write_stand_models(tmp_path, local_models(tmp_path, url, with_key=False))


def test_a_scheduled_run_with_a_keyless_local_server_is_configured_and_sends_no_authorization_header(tmp_path):
    from kos_graph.extraction import model
    setup = model.configure({model.CONFIG_VARIABLE: keyless(tmp_path)}, scheduled=True, prompt="x")
    assert setup.host == "127.0.0.1" and setup.scheduled is True
    assert setup.key.value() is None and "<no key>" in repr(setup)
    seen = {}

    class Post:
        def post(self, url, headers, body):
            seen.update(headers)
            return model.Response(503, {}, b"")

    source = model.ModelSource(setup, Post(), sleep=lambda delay: None)
    with pytest.raises(Exception):
        source.get(1, "test", stage="roots")
    assert seen and "Authorization" not in seen


def test_the_same_keyless_server_serves_the_direct_route_too_but_a_named_missing_key_is_refused(tmp_path):
    from kos_graph.extraction import model
    setup = model.configure({model.CONFIG_VARIABLE: keyless(tmp_path)}, prompt="x")
    assert setup.key.value() is None and setup.scheduled is False
    from test_extraction_model import local_models
    from conftest import write_stand_models
    named = write_stand_models(tmp_path, local_models(tmp_path, "http://127.0.0.1:9009/v1"), "named.toml")
    (tmp_path / "local-stub.env").write_text("OTHER=1\n")
    (tmp_path / "local-stub.env").chmod(0o600)
    with pytest.raises(model.ConfigRefused) as raised:
        model.configure({model.CONFIG_VARIABLE: named}, prompt="x")
    assert raised.value.reason != "key_not_referenced"


# ---- B0, the graph's direct route: 585 s for a local recipient, 240 for a cloud one ----

def setup_of(locality):
    from kos_graph.extraction import model
    return model.Setup({"locality": locality}, None, "m", "127.0.0.1", "synthetic", "http://127.0.0.1:9/v1")


def test_the_direct_routes_call_is_cut_at_585_seconds_for_a_local_recipient_and_240_for_a_cloud_one():
    from kos_graph.extraction import model
    assert (model.LOCAL_DEADLINE_SECONDS, model.DEADLINE_SECONDS) == (585, 240)
    assert model.ModelSource(setup_of("local")).transport.deadline == 585
    assert model.ModelSource(setup_of("cloud")).transport.deadline == 240


def test_the_deadline_bounds_the_whole_call_in_the_callers_thread_and_on_the_socket():
    import http.server
    import threading
    import time
    from kos_graph.extraction import model

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            time.sleep(float(self.path.strip("/")))
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        transport = model.HttpTransport(2.0)                       # the scaled deadline of the double
        assert transport.post(base + "/1", {}, b"{}").status == 200  # first byte inside the deadline: served
        started = time.monotonic()
        with pytest.raises(TimeoutError):
            transport.post(base + "/5", {}, b"{}")                   # past it: cut, in time
        assert time.monotonic() - started < 3.5
    finally:
        server.shutdown()


LOCAL_RECIPIENT = {"provider": "mac_model", "scheme": "http", "host": "127.0.0.1", "port": 9, "path": "/v1/messages", "model": "m",
                   "upstream_pin": False, "session_header": None, "settled_cost": ["cost"], "drawn_allowance": None, "free": True}


def fake_docker(tmp_path, monkeypatch, broker_lines=""):
    """A `docker` that logs its arguments: the setup ends, the broker says `ready` (and what else `broker_lines` adds), the worker never ends."""
    import os
    folder = tmp_path / "bin"
    folder.mkdir()
    log = tmp_path / "docker.log"
    script = folder / "docker"
    script.write_text(f"""#!/bin/sh
echo "$@" >> "{log}"
case "$1" in
  run)
    case "$*" in
      *-setup*) exit 0 ;;
      *-broker*) echo '{{"event":"ready"}}'; {broker_lines} exec sleep 40 ;;
      *) exec sleep 40 ;;
    esac ;;
esac
exit 0
""")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    return log


def test_the_runner_ends_the_attempt_at_the_latch_of_a_silent_model_not_when_the_worker_gives_up(tmp_path, monkeypatch):
    """Measured on the stand: the broker's reason came at 285 s and the pass ended 15 s later, at the agent's own limit. The broker here says `ready`
    and then the silent row, and the worker never ends: the attempt must end on the row, long before the worker or the 60 s of the pass."""
    import time
    fake_docker(tmp_path, monkeypatch, """sleep 1; echo '{"event":"denied","reason":"upstream_silent","status":504,"permanent":true,"cause":"-"}';""")
    began = time.monotonic()
    result = runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=60, recipient=LOCAL_RECIPIENT))
    assert result.reason == "harness_upstream_silent" and time.monotonic() - began < 20


@pytest.mark.parametrize("recipient, expected", [(LOCAL_RECIPIENT, 1701), (None, 601)], ids=["local", "cloud"])
def test_the_workers_own_clock_is_the_notes_time_for_a_local_recipient_and_600_for_a_cloud_one(tmp_path, monkeypatch, recipient, expected):
    """Test 15 for the graph, by behaviour: the worker is started with the pass's seconds, 1,700 given: all of them for a local recipient, 600
    for a cloud one (the worker gets the seconds plus one)."""
    log = fake_docker(tmp_path, monkeypatch)
    calls = lambda: log.read_text() if log.exists() else ""   # noqa: E731
    runner.run_attempt(runner.Spec(files={"REQUEST.md": b"x\n"}, prompt="p\n", key="stub-key", seconds=1700, recipient=recipient,
                                   cancelled=lambda: "KOS_WORKER_SECONDS" in calls()))
    worker = next(line for line in calls().splitlines() if "KOS_WORKER_SECONDS" in line)
    assert f"KOS_WORKER_SECONDS={expected}" in worker or f"KOS_WORKER_SECONDS={expected - 1}" in worker


def test_the_routes_pass_time_is_the_notes_for_a_local_recipient_and_600_for_a_cloud_one():
    assert pins.pass_seconds(True, 1700) == 1700 and pins.pass_seconds(False, 1700) == 600
    assert pins.pass_seconds(False, 100) == 100


def test_the_harness_routes_setup_for_a_keyless_local_server_holds_a_key_the_route_can_read(tmp_path):
    """Found on the stand: the route reads `setup.key.value()`, and the placeholder was a bare string, so the first note ended in an AttributeError."""
    from kos_graph.harness import config as harness_config
    placeholder = harness_config._PlaceholderKey()
    assert placeholder.value() == harness_config.LOCAL_WITHOUT_KEY and "local-model" not in repr(placeholder)
    source = open(harness_config.__file__).read()
    assert "key = _PlaceholderKey()" in source and "key = LOCAL_WITHOUT_KEY" not in source
