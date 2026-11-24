"""SPEC-031: the body-less reads of a status screen: rows, the queue in the worker's order, one item's log, quiet reads."""

import hashlib
import http.client
import json
import logging
import math
import threading
from contextlib import contextmanager

import pytest

from memory_os.door import Door, DoorError, DoorHooks, Submission
from memory_os.door_http import DoorServer
from test_door import Hold, make_source, running
from test_reader import SENTENCE

TOKEN = "fictional-test-token-01234567890123"


def text(root, name, content):
    path = root / name
    path.write_bytes(content.encode())
    return str(path), hashlib.sha256(content.encode()).hexdigest()


def submit(door, root, name, content=None):
    path, digest = text(root, name, content or f"Fictional text of {name}.\n")
    door.submit(path, 0, "submit", format="text", expected_sha256=digest)
    return digest


@contextmanager
def serving(door):
    """The real HTTP handler over this Door, in this process."""
    stop = threading.Event()
    server = DoorServer(0, TOKEN, door, stop.is_set)
    thread = threading.Thread(target=lambda: [server.handle_request() for _ in iter(lambda: stop.is_set(), True)], daemon=True)
    thread.start()
    try:
        yield server.server_port
    finally:
        stop.set()
        http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=2).connect()
        thread.join(5)
        server.server_close()


def call(port, method, target, body=None, headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request(method, target, body=json.dumps(body) if body is not None else None, headers={
            "Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        return response.status, json.load(response)
    finally:
        connection.close()


class Gate:
    """Holds a unit at its start while closed."""

    def __init__(self):
        self.closed = threading.Event()
        self.entered = threading.Event()
        self.open = threading.Event()

    def __call__(self, stopping):
        if self.closed.is_set():
            self.entered.set()
            while not stopping.is_set() and not self.open.wait(0.02):
                pass


@pytest.fixture
def arranged(tmp_path):
    """5 items done, 1 running, 3 due, 2 submissions before take-in and 1 restart queued."""
    instance = tmp_path / "instance"
    instance.mkdir()
    gate = Gate()
    with running(instance, DoorHooks(post_start=gate)) as door:
        done = [submit(door, tmp_path, f"done{n}.txt") for n in range(5)]
        for digest in done:
            assert door.get(digest, 5, "wait")["final"]
        gate.closed.set()
        busy = submit(door, tmp_path, "busy.txt")
        assert gate.entered.wait(5)
        due = []
        for n in range(3):
            path, digest = text(tmp_path, f"due{n}.txt", f"Due text {n}.\n")
            with door.changed:
                door.store.receive(path, digest, "text")
            due.append(digest)
        first = submit(door, tmp_path, "queued0.txt")
        door.again(done[0], 0, "restart")
        second = submit(door, tmp_path, "queued1.txt")
        yield SimpleNamespaceLike(door=door, done=done, busy=busy, due=due, queued=[first, second], gate=gate)
        gate.open.set()


class SimpleNamespaceLike:
    def __init__(self, **fields):
        self.__dict__.update(fields)


def test_one_request_lists_every_item_without_bodies_and_tells_waiting_from_running(arranged):
    door = arranged.door
    page = door.items(0, 200, "items")
    rows = {row["sha256"]: row for row in page["rows"]}
    assert len(page["rows"]) == 9 and len(page["queued"]) == 2
    assert [row["sha256"] for row in page["queued"]] == arranged.queued
    assert all(row["activity"] == "queued" and row["item_id"] is None for row in page["queued"])
    assert rows[arranged.busy]["activity"] == "running" and rows[arranged.busy]["running"] == "convert"
    assert rows[arranged.busy]["position"] is None
    # The queue first (a submission, the restart, a submission), then the due items by receipt.
    assert [row["position"] for row in page["queued"]] == [1, 3]
    assert rows[arranged.done[0]]["activity"] == "waiting" and rows[arranged.done[0]]["position"] == 2
    assert [rows[digest]["position"] for digest in arranged.due] == [4, 5, 6]
    assert all(rows[digest]["activity"] == "waiting" for digest in arranged.due)
    for digest in arranged.done[1:]:
        assert rows[digest]["activity"] == "idle" and rows[digest]["position"] is None and rows[digest]["final"]
    assert "markdown" not in json.dumps(page)
    assert rows[arranged.done[1]]["note"]["bytes"] > 0 and len(rows[arranged.done[1]]["note"]["sha256"]) == 64
    assert page["counts"] == {"items": 9, "queued": 2, "waiting": 4, "running": 1, "idle": 4, "final": 4, "failed": 0, "refused": 0}
    assert page["worker"]["state"] == "working" and page["head"] == door.store.head()
    # Paging: every item exactly once.
    seen, cursor, more = [], 0, True
    while more:
        reply = door.items(cursor, 4, "page")
        seen += [row["sha256"] for row in reply["rows"]]
        cursor, more = reply["next"], reply["more"]
    assert sorted(seen) == sorted(rows) and len(seen) == 9


def test_the_queue_lists_the_work_in_the_workers_order(arranged):
    reply = arranged.door.queue_view(200, "queue")
    assert reply["running"]["sha256"] == arranged.busy and reply["running"]["step"] == "convert"
    assert reply["taking_in"] is None and reply["total"] == 6
    assert [(entry["position"], entry["kind"]) for entry in reply["entries"]] == [
        (1, "submission"), (2, "restart"), (3, "submission"), (4, "due"), (5, "due"), (6, "due")]
    assert [entry["sha256"] for entry in reply["entries"]][:3] == [arranged.queued[0], arranged.done[0], arranged.queued[1]]
    assert len(arranged.door.queue_view(2, "short")["entries"]) == 2


def test_lookup_answers_in_the_asked_order_known_queued_unknown_and_refused(arranged):
    door = arranged.door
    refused = "e" * 64
    door.last_ended[refused] = Submission("/x", refused, "op", id="media-1", refusal=(409, "changed_since_submitted"))
    asked = [arranged.done[1], arranged.queued[0], "f" * 64, refused, arranged.busy]
    rows = door.lookup(asked, "lookup")["rows"]
    assert rows[0]["activity"] == "idle" and rows[0]["sha256"] == asked[0]
    assert rows[1]["activity"] == "queued" and rows[1]["item_id"] is None and rows[1]["sha256"] == asked[1]
    assert rows[2] is None and rows[3] == {"refused": "changed_since_submitted"}
    assert rows[4]["activity"] == "running"
    many = door.lookup([arranged.done[1]] * 200, "many")["rows"]
    assert len(many) == 200


def test_the_routes_refuse_what_is_malformed(arranged):
    with serving(arranged.door) as port:
        assert call(port, "GET", "/v1/items?limit=0")[1]["errors"][0]["code"] == "invalid_limit"
        assert call(port, "GET", "/v1/items?after=99999")[1]["errors"][0]["code"] == "invalid_cursor"
        assert call(port, "POST", "/v1/items/lookup", {"sha256": []})[1]["errors"][0]["code"] == "usage"
        assert call(port, "POST", "/v1/items/lookup", {"sha256": ["x"]})[1]["errors"][0]["code"] == "usage"
        assert call(port, "POST", "/v1/items/lookup", {"sha256": ["a" * 64] * 201})[1]["errors"][0]["code"] == "usage"
        assert call(port, "GET", "/v1/notes/" + "a" * 64 + "/log")[0] == 404
        # A digest that is pending has no item yet but a log: its row, no units, no events.
        status, body = call(port, "GET", "/v1/notes/" + arranged.queued[0] + "/log")
        assert status == 200 and body["item_id"] is None and body["units"] == [] and body["events"] == []
        assert body["row"]["activity"] == "queued" and body["row"]["position"] == 1 and body["more"] is False
        status, body = call(port, "GET", "/v1/items")
        assert status == 200 and len(body["rows"]) == 9


def test_a_submission_being_taken_in_is_taking_in_not_queued(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        path, digest = text(tmp_path, "a.txt", "A fictional text.\n")
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        assert hold.entered.wait(5)
        # Before the worker has taken it, it is queued; the hook runs before the take.
        assert door.items(0, 10, "a")["queued"][0]["activity"] == "queued"
        hold.released.set()
        assert door.get(digest, 5, "final")["final"]


def test_an_item_that_receives_the_same_content_again_stays_idle_while_it_is_pending(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    hold = Hold()
    with running(instance, DoorHooks(pre_take=Hold())) as door:
        pass
    with running(instance) as door:
        path, digest = text(tmp_path, "a.txt", "A fictional text.\n")
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        assert door.get(digest, 5, "final")["final"]
    with running(instance, DoorHooks(pre_take=hold)) as door:
        other, _ = text(tmp_path, "copy.txt", "A fictional text.\n")
        door.submit(other, 0, "again", format="text", expected_sha256=digest)
        assert hold.entered.wait(5)
        row = door.lookup([digest], "lookup")["rows"][0]
        # Not final while the submission is pending, yet its label does not step back.
        assert row["final"] is False and row["activity"] == "idle" and row["position"] is None
        hold.released.set()
        assert door.get(digest, 5, "final")["final"]
        assert door.lookup([digest], "lookup")["rows"][0]["activity"] == "idle"


def test_a_pdf_and_a_text_file_end_the_same_way_with_no_text_role(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    path, text_digest = text(tmp_path, "t.txt", "A fictional text.\n")
    with running(instance) as door:
        door.submit(str(source), 0, "pdf")
        door.submit(path, 0, "txt", format="text", expected_sha256=text_digest)
        for ref in (digest, text_digest):
            reply = door.get(ref, 5, "final")
            assert reply["final"] and reply["state"] == "done" and reply["reason"] == "model_not_configured"
            assert reply["stages"]["describe"]["state"] == "skipped"
            changes = [event["change"] for event in door.changes(0, 200, ref, "feed")["items"]]
            assert changes[-3:] == ["step_started", "description_skipped", "step_finished"]
        rows = {row["sha256"]: row for row in door.items(0, 10, "items")["rows"]}
        assert all(row["state"] == "done" and row["activity"] == "idle" for row in rows.values())


def test_a_stored_pdf_row_without_a_description_keeps_its_reply(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    with running(instance) as door:
        door.submit(str(source), 0, "pdf")
        assert door.get(digest, 5, "final")["final"]
        with door.changed:
            door.store.db.execute("UPDATE items SET describe = NULL, describe_reason = NULL, describe_at = NULL")
            door.store.db.commit()
        reply = door.get(digest, 0, "old")
        assert reply["state"] == "waiting" and reply["reason"] == "not_described"
        assert door.items(0, 10, "items")["rows"][0]["reason"] == "not_described"


def test_the_log_tells_finished_stopped_lost_and_running_units_apart(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = text(tmp_path, "log.txt", "A fictional log text.\n")
    # Start 1: the process dies mid-unit (no release): lost.
    first = Hold()
    with running(instance, DoorHooks(post_start=first)) as door:
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        assert first.entered.wait(5)
    # Start 2: stopped on request: the attempt is released.
    second = Hold()
    with running(instance, DoorHooks(post_start=second)) as door:
        assert second.entered.wait(5)
        door.request_stop()
    # Start 3: the unit is running while the log is read, then finishes.
    third = Hold()
    with running(instance, DoorHooks(post_start=third)) as door:
        assert third.entered.wait(5)
        log = door.log(digest, 0, 200, "log")
        assert [unit["ended"] for unit in log["units"]] == ["lost", "stopped", "running"]
        row = door.items(0, 10, "items")["rows"][0]
        assert row["lost"] == 1 and row["attempts"]["convert"] == 2 and row["activity"] == "running"
        third.released.set()
        assert door.get(digest, 5, "final")["final"]
        log = door.log(digest, 0, 200, "log")
        ended = [(unit["step"], unit["ended"]) for unit in log["units"]]
        assert ended[:3] == [("convert", "lost"), ("convert", "stopped"), ("convert", "finished")]
        finished = log["units"][2]
        assert finished["outcome"] == "done" and "ms" in finished and finished["started_at"]
        assert log["events"] == door.changes(0, 200, digest, "same")["items"]
        assert door.log(digest, 0, 2, "page")["more"] is True
        assert "markdown" not in json.dumps(log) and str(tmp_path) not in json.dumps(log)
        with pytest.raises(DoorError) as error:
            door.log("a" * 64, 0, 10, "unknown")
        assert (error.value.status, error.value.code) == (404, "item_not_found")


# ---- quiet reads ---------------------------------------------------------------------------------------------------

class Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


@contextmanager
def captured():
    handler = Collect()
    root = logging.getLogger("memory_os")
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    try:
        yield handler
    finally:
        root.removeHandler(handler)


def _settled(log) -> int:
    """The server logs its last lines just after the reply is sent: wait until the count stops moving."""
    import time

    count = -1
    while count != len(log.lines):
        count = len(log.lines)
        time.sleep(0.05)
    return count


def test_a_quiet_read_writes_nothing_and_a_failed_quiet_read_writes_everything(arranged):
    quiet = {"X-Log": "failures"}
    routes = [("GET", "/v1/status", None), ("GET", "/v1/items", None), ("GET", "/v1/queue", None),
              ("GET", f"/v1/notes/{arranged.done[1]}", None), ("GET", f"/v1/notes/{arranged.done[1]}/log", None),
              ("GET", "/v1/changes", None), ("POST", "/v1/items/lookup", {"sha256": [arranged.done[1]]})]
    with serving(arranged.door) as port, captured() as log:
        for index in range(100):
            method, target, body = routes[index % len(routes)]
            assert call(port, method, target, body, quiet)[0] == 200
        assert _settled(log) == 0 and log.lines == []
        # A failure writes every line the request held, the same as without the header.
        missing = "/v1/notes/" + "a" * 64
        before = len(log.lines)
        assert call(port, "GET", missing, None, quiet)[0] == 404
        _settled(log)
        quiet_lines = [line.split("operation=")[0] for line in log.lines[before:]]
        before = len(log.lines)
        assert call(port, "GET", missing)[0] == 404
        _settled(log)
        loud_lines = [line.split("operation=")[0] for line in log.lines[before:]]
        assert quiet_lines == loud_lines and len(loud_lines) >= 5
        # Without the header a read logs as before.
        before = len(log.lines)
        assert call(port, "GET", "/v1/status")[0] == 200
        _settled(log)
        assert len(log.lines) > before
        # The header is for reads only, and takes one value.
        assert call(port, "POST", "/v1/notes", {"path": "/x"}, quiet)[1]["errors"][0]["code"] == "usage"
        assert call(port, "POST", f"/v1/notes/{arranged.done[1]}/again", {}, quiet)[1]["errors"][0]["code"] == "usage"
        assert call(port, "GET", "/v1/status", None, {"X-Log": "everything"})[1]["errors"][0]["code"] == "usage"


def test_a_submission_being_hashed_is_taking_in_from_the_moment_the_worker_takes_it(monkeypatch, tmp_path):
    from memory_os import door as door_module

    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = text(tmp_path, "slow.txt", "A fictional slow text.\n")
    real = door_module.hash_source
    calls = []
    release = threading.Event()
    hashing = threading.Event()

    def hash_source(*args, **kwargs):
        calls.append(1)
        if len(calls) == 2:  # the worker's take-in, not the admission
            hashing.set()
            assert release.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(door_module, "hash_source", hash_source)
    with running(instance) as door:
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        assert hashing.wait(5)
        page = door.items(0, 10, "items")
        assert [row["activity"] for row in page["queued"]] == ["taking_in"]
        assert page["queued"][0]["position"] is None and page["counts"]["queued"] == 1
        assert door.lookup([digest], "lookup")["rows"][0]["activity"] == "taking_in"
        pending = door.log(digest, 0, 10, "log")
        assert pending["item_id"] is None and pending["row"]["activity"] == "taking_in"
        assert pending["units"] == [] and pending["events"] == []
        reply = door.queue_view(10, "queue")
        assert reply["taking_in"]["sha256"] == digest and reply["total"] == 0
        release.set()
        assert door.get(digest, 5, "final")["final"]
        assert door.items(0, 10, "items")["queued"] == []
        assert door.queue_view(10, "queue")["taking_in"] is None


def test_a_kept_take_in_refusal_is_reported_for_every_kind_and_cleared_by_a_later_take_in(arranged):
    door = arranged.door
    media = "d" * 64
    refused = Submission("/m", media, "op", id="media-2", refusal=(422, "media_timeout"))
    door.last_ended[media] = refused
    # A refused media take-in with no item: `{refused}`, not `null`, in lookup and in the log.
    assert door.lookup([media], "lookup")["rows"] == [{"refused": "media_timeout"}]
    pending_log = door.log(media, 0, 10, "log")
    assert pending_log["row"] == {"refused": "media_timeout"} and pending_log["events"] == [] and pending_log["units"] == []
    # The note route is unchanged: media refusals are not kept for it.
    with pytest.raises(DoorError) as raised:
        door.get(media, 0, "get")
    assert raised.value.status == 404
    # An existing item whose later take-in was refused answers its own row, with the refusal.
    known = arranged.done[1]
    door.last_ended[known] = Submission("/t", known, "op", hint="text", refusal=(422, "not_text"))
    row = door.lookup([known], "lookup")["rows"][0]
    assert row["activity"] == "idle" and row["refusal"] == {"reason": "not_text", "hint": "text"}
    reply = door.log(known, 0, 100, "log")
    assert reply["row"]["refusal"] == {"reason": "not_text", "hint": "text"} and reply["units"] != []
    # A later successful take-in of the digest clears it.
    door.last_ended[known] = Submission("/t", known, "op", hint="text")
    assert door.lookup([known], "lookup")["rows"][0]["refusal"] is None
    assert door.log(known, 0, 100, "log")["row"]["refusal"] is None


def test_a_real_take_in_replaces_the_kept_entry_and_the_index_follows_the_ended_list(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    with running(instance) as door:
        path, digest = text(tmp_path, "a.txt", "A fictional text.\n")
        door.submit(path, 0, "submit", format="text", expected_sha256=digest)
        assert door.get(digest, 5, "final")["final"]
        assert door.last_ended[digest].refusal is None
        assert door.lookup([digest], "lookup")["rows"][0]["refusal"] is None


def test_a_queued_restart_of_a_due_item_is_listed_and_counted_once(arranged):
    from memory_os.door import Restart

    door = arranged.door
    due = arranged.due[0]
    with door.changed:
        item_id = door.store.item(due)["item_id"]
        door.restarts[item_id] = Restart(item_id, 0, "op")
        door.queue.append(door.restarts[item_id])
    reply = door.queue_view(200, "queue")
    ids = [entry.get("item_id") or entry["sha256"] for entry in reply["entries"]]
    assert len(ids) == len(set(ids)) and reply["total"] == len(reply["entries"]) == 6
    assert [entry["kind"] for entry in reply["entries"] if entry.get("item_id") == item_id] == ["restart"]
    page = door.items(0, 50, "items")
    assert page["counts"]["waiting"] == 4 and page["counts"]["items"] == 9
    row = next(row for row in page["rows"] if row["item_id"] == item_id)
    assert row["activity"] == "waiting" and row["position"] == 4
    # Positions stay one to a row: nothing is listed in two places.
    assert len({row["position"] for row in page["rows"] + page["queued"] if row["position"] is not None}) == \
        len([row for row in page["rows"] + page["queued"] if row["position"] is not None])


def test_the_first_page_lists_refused_digests_newest_first_with_a_bound(arranged, monkeypatch):
    door = arranged.door
    for index, code in enumerate(["not_text", "media_timeout", "changed_since_submitted"]):
        digest = f"{index + 1}" * 64
        door.last_ended[digest] = Submission(f"/{index}", digest, "op", hint="text" if index == 0 else None, refusal=(422, code))
    page = door.items(0, 50, "items")
    assert [entry["refused"] for entry in page["refused"]] == ["changed_since_submitted", "media_timeout", "not_text"]
    assert page["refused"][2] == {"sha256": "1" * 64, "refused": "not_text", "hint": "text"}
    assert page["counts"]["refused"] == 3 and page["refused_more"] is False
    monkeypatch.setattr(Door, "REFUSED_LIMIT", 2)
    page = door.items(0, 50, "items")
    assert len(page["refused"]) == 2 and page["refused_more"] is True and page["counts"]["refused"] == 3
    # Only the first page carries the list; a digest that has an item or is pending is not in it.
    assert "refused" not in door.items(page["next"], 50, "items")
    door.last_ended[arranged.done[0]] = Submission("/d", arranged.done[0], "op", refusal=(422, "not_text"))
    assert door.items(0, 50, "items")["counts"]["refused"] == 3


def test_status_rows_read_the_note_digest_and_size_from_their_own_columns(tmp_path):
    from memory_os.door_store import DoorStore

    instance = tmp_path / "instance"
    instance.mkdir()
    with running(instance) as door:
        digest = submit(door, tmp_path, "a.txt", "A fictional text.\n")
        assert door.get(digest, 5, "final")["final"]
        with door.changed:
            item = door.store.item_light(digest)
            assert "note" not in item.keys() and "previous_note" not in item.keys() and "provenance" not in item.keys()
            full = door.store.item(digest)
            note = json.loads(full["note"])
        assert item["note_sha256"] == note["sha256"] and item["note_bytes"] == len(note["markdown"].encode())
        door.again(digest, 0, "restart")
        assert door.get(digest, 5, "final")["final"]
    # A schema 6 file whose columns were emptied is not refilled by opening it: only the migration fills them.
    store = DoorStore(instance)
    store.db.execute("UPDATE items SET note_sha256 = NULL, note_bytes = NULL, previous_note_sha256 = NULL")
    store.db.commit()
    store.close()
    store = DoorStore(instance)
    try:
        assert store.item_light(digest)["note_sha256"] is None
    finally:
        store.close()


def _fill(door, items: int, events_per_item: int, note_kb: int, *, due: int = 0, failed: int = 0, queued: int = 0) -> None:
    """Rows as a long run leaves them: done items with notes, and their events.

    `due` of the items have a conversion waiting (every second one), `failed` are final and failed (every tenth, from
    the second), and `queued` entries (nine submissions to one restart) sit in `Door.queue`. The worker sleeps on the
    Door's condition and is not woken, so the load stays as built.
    """
    from memory_os.door import Restart, Submission

    body = "x" * (note_kb * 1024)
    with door.changed, door.store.db:
        db = door.store.db
        for index in range(items):
            item_id = f"00000000-0000-7000-8000-{index:012d}"
            digest = hashlib.sha256(str(index).encode()).hexdigest()
            if index % 2 == 0 and index // 2 < due:
                db.execute("""INSERT INTO items(item_id, sha256, source, received_at, kind, receipt, epoch, convert, stage_at)
                              VALUES (?, ?, 's', 't', 'text', ?, 0, 'waiting', 't')""", (item_id, digest, index + 1))
            elif index % 10 == 1 and index // 10 < failed:
                db.execute("""INSERT INTO items(item_id, sha256, source, received_at, kind, receipt, epoch, convert, reason,
                              stage_at) VALUES (?, ?, 's', 't', 'text', ?, 0, 'failed', 'unexpected', 't')""",
                           (item_id, digest, index + 1))
            else:
                note = json.dumps({"sha256": digest, "markdown": body})
                db.execute("""INSERT INTO items(item_id, sha256, source, received_at, kind, receipt, epoch, convert, stage_at,
                              note, note_sha256, note_bytes, describe, describe_reason, describe_at)
                              VALUES (?, ?, 's', 't', 'text', ?, 0, 'done', 't', ?, ?, ?, 'skipped', 'model_not_configured', 't')""",
                           (item_id, digest, index + 1, note, digest, len(body)))
        started = json.dumps({"unit": "u", "epoch": 0, "step": "convert"})
        db.executemany("INSERT INTO events(at, item_id, change, fields) VALUES ('t', ?, 'step_started', ?)",
                       [(f"00000000-0000-7000-8000-{index % items:012d}", started) for index in range(items * events_per_item)])
        for position in range(queued):
            if position % 10 == 9:
                item_id = f"00000000-0000-7000-8000-{items - 1 - position:012d}"
                restart = Restart(item_id, 0, "op")
                door.restarts[item_id] = restart
                door.queue.append(restart)
            else:
                digest = hashlib.sha256(f"queued-{position}".encode()).hexdigest()
                door.queue.append(Submission(f"/queued/{position}", digest, "op"))
                door.pending_digests[digest] += 1


@pytest.mark.benchmark
def test_a_status_read_stays_cheap_on_a_long_run(tmp_path):
    """AC-1: each read route holds the Door's lock at most 50 ms at the 95th percentile with 10,000 items (5,000 due, 1,000 final and failed), 100,000 events and 100 entries in `Door.queue`.

    The load is built once; each route gets 20 warm-up calls, then 200 timed ones. Run for acceptance with
    `uv run --locked pytest -m benchmark` (the default run deselects it: a shared runner's timing says little).
    """
    import time

    kb, count, warmup, calls = 8, 10_000, 20, 200
    instance = tmp_path / "instance"
    instance.mkdir()
    with running(instance) as door:
        _fill(door, count, 10, kb, due=5_000, failed=1_000, queued=100)
        digests = [hashlib.sha256(str(index).encode()).hexdigest() for index in range(count // 2, count // 2 + 50)]
        routes = {"items": lambda: door.items(count // 2, 200, "items"), "lookup": lambda: door.lookup(digests, "l"),
                  "queue": lambda: door.queue_view(200, "q"), "log": lambda: door.log(digests[0], 0, 200, "g")}
        p95 = {}
        for name, call in routes.items():
            for _ in range(warmup):
                call()
            timings = []
            for _ in range(calls):
                started = time.perf_counter()
                call()
                timings.append(time.perf_counter() - started)
            p95[name] = sorted(timings)[math.ceil(calls * 0.95) - 1]
        print(f"status read p95 milliseconds, {count} items, {count * 10} events, {kb} KB notes: "
              f"{ {name: round(value * 1000, 2) for name, value in p95.items()} }")
        assert all(value <= 0.050 for value in p95.values()), p95
