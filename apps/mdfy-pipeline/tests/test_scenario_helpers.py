"""The helpers of the tests and drivers that start a service: its clean environment and the slow model stub.

No test or driver gives a started service the developer's key or model settings (SPEC-021, AC-15)."""

import ast
import hashlib
import json
import signal
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest

from memory_os.door import Door
from memory_os.model_roles import ModelRoles
from service_env import clean_environment

MODULE = Path(__file__).resolve().parents[1]
STARTS = ("memory_os.cli", "memory-os", '"pnpm", "start"', "main.ts")
# These start no service and no host: they run a provider stand-in, a reference copy of the code or the
# host's unit tests, and pass the environment through on purpose.
EXEMPT = {"check_speech_failure.py", "check_speech_series.py", "check_t021_selftest.py", "check_t021_criteria.py",
          "check_host_validator.py", "check_t023_host.py", "test_line_cuts.py", "test_header_facts.py",
          "t026_text_v1_host.py", "t026_saved_notes_host.py",
          # A real-provider run on a saved instance: it names the variables it passes (`passthrough`).
          "t026_saved_notes.py"}


def test_clean_environment_drops_the_key_and_every_module_setting_and_adds_only_what_is_named(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sentinel")
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "probe")
    monkeypatch.setenv("MEMORY_OS_TEXT_ENDPOINT", "http://127.0.0.1:1/v1")
    monkeypatch.setenv("MEMORY_OS_WHISPER_MODEL", "/fictional/weights")
    monkeypatch.setenv("PATH_KEPT_FOR_TEST", "yes")
    environment = clean_environment(MEMORY_OS_DOOR_TOKEN="token")
    assert not any(name.startswith("MEMORY_OS_") and name != "MEMORY_OS_DOOR_TOKEN" for name in environment)
    assert "OPENAI_API_KEY" not in environment
    assert environment["MEMORY_OS_DOOR_TOKEN"] == "token" and environment["PATH_KEPT_FOR_TEST"] == "yes"
    assert clean_environment(OPENAI_API_KEY="named")["OPENAI_API_KEY"] == "named"
    assert "OPENAI_API_KEY" not in clean_environment({"OPENAI_API_KEY": "x", "A": "b"}) and \
        clean_environment({"MEMORY_OS_X": "x", "A": "b"}) == {"A": "b"}


def test_a_driver_that_means_a_model_names_each_variable_it_passes_through(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sentinel")
    monkeypatch.setenv("MEMORY_OS_TEXT_MODEL", "probe")
    monkeypatch.setenv("MEMORY_OS_PAGE_MODEL", "not-named")
    environment = clean_environment(allow=("OPENAI_API_KEY", "MEMORY_OS_TEXT_MODEL", "MEMORY_OS_NOT_SET"))
    assert environment["OPENAI_API_KEY"] == "sentinel" and environment["MEMORY_OS_TEXT_MODEL"] == "probe"
    assert "MEMORY_OS_PAGE_MODEL" not in environment and "MEMORY_OS_NOT_SET" not in environment
    # A named value of the caller wins over the passed-through one.
    assert clean_environment(allow=("OPENAI_API_KEY",), OPENAI_API_KEY="named")["OPENAI_API_KEY"] == "named"
    for pattern in ("MEMORY_OS_*", "*", "", "MEMORY_OS_[A-Z]"):
        with pytest.raises(ValueError):
            clean_environment(allow=(pattern,))


def test_the_host_driver_passes_only_the_listed_model_variables():
    import check_host_pipeline as probe
    assert probe.Host.allow == ()
    assert all(name == "OPENAI_API_KEY" or name.startswith("MEMORY_OS_") for name in probe.MODEL_VARIABLES)
    assert not any("*" in name for name in probe.MODEL_VARIABLES)


def sources():
    for folder in ("tests", "scenarios"):
        for path in sorted((MODULE / folder).glob("*.py")):
            if path.name not in EXEMPT | {"service_env.py", Path(__file__).name}:
                yield path


def starts(path):
    """`subprocess` calls that start the service or the host, with their `env` argument's source."""
    tree = ast.parse(path.read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr not in {"Popen", "run", "check_output", "check_call"}:
            continue
        owner = ast.unparse(node.func.value)
        if owner not in {"subprocess", "sp"}:
            continue
        text = ast.unparse(node)
        if any(marker in text for marker in STARTS) or '"serve"' in text or "CLI" in text:
            env = next((ast.unparse(keyword.value) for keyword in node.keywords if keyword.arg == "env"), None)
            yield node.lineno, env


def test_every_start_of_the_service_or_the_host_builds_its_environment_with_the_helper():
    found, wrong = 0, []
    for path in sources():
        for line, env in starts(path):
            found += 1
            built = env is not None and (
                "clean_environment(" in env or (env.isidentifier() and f"{env} = clean_environment(" in path.read_text()))
            if not built:
                wrong.append(f"{path.name}:{line} env={env}")
    assert found >= 5, "the scan should find the service and host starts"
    # A variable holding an environment (`env`, `ENV`, `environment`) must come from the helper too.
    assert not wrong, wrong


@pytest.mark.parametrize("name", sorted(path.name for path in sources()))
def test_no_driver_passes_the_whole_environment_through(name):
    text = next(path for path in sources() if path.name == name).read_text()
    assert "{**os.environ" not in text, name


STUB = MODULE / "scenarios" / "slow_model_stub.py"


def test_the_stub_answers_503_after_its_delay_and_logs_without_content(tmp_path):
    import http.client
    log = tmp_path / "stub.log"
    process = subprocess.Popen([sys.executable, "-B", str(STUB), "--delay", "0.4", "--log", str(log)],
                               stdout=subprocess.PIPE, text=True, env=clean_environment())
    try:
        port = json.loads(process.stdout.readline())["port"]
        started = monotonic()
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("POST", "/v1/chat/completions", body=b'{"secret": "document text"}')
        response = connection.getresponse()
        assert response.status == 503 and monotonic() - started >= 0.4
        connection.close()
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=5)
    events = [json.loads(line) for line in log.read_text().splitlines()]
    assert [(event["event"], event["call"]) for event in events] == [("request", 1), ("answered", 1)]
    assert "document text" not in log.read_text()


def test_a_text_description_through_the_stub_ends_after_one_call_with_model_refused(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "note.txt"
    source.write_text("A fictional note about tide gauges.\n")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    log = tmp_path / "stub.log"
    process = subprocess.Popen([sys.executable, "-B", str(STUB), "--delay", "0.2", "--log", str(log)],
                               stdout=subprocess.PIPE, text=True, env=clean_environment())
    try:
        base = json.loads(process.stdout.readline())["base_url"]
        roles = ModelRoles.from_env({"MEMORY_OS_TEXT_MODEL": "stub-model", "MEMORY_OS_TEXT_ENDPOINT": base})
        service = Door(instance, roles=roles)
        service.start()
        try:
            service.submit(str(source), 0, "submit", format="text", expected_sha256=digest)
            reply = service.get(digest, 20, "final")
        finally:
            service.close()
    finally:
        process.send_signal(signal.SIGTERM)
        process.wait(timeout=5)
    assert reply["final"] and reply["stages"]["convert"]["state"] == "done"
    assert reply["stages"]["describe"]["state"] == "failed" and reply["stages"]["describe"]["reason"] == "model_refused"
    assert [json.loads(line)["event"] for line in log.read_text().splitlines()] == ["request", "answered"]


def test_read_host_pdf_builds_its_page_reader_from_the_models_file(tmp_path):
    """No network: the driver asks `ModelRoles.from_env` as the service does, so a configured `read_pages` job is used."""
    import read_host_pdf

    config = tmp_path / "models.toml"
    config.write_text('version = 1\n[instance]\nlayer = "synthetic"\n[providers.mac_llm]\n'
                      'protocol = "chat-completions"\nlocality = "local"\nbase_url = "http://127.0.0.1:9/v1"\n'
                      '[jobs.read_pages]\nuse = ["mac_llm:fixture-model"]\n')
    config.chmod(0o600)
    environ = {"KOS_MODELS_CONFIG": str(config)}
    assert callable(read_host_pdf.page_reader_of("0" * 64, environ))
    assert read_host_pdf.page_reader_of("0" * 64, {}) is None  # no job configured: no reader, as before
