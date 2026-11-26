"""Independent synthetic process probe for SPEC-002, with no service imports."""

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import select
import signal
import sqlite3
import subprocess
import sys
from time import monotonic
from urllib.parse import urlsplit
from uuid import UUID

import yaml

from service_env import clean_environment


ROOT = Path(__file__).resolve().parents[1]
TOKEN = secrets.token_hex(32)
ENV = clean_environment(MEMORY_OS_DOOR_TOKEN=TOKEN, PYTHONDONTWRITEBYTECODE="1")
CLI = ("uv", "run", "--locked", "memory-os", "serve")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def fixture(directory, name):
    sentence = f"Fictional PDF fixture {name}."
    command = f"BT /F1 12 Tf 40 120 Td ({sentence}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(command)} >>\nstream\n".encode() + command + b"\nendstream",
    ]
    content = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(content))
        content.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(content)
    content.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        content.extend(f"{offset:010d} 00000 n \n".encode())
    content.extend(f"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    path = directory / name
    path.write_bytes(content)
    return path, sha(content), sentence


def line(stream, timeout=12):
    assert select.select([stream], [], [], timeout)[0], "Process pipe timed out"
    value = stream.readline()
    assert value, "Process pipe closed"
    return json.loads(value)


class Server:
    def __init__(self, process, ready, control, events):
        self.process = process
        self.ready = ready
        url = urlsplit(ready["url"])
        assert url.scheme == "http" and url.hostname == "127.0.0.1" and url.port
        self.port = url.port
        self.control = control
        self.events = events

    def receive(self, boundary):
        while line(self.events)["boundary"] != boundary:
            pass

    def release(self, boundary):
        self.control.write(f"release {boundary}\n".encode())

    def call(self, method, route, data=None, *, status=200, code=None, headers=None):
        if headers is None:
            headers = {"Authorization": f"Bearer {TOKEN}"}
        if data is not None:
            headers = {**headers, "Content-Type": "application/json"}
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=22)) as connection:
            connection.request(method, route, None if data is None else json.dumps(data), headers)
            response = connection.getresponse()
            body = json.loads(response.read())
            assert response.status == status, (method, route, response.status, body)
            assert UUID(body["operation"]).version == 7
            assert response.getheader("X-Operation-Id") == body["operation"]
            if code:
                assert body["result"] is None and body["errors"][0]["code"] == code, body
            return body

    def submit(self, source, wait=0):
        return self.call("POST", "/v1/notes", {"path": str(source), "wait_seconds": wait})

    def get(self, ref, wait=0, **kwargs):
        return self.call("GET", f"/v1/notes/{ref}?wait_seconds={wait}", **kwargs)

    def again(self, ref, wait=0):
        return self.call("POST", f"/v1/notes/{ref}/again", {"wait_seconds": wait})

    def feed(self, after=0, limit=200, item=None):
        route = f"/v1/changes?after_event={after}&limit={limit}"
        return self.call("GET", route + (f"&item={item}" if item else ""))


def write_profile(instance, database):
    permitted = (database, database + "-journal")
    clauses = " ".join(f"(literal {json.dumps(str(instance / name))})" for name in permitted)
    return f"(version 1) (allow default) (deny file-write*) (allow file-write* {clauses})"


@contextmanager
def service(instance, evidence, label, *, holds=(), database=None, controlled=True):
    instance.mkdir(exist_ok=True)
    endpoint = ("--instance", str(instance))
    pass_fds = ()
    control = events = None
    if controlled:
        control_in, control_out = os.pipe()
        event_in, event_out = os.pipe()
        control = os.fdopen(control_out, "wb", buffering=0)
        events = os.fdopen(event_in, "rb", buffering=0)
        pass_fds = (control_in, event_out)
        command = (
            sys.executable, "-B", str(Path(__file__).resolve()), "--trace-sql-in-child", *endpoint,
            "--control-fd", str(control_in), "--events-fd", str(event_out),
            *(arg for boundary in holds for arg in ("--hold", boundary)),
        )
    else:
        command = (*CLI, *endpoint)
    if database:
        command = ("sandbox-exec", "-p", write_profile(instance, database), *command)
    with (evidence / f"{label}.log").open("wb") as log:
        process = subprocess.Popen(
            command, cwd=ROOT, env=ENV, stdout=subprocess.PIPE,
            stderr=log, pass_fds=pass_fds, bufsize=0,
        )
        for descriptor in pass_fds:
            os.close(descriptor)
        try:
            ready = line(process.stdout)
            assert ready["ready"] is True and ready["contract"] == "memory-os-door/2"
            assert ready["pid"] > 0
            yield Server(process, ready, control, events)
        finally:
            if process.poll() is None:
                os.kill(ready["pid"], signal.SIGKILL) if "ready" in locals() else process.kill()
                process.wait(timeout=10)
            assert not process.stdout.read(), "Unexpected extra stdout"
            process.stdout.close()
            if control:
                control.close()
                events.close()


def sql_snapshot(instance, database):
    with closing(sqlite3.connect((instance / database).as_uri() + "?mode=ro", uri=True)) as db:
        return tuple(db.iterdump())


def sql_writes(log):
    return [line.removeprefix("QA_SQL_WRITE ") for line in log.read_text().splitlines()
            if line.startswith("QA_SQL_WRITE ")]


def expose_snapshot(evidence, label, instance, database):
    dump = sql_snapshot(instance, database)
    (evidence / f"{label}.sql").write_text("\n".join(dump))
    return dump


def same_state(instance, database, expected):
    assert sql_snapshot(instance, database) == expected


def compare_state(instance, database, public_events, *replies):
    with closing(sqlite3.connect((instance / database).as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        with db:
            rows = db.execute("SELECT seq, at, item_id, change, fields FROM events ORDER BY seq").fetchall()
            durable = [
                dict(seq=row["seq"], at=row["at"], item_id=row["item_id"],
                     change="started_again" if row["change"] == "restarted" else row["change"],
                     **json.loads(row["fields"]))
                for row in rows
            ]
            assert durable == public_events
            for reply in replies:
                row = db.execute("SELECT * FROM items WHERE item_id = ?", (reply["item_id"],)).fetchone()
                keys = ("item_id", "sha256", "source", "kind", "received_at", "epoch")
                assert {key: row[key] for key in keys} == {key: reply[key] for key in keys}
                assert row["convert"] == reply["stages"]["convert"]["state"]
                # A skipped conversion keeps its reason though nothing failed (SPEC-022).
                assert row["reason"] == (reply["reason"] if reply["review"] or reply["stages"]["convert"]["state"] == "skipped" else None)
                assert (json.loads(row["note"]) if row["note"] else None) == reply["note"]


def check_boundary(evidence, source, instance, database):
    program = """
import os, sys
source, probe, allowed = sys.argv[1:]
for path, flags in ((source, os.O_WRONLY), (probe, os.O_WRONLY | os.O_CREAT)):
    try:
        fd = os.open(path, flags, 0o600)
    except PermissionError:
        pass
    else:
        os.close(fd)
        raise AssertionError("Disallowed write succeeded")
with open(allowed, "wb") as handle:
    handle.write(b"allowed")
os.unlink(allowed)
"""
    instance.mkdir()
    subprocess.run(
        ["sandbox-exec", "-p", write_profile(instance, database), sys.executable, "-B", "-c",
         program, str(source), str(evidence / "write-probe"), str(instance / (database + "-journal"))],
        check=True,
    )
    assert not (evidence / "write-probe").exists()


def check_success(item, source_sha, sentence):
    assert item["sha256"] == source_sha
    assert item["final"] and item["kind"] == "pdf"
    # With no text role the description unit ends at once, skipped, for a PDF as for text and media (SPEC-031).
    assert (item["state"], item["stage"], item["reason"]) == ("done", "describe", "model_not_configured")
    assert item["stages"]["convert"]["state"] == "done"
    assert item["stages"]["describe"]["state"] == "skipped"
    assert not item["review"] and not item["blocked"]
    note = item["note"]
    assert sha(note["markdown"].encode()) == note["sha256"]
    _, header, body = re.split(r"^---$", note["markdown"], maxsplit=2, flags=re.M)
    assert yaml.safe_load(header) == note["header"]
    assert note["header"]["sha256"] == source_sha
    assert note["header"]["kind"] == "pdf" and note["header"]["converter"] == "pdfium"
    assert body == f"\n\n{sentence}\n", repr(body)


def check_reason(item, reason, state="failed"):
    assert item["final"] and item["state"] == "failed" and item["stage"] == "convert"
    assert item["reason"] == reason and item["review"] == [reason] and item["note"] is None
    assert item["stages"]["convert"]["state"] == state
    assert item["stages"]["describe"]["reason"] == "not_converted"


def check_unit(events, item, *, successful=True):
    epoch = item["epoch"]
    unit_events = [event for event in events if event.get("epoch") == epoch]
    assert [event["change"] for event in unit_events] == (
        # A converted item with no text role has its description unit, ended at once, skipped (SPEC-031).
        ["step_started", "converted", "note_written", "step_finished",
         "step_started", "description_skipped", "step_finished"] if successful
        else ["step_started", item["stages"]["convert"]["state"], "step_finished"]
    ), unit_events
    if successful:
        unit_events = unit_events[:4]
    start, *_, finish = unit_events
    assert start["unit"] == finish["unit"]
    UUID(start["unit"])
    assert start["step"] == finish["step"] == "convert"
    assert isinstance(finish["ms"], int)
    if successful:
        assert finish["outcome"] == "done" and finish["route"]
        assert unit_events[2]["note_sha256"] == item["note"]["sha256"]
    else:
        assert finish["reason"] == unit_events[1]["reason"] == item["reason"]


def report(evidence, label, **data):
    with (evidence / "observed.jsonl").open("a") as output:
        print(json.dumps({"case": label, **data}), file=output, flush=True)
    print(label, flush=True)


def check_cli(evidence):
    instance = evidence / "cli"
    with service(instance, evidence, "cli", controlled=False) as server:
        listener = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-a", "-p", str(server.ready["pid"]), "-iTCP", "-sTCP:LISTEN"],
            check=True, capture_output=True, text=True,
        ).stdout
        assert listener.count("LISTEN") == 1 and f"127.0.0.1:{server.port} (LISTEN)" in listener
        status = server.call("GET", "/v1/status")
        assert status["contract"] == server.ready["contract"]
        assert status["stages"] == ["convert", "describe"]
        assert status["queued"] == status["not_final"] == 0
        rival = subprocess.run(
            [*CLI, "--instance", str(instance)], cwd=ROOT, env=ENV,
            capture_output=True, timeout=10,
        )
        (evidence / "rival.log").write_bytes(rival.stderr)
        assert rival.returncode == 3 and not rival.stdout and rival.stderr
        os.kill(server.ready["pid"], signal.SIGTERM)
        assert server.process.wait(timeout=10) == 0
        report(evidence, "CLI and instance lock", status=status, listener="IPv4 loopback only")


def acceptance_one(evidence, sources, database):
    instance = evidence / "submission"
    log = evidence / "submission.log"
    source, digest, sentence = fixture(sources, "submit")
    original = source.stat()
    check_boundary(evidence, source, instance, database)
    with service(instance, evidence, "submission", holds=("pre_take", "post_start"), database=database) as server:
        startup_writes = sql_writes(log)
        # Fresh schema 6: schema 5 adds two previous-note columns; schema 6 adds three note metadata columns.
        assert Counter(startup_writes) == {"CREATE": 12, "PRAGMA": 4, "ALTER items": 5, "UPDATE items": 1}, startup_writes
        first = server.submit(source)
        server.receive("pre_take")
        duplicate = server.submit(source)
        pending = server.get(digest)
        assert first["submission"] == duplicate["submission"] == {"sha256": digest, "outcome": "queued"}
        assert first["operation"] != duplicate["operation"]
        assert pending["epoch"] == 0 and pending["final"] is False
        assert all(pending[key] is None for key in ("item_id", "kind", "source", "received_at", "note"))
        assert pending["stages"]["convert"]["reason"] == "queued"
        assert server.feed()["items"] == []
        assert server.call("GET", "/v1/status")["queued"] == 1
        expose_snapshot(evidence, "submission-queued", instance, database)
        server.release("pre_take")
        server.receive("post_start")
        processing = server.get(digest)
        by_id = server.get(processing["item_id"])
        assert by_id["note"] is None and not by_id["final"]
        assert by_id["workers"][0]["item"] == by_id["item_id"]
        assert by_id["stages"]["convert"]["reason"] == "intake_unfinished"
        started = server.feed()["items"]
        assert [event["change"] for event in started] == ["received", "step_started"]
        assert started[-1]["unit"] == by_id["workers"][0]["unit"]
        compare_state(instance, database, started, by_id)
        expose_snapshot(evidence, "submission-started", instance, database)
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(server.get, digest, 15)
            server.receive("wait_entered")
            server.release("post_start")
            # SPEC-031 starts a description unit after conversion, even without a text role.
            server.receive("post_start")
            server.release("post_start")
            item = waiting.result()
        check_success(item, digest, sentence)
        assert item["source"] == str(source) and item["epoch"] == 0
        repeat = server.submit(source)
        assert repeat["item_id"] == item["item_id"] and not repeat["final"] and repeat["note"] == item["note"]
        server.receive("pre_take")
        server.release("pre_take")
        repeated = server.get(digest, 15)
        assert repeated["final"] and repeated["received_at"] == item["received_at"]
        events = server.feed()["items"]
        assert [event["change"] for event in events] == [
            "received", "step_started", "converted", "note_written", "step_finished",
            "step_started", "description_skipped", "step_finished", "submitted_again",
        ], events
        check_unit(events, item)
        for filter_ref in (None, digest, item["item_id"]):
            cursor = 0
            paged = []
            while True:
                page = server.feed(cursor, 2, filter_ref)
                paged.extend(page["items"])
                if not page["more_items"]:
                    break
                assert page["next_event"] > cursor
                cursor = page["next_event"]
            assert paged == events
        compare_state(instance, database, events, item)
        dump = expose_snapshot(evidence, "submission-committed", instance, database)
        assert any(item["item_id"] in row and digest in row for row in dump)
        for candidate in instance.iterdir():
            assert source.read_bytes() not in candidate.read_bytes()
        after = source.stat()
        assert (original.st_ino, original.st_mtime_ns, original.st_size) == (after.st_ino, after.st_mtime_ns, after.st_size)
        assert sha(source.read_bytes()) == digest
        os.kill(server.ready["pid"], signal.SIGTERM)
        assert server.process.wait(timeout=10) == 0
        writes = sql_writes(log)[len(startup_writes):]
        # One row, receipt and stage updates, an attempt for each stage, and the verified public events.
        assert Counter(writes) == {"INSERT items": 1, "UPDATE items": 3, "INSERT attempts": 2,
                                   "INSERT events": len(events)}, writes
        report(evidence, "AC-1", first=first, pending=pending, started=started, item=item,
               events=events, sqlite_startup_writes=startup_writes, sqlite_writes=writes)


def acceptance_two(evidence, sources, database):
    instance = evidence / "epochs"
    fixtures = {name: fixture(sources, name) for name in ("same", "missing", "changed", "unreadable")}
    with service(instance, evidence, "epochs", database=database) as server:
        originals = {}
        for name, (path, digest, sentence) in fixtures.items():
            originals[name] = server.submit(path, 15)
            check_success(originals[name], digest, sentence)
        fixtures["missing"][0].unlink()
        replacement = fixture(sources, "replaced-recorded")
        fixtures["changed"][0].write_bytes(replacement[0].read_bytes())
        unreadable = fixtures["unreadable"][0]
        unreadable.chmod(0)
        try:
            unreadable.read_bytes()
        except PermissionError:
            pass
        else:
            raise AssertionError("Service account can read the permission-denied fixture")
        histories = {}
        for name, reason in (("same", None), ("missing", "source_missing"),
                             ("changed", "source_changed"), ("unreadable", "source_unreadable")):
            original = originals[name]
            item = server.again(original["item_id"], 15)
            assert item["final"] and item["epoch"] > 0
            assert item["again"] == {"from": 0, "outcome": "restarted", "step": "full", "event": item["epoch"]}
            events = server.feed(item=item["item_id"])["items"]
            boundary = [event for event in events if event["change"] == "started_again"]
            assert len(boundary) == 1 and boundary[0]["seq"] == item["epoch"]
            check_unit(events, original)
            if reason:
                check_reason(item, reason)
            else:
                check_success(item, *fixtures[name][1:])
            check_unit(events, item, successful=not reason)
            histories[name] = {"item": item, "events": events}
        server.get(replacement[1], status=404, code="item_not_found")

        unsupported = sources / "unsupported"
        damaged = sources / "damaged"
        unsupported.write_bytes(b"fictional unsupported bytes\n")
        damaged.write_bytes(b"%PDF-1.4\nfictional invalid PDF")
        for source, reason, state in ((unsupported, "unsupported_source", "skipped"),
                                      (damaged, "malformed_pdf", "failed")):
            item = server.submit(source, 15)
            if state == "skipped":
                # A file no converter reads is a final item, done and not failed (SPEC-022).
                assert item["final"] and item["state"] == "done" and item["stage"] == "convert"
                assert item["reason"] == reason and item["review"] == [] and item["note"] is None
                assert item["stages"]["convert"]["state"] == state
                assert item["stages"]["describe"]["reason"] == "not_converted"
            else:
                check_reason(item, reason, state)
            events = server.feed(item=item["item_id"])["items"]
            check_unit(events, item, successful=False)
            histories[source.name] = {"item": item, "events": events}
        before = sql_snapshot(instance, database)
        refused = server.call("POST", "/v1/notes", {"path": str(sources / "absent")},
                              status=422, code="not_found")
        same_state(instance, database, before)
        compare_state(instance, database, server.feed()["items"],
                      *(case["item"] for case in histories.values()))
        expose_snapshot(evidence, "epochs-committed", instance, database)
        report(evidence, "AC-2 recorded and refused sources", histories=histories, refused=refused)

    instance = evidence / "reject-take-in"
    path, digest, _ = fixture(sources, "queued-change")
    gone, absent_digest, _ = fixture(sources, "queued-remove")
    new_path, new_digest, new_sentence = fixture(sources, "queued-replacement")
    valid, valid_digest, valid_sentence = fixture(sources, "after-refusals")
    with service(instance, evidence, "reject-take-in", holds=("pre_take",), database=database) as server:
        first = server.submit(path)
        server.receive("pre_take")
        second = server.submit(gone)
        assert first["submission"]["outcome"] == second["submission"]["outcome"] == "queued"
        path.write_bytes(new_path.read_bytes())
        gone.unlink()
        baseline = sql_snapshot(instance, database)
        server.release("pre_take")
        server.receive("pre_take")
        changed = server.get(digest, status=409, code="changed_since_submitted")
        server.release("pre_take")
        missing = server.get(absent_digest, 15, status=422, code="not_found")
        assert server.get(digest, status=409, code="changed_since_submitted")["result"] is None
        assert server.get(absent_digest, status=422, code="not_found")["result"] is None
        server.get(new_digest, status=404, code="item_not_found")
        same_state(instance, database, baseline)
        assert server.feed()["items"] == []
        for source, expected, sentence in ((path, new_digest, new_sentence), (valid, valid_digest, valid_sentence)):
            server.submit(source)
            server.receive("pre_take")
            server.release("pre_take")
            check_success(server.get(expected, 15), expected, sentence)
        expose_snapshot(evidence, "reject-take-in", instance, database)
        report(evidence, "AC-2 queued refusals", changed=changed, missing=missing)


def acceptance_three(evidence, sources, database):
    instance = evidence / "recovery"
    old_path, old_digest, old_sentence = fixture(sources, "surviving-commit")
    held_path, held_digest, held_sentence = fixture(sources, "interrupted")
    lost_path, lost_digest, lost_sentence = fixture(sources, "lost-request")
    stopping_path, stopping_digest, _ = fixture(sources, "stopping")
    with service(instance, evidence, "recovery-before-kill", holds=("post_start",), database=database) as server:
        old = server.submit(old_path)
        # Let both the conversion and the no-model description complete (SPEC-031).
        server.receive("post_start")
        server.release("post_start")
        server.receive("post_start")
        server.release("post_start")
        old = server.get(old_digest, 15)
        check_success(old, old_digest, old_sentence)
        old_events = server.feed(item=old_digest)["items"]
        before = sql_snapshot(instance, database)
        refusals = [
            server.call("GET", "/v1/status", status=403, code="host_not_allowed",
                        headers={"Host": f"foreign.invalid:{server.port}", "Authorization": f"Bearer {TOKEN}"}),
            server.call("GET", "/v1/status", status=403, code="origin_not_allowed",
                        headers={"Origin": "http://foreign.invalid", "Authorization": f"Bearer {TOKEN}"}),
            server.call("GET", "/v1/status", status=401, code="unauthorized", headers={}),
        ]
        assert len({reply["operation"] for reply in refusals}) == len(refusals)
        same_state(instance, database, before)
        server.submit(held_path)
        server.receive("post_start")
        held = server.get(held_digest)
        assert not held["final"] and held["note"] is None
        interrupted = server.feed(item=held_digest)["items"]
        assert [event["change"] for event in interrupted] == ["received", "step_started"]
        lost = server.submit(lost_path)
        restart = server.again(old_digest)
        assert lost["submission"]["outcome"] == "queued"
        # The reply carries the effective step, including the default full restart (SPEC-011).
        assert restart["again"] == {"from": 0, "outcome": "queued", "step": "full"}, restart["again"]
        assert not server.get(lost_digest)["final"] and not server.get(old_digest)["final"]
        assert server.call("GET", "/v1/status")["queued"] == 2
        dump = expose_snapshot(evidence, "recovery-before-kill", instance, database)
        assert not any(lost_digest in row for row in dump)
        feed = server.feed()
        compare_state(instance, database, feed["items"], old, held)
        cursor = feed["next_event"]
        os.kill(server.ready["pid"], signal.SIGKILL)
        assert server.process.wait(timeout=10) == -signal.SIGKILL

    with service(instance, evidence, "recovery-after-kill", database=database) as server:
        recovered = server.get(held_digest, 15)
        check_success(recovered, held_digest, held_sentence)
        assert recovered["epoch"] == held["epoch"] == 0
        events = server.feed(item=held_digest)["items"]
        assert events[:2] == interrupted
        assert interrupted[1]["unit"] != events[2]["unit"]
        check_unit(events[2:], recovered)
        assert server.feed(cursor)["items"] == events[2:]
        server.get(lost_digest, status=404, code="item_not_found")
        old_again = server.get(old_digest)
        assert old_again["epoch"] == old["epoch"] and old_again["note"] == old["note"] and old_again["final"]
        assert server.feed(item=old_digest)["items"] == old_events
        compare_state(instance, database, server.feed()["items"], old_again, recovered)
        expose_snapshot(evidence, "recovery-after-kill", instance, database)
        check_success(server.submit(lost_path, 15), lost_digest, lost_sentence)
        retried = server.again(old_digest, 15)
        check_success(retried, old_digest, old_sentence)
        assert retried["epoch"] > old["epoch"]
        assert retried["again"] == {"from": old["epoch"], "outcome": "restarted", "step": "full",
                                    "event": retried["epoch"]}
        before_reopen = server.feed()["items"]

    old_path.unlink()
    with service(instance, evidence, "recovery-shutdown", holds=("post_start",), database=database) as server:
        absent = server.get(old_digest)
        assert absent["final"] and absent["epoch"] == retried["epoch"] and absent["note"] == retried["note"]
        assert server.feed()["items"] == before_reopen
        compare_state(instance, database, before_reopen, absent)
        server.submit(stopping_path)
        server.receive("post_start")
        expose_snapshot(evidence, "recovery-shutdown", instance, database)
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(server.get, stopping_digest, 19)
            server.receive("wait_entered")
            sent = monotonic()
            os.kill(server.ready["pid"], signal.SIGTERM)
            released = waiting.result(timeout=10)
            assert not released["final"] and released["note"] is None
            assert server.process.wait(timeout=10) == 0
            elapsed = monotonic() - sent
            assert elapsed <= 10
        report(evidence, "AC-3", refusals=refusals, queued_restart=restart["again"],
               interrupted=interrupted, recovery=events[2:],
               retried=retried, reopened=absent, released=released, shutdown_seconds=elapsed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path, help="new directory under a disposable scratch directory")
    parser.add_argument("--database", default="door.sqlite3")
    parser.add_argument("--only", choices=("cli", "one", "two", "three"))
    options = parser.parse_args()
    evidence = options.evidence.resolve()
    evidence.mkdir()
    sources = evidence / "fixtures"
    sources.mkdir()
    outcomes = (
        ("cli", lambda: check_cli(evidence)),
        ("one", lambda: acceptance_one(evidence, sources, options.database)),
        ("two", lambda: acceptance_two(evidence, sources, options.database)),
        ("three", lambda: acceptance_three(evidence, sources, options.database)),
    )
    for name, check in outcomes:
        if options.only is None or options.only == name:
            check()
    for log in evidence.glob("*.log"):
        output = log.read_text()
        assert TOKEN not in output and str(sources) not in output and "Fictional PDF fixture " not in output, log.name


def trace_sql_in_child():
    native_connect = sqlite3.connect

    def account(statement):
        # Trace real SQLite statements without emitting SQL arguments or note text.
        verb = statement.split()[0].rstrip(";").upper()
        if verb == "SELECT" or "=" not in statement and verb == "PRAGMA":
            return
        if verb in {"BEGIN", "COMMIT", "ROLLBACK"}:
            return
        if "%PDF-" in statement or verb not in {"CREATE", "ALTER", "INSERT", "UPDATE", "DELETE", "PRAGMA"}:
            print("QA_SQL_WRITE unexpected", file=sys.stderr, flush=True)
            return
        if verb == "PRAGMA" and "foreign_keys" in statement:
            return
        if verb in {"ALTER", "INSERT", "UPDATE", "DELETE"}:
            target = re.match(r"\s*(?:ALTER TABLE|INSERT INTO|UPDATE|DELETE FROM) (\w+)", statement, re.I)
            if target is None or target[1] not in {"items", "attempts", "events", "speech_checkpoints"}:
                print("QA_SQL_WRITE unexpected", file=sys.stderr, flush=True)
                return
            verb = f"{verb} {target[1]}"
        print(f"QA_SQL_WRITE {verb}", file=sys.stderr, flush=True)

    def connect(*args, **kwargs):
        database = native_connect(*args, **kwargs)
        database.set_trace_callback(account)
        return database

    sqlite3.connect = connect
    script = ROOT / "scenarios" / "serve_controlled.py"
    sys.argv[:2] = [str(script)]
    runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trace-sql-in-child"]:
        trace_sql_in_child()
    else:
        main()
