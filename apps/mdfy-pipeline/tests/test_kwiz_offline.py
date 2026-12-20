"""Offline startup, per-recording policy and durable recovery. Only invented files and loopback."""

from contextlib import contextmanager
from hashlib import sha256
import json
import logging
from pathlib import Path
import select
import sqlite3
import subprocess
import sys
from time import monotonic, sleep
from urllib.parse import urlsplit
import wave

import pytest

from memory_os import cli, door_steps, harness_enrich, model_config
from memory_os.door import Door
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from service_env import clean_environment
from test_door_http import call, TOKEN

SWITCH = "MEMORY_OS_KWIZ_OFFLINE"
GRAPH = "extract_graph_harness"
A, B = "a" * 64, "b" * 64
BASE = """version = 1
[instance]
layer = "owner"
[providers.asr]
protocol = "whisper-cpp"
locality = "local"
weights = "WEIGHTS"
[jobs.recognize_speech]
use = ["asr"]
"""
LOCAL = """
[providers.loop]
protocol = "messages"
locality = "local"
base_url = "http://127.0.0.1:8801/v1"
"""
JOBS = """
[jobs.harness_generate]
use = ["loop:local-a"]
[jobs.harness_review]
use = ["loop:local-a"]
[jobs.extract_graph_harness]
use = ["loop:local-a"]
"""
RULE = f"""
[[egress]]
to = "loop"
layers = ["owner"]
material = ["transcripts"]
models = ["local-a"]
sources = "listed"
listed = [{{sha256 = "{A}"}}]
recorded = "private-reference"
"""


def config(root, text=BASE):
    path = root / "private-path.toml"
    path.write_text(text.replace("WEIGHTS", str(root / "private-weights")))
    path.chmod(0o600)
    return {SWITCH: "1", "KOS_MODELS_CONFIG": str(path)}


def trap(*args, **kwargs):
    pytest.fail("unexpected model, key lookup or instance access")


@pytest.mark.parametrize("text", [
    BASE.replace('"owner"', '"synthetic"'), BASE.replace('["asr"]', '[]'),
    BASE.replace('["asr"]', '["asr", "asr"]'),
    BASE + LOCAL.replace('http:', 'https:').replace('"local"', '"cloud"'),
    BASE + LOCAL.replace("127.0.0.1", "other.example"),
    BASE + LOCAL.replace("http:", "https:"), BASE + LOCAL + 'forwards_to = "asr"',
    BASE + LOCAL + 'key = {env = "INVENTED"}',
    BASE + LOCAL.replace('"messages"', '["chat-completions", "messages"]'),
    BASE + LOCAL + JOBS.replace("[jobs.harness_review]", "mcp_enrich_again = true\n[jobs.harness_review]"),
    BASE + LOCAL + JOBS.replace("local-a", "local-b", 1),
    BASE + LOCAL + '[jobs.harness_review]\nuse = ["loop:local-a"]',
    BASE + LOCAL.replace("messages", "embeddings") + '[jobs.embed]\nuse = ["loop:v"]',
    *[BASE + LOCAL + JOBS + RULE + bad for bad in (
        RULE.replace('sources = "listed"', 'sources = "all"').replace(f'listed = [{{sha256 = "{A}"}}]', ''),
        RULE.replace('listed = [', f'listed = [{{sha256 = "{A}", pages = [1]}}, '),
        RULE.replace('["owner"]', '["owner", "synthetic"]'),
        RULE.replace('to = "loop"', ''), RULE.replace('models = ["local-a"]', ''),
        RULE.replace('private-reference', '  '), RULE.replace('to = "loop"', 'to = "asr"'),
    )],
])
def test_refuse_before_keys_or_lock(tmp_path, monkeypatch, capsys, text):
    for key, value in config(tmp_path, text).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", TOKEN)
    monkeypatch.setattr(model_config, "_resolve_keys", trap)
    monkeypatch.setattr(cli, "_instance_lock", trap)
    for flags in ([], ["--defer-env-keys", "--json"]):
        assert cli.main(["config", "check", *flags]) == 2
        out = capsys.readouterr().out
        assert "private-" not in out
        if flags:
            assert json.loads(out)["errors"][0]["reason"] in model_config.REASONS
    assert cli.main(["serve", "--instance", str(tmp_path)]) == 6


def test_offline_is_explicit_and_file_only(tmp_path, monkeypatch):
    env = config(tmp_path)
    path = env["KOS_MODELS_CONFIG"]
    assert model_config.load({}).valid and model_config.load({"KOS_MODELS_CONFIG": path}).valid
    monkeypatch.setattr(model_config, "_resolve_keys", trap)
    assert model_config.load({SWITCH: "1"}, config_path=path).valid
    assert model_config.load(env, config_path=path).valid
    assert not model_config.load(env, config_path=path + ".other").valid
    assert not model_config.load({SWITCH: "1"}).valid
    for key, value in [(SWITCH, ""), (SWITCH, "0"), ("KOS_MODELS_CONFIG", "relative"),
                       ("MEMORY_OS_WHISPER_MODEL", path), ("MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS", "1"),
                       ("MEMORY_OS_DSH_PROFILE", "owner"), ("MEMORY_OS_PAGE_ENDPOINT", "http://127.0.0.1"),
                       ("SEARCH_EMBEDDING_MODEL", path)]:
        assert not model_config.load({**env, key: value}).valid
    Path(path).chmod(0o666)
    assert not model_config.load(env).valid
    Path(path).unlink()
    assert not model_config.load(env).valid
    assert model_config.load({"KOS_MODELS_CONFIG": path}).valid


def test_consent_by_source_and_recipient(tmp_path, monkeypatch):
    env = config(tmp_path, BASE + LOCAL + JOBS + RULE)
    roles = ModelRoles.from_env(env)
    report = model_config.report(roles.effective, environ=env)
    assert report["nothing_leaves"] and report["routes"] == {"text": "none", "media": "none"}
    assert "private-" not in json.dumps(report) + str(model_config.render_words(roles.effective, report))
    assert harness_enrich.authorize(roles, "owner", A, "transcripts").egress == "listed"
    job = model_config.extract_graph_job(env, GRAPH)

    def allowed(digest):
        return model_config.extract_graph_allows(job, digest, env, "transcripts", [(B, "transcripts")], GRAPH)

    assert allowed(A) == {"allowed": True, "scope": "listed", "also": {B: False}}
    assert not allowed(B)["allowed"]
    monkeypatch.setattr(harness_enrich, "preflight", trap)
    for rule in ("", RULE.replace("local-a", "local-b"), RULE.replace('to = "loop"', 'to = "second"')):
        config(tmp_path, BASE + LOCAL + LOCAL.replace("loop", "second") + JOBS + rule)
        changed = ModelRoles.from_env(env)
        assert not allowed(A)["allowed"]
        with pytest.raises(harness_enrich.HarnessFailure):
            harness_enrich.authorize(changed, "owner", A, "transcripts")
        events = []
        result = door_steps._describe_harness(
            {"kind": "media", "sha256": A, "source": "unused"}, changed,
            lambda _, event, **fields: events.append(event), None, None, "owner")
        assert result.reason == "speech_text_not_authorized" and events == ["HARNESS_NOT_PUBLISHED"]
    # The running worker retains its original policy.
    assert harness_enrich.authorize(roles, "owner", A, "transcripts").egress == "listed"


def test_runnable_first_and_one_hold_per_outage(tmp_path, monkeypatch, caplog):
    service = Door(tmp_path, roles=ModelRoles.from_env(config(tmp_path)))
    service.store = DoorStore(tmp_path, service.service_operation)
    caplog.set_level(logging.INFO)
    now = [1.0]
    monkeypatch.setattr("memory_os.door.monotonic", lambda: now[0])
    weights = tmp_path / "private-weights"
    weights.mkdir()  # a directory is not a readable weights file
    try:
        for i, kind in enumerate(["media", "text", "media", "text"]):
            service.store.receive("unused", str(i) * 64, kind)

        def order():
            projected = [x["sha256"][0] for x in service.queue_view(10, "test")["entries"]]
            with service.changed:
                hold = service._hold_media()
                assert service.store.due(hold_media=hold)["sha256"][0] == projected[0]
            return projected

        assert order() == list("1302")
        assert service.store.due(hold_media=True)["sha256"] == "1" * 64
        now[0] += 1
        assert order() == list("1302")
        weights.rmdir()
        weights.touch()
        assert order() == list("1302")
        now[0] += 1
        assert order() == list("0123")
        weights.unlink()
        assert order() == list("1302")
        assert caplog.text.count("MEDIA_WAITING_FOR_WEIGHTS") == 4
    finally:
        service.store.close()


# The test child uses the actual CLI and store. Only successful transcription is simulated.
CHILD = """
import sys
from types import SimpleNamespace
from memory_os import cli

def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo") or (
            event == "subprocess.Popen" and args[0] != sys.executable):
        print("unexpected dispatch", file=sys.stderr)
        raise RuntimeError("unexpected dispatch")
sys.addaudithook(offline)

def transcribe(*args, **kwargs):
    info = SimpleNamespace(duration_ms=1000, audio_stream=0, media_kind="audio", container="wav", seam_cuts=[])
    return info, [SimpleNamespace(start_ms=0, end_ms=1000, text="privatetranscript")]
if sys.argv.pop(1) == "stub":
    from memory_os.speech import runtime
    runtime.transcribe = transcribe
raise SystemExit(cli.main())
"""


@contextmanager
def child(root, instance, mode, index):
    log = root / f"trace-{index}.log"
    args = [sys.executable, "-B", "-c", CHILD, mode, "serve", "--instance", str(instance)]
    env = clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN, **config(root, BASE + LOCAL + JOBS + RULE))
    with log.open("w") as trace, subprocess.Popen(
            args, env=env, stdout=subprocess.PIPE, stderr=trace, text=True) as process:
        try:
            assert select.select([process.stdout], [], [], 10)[0]
            line = process.stdout.readline()
            assert line, log.read_text()
            url = urlsplit(json.loads(line)["url"])
            assert url.hostname == "127.0.0.1"
            yield url.port
        finally:
            if process.poll() is None:
                process.terminate()
            assert process.wait(8) == 0, log.read_text()
    events = log.read_text()
    assert all(marker not in events for marker in ("private-", "privatetranscript", TOKEN, "unexpected dispatch"))
    assert "MODEL_CONFIG_LOADED" in events and "cloud_jobs=0" in events


def get(port, path):
    status, answer = call(port, "GET", "/v1/" + path)
    assert status == 200, answer
    return answer


def submit(port, path, kind):
    digest = sha256(path.read_bytes()).hexdigest()
    body = {"path": str(path), "format": kind, "expected_sha256": digest, "wait_seconds": 0}
    assert call(port, "POST", "/v1/notes", body=json.dumps(body), Content_Type="application/json")[0] == 200
    return digest


def stored(instance, digest):
    db = sqlite3.connect((instance / "door.sqlite3").as_uri() + "?mode=ro", uri=True)
    try:
        row = db.execute("SELECT item_id, receipt, epoch FROM items WHERE sha256 = ?", (digest,)).fetchone()
        changes = [change for change, in db.execute(
            "SELECT change FROM events WHERE item_id = ? ORDER BY seq", (row[0],))]
        return row, changes
    finally:
        db.close()


@pytest.mark.parametrize("scenario", ["idle", "restart", "changed", "invalid"])
def test_recovery(tmp_path, scenario):
    instance = tmp_path / "instance"
    instance.mkdir()
    weights = tmp_path / "private-weights"
    wav = tmp_path / "private-source.wav"
    with wave.open(str(wav), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(32000))
    text = tmp_path / "private-source.txt"
    text.write_text("private-content")
    with child(tmp_path, instance, "real", 1) as port:
        assert call(port, "GET", "/v1/status", Authorization="")[0] == 401
        digest = submit(port, wav, "media")
        note = f"notes/{digest}"
        end = monotonic() + 5
        while not get(port, note)["item_id"]:
            assert monotonic() < end
            sleep(0.03)
        original, changes = stored(instance, digest)
        assert changes == ["received"]
        other = submit(port, text, "text")
        base = get(port, f"notes/{other}?wait_seconds=5")
        assert base["final"] and "private-content" in str(base["note"])
        assert base["stages"]["describe"]["state"] == "skipped"
        submit(port, wav, "media")
        end = monotonic() + 5
        while stored(instance, digest)[1] == ["received"]:
            assert monotonic() < end
            sleep(0.03)
        assert stored(instance, digest) == (original, ["received", "submitted_again"])
        status = get(port, "status")
        assert status["not_final"] == 1 and "private-" not in json.dumps(status)
        assert get(port, "queue")["entries"][0]["item_id"] == original[0]
        log = get(port, note + "/log")
        assert not log["units"] and log["row"]["lost"] == log["row"]["attempts"]["convert"] == 0
    assert (tmp_path / "trace-1.log").read_text().count("MEDIA_WAITING_FOR_WEIGHTS") == 1
    if scenario == "changed":
        wav.write_bytes(wav.read_bytes()[:-1] + b"x")
    if scenario != "idle":
        weights.write_bytes(b"test")
    with child(tmp_path, instance, "stub" if scenario in ("idle", "restart") else "real", 2) as port:
        if scenario == "idle":
            sleep(1.2)
            assert not get(port, note)["final"] and not get(port, note + "/log")["units"]
            weights.write_bytes(b"test")
        result = get(port, note + "?wait_seconds=8")
        assert result["final"] and get(port, "queue")["total"] == 0
        assert get(port, f"notes/{other}")["note"] == base["note"]
        current, changes = stored(instance, digest)
        assert current == original and changes.count("received") == 1
        assert get(port, note + "/log")["row"]["attempts"]["convert"] == 1
        if scenario in ("idle", "restart"):
            assert changes.count("converted") == 1 and "privatetranscript" in str(result["note"])
            assert result["stages"]["describe"]["state"] == "skipped"
        else:
            assert result["reason"] == ("source_changed" if scenario == "changed" else "media_dependency_unavailable")
            assert result["note"] is None and "converted" not in changes
    assert (tmp_path / "trace-2.log").read_text().count("MEDIA_WAITING_FOR_WEIGHTS") == int(scenario == "idle")


def test_text_policy_migrates_only_its_private_policy_and_checks_before_open(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    instance.mkdir()
    path = instance / "models.toml"
    path.write_text(BASE.replace("WEIGHTS", str(instance / "whisper.bin")))
    path.chmod(0o600)
    monkeypatch.setenv(SWITCH, "1")
    monkeypatch.setenv("KOS_MODELS_CONFIG", str(path))
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", TOKEN)
    command = ["migrate", "--instance", str(instance)]
    assert cli.main(command) == 2
    monkeypatch.setenv(model_config.TEXT_POLICY, sha256(path.read_bytes()).hexdigest())
    assert cli.main(command) == 0
    assert (instance / "door.sqlite3").is_file()
    monkeypatch.setattr(cli, "_instance_lock", trap)
    path.write_bytes(path.read_bytes() + b"\n")
    assert cli.main(command) == 6
    assert cli.main(["serve", *command[1:]]) == 6


def test_text_policy_keeps_media_held_even_with_weights(tmp_path, monkeypatch):
    env = config(tmp_path)
    env[model_config.TEXT_POLICY] = sha256(Path(env["KOS_MODELS_CONFIG"]).read_bytes()).hexdigest()
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance, roles=ModelRoles.from_env(env))
    monkeypatch.setattr(service, "_start_docling", trap)
    service.start()
    try:
        with service.changed:
            service.store.receive("unused", A, "media")
            assert service._hold_media()
            (tmp_path / "private-weights").touch()
            assert service._hold_media()
            assert service.store.due(hold_media=True) is None
    finally:
        service.stop()
