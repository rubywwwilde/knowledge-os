"""A failing unit fails alone, attempts are bounded, a dying worker ends its process, a reprocess keeps the note."""

import hashlib
import json
import os
import signal
import sqlite3
import sys
import threading
from contextlib import closing, contextmanager
from time import monotonic, sleep

import pytest

from service_env import clean_environment
from memory_os import cli, door, door_steps
from memory_os.door import Door, DoorError, DoorHooks, Fault, parse_fault
from memory_os.door_store import DATABASE_NAME, MAX_ATTEMPTS, SCHEMA_VERSION, DoorStore
from test_door import Hold, make_source, running
from test_reader import SENTENCE, pdf

TOKEN = "fictional-test-token-01234567890123"


def text_file(root, name, content):
    path = root / name
    path.write_bytes(content.encode())
    return str(path), hashlib.sha256(content.encode()).hexdigest()


def submit_text(door, path, digest):
    return door.submit(path, 0, "submit", format="text", expected_sha256=digest)


def rows(instance, sql, params=()):
    with closing(sqlite3.connect(f"file:{instance / DATABASE_NAME}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return db.execute(sql, params).fetchall()


def events(door_):
    return door_.changes(0, 500, None, "feed")["items"]


@pytest.fixture
def instance(tmp_path):
    path = tmp_path / "instance"
    path.mkdir()
    return path


# --- AC-6: a unit fails alone ------------------------------------------------------------------

@pytest.mark.parametrize("error", [RuntimeError("secret detail"), ValueError("secret detail"), StopIteration(),
                                   sqlite3.OperationalError("secret detail")])
@pytest.mark.parametrize("step", ["convert", "describe"])
def test_an_exception_inside_a_step_fails_its_own_unit_and_the_worker_goes_on(monkeypatch, tmp_path, instance,
                                                                              error, step, caplog):
    caplog.set_level("INFO")
    poisoned, poisoned_digest = text_file(tmp_path, "poisoned.txt", "Poisoned fictional text.\n")
    healthy, healthy_digest = text_file(tmp_path, "healthy.txt", "Healthy fictional text.\n")
    original = getattr(door_steps, step)

    def step_that_raises(item, *args, **kwargs):
        if item["sha256"] == poisoned_digest:
            raise error
        return original(item, *args, **kwargs)

    monkeypatch.setattr(door_steps, step, step_that_raises)
    with running(instance) as service:
        submit_text(service, poisoned, poisoned_digest)
        submit_text(service, healthy, healthy_digest)
        bad = service.get(poisoned_digest, 5, "bad")
        good = service.get(healthy_digest, 5, "good")
        assert good["final"] and good["stages"]["describe"]["state"] == "skipped"
        assert bad["final"]
        if step == "convert":
            assert bad["stages"]["convert"] == {"state": "failed", "at": bad["stages"]["convert"]["at"],
                                                "reason": "attempts_exhausted"}
            assert bad["note"] is None
        else:
            # The base note stays, as for any failed description.
            assert bad["stages"]["convert"]["state"] == "done" and bad["note"] is not None
            assert bad["stages"]["describe"]["state"] == "failed"
            assert bad["stages"]["describe"]["reason"] == "attempts_exhausted"
        assert service.worker_state == {"state": "idle"} and not service.aborted
    stage = "convert" if step == "convert" else "describe"
    failed = [r for r in caplog.records if "[UNIT_FAILED]" in r.getMessage()]
    # SPEC-324: "unexpected" is a reversible failure, so the unit starts three times before it is given up on.
    assert len(failed) == 4   # three failed starts, and the closing failure that gives the unit up
    message = failed[0].getMessage()
    assert f"stage={stage} reason=unexpected error_class={type(error).__name__}" in message
    assert "secret detail" not in caplog.text
    assert "WORK_ABORTED" not in caplog.text


def test_a_take_in_that_raises_ends_as_a_refusal_and_the_worker_takes_the_next_entry(monkeypatch, tmp_path, instance,
                                                                                    caplog):
    caplog.set_level("INFO")
    first, first_digest = text_file(tmp_path, "first.txt", "First fictional text.\n")
    second, second_digest = text_file(tmp_path, "second.txt", "Second fictional text.\n")
    real = door.hash_source
    seen = {}

    def hashing(path, *args, **kwargs):
        # The admission hashes once; only the take-in of the first path raises.
        seen[path] = seen.get(path, 0) + 1
        if path == first and seen[path] == 2:
            raise ValueError("fictional hashing failure")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(door, "hash_source", hashing)
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as service:
        submit_text(service, first, first_digest)
        assert hold.entered.wait(5)
        submit_text(service, second, second_digest)
        hold.released.set()
        with pytest.raises(DoorError) as refusal:
            service.get(first_digest, 5, "refused")
        assert (refusal.value.status, refusal.value.code) == (500, "unexpected")
        assert service.get(second_digest, 5, "taken")["final"]
        assert not service.aborted
    assert "[RECEIPT_REFUSED]" in caplog.text and "error_class=ValueError" in caplog.text


def test_a_receipt_that_cannot_be_stored_ends_as_a_refusal_too(monkeypatch, tmp_path, instance):
    path, digest = text_file(tmp_path, "receipt.txt", "Receipt fictional text.\n")
    other, other_digest = text_file(tmp_path, "other.txt", "Other fictional text.\n")
    real = DoorStore.receive

    def receive(self, source, sha, kind):
        if sha == digest:
            raise sqlite3.OperationalError("fictional failure")
        return real(self, source, sha, kind)

    monkeypatch.setattr(DoorStore, "receive", receive)
    with running(instance) as service:
        submit_text(service, path, digest)
        submit_text(service, other, other_digest)
        with pytest.raises(DoorError, match="unexpected"):
            service.get(digest, 5, "refused")
        assert service.get(other_digest, 5, "ok")["final"]


# --- MEMORY_OS_FAULT ---------------------------------------------------------------------------

def test_fault_setting_has_two_modes_two_steps_and_nothing_else():
    digest = "a" * 64
    assert parse_fault({}) is None and parse_fault({"MEMORY_OS_FAULT": ""}) is None
    assert parse_fault({"MEMORY_OS_FAULT": f"raise:{digest}:convert"}) == Fault(digest, "convert", "raise")
    assert parse_fault({"MEMORY_OS_FAULT": f"exit:{digest}:describe"}) == Fault(digest, "describe", "exit")
    for value in (f"raise:{digest}", f"hang:{digest}:convert", f"raise:{digest}:take", "raise:abc:convert",
                  f"raise:{digest}:convert:x", f"RAISE:{digest}:convert"):
        with pytest.raises(ValueError, match="invalid_fault_config"):
            parse_fault({"MEMORY_OS_FAULT": value})


def test_fault_raise_fails_only_the_named_unit_and_is_announced_at_startup(tmp_path, instance, caplog):
    caplog.set_level("INFO")
    poisoned, poisoned_digest = text_file(tmp_path, "poisoned.txt", "Poisoned fictional text.\n")
    healthy, healthy_digest = text_file(tmp_path, "healthy.txt", "Healthy fictional text.\n")
    fault = Fault(poisoned_digest, "convert", "raise")
    service = Door(instance, fault=fault)
    service.start()
    try:
        submit_text(service, poisoned, poisoned_digest)
        submit_text(service, healthy, healthy_digest)
        assert service.get(poisoned_digest, 5, "bad")["stages"]["convert"]["reason"] == "attempts_exhausted"
        assert service.get(healthy_digest, 5, "good")["stages"]["convert"]["state"] == "done"
    finally:
        service.close()
    armed = [r for r in caplog.records if "[FAULT_ARMED]" in r.getMessage()]
    assert len(armed) == 1 and armed[0].levelname == "ERROR"
    assert f"sha256={poisoned_digest} step=convert mode=raise" in armed[0].getMessage()
    assert "[IMP:10]" in armed[0].getMessage()


def test_invalid_fault_setting_refuses_startup(monkeypatch, instance, capsys):
    for name in [name for name in os.environ if name == "OPENAI_API_KEY" or name.startswith("MEMORY_OS_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", TOKEN)
    monkeypatch.setenv("MEMORY_OS_FAULT", "raise:nothing:convert")
    assert cli.main(["serve", "--instance", str(instance), "--port", "0"]) == 2


# --- AC-7: bounded attempts --------------------------------------------------------------------

def test_a_unit_that_never_finishes_is_given_up_on_the_fourth_start(monkeypatch, tmp_path, instance, caplog):
    caplog.set_level("INFO")
    path, digest = text_file(tmp_path, "killer.txt", "Killer fictional text.\n")
    other, other_digest = text_file(tmp_path, "other.txt", "Other fictional text.\n")
    # Three starts that end without finishing (the process was killed), each with its own unit.
    for attempt in range(MAX_ATTEMPTS):
        hold = Hold()
        with running(instance, DoorHooks(post_start=hold)) as service:
            if attempt == 0:
                submit_text(service, path, digest)
            assert hold.entered.wait(5)
    assert [row["released"] for row in rows(instance, "SELECT released FROM attempts")] == [0, 0, 0]

    def must_not_read(*args, **kwargs):
        raise AssertionError("the source of an exhausted unit is not read")

    monkeypatch.setattr(door_steps, "convert", must_not_read)
    with running(instance) as service:
        reply = service.get(digest, 5, "exhausted")
        assert reply["final"] and reply["stages"]["convert"]["state"] == "failed"
        assert reply["stages"]["convert"]["reason"] == "attempts_exhausted"
        changes = [event["change"] for event in events(service)]
        assert changes.count("step_started") == MAX_ATTEMPTS + 1
        assert changes[-2:] == ["failed", "step_finished"]
        assert events(service)[-2]["reason"] == "attempts_exhausted"
    assert "UNIT_FAILED" in caplog.text and "reason=attempts_exhausted attempt=3" in caplog.text
    assert len(rows(instance, "SELECT unit FROM attempts")) == MAX_ATTEMPTS


def test_attempts_are_counted_per_epoch_and_step(tmp_path, instance):
    path, digest = text_file(tmp_path, "again.txt", "Again fictional text.\n")
    with running(instance) as service:
        submit_text(service, path, digest)
        assert service.get(digest, 5, "first")["final"]
        service.again(digest, 5, "again")
    assert len(rows(instance, "SELECT DISTINCT epoch FROM attempts")) == 2
    assert all(row["n"] <= 2 for row in rows(instance, "SELECT COUNT(*) AS n FROM attempts GROUP BY epoch, step"))


@contextmanager
def serving(instance, monkeypatch, hooks=None):
    """The service as `memory-os serve` runs it, in this process, ended by a real SIGTERM."""
    # `cli.serve` reads this process's own environment: the developer's key and models must not reach it.
    for name in [name for name in os.environ if name == "OPENAI_API_KEY" or name.startswith("MEMORY_OS_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("MEMORY_OS_DOOR_TOKEN", TOKEN)
    result = {}

    def run():
        result["status"] = cli.serve(instance, 0, "serve-operation", hooks=hooks)

    yield run, result


def wait_until(check, label, seconds=20):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        if check():
            return
        sleep(0.02)
    raise AssertionError(label)


def terminate_when(check, label):
    """Send this process SIGTERM from a thread as soon as `check()` holds."""
    def watcher():
        wait_until(check, label)
        os.kill(os.getpid(), signal.SIGTERM)

    thread = threading.Thread(target=watcher, daemon=True)
    thread.start()
    return thread


@pytest.mark.parametrize("kind", ["text", "media"])
def test_a_unit_stopped_by_sigterm_three_times_still_resumes_and_finishes(monkeypatch, tmp_path, instance, kind,
                                                                           capsys):
    if kind == "media":
        path = tmp_path / "recording.wav"
        path.write_bytes(b"RIFF fictional recording bytes")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        path = str(path)
    else:
        path, digest = text_file(tmp_path, "interrupted.txt", "Interrupted fictional text.\n")
    # The item is received and its first unit has started; this setup run is not under test.
    setup = Hold()
    with running(instance, DoorHooks(post_start=setup)) as service:
        if kind == "media":
            service.submit(path, 0, "submit", format="media", expected_sha256=digest)
        else:
            submit_text(service, path, digest)
        assert setup.entered.wait(10)
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute("UPDATE attempts SET released = 1")
    for _ in range(MAX_ATTEMPTS):
        entered = threading.Event()

        def hold(stopping):
            entered.set()
            stopping.wait(10)

        with serving(instance, monkeypatch, DoorHooks(post_start=hold)) as (run, result):
            thread = terminate_when(entered.is_set, "unit started")
            run()
            thread.join()
        assert result["status"] == 0
    assert [row["released"] for row in rows(instance, "SELECT released FROM attempts")] == [1, 1, 1, 1]
    # The fourth start is the unit's fourth, yet it runs: the stops were requested, not failures.
    with serving(instance, monkeypatch) as (run, result):
        thread = terminate_when(lambda: rows(instance, "SELECT convert FROM items WHERE convert != 'waiting'"),
                                "unit finished")
        run()
        thread.join()
    (final,) = rows(instance, "SELECT convert, reason FROM items")
    assert final["convert"] != "waiting"
    assert final["reason"] not in ("attempts_exhausted", "unexpected")


# --- AC-8: a dying worker makes the process exit ------------------------------------------------

WRAPPER = """
import sys
from time import monotonic
from memory_os import door_http, door_store
def finish(self, *args, **kwargs):
    raise RuntimeError("fictional store failure")
door_store.DoorStore.finish = finish
original = door_http.DoorServer.drain
def drain(self):
    # Keep answering for a second, so that a call after the abort can be seen to get 503.
    started = monotonic()
    while monotonic() - started < 1:
        self.handle_request()
    original(self)
door_http.DoorServer.drain = drain
from memory_os.cli import main
raise SystemExit(main(sys.argv[1:]))
"""


def test_an_aborted_worker_ends_the_process_with_status_four(tmp_path, instance):
    import http.client
    import subprocess

    source, digest = make_source(tmp_path)
    process = subprocess.Popen(
        [sys.executable, "-B", "-c", WRAPPER, "serve", "--instance", str(instance), "--port", "0"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        env=clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN),
    )
    try:
        port = json.loads(process.stdout.readline())["url"].rsplit(":", 1)[1]

        def call(method, target, body=None):
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            try:
                connection.request(method, target, body=json.dumps(body) if body else None,
                                   headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
                response = connection.getresponse()
                return response.status, json.load(response)
            finally:
                connection.close()

        assert call("POST", "/v1/notes", {"path": str(source), "wait_seconds": 0})[0] == 200
        waiting = {}
        poll = threading.Thread(target=lambda: waiting.update(reply=call("GET", f"/v1/notes/{digest}?wait_seconds=10")))
        poll.start()
        poll.join(10)
        aborted = monotonic()
        status, body = waiting["reply"]
        # The long poll waiting at the abort returns its current snapshot.
        assert status == 200 and body["final"] is False
        assert call("GET", "/v1/status")[0] == 503
        assert process.wait(timeout=5) == 4
        assert monotonic() - aborted < 2 + 1
        log = process.stderr.read()
        assert "[WORK_ABORTED]" in log and "reason=unexpected error_class=RuntimeError" in log
        assert "[STOPPING]" in log and "[STOPPED]" in log and "status=4" in log
    finally:
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()
        process.stderr.close()
    # The instance lock is released: a new service starts on the same instance.
    follower = Door(instance)
    follower.start()
    follower.close()


# --- AC-9: a full reprocess keeps the current note until the new one is done ---------------------

def test_a_failed_reprocess_keeps_the_earlier_note_and_a_successful_one_replaces_it(tmp_path, instance):
    source, digest = make_source(tmp_path)
    with running(instance) as service:
        first = service.submit(str(source), 5, "submit")
        assert first["final"] and "previous_note" not in first
        base = first["note"]
        source.write_bytes(pdf("Another fictional sentence."))
        failed = service.again(digest, 5, "again")
        assert failed["final"] and failed["stages"]["convert"]["reason"] == "source_changed"
        assert failed["note"] is None
        assert failed["previous_note"] == {"epoch": 0, "note": base}
        assert failed["previous_note"]["note"]["sha256"] == base["sha256"]
        stored = rows(instance, "SELECT previous_note, previous_epoch FROM items")[0]
        # The store also keeps what stood beside the note, for a start that must leave it as it was; no reply shows that.
        kept = json.loads(stored["previous_note"])
        assert kept.pop("beside")["provenance"] and kept == base and stored["previous_epoch"] == 0
        # A second failed reprocess still holds the first good note.
        again = service.again(digest, 5, "again-2")
        assert again["previous_note"]["note"] == base and again["previous_note"]["epoch"] == 0
        source.write_bytes(pdf(SENTENCE))
        recovered = service.again(digest, 5, "again-3")
        assert recovered["final"] and recovered["note"] is not None
        assert "previous_note" not in recovered
        stored = rows(instance, "SELECT previous_note, previous_epoch FROM items")[0]
        assert stored["previous_note"] is None and stored["previous_epoch"] is None


def test_the_reply_carries_previous_note_while_the_new_epoch_waits(tmp_path, instance):
    source, digest = make_source(tmp_path)
    hold = Hold()
    with running(instance, DoorHooks(post_start=hold)) as service:
        first = service.submit(str(source), 0, "submit")
        assert hold.entered.wait(5)
        hold.released.set()
        base = service.get(digest, 5, "final")["note"]
        again_hold = Hold()
        service.hooks = DoorHooks(post_start=again_hold)
        service.again(digest, 0, "again")
        assert again_hold.entered.wait(5)
        waiting = service.get(digest, 0, "waiting")
        assert waiting["note"] is None and waiting["previous_note"]["note"] == base
        again_hold.released.set()
        assert "previous_note" not in service.get(digest, 5, "done")
        assert first["note"] is None


def test_schema_four_instances_open_as_six_and_keep_every_row(tmp_path, instance):
    path, digest = text_file(tmp_path, "old.txt", "Old fictional text.\n")
    with running(instance) as service:
        submit_text(service, path, digest)
        before = service.get(digest, 5, "before")
        history = events(service)
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute("DROP TABLE attempts")
        db.execute("ALTER TABLE items DROP COLUMN previous_note")
        db.execute("ALTER TABLE items DROP COLUMN previous_epoch")
        db.execute("PRAGMA user_version = 4")
    with running(instance) as service:
        assert service.status("status")["schema_version"] == SCHEMA_VERSION
        assert service.get(digest, 0, "after") == before
        assert events(service) == history
    assert rows(instance, "PRAGMA user_version")[0][0] == SCHEMA_VERSION


def _schema_five_instance(tmp_path, instance):
    """A schema 5 instance that holds a note and a previous note, as a build before schema 6 left it."""
    path, digest = text_file(tmp_path, "five.txt", "Fictional text \u2014 with a dash.\n")
    with running(instance) as service:
        submit_text(service, path, digest)
        service.get(digest, 5, "done")
    note = {"sha256": "a" * 64, "markdown": "Previous note \u00e9\n"}
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute("UPDATE items SET previous_note = ?, previous_epoch = 0", (json.dumps(note, ensure_ascii=False),))
        # Stale values the migration must overwrite, and the unreleased build's columns, which nothing reads.
        db.execute("UPDATE items SET note_sha256 = 'stale', note_bytes = -1, previous_note_sha256 = 'stale'")
        db.execute("PRAGMA user_version = 5")
        stored = db.execute("SELECT note FROM items").fetchone()[0]
    return digest, json.loads(stored), note


def test_schema_five_instances_gain_the_note_columns_in_one_migration(tmp_path, instance):
    digest, note, previous = _schema_five_instance(tmp_path, instance)
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute("ALTER TABLE items DROP COLUMN note_sha256")
        db.execute("ALTER TABLE items DROP COLUMN note_bytes")
        db.execute("ALTER TABLE items DROP COLUMN previous_note_sha256")
        db.execute("ALTER TABLE items ADD COLUMN note_sha TEXT")
    with closing(DoorStore(instance)) as store:
        row = store.item_light(digest)
        assert row["note_sha256"] == note["sha256"]
        assert row["note_bytes"] == len(note["markdown"].encode("utf-8"))
        assert row["previous_note_sha256"] == previous["sha256"]
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION


def test_the_migration_overwrites_stale_columns_and_leaves_null_where_there_is_no_note(tmp_path, instance):
    digest, note, previous = _schema_five_instance(tmp_path, instance)
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute("INSERT INTO items(item_id, sha256, source, received_at, kind, receipt, stage_at, "
                   "note_sha256, note_bytes, previous_note_sha256) "
                   "VALUES ('00000000-0000-7000-8000-000000000001', ?, 's', 't', 'text', 99, 't', 'x', 7, 'x')",
                   ("b" * 64,))
    with closing(DoorStore(instance)) as store:
        row = store.item_light(digest)
        assert (row["note_sha256"], row["note_bytes"]) == (note["sha256"], len(note["markdown"].encode("utf-8")))
        assert row["previous_note_sha256"] == previous["sha256"]
        empty = store.item_light("b" * 64)
        assert (empty["note_sha256"], empty["note_bytes"], empty["previous_note_sha256"]) == (None, None, None)


def test_a_schema_six_instance_is_not_changed_by_opening_it(tmp_path, instance):
    digest, note, _ = _schema_five_instance(tmp_path, instance)
    with closing(DoorStore(instance)) as store:
        assert store.db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION
        store.db.execute("UPDATE items SET note_sha256 = 'kept', note_bytes = 5")
        store.db.commit()
    with closing(DoorStore(instance)) as store:
        row = store.item_light(digest)
        assert (row["note_sha256"], row["note_bytes"]) == ("kept", 5)


def test_a_newer_schema_is_refused(tmp_path, instance):
    _schema_five_instance(tmp_path, instance)
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(ValueError, match="unsupported schema version"):
        DoorStore(instance)
    assert rows(instance, "PRAGMA user_version")[0][0] == SCHEMA_VERSION + 1


def _migration_lines(caplog):
    return [record.getMessage() for record in caplog.records if "[migrate][MIGRATION_" in record.getMessage()]


def test_migrate_brings_a_schema_five_instance_to_six_with_its_events_and_exits_0(tmp_path, instance, caplog):
    digest, note, _ = _schema_five_instance(tmp_path, instance)
    caplog.clear()
    with caplog.at_level("INFO"):
        assert cli.main(["migrate", "--instance", str(instance)]) == 0
    started, finished = _migration_lines(caplog)
    assert "[MIGRATION_STARTED]" in started and "from_version=5" in started and "items=1" in started
    assert "[MIGRATION_FINISHED]" in finished and f"to_version={SCHEMA_VERSION}" in finished and "items=1" in finished and "elapsed_ms=" in finished
    assert rows(instance, "PRAGMA user_version")[0][0] == SCHEMA_VERSION
    assert rows(instance, "SELECT note_sha256 FROM items")[0][0] == note["sha256"]


def test_migrate_on_a_current_instance_says_not_needed_and_exits_0(tmp_path, instance, caplog, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DOOR_TOKEN", raising=False)  # `migrate` needs no token
    _schema_five_instance(tmp_path, instance)
    assert cli.main(["migrate", "--instance", str(instance)]) == 0
    caplog.clear()
    with caplog.at_level("INFO"):
        assert cli.main(["migrate", "--instance", str(instance)]) == 0
    (line,) = _migration_lines(caplog)
    assert "[MIGRATION_NOT_NEEDED]" in line and f"version={SCHEMA_VERSION}" in line


def test_migrate_exits_3_when_the_instance_is_in_use_and_5_when_the_migration_fails(tmp_path, instance, caplog):
    _schema_five_instance(tmp_path, instance)
    lock = cli._instance_lock(instance)
    try:
        assert cli.main(["migrate", "--instance", str(instance)]) == 3
    finally:
        os.close(lock)
    assert rows(instance, "PRAGMA user_version")[0][0] == 5
    with closing(sqlite3.connect(instance / DATABASE_NAME)) as db, db:
        db.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    caplog.clear()
    with caplog.at_level("INFO"):
        assert cli.main(["migrate", "--instance", str(instance)]) == 5
    # A store newer than the code is refused before a migration starts: only the failure is logged.
    assert len(_migration_lines(caplog)) == 1
    failed = [line for line in _migration_lines(caplog) if "[MIGRATION_FAILED]" in line]
    assert len(failed) == 1 and "reason=unsupported_schema" in failed[0] and "error_class=ValueError" in failed[0]
    assert rows(instance, "PRAGMA user_version")[0][0] == SCHEMA_VERSION + 1


def test_a_failing_migration_rolls_back_and_the_next_start_repeats_it(tmp_path, instance, caplog, monkeypatch):
    digest, note, _ = _schema_five_instance(tmp_path, instance)
    original = DoorStore._migrate_to_6

    def broken(self):
        self.db.executescript("BEGIN; UPDATE items SET note_sha256 = 'half', note_bytes = 1;")
        raise RuntimeError("interrupted")

    monkeypatch.setattr(DoorStore, "_migrate_to_6", broken)
    caplog.clear()
    with caplog.at_level("INFO"):
        assert cli.main(["migrate", "--instance", str(instance)]) == 5
    assert any("reason=migration_failed" in line and "error_class=RuntimeError" in line for line in _migration_lines(caplog))
    assert rows(instance, "PRAGMA user_version")[0][0] == 5
    monkeypatch.setattr(DoorStore, "_migrate_to_6", original)
    assert cli.main(["migrate", "--instance", str(instance)]) == 0
    assert rows(instance, "PRAGMA user_version")[0][0] == SCHEMA_VERSION
    assert rows(instance, "SELECT note_sha256 FROM items")[0][0] == note["sha256"]


def test_serve_migrates_a_store_with_the_same_events(tmp_path, instance, caplog):
    _schema_five_instance(tmp_path, instance)
    caplog.clear()
    with caplog.at_level("INFO"), running(instance):
        pass
    lines = _migration_lines(caplog)
    assert [("STARTED" in line, "FINISHED" in line) for line in lines] == [(True, False), (False, True)]


def test_a_describe_only_restart_of_a_missing_item_is_dropped_not_raised(tmp_path, instance):
    with closing(DoorStore(instance)) as store:
        assert store.reopen_for_description("00000000-0000-7000-8000-000000000000") is None
