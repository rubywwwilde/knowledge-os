"""Drive the real mixed-PDF service and host with synthetic files and loopback providers."""

import argparse
import json
import os
import signal
import sqlite3
import sys
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
from time import monotonic, sleep

import check_http_service as http
from check_host_pipeline import MODEL_VARIABLES, Host, until
Host.allow = MODEL_VARIABLES  # this driver sets model variables in its own environment on purpose

NATIVE = "NativeOriginalSentinel: fictional observatory report."
HIDDEN = "InvisibleGlyphSentinel"
VISUAL = "SyntheticVisualSentinel"
DESCRIPTION = {"doc_type": "report", "topic": "Fictional calibration", "summary": "The observatory reports calibration.",
               "tags": ["calibration"], "people": [], "organizations": [], "places": []}
IMAGE = b"q 90 0 0 65 40 30 cm /Image Do Q"



def wait_result(host, digest):
    deadline = monotonic() + 2115
    while monotonic() < deadline:
        receipt = host.root.parent / "outbound.json"
        if receipt.is_file() and json.loads(receipt.read_text()).get("refused"):
            raise RuntimeError("outbound content differs from the approved fixture")
        for event in host.events():
            result = event.get("result")
            if result and result["digest"] == digest:
                if not result["ok"]:
                    raise RuntimeError("observer failed: " + result["reason"])
                return result
        sleep(0.25)
    raise RuntimeError("observer deadline")

def visual_answer(text):
    return {"text": text, "credits": [], "claims": []}


def write_pdf(path, drawings, width=300):
    def stream(data, header=b""):
        return b"<< " + header + b" /Length %d >>\nstream\n" % len(data) + data + b"\nendstream"

    kids = b" ".join(b"%d 0 R" % index for index in range(5, 5 + 2 * len(drawings), 2))
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % len(drawings),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        stream(bytes(range(16)), b"/Type /XObject /Subtype /Image /Width 4 /Height 4 /ColorSpace /DeviceGray /BitsPerComponent 8"),
    ]
    for drawing in drawings:
        objects.extend([b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d 200] /Contents %d 0 R " % (width, len(objects) + 2)
                        + b"/Resources << /Font << /F 3 0 R >> /XObject << /Image 4 0 R >> >> >>",
                        stream(drawing)])
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    start = len(data)
    data.extend(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        data.extend(b"%010d 00000 n \n" % offset)
    data.extend(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))
    path.write_bytes(data)
    return path


def layer(body, hidden=False):
    return ("BT /F 10 Tf 20 170 Td %s Tr (%s) Tj ET " % (3 if hidden else 0, body)).encode()


def mixed(path):
    compact = b"".join(b"%d 35 15 15 re f " % x for x in (20, 45, 70, 95))
    return write_pdf(path, [layer("Plain text."), layer("Thin separators.") + b"20 50 210 1 re f",
                            layer(NATIVE) + IMAGE, layer("Vector figure.") + compact, IMAGE,
                            b"", layer(HIDDEN, hidden=True) + IMAGE])


@contextmanager
def provider(plan):
    requests = SimpleQueue()
    scenarios = iter(plan)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.put((self.path.removesuffix("/chat/completions"), request))
            action = next(scenarios)
            if callable(action):
                action = action(request)
            if action == "trickle":
                # A stream that sends only SSE comments: no progress, so the call ends at its first-content limit.
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    while True:
                        self.wfile.write(b": keep-alive\n\n")
                        self.wfile.flush()
                        sleep(1)
                except (BrokenPipeError, ConnectionResetError):
                    return
            if action == "refuse":
                envelope = {"choices": [{"finish_reason": "stop", "message": {"refusal": "fictional refusal"}}]}
            elif action == "invalid":
                envelope = {"choices": [{"finish_reason": "stop", "message": {"content": "{INVALID"}}]}
            else:
                answer = DESCRIPTION if action == "hold" else action
                envelope = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(answer)}}]}
            payload = json.dumps(envelope).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                if action == "hold":
                    for byte in payload:
                        self.wfile.write(bytes((byte,)))
                        sleep(1)
                else:
                    self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield server.server_port, requests
        finally:
            server.shutdown()
            thread.join()


def discover(request):
    records = [json.loads(line) for line in request["messages"][-1]["content"].splitlines()]
    text = "".join(record["text"] for record in records)
    keyword = next(word.strip(".,:;") for word in text.split() if word.isalpha())
    return {"sections": [{"start": records[0]["candidate"], "title": "Observatory",
                          "summary": "Fictional observations.", "keywords": [keyword], "credits": [], "claims": []}]}


def model_env(port=None, roles=()):
    env = {key: value for key, value in os.environ.items()
           if not key.startswith("MEMORY_OS_") and key != "OPENAI_API_KEY"}
    for role in roles:
        env[f"MEMORY_OS_{role.upper()}_MODEL"] = f"test-{role}"
        env[f"MEMORY_OS_{role.upper()}_ENDPOINT"] = f"http://127.0.0.1:{port}/{role}"
    return env


STALL_SECONDS = 5  # the first-content limit the timeout check lowers in its own service process (SPEC-072)


def service(work, name, env, stall=None):
    http.ENV = {**env, "MEMORY_OS_DOOR_TOKEN": http.TOKEN, "PYTHONDONTWRITEBYTECODE": "1"}
    http.CLI = ((sys.executable, "-B", "-m", "memory_os.cli", "serve") if stall is None else (
        sys.executable, "-B", "-c",
        f"from memory_os import model_roles, cli; model_roles.FIRST_CONTENT_SECONDS = {stall}; cli.main()", "serve"))
    return http.service(work / "instance", work, name, controlled=False)


def until_final(server, source, seconds=10):
    digest = http.sha(source.read_bytes())
    def final():
        reply = server.get(digest)
        return reply if reply and reply["final"] else None
    return until(final, "terminal item", seconds)


def assert_empty(queue):
    try:
        queue.get(timeout=0.15)
    except Empty:
        return
    raise AssertionError("unexpected provider request")


def check_routes(work):
    source = mixed(work / "mixed.pdf")
    blank = write_pdf(work / "blank.pdf", [b""])
    scan = write_pdf(work / "scan.pdf", [IMAGE])
    counts = {"text": 2, "mixed": 2, "scan": 2, "blank": 1, "unread": 0, "model_read": 0, "visual_unread": 4}
    text_pdf, _, sentence = http.fixture(work, "legacy.pdf")
    with service(work, "disabled", model_env()) as server:
        server.submit(text_pdf)
        assert markdown_body(until_final(server, text_pdf)["note"]["markdown"]) == sentence + "\n"
        server.submit(source)
        native = until_final(server, source)
        assert native["stages"]["convert"]["pages"] == counts
        for fixture, reason in ((blank, "no_text"), (scan, "visual_unread")):
            server.submit(fixture)
            empty = until_final(server, fixture)
            assert empty["stages"]["convert"]["reason"] == reason and empty["note"] is None
    plan = [visual_answer(NATIVE), visual_answer(VISUAL), visual_answer("P" * 32001), "invalid"]
    with provider(plan) as (port, requests), service(work, "routes", model_env(port, ("page",))) as server:
        server.again(http.sha(source.read_bytes()))
        result = until_final(server, source)
        expected = {**counts, "model_read": 1, "visual_unread": 3}
        assert result["stages"]["convert"]["pages"] == expected
        note = result["note"]["markdown"]
        assert note.count(NATIVE) == 1 and HIDDEN not in note
        assert "### Visual content (page 4)" in note and VISUAL in note
        for _ in plan:
            path, request = requests.get(timeout=2)
            assert path == "/page"
            image = request["messages"][-1]["content"][1]["image_url"]["url"]
            assert image.startswith("data:image/png;base64,")
        assert_empty(requests)
    trace = (work / "routes.log").read_text()
    assert NATIVE not in trace and HIDDEN not in trace and VISUAL not in trace and str(work) not in trace
    print("AC-1 routes", json.dumps(expected), flush=True)


def markdown_body(markdown):
    return markdown.split("\n---\n\n", 1)[1]


def check_host(work):
    base = None
    for label, roles, plan, state in (
        ("text-only", ("text",), [discover, DESCRIPTION], "done"),
        ("mixed", ("text", "page"), [visual_answer(VISUAL)] * 4 + [discover, DESCRIPTION], "done"),
        ("refusal", ("text",), ["refuse"], "failed"),
        ("disabled", (), [], "waiting"),
        ("scan", ("text", "page"), [visual_answer(VISUAL)], "skipped"),
    ):
        inbox = work / f"inbox-{label}"
        inbox.mkdir()
        with provider(plan) as (port, requests):
            previous = os.environ.copy()
            configured = model_env(port, roles)
            os.environ.clear()
            os.environ.update(configured)
            try:
                with Host(work, f"host-{label}").run() as host:
                    host.ready()
                    assert host.pipeline("/v1/status")["models"] == {"page": "page" in roles,
                                                                   "text": "text" in roles, "flag": False}
                    host.watch(inbox)
                    name = inbox / "PrivateFilenameSentinel.pdf"
                    if label == "scan":
                        write_pdf(name, [IMAGE])
                    else:
                        mixed(name)
                    digest = http.sha(name.read_bytes())
                    outcome = wait_result(host, digest)
                    item = host.item(digest)
                    assert item["stages"]["describe"]["state"] == state
                    assert outcome["markdownSha256"] == item["note"]["sha256"]
                    assert outcome["markdownSha256"] == http.sha(outcome["markdown"].encode())
                    body = markdown_body(outcome["markdown"])
                    assert outcome["bodySha256"] == http.sha(body.encode())
                    if label in ("refusal", "disabled"):
                        if base is None:
                            base = body
                        assert body == base
                    if state == "done":
                        assert item["note"]["header"]["enriched_by"] == "test-text"
                    for _ in plan:
                        path, request = requests.get(timeout=2)
                        if path == "/text":
                            body = request["messages"][-1]["content"]
                            first_record = json.loads(body.splitlines()[0])
                            if "candidate" in first_record:
                                assert NATIVE in body
                            else:
                                assert set(first_record) == {"id", "title", "summary", "keywords", "eligible_bytes", "local_bytes"}
                            assert all(marker not in body for marker in (HIDDEN, VISUAL, "PrivateFilenameSentinel"))
                    assert_empty(requests)
            finally:
                os.environ.clear()
                os.environ.update(previous)
    print("AC-2 host: text-only, both roles, refusal, disabled, scan-only", flush=True)


def check_recovery(work):
    source, digest, _ = http.fixture(work, "recovery.pdf")
    with provider([discover, "hold"]) as (port, requests), service(work, "interrupted", model_env(port, ("text",))) as server:
        server.submit(source)
        assert requests.get(timeout=10)[0] == "/text"
        assert requests.get(timeout=10)[0] == "/text"
        inflight = server.get(digest)
        assert not inflight["final"] and inflight["note"]
        server.process.send_signal(signal.SIGKILL)
        assert server.process.wait(timeout=10) == -signal.SIGKILL
    with provider([discover, DESCRIPTION, discover, DESCRIPTION]) as (port, requests), service(work, "recovered", model_env(port, ("text",))) as server:
        result = until_final(server, source)
        assert result["epoch"] == inflight["epoch"] and result["stages"]["describe"]["state"] == "done"
        assert requests.get(timeout=2)[0] == "/text"
        assert requests.get(timeout=2)[0] == "/text"
        prior = result["epoch"]
        server.again(digest)
        until(lambda: (reply := server.get(digest))["epoch"] > prior, "new restart epoch")
        result = until_final(server, source)
        assert result["epoch"] > prior
        assert requests.get(timeout=2)[0] == "/text"
        assert requests.get(timeout=2)[0] == "/text"
        assert_empty(requests)
    with closing(sqlite3.connect((work / "instance" / "door.sqlite3").as_uri() + "?mode=ro", uri=True)) as db:
        units = [(change, json.loads(fields)) for change, fields in db.execute(
            "SELECT change, fields FROM events WHERE change IN ('step_started', 'step_finished') ORDER BY seq")]
    started = [field for change, field in units if change == "step_started" and field["step"] == "describe"]
    finished = [field for change, field in units if change == "step_finished" and field["step"] == "describe"]
    assert len(started) == 3 and len(finished) == 2
    assert len({row["unit"] for row in started}) == 3
    assert [row["epoch"] for row in started] == [prior, prior, result["epoch"]]
    assert [row["unit"] for row in finished] == [row["unit"] for row in started[1:]]
    print("AC-3 interrupted start, same-epoch resume, explicit restart", flush=True)


def check_missing_role_and_migration(work):
    source, digest, _ = http.fixture(work, "legacy-schema.pdf")
    pending, pending_digest, _ = http.fixture(work, "pending-model.pdf")
    broken = work / "malformed.pdf"
    broken.write_bytes(b"%PDF-1.7\ninvalid")
    with service(work, "legacy-seed", model_env()) as server:
        server.submit(source)
        old = until_final(server, source)
        events = server.feed(item=old["item_id"])
    database = work / "instance" / "door.sqlite3"
    # Recreate the former storage shape without changing existing events or note bytes.
    with sqlite3.connect(database) as db:
        for column in ("describe_model", "describe_at", "describe_reason", "describe", "convert_model", "convert_pages",
                       "provenance", "legacy_description"):
            db.execute("ALTER TABLE items DROP COLUMN " + column)
        db.execute("PRAGMA user_version=1")
    with provider(["hold"]) as (port, requests), service(work, "missing-interrupted", model_env(port, ("text",))) as server:
        migrated = server.get(digest)
        assert migrated["note"] == old["note"] and migrated["final"]
        assert migrated["stages"]["describe"]["reason"] == "not_described"
        assert server.feed(item=old["item_id"])["items"] == events["items"]
        server.submit(broken)
        assert until_final(server, broken)["stages"]["convert"]["reason"] == "malformed_pdf"
        assert_empty(requests)
        server.submit(pending)
        assert requests.get(timeout=10)[0] == "/text"
        inflight = server.get(pending_digest)
        server.process.send_signal(signal.SIGKILL)
        assert server.process.wait(timeout=10) == -signal.SIGKILL
    with service(work, "missing-role", model_env()) as server:
        skipped = until_final(server, pending)
        assert skipped["epoch"] == inflight["epoch"] and skipped["note"] == inflight["note"]
        assert skipped["stages"]["describe"]["state"] == "skipped"
        assert skipped["stages"]["describe"]["reason"] == "model_not_configured"
    print("AC-3 schema 1 migration, damaged input, and interrupted describe with role removed", flush=True)


def check_timeout(work):
    source, digest, _ = http.fixture(work, "timeout.pdf")
    following, _, _ = http.fixture(work, "following.pdf")
    # A stalled discovery call is asked again at the same size (SPEC-072); a unit's second stall ends the description.
    with provider(["trickle", "trickle", discover, DESCRIPTION]) as (port, requests), service(
            work, "timeout", model_env(port, ("text",)), stall=STALL_SECONDS) as server:
        server.submit(source)
        assert requests.get(timeout=10)[0] == "/text"
        started = monotonic()
        server.submit(following)
        limit = 2 * STALL_SECONDS
        failed = until_final(server, source, limit + 15)
        elapsed = monotonic() - started
        assert limit - 3 <= elapsed <= limit + 8, elapsed
        assert failed["stages"]["describe"]["reason"] == "model_timeout"
        assert failed["note"] and failed["stages"]["convert"]["state"] == "done"
        assert until_final(server, following)["stages"]["describe"]["state"] == "done"
        print(f"AC-3 two stalled calls ended the description after {elapsed:.1f}s; next item completed", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("check", choices=("routes", "host", "recovery", "timeout", "migration"))
    args = parser.parse_args()
    work = args.work.resolve()
    work.mkdir(mode=0o700)
    checks = {"routes": check_routes, "host": check_host, "recovery": check_recovery, "timeout": check_timeout,
              "migration": check_missing_role_and_migration}
    checks[args.check](work)


if __name__ == "__main__":
    main()
