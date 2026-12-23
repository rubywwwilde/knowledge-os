"""SPEC-327 B4 D4: recordings are held whenever speech weights are configured and unreadable, with no offline policy, and go on by themselves."""

import hashlib
import json
import logging
from time import sleep

from memory_os.door import Door
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from test_kwiz_offline import BASE


def ordinary(tmp_path, text=BASE):
    path = tmp_path / "models.toml"
    path.write_text(text.replace("WEIGHTS", str(tmp_path / "weights-file")))
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}           # no offline switch


def open_door(tmp_path, text=BASE):
    service = Door(tmp_path, roles=ModelRoles.from_env(ordinary(tmp_path, text)))
    service.store = DoorStore(tmp_path, service.service_operation)
    return service


def test_media_is_held_while_the_weights_are_missing_and_goes_on_when_they_come_back(tmp_path, monkeypatch, caplog):
    service = open_door(tmp_path)
    caplog.set_level(logging.INFO)
    now = [1.0]
    monkeypatch.setattr("memory_os.door.monotonic", lambda: now[0])
    try:
        service.store.receive("unused", "a" * 64, "media")
        service.store.receive("unused", "b" * 64, "text")
        with service.changed:
            assert service._hold_media() is True
            assert service.store.due(hold_media=True)["sha256"] == "b" * 64
        assert caplog.text.count("MEDIA_WAITING_FOR_WEIGHTS") == 1
        (tmp_path / "weights-file").touch()
        now[0] += 2
        with service.changed:
            assert service._hold_media() is False
            assert service.store.due(hold_media=False)["sha256"] == "a" * 64
        (tmp_path / "weights-file").unlink()
        now[0] += 2
        with service.changed:
            assert service._hold_media() is True
    finally:
        service.store.close()


def test_no_weights_configured_is_not_a_hold(tmp_path):
    service = open_door(tmp_path, BASE.replace('[providers.asr]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "WEIGHTS"\n[jobs.recognize_speech]\nuse = ["asr"]\n', ""))
    try:
        assert service.roles.whisper is None
        service.store.receive("unused", "a" * 64, "media")
        with service.changed:
            assert service._hold_media() is False
    finally:
        service.store.close()


def rows(caplog, name="speech_weights"):
    return [line for line in caplog.text.splitlines() if "[DEPENDENCY_CHECKED]" in line and f"dependency={name}" in line]


def test_the_register_shows_the_weights_and_follows_the_hold(tmp_path, caplog):
    """D4 (test 11): the state of the hold is the register's row, recorded for the status; a running service, no call of its parts."""
    caplog.set_level(logging.INFO)
    source = tmp_path / "a.wav"
    source.write_bytes(b"RIFF fictional")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance, roles=ModelRoles.from_env(ordinary(tmp_path)))
    service.start()

    def state():
        try:
            return json.loads((instance / "dependencies.json").read_text()).get("speech_weights", {})
        except OSError:
            return {}

    def until(condition):
        for _ in range(400):
            if condition():
                return True
            sleep(0.02)
        return False

    try:
        service.submit(str(source), 0, "submit", format="media", expected_sha256=digest)
        assert until(lambda: state().get("state") == "down") and state()["check"] == "weights_missing"
        assert service._dep["speech_weights"].down and all(row.name != "speech_weights" for row in service._rows)
        assert len(rows(caplog)) == 1                      # one line for an outage, however often the file is looked for
        assert service.lookup([digest], "look")["rows"][0]["stages"]["convert"]["state"] == "waiting"
        (tmp_path / "weights-file").touch()
        assert until(lambda: state().get("state") == "up")
        assert until(lambda: service.lookup([digest], "look")["rows"][0]["stages"]["convert"]["state"] != "waiting")
        assert ["outcome=down" in rows(caplog)[0], "outcome=up" in rows(caplog)[1]] == [True, True]
    finally:
        service.close()


def test_the_register_has_no_row_for_weights_that_are_not_configured(tmp_path):
    from memory_os import dependencies

    configured = ModelRoles.from_env(ordinary(tmp_path))
    assert "speech_weights" in [row.name for row in dependencies.register(configured, {})]
    none = ModelRoles.from_env(ordinary(tmp_path, BASE.replace('[providers.asr]\nprotocol = "whisper-cpp"\nlocality = "local"\nweights = "WEIGHTS"\n[jobs.recognize_speech]\nuse = ["asr"]\n', "")))
    assert "speech_weights" not in [row.name for row in dependencies.register(none, {})]
