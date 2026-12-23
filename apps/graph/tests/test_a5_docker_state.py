"""SPEC-324, Amendment 1, C1: the runtime check asks the daemon when `image inspect` fails. The fake `docker` is a shell script that
behaves like the real client: `image inspect` prints `[]` and exits 1 both for a daemon out of reach and for an absent image."""

import time

import pytest

from kos_graph.harness import runner

FAKE = r'''#!/bin/sh
printf '%s\n' "$*" >> "$FAKE_LOG"
case "$1" in
  version)
    if [ "$FAKE_DAEMON" = "down" ]; then echo "Cannot connect to the Docker daemon" >&2; exit 1; fi
    if [ "$FAKE_DAEMON" = "silent" ]; then exit 0; fi
    echo "27.0.0"; exit 0 ;;
  image)
    case "$FAKE_IMAGE" in
      ok) echo "sha256:abc"; exit 0 ;;
      *) echo '[]'; exit 1 ;;
    esac ;;
esac
exit 0
'''


def fake(tmp_path, monkeypatch, daemon, image):
    docker = tmp_path / "docker"
    docker.write_text(FAKE)
    docker.chmod(0o755)
    monkeypatch.setenv("FAKE_LOG", str(tmp_path / "calls"))
    monkeypatch.setenv("FAKE_DAEMON", daemon)
    monkeypatch.setenv("FAKE_IMAGE", image)
    monkeypatch.setattr(runner, "docker_command", lambda: str(docker))
    return str(docker)


@pytest.mark.parametrize("daemon, image, reason", [
    ("down", "missing", "harness_runtime_unavailable"),
    ("up", "missing", "harness_image_missing"),
])
def test_an_empty_inspect_is_an_outage_or_a_missing_image_by_what_the_daemon_says(tmp_path, monkeypatch, daemon, image, reason):
    fake(tmp_path, monkeypatch, daemon, image)
    with pytest.raises(runner.InfraError) as error:
        runner.check_runtime()
    assert error.value.reason == reason


def test_a_present_image_passes(tmp_path, monkeypatch):
    fake(tmp_path, monkeypatch, "up", "ok")
    runner.check_runtime()


def test_the_daemon_is_ready_only_when_it_prints_a_server_version(tmp_path, monkeypatch):
    docker = fake(tmp_path, monkeypatch, "up", "ok")
    assert runner._daemon_ready(docker, time.monotonic() + 5)
    monkeypatch.setattr(runner, "READY_SECONDS", 0.5)
    for daemon in ("down", "silent"):      # an exit 0 with no server version is no answer
        monkeypatch.setenv("FAKE_DAEMON", daemon)
        assert not runner._daemon_ready(docker, time.monotonic() + 5)


def test_the_image_missing_stops_the_note_runs_like_the_other_infrastructure_codes():
    assert "harness_image_missing" in runner.INFRASTRUCTURE
