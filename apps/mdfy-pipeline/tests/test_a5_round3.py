"""SPEC-324, Amendment 1, C1: a unit held on a dependency of its own (Docling's) is held again, before any start, by every later start of
the service, from a hidden event that names the dependency."""

import dataclasses

import pytest

from memory_os import dependencies, door_steps
from memory_os.door_store import DoorStore
from time import sleep

from test_a5_dependencies import attempts, db, submit, text_file, wait_for
from test_door import running


@pytest.fixture
def instance(tmp_path):
    path = tmp_path / "instance"
    path.mkdir()
    return path


class Docling:
    def __init__(self, up=False):
        self.up, self.calls = up, []

    def row(self, active=True):
        return dataclasses.replace(dependencies.docling_row(), check=lambda trace: dependencies.UP if self.up
                                   else dependencies.Verdict("down", "docling_unavailable"), active=lambda: active)

    def convert(self, item, *a, **k):
        self.calls.append(item["sha256"])
        if not self.up:
            return door_steps.StepResult("failed", "docling_unavailable")
        return door_steps.StepResult("done", None, route="docling", note={"sha256": "0" * 64, "markdown": "x"})


@pytest.fixture
def world(monkeypatch, tmp_path, instance):
    docling = Docling()
    rows = {"active": True, "present": True}
    monkeypatch.setattr(dependencies, "register",
                        lambda roles, environ=None, opener=None: [docling.row(rows["active"])] if rows["present"] else [])
    monkeypatch.setattr(door_steps, "convert", docling.convert)
    path, digest = text_file(tmp_path, "w.txt", "A fictional file for Docling.\n")
    with running(instance) as service:
        submit(service, path, digest)
        wait_for(lambda: len(docling.calls) == 1)
        wait_for(lambda: db(instance, "SELECT COUNT(*) FROM events WHERE change = 'dependency_held'")[0][0] == 1)
    return docling, rows, digest


def test_the_hold_is_recorded_with_the_release_in_one_transaction(monkeypatch, instance, tmp_path):
    store = DoorStore(instance)
    path, digest = text_file(tmp_path, "t.txt", "A fictional transactional file.\n")
    item = store.item(store.receive(path, digest, "text")[1])
    store.started(item, "u1")
    monkeypatch.setattr(store, "_event", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("crash between release and record")))
    with pytest.raises(RuntimeError):
        store.hold_start("convert", item, "u1", "docling_runtime")
    assert [row[0] for row in db(instance, "SELECT released FROM attempts")] == [0]    # neither happened
    store.close()


def test_the_event_stays_out_of_the_changes_feed(world, instance):
    store = DoorStore(instance)
    try:
        assert all(row["change"] != "dependency_held" for row in store.changes(0, 100, None)["items"]) if "items" in store.changes(0, 100, None) else True
        assert "dependency_held" not in str(store.changes(0, 100, None))
    finally:
        store.close()


def test_an_outage_that_ends_while_the_service_is_off_lets_the_file_start_at_once(world, instance):
    docling, _, digest = world
    docling.up = True
    with running(instance) as service:
        assert service.get(digest, 10, "back")["stages"]["convert"]["state"] == "done"
    assert attempts(instance, "convert") == [2, 0]          # the first given back, the second is the one that converted


def test_a_row_that_no_longer_exists_or_is_not_in_use_starts_the_unit_normally(world, instance):
    docling, rows, digest = world
    rows["present"] = False
    docling.up = True
    with running(instance) as service:
        assert service.get(digest, 10, "gone")["stages"]["convert"]["state"] == "done"


def test_retry_now_during_the_outage_starts_the_file_again(world, instance):
    docling, _, digest = world
    store = DoorStore(instance)
    store.restart(store.receive("/x", digest, "text")[1])           # the operator's press: a new event on the item
    store.close()
    with running(instance):
        wait_for(lambda: len(docling.calls) == 2)                   # it is not held by the old record


def test_a_store_written_without_the_record_starts_normally(monkeypatch, instance, tmp_path):
    docling = Docling()
    monkeypatch.setattr(dependencies, "register", lambda roles, environ=None, opener=None: [docling.row()])
    monkeypatch.setattr(door_steps, "convert", docling.convert)
    store = DoorStore(instance)
    path, digest = text_file(tmp_path, "o.txt", "A fictional old file.\n")
    store.receive(path, digest, "text")
    store.close()
    with running(instance):
        wait_for(lambda: len(docling.calls) == 1)                   # nothing recorded: it starts once, and is then held


# ---- R1: a unit that cannot be reopened does not hold the worker --------------------------------------------------------------------------

from contextlib import contextmanager  # noqa: E402

from memory_os.model_roles import ModelRoles  # noqa: E402
from test_a5_dependencies import LOCAL, Outage, arrange, describing, done, stored_as_c3cb007  # noqa: E402


@contextmanager
def recovering(monkeypatch, instance):
    arrange(monkeypatch, Outage(down=False))
    calls = describing(monkeypatch, lambda item, n: done())
    from memory_os.door import Door

    door = Door(instance, roles=ModelRoles(harness_recipients=LOCAL))
    door.start()
    try:
        yield door, calls
    finally:
        door.close()


def stored_without_a_base(instance, marker):
    item_id = stored_as_c3cb007(instance, "image_missing", marker=marker)
    store = DoorStore(instance)
    store.db.execute("UPDATE items SET kind = 'unknown' WHERE item_id = ?", (item_id,))     # `reopen_for_description` refuses it
    store.db.commit()
    store.close()
    return item_id


def test_r1_a_unit_without_a_base_is_passed_over_once_and_new_files_and_the_one_with_a_base_go_on(monkeypatch, instance, tmp_path):
    stored_without_a_base(instance, 1)
    kept = stored_as_c3cb007(instance, "image_missing", marker=2)
    path, digest = text_file(tmp_path, "n.txt", "A fictional new file during the recovery.\n")
    with recovering(monkeypatch, instance) as (door, calls):
        wait_for(lambda: db(instance, "SELECT describe FROM items WHERE item_id = ?", (kept,)) == [("done",)])
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        wait_for(lambda: db(instance, "SELECT describe FROM items WHERE sha256 = ?", (digest,)) == [("done",)], 15)
    with recovering(monkeypatch, instance) as (door, calls):                                   # and after a restart
        path2, digest2 = text_file(tmp_path, "m.txt", "Another fictional file after the restart.\n")
        door.submit(path2, 0, "submit", format="text", expected_sha256=digest2)
        wait_for(lambda: db(instance, "SELECT describe FROM items WHERE sha256 = ?", (digest2,)) == [("done",)], 15)


def test_r1_the_update_pause_stops_the_recovery_too(monkeypatch, instance, tmp_path):
    marker = tmp_path / "pause"
    marker.write_text("x")
    monkeypatch.setenv("MEMORY_OS_PAUSE_FILE", str(marker))
    kept = stored_as_c3cb007(instance, "image_missing", marker=3)
    with recovering(monkeypatch, instance) as (door, calls):
        sleep(0.6)
        assert db(instance, "SELECT describe FROM items WHERE item_id = ?", (kept,)) == [("skipped",)]
        marker.unlink()
        wait_for(lambda: db(instance, "SELECT describe FROM items WHERE item_id = ?", (kept,)) == [("done",)])


def test_r1_retry_now_during_a_long_recovery_is_served_between_batches(monkeypatch, instance, tmp_path):
    for number in range(80):
        stored_without_a_base(instance, 100 + number)
    with recovering(monkeypatch, instance) as (door, calls):
        path, digest = text_file(tmp_path, "r.txt", "A fictional file pressed during the recovery.\n")
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        wait_for(lambda: db(instance, "SELECT describe FROM items WHERE sha256 = ?", (digest,)) == [("done",)], 15)


# ---- R2: one reading of the clock for a turn --------------------------------------------------------------------------------------------

def test_r2_the_three_readings_of_a_turn_share_the_clock_handed_to_them(monkeypatch, instance):
    """A retry time that falls between the reading of what is skipped and the reading of the next wake would be lost: with one `now`, a
    time at or before it is seen by `_not_due_now` as due, and `_next_wake` does not count it as a wake either."""
    from memory_os.door import Door

    arrange(monkeypatch, Outage(down=False))
    door = Door(instance)
    door.start()
    try:
        item_id = DoorStore(instance).receive("/x", "a" * 64, "text")[1]
        item = door.store.item(item_id)
        door._retry_at[item_id] = (item["epoch"], "convert", 1000.0)
        with door.changed:
            assert item_id not in door._not_due_now(1000.0) and door._next_wake(False, True, 1000.0) is None   # exactly due: not skipped
            assert item_id in door._not_due_now(999.0) and door._next_wake(False, True, 999.0) == pytest.approx(1.0)
    finally:
        door.close()


# ---- R4: both orders of the pipe and SIGTERM are a request -------------------------------------------------------------------------------

def test_r4_a_sigterm_that_comes_during_the_drain_after_the_pipe_closed_gives_the_start_back(tmp_path, instance):
    import signal

    from test_a5_round2 import _boot, _gone, _receive, _starts

    bad = _receive(tmp_path, instance, "k.txt", "A fictional unit stopped in the other order.\n")
    process = _boot(tmp_path, instance, bad, slow_drain=True)
    try:
        wait_for(lambda: _starts(instance) == [0], 15)
        process.stdin.close()                      # the pipe closes first: the drain begins
        sleep(1.0)
        assert _starts(instance) == [0] and process.poll() is None     # not yet a request, the drain is on
        process.send_signal(signal.SIGTERM)        # and the order comes during the drain
        wait_for(lambda: _starts(instance) == [1], 10)
    finally:
        _gone(process)
