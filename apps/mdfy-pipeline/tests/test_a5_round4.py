"""SPEC-324, Amendment 1, C1: the container check and the start's sweep of leftovers share one Docker endpoint, and the sweep is not lost
when Docker is down at the start."""

import threading
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

from conftest import REAL_SWEEP_LEFTOVERS
from memory_os import dependencies, harness_worker
from memory_os.door import Door
from memory_os.model_roles import ModelRoles
from test_a5_dependencies import LOCAL, arrange, db, describing, done, instance, submit, text_file, wait_for  # noqa: F401

FAKE_DOCKER = """#!/bin/sh
echo "$DOCKER_HOST|$*" >> "$CALLS"
case "$1 $2" in
  "context inspect") sleep 0.3; echo '[{"Endpoints":{"docker":{"Host":"unix:///fictional.sock"}}}]'; exit 0 ;;
esac
if [ ! -f "$UPFLAG" ]; then
  case "$1" in
    version) exit 1 ;;
    *) echo "[]"; exit 1 ;;               # the real client prints [] and exits 1 for an unreachable daemon too
  esac
fi
case "$1 $2" in
  "image inspect") echo '[{"Id":"IMAGE","Os":"linux","Architecture":"arm64"}]' ;;
  "ps --all") [ -f "$LISTFAILS" ] && exit 1; printf '%s\\n' "$CONTAINERS" ;;
  "volume ls") [ -f "$LISTFAILS" ] && exit 1; printf '%s\\n' "$VOLUMES" ;;
  "version "*) echo 28.0.0 ;;
esac
exit 0
""".replace("IMAGE", harness_worker.IMAGE)
OLD = "0123456789abcdef"


def test_the_check_never_shows_a_reader_a_cleared_endpoint_while_it_looks(monkeypatch):
    seen = []
    inside, go = threading.Event(), threading.Event()

    def verify():
        inside.set()
        go.wait(5)
        return "unix:///new.sock"

    monkeypatch.setattr(harness_worker, "_verify_sandbox", verify)
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", "unix:///old.sock")
    worker = threading.Thread(target=lambda: harness_worker.sandbox_rechecked(lambda *a, **k: None))
    worker.start()
    assert inside.wait(5)
    seen.append(harness_worker.SANDBOX_ENDPOINT)          # a reader that does not take the lock (a running start)
    go.set()
    worker.join(5)
    assert seen == ["unix:///old.sock"] and harness_worker.SANDBOX_ENDPOINT == "unix:///new.sock"


def test_a_refusal_clears_the_endpoint_and_is_not_kept(monkeypatch):
    def refuse():
        raise harness_worker.SandboxRefused("docker_unavailable")

    monkeypatch.setattr(harness_worker, "_verify_sandbox", refuse)
    with pytest.raises(harness_worker.SandboxRefused):
        harness_worker.sandbox_rechecked(lambda *a, **k: None)
    assert harness_worker.SANDBOX_ENDPOINT is None


@pytest.fixture
def docker(monkeypatch, tmp_path):
    """A `docker` program on the PATH, as the real client behaves: the real `_docker`, the real container check, the real sweep."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "docker"
    fake.write_text(FAKE_DOCKER)
    fake.chmod(0o755)
    calls = tmp_path / "calls"
    calls.write_text("")
    up = tmp_path / "up"
    up.write_text("")
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin")
    monkeypatch.delenv("DOCKER_HOST", raising=False)
    monkeypatch.setenv("CALLS", str(calls))
    monkeypatch.setenv("UPFLAG", str(up))
    monkeypatch.setenv("LISTFAILS", str(tmp_path / "list-fails"))
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    monkeypatch.setenv("CONTAINERS", f"mdfy-harness-{OLD}-broker\t{OLD}\nsomeone-else\t{OLD}")
    monkeypatch.setenv("VOLUMES", f"mdfy-harness-{OLD}-input\t{OLD}")
    monkeypatch.setattr(harness_worker, "sweep_leftovers", REAL_SWEEP_LEFTOVERS)
    monkeypatch.setattr(harness_worker, "SANDBOX_ENDPOINT", None)
    monkeypatch.setattr(harness_worker, "SANDBOX_TIMEOUT", 5)
    import shutil
    import threading
    real_which, seen = shutil.which, {"sweep": 0}

    def which(name, *args, **kwargs):
        # The PATH lookup of the sweep that follows its own look at Docker is slow: the check of the container runs meanwhile.
        if threading.current_thread().name == "harness-leftovers":
            seen["sweep"] += 1
            if seen["sweep"] == 2:
                sleep(0.15)
        return real_which(name, *args, **kwargs)

    monkeypatch.setattr(shutil, "which", which)
    return SimpleNamespace(calls=calls, up=up, fails=tmp_path / "list-fails")


def sent(stand):
    return [line.split("|", 1)[1] for line in stand.calls.read_text().splitlines()]


def removed(stand):
    return [line for line in sent(stand) if line.startswith(("rm ", "volume rm "))]


def listed(stand):
    return [line for line in sent(stand) if line.startswith(("ps ", "volume ls"))]


def waiting_description(instance):
    """A file whose conversion ended in an earlier process and whose description waits: the check runs at the start, with the sweep."""
    from memory_os.door_store import DoorStore

    store = DoorStore(instance)
    try:
        _, item_id, _, _ = store.receive("fictional.txt", "7" * 64, "text")
        item = store.item(item_id)
        store.finish(item, "u7", "done", None, "text", {"sha256": "n" * 64, "markdown": "# x\n"}, 1, describe_due=True,
                     provenance={"note_sha256": "n" * 64, "epoch": item["epoch"]})
    finally:
        store.close()


def real_container_row(monkeypatch):
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [dependencies.container_row(True)])


def start_door(instance):
    door = Door(instance, roles=ModelRoles(harness_recipients=LOCAL))
    door.start()
    return door


GONE = [f"rm --force mdfy-harness-{OLD}-broker", f"volume rm --force mdfy-harness-{OLD}-input"]


def test_a_restart_with_work_waiting_removes_the_leftovers_of_the_earlier_start(monkeypatch, docker, instance):
    real_container_row(monkeypatch)
    describing(monkeypatch, lambda item, n: done())
    waiting_description(instance)
    door = start_door(instance)
    try:
        wait_for(lambda: len(removed(docker)) == 2, 10)
    finally:
        door.close()
    assert removed(docker) == GONE
    assert all("label=knowledge-os.harness.instance=" in line for line in listed(docker))      # only this instance's, by the label


def test_docker_down_at_the_start_and_then_up_sweeps_once_it_is_back(monkeypatch, docker, instance, tmp_path):
    docker.up.unlink()                                  # the daemon does not answer
    real_container_row(monkeypatch)
    describing(monkeypatch, lambda item, n: done())
    monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "500")
    waiting_description(instance)
    door = start_door(instance)
    try:
        sleep(1.5)
        assert removed(docker) == []                    # Docker is down: nothing is touched
        docker.up.write_text("")
        wait_for(lambda: len(removed(docker)) == 2, 15)
    finally:
        door.close()
    assert removed(docker) == GONE


def test_a_sweep_whose_listing_failed_is_repeated_at_the_next_passed_check_of_the_container(monkeypatch, docker, instance):
    docker.fails.write_text("")                         # Docker answers the check and fails both listings
    real_container_row(monkeypatch)
    describing(monkeypatch, lambda item, n: done())
    monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "500")
    waiting_description(instance)
    door = start_door(instance)
    try:
        wait_for(lambda: len(listed(docker)) >= 1, 10)
        sleep(0.5)
        assert removed(docker) == []
        docker.fails.unlink()
        with door.changed:                              # the next passed check: a description fails for a reason of the dependency
            door._apply_checks([(door._rows[0], dependencies.UP, "test")])
        wait_for(lambda: len(removed(docker)) == 2, 10)
    finally:
        door.close()
    assert removed(docker) == GONE


def test_units_waiting_for_their_turn_in_a_recovery_do_not_say_install_the_image(monkeypatch, instance):
    from collections import deque

    from memory_os.door_health import summary
    from memory_os.door_store import DoorStore
    from test_a5_dependencies import stored_as_c3cb007

    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    waiting = stored_as_c3cb007(instance, "image_missing", marker=1)
    other = stored_as_c3cb007(instance, "image_missing", marker=2)
    door = Door(instance)
    door.store = DoorStore(instance)
    try:
        before = {(g["state"], g["reason"], g["check"]): g["count"] for g in summary(door)["groups"]}
        assert before == {("skipped", "model_not_configured", "image_missing"): 2}
        door._recover_ids = deque([waiting])             # one of the two is taken in the next turn, the other is not in the list
        after = {(g["state"], g["reason"], g["check"]): g["count"] for g in summary(door)["groups"]}
        assert after == {("skipped", "model_not_configured", "image_missing"): 1, ("eligible", "queued", None): 1}
        assert other not in door._recover_ids
    finally:
        door.store.close()
