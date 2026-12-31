"""SPEC-327 B2 and B3: pictures left unread by an outage are read when the page model is back, and a reading that fails, gains nothing or is
killed costs the file nothing. Invented files; the page model is a loopback stub; the Docling child is a stub that writes a receipt and
an asset under its epoch, as the real one does. Every check reads the store and the folder, not a return value."""

import hashlib
import http.server
import json
import os
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path
from time import monotonic, sleep

import pytest

from memory_os import dependencies, door_health, door_steps, later_reading, model_roles, not_run
from memory_os.converters import docling_comparison, docling_input
from memory_os.converters.docling_comparison import READER
from memory_os.door import Door, DoorError
from memory_os.door_store import DATABASE_NAME, DoorStore
from memory_os.model_roles import ModelConfigRefused, ModelError, ModelRoles
from memory_os.notes import render_note
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_model_config import OPENAI, RULE

HARNESS = ('[providers.mac_text]\nprotocol = "messages"\nlocality = "local"\nbase_url = "http://127.0.0.1:PORT/v1"\n'
           '[jobs.harness_generate]\nuse = ["mac_text:m-local"]\n[jobs.harness_review]\nuse = ["mac_text:m-local"]\n')
FAST = {"KWIZ_RETRY_FIRST_MS": "60", "KWIZ_RETRY_SECOND_MS": "60", "KWIZ_DEPENDENCY_RECHECK_MS": "60"}
PAGES_ROW = "model_endpoint_read_pages"
OPERATION = "0" * 31 + "1"     # a person's request


class PageServer:
    """The page model's endpoint: `up()` and `down()` open and close the same port; `asked` counts the pictures it was asked for."""

    def __init__(self):
        self.asked, self.listed, self.status, self.server = 0, 0, 200, None
        self.usage = None             # what the answer says of its tokens and cost
        self.on_ask = lambda number: None
        self.up()
        self.port = self.server.server_address[1]

    def up(self):
        if self.server is not None:
            return
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.listed += 1
                self.reply(200, {"data": []})

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                outer.asked += 1
                outer.on_ask(outer.asked)
                answer = {"text": "Visible words.", "claims": [], "credits": [], "lines": []}
                self.reply(outer.status, {"choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(answer)}}],
                                          **({} if outer.usage is None else {"usage": outer.usage})})

        class Server(http.server.ThreadingHTTPServer):
            allow_reuse_address = True

        self.server = Server(("127.0.0.1", getattr(self, "port", 0)), Handler)
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    def down(self):
        server, self.server = self.server, None
        if server is not None:
            server.shutdown()
            server.server_close()


@pytest.fixture
def page():
    server = PageServer()
    server.text = PageServer()        # the description's model, on a server of its own
    yield server
    server.down()
    server.text.down()


def config(root, port, extra=""):
    path = Path(root) / "models.toml"
    path.write_text('version = 1\n[instance]\nlayer = "synthetic"\n[providers.mac_llm]\nprotocol = ["chat-completions", "messages"]\n'
                    f'locality = "local"\nbase_url = "http://127.0.0.1:{port}/v1"\n[jobs.read_pages]\nuse = ["mac_llm:m-page"]\n' + extra)
    path.chmod(0o600)
    return {"KOS_MODELS_CONFIG": str(path)}


VERSIONS = {"docling": "2.99.0"}


def convert_stub(pictures=5, script=None, change=None):
    """A Docling conversion of a file with `pictures` pictures, each asked of the real page reader, with a receipt in the real one's form.
    `script` gives a picture an outcome of its own without asking; `change` edits the receipt before it is written."""

    def prepare_office(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
        name = f"{digest}.{epoch}"
        (trial.directory / (name + ".json")).unlink(missing_ok=True)
        _, identity = docling_input.read_verified_input(str(path), digest, 10**7)
        read, body, slots = roles.page_reader(digest, unit="picture"), ["The words of the file."], []
        for number in range(1, pictures + 1):
            outcome = (script or {}).get(number)
            if outcome is None:
                try:
                    body.append(f"Picture {number}: {read(number, b'png', 'scan')['text']}")
                    outcome = "read"
                except ModelError as error:
                    outcome = error.args[0]
            elif outcome == "read":
                body.append(f"Picture {number}: Visible words.")
            if outcome != "read":
                not_run.note_not_run(outcome)
                body.append(f"Picture {number} not read.")
            slots.append({"picture": number, "occurrence": number, "media_part": f"word/media/{number}.png", "outcome": outcome})
        count = sum(slot["outcome"] == "read" for slot in slots)
        assets = trial.directory / (name + ".assets")
        assets.mkdir(exist_ok=True)
        (assets / "picture-1.png").write_bytes(f"asset of {epoch}".encode())
        markdown = render_note("\n\n".join(body) + "\n", digest, identity[2], READER, kind=kind)
        note_sha = hashlib.sha256(markdown.encode()).hexdigest()
        report = {"source_sha256": digest, "kind": kind, "epoch": epoch, "unit": unit, "note_sha256": note_sha, "items": [], "status": "ready",
                  "versions": VERSIONS, "office": {"slots": slots, "unread": {}}}
        if change is not None:
            change(report)
        receipt = json.dumps(report).encode()
        (trial.directory / (name + ".json")).write_bytes(receipt)
        return markdown, identity, {"reader": READER, "epoch": epoch, "unit": unit, "note_sha256": note_sha,
                                    "comparison_receipt_sha256": hashlib.sha256(receipt).hexdigest(), "readings": count}

    return prepare_office


class Stand:
    def __init__(self, root, page, extra=""):
        self.root, self.page, self.instance = Path(root), page, Path(root) / "instance"
        self.instance.mkdir(exist_ok=True)
        self.env = config(root, page.port, extra)

    def source(self, name="a.docx", text="fictional"):
        path = self.root / name
        path.write_bytes(text.encode())
        return str(path), hashlib.sha256(text.encode()).hexdigest()

    @contextmanager
    def door(self, **options):
        service = Door(self.instance, roles=ModelRoles.from_env(self.env), **options)
        service.start()
        try:
            yield service
        finally:
            service.close()
            service.worker.join(20)

    def submit(self, service, path, digest):
        return service.submit(path, 0, "submit", format="docx", expected_sha256=digest)

    def query(self, sql, params=()):
        with closing(sqlite3.connect(f"file:{self.instance / DATABASE_NAME}?mode=ro", uri=True)) as connection:
            connection.row_factory = sqlite3.Row
            return connection.execute(sql, params).fetchall()

    def write(self, sql, params=()):
        with closing(sqlite3.connect(self.instance / DATABASE_NAME)) as connection:
            connection.execute(sql, params)
            connection.commit()

    def row(self, digest):
        found = self.query("SELECT * FROM items WHERE sha256 = ?", (digest,))
        return dict(found[0]) if found else {"convert": None, "convert_jobs_not_run": None}

    def events(self, change=None):
        return [(row["seq"], row["change"], json.loads(row["fields"])) for row in self.query("SELECT seq, change, fields FROM events ORDER BY seq")
                if change in (None, row["change"])]

    def outcomes(self):
        return [fields["outcome"] for _, _, fields in self.events("pages_reading_ended")]

    def files(self):
        folder = self.instance / "docling"
        return {str(path.relative_to(folder)): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}

    def lost(self, digest):
        raw = self.row(digest)["convert_jobs_not_run"]
        return {entry["reason"]: entry["units"] for entry in json.loads(raw)} if raw else {}

    def read_whole(self, digest):
        row = self.row(digest)
        return row["convert"] == "done" and row["convert_jobs_not_run"] is None


def wait_for(condition, seconds=20):
    end = monotonic() + seconds
    while not condition() and monotonic() < end:
        sleep(0.02)
    assert condition()


@pytest.fixture
def stand(tmp_path, runtime, page, monkeypatch):  # noqa: F811
    for name, value in FAST.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
    return Stand(tmp_path, page)


CLOUD_PAGES = (OPENAI + '[providers.cloud_pages]\nprotocol = "chat-completions"\nlocality = "cloud"\nbase_url = "http://127.0.0.1:PORT/v1"\n'
               'forwards_to = "openai"\n' + RULE)


def made_cloud(stand):
    """The owner gives the pages to a cloud model in the models file. Its address is the stub's, so nothing leaves the machine."""
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    path.write_text(path.read_text().replace('use = ["mac_llm:m-page"]', 'use = ["cloud_pages:m-page"]')
                    + CLOUD_PAGES.replace("PORT", str(stand.page.port)))
    stand.env["STUB_KEY"] = "k" * 8


def without_pages(stand):
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    path.write_text("".join(line + "\n" for line in path.read_text().splitlines()
                            if line not in ("[jobs.read_pages]", 'use = ["mac_llm:m-page"]', 'use = ["cloud_pages:m-page"]')))


def described(monkeypatch, stand, reason="described", failing=0):
    """A description is set up, local, and its container answers. The list holds the epochs described. The first `failing` ones fail for
    good."""
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    stand.env = config(stand.root, stand.page.port, HARNESS.replace("PORT", str(stand.page.text.port)))
    monkeypatch.setattr(dependencies, "_container_check", lambda trace: dependencies.UP)
    runs = []

    def describe(item, *args, **kwargs):
        runs.append(item["epoch"])
        # The description reads the receipt of its base, as the real one does.
        saved = json.loads(item["provenance"])
        receipt = (stand.instance / "docling" / f"{item['sha256']}.{saved.get('base_epoch', saved['epoch'])}.json").read_bytes()
        assert hashlib.sha256(receipt).hexdigest() == saved["comparison_receipt_sha256"]
        if len(runs) <= failing:
            return door_steps.StepResult("failed", "model_key_refused")
        markdown = json.loads(item["note"])["markdown"] + "\nDescribed.\n"
        return door_steps.StepResult("done", reason, door_steps._note(markdown), model="m-local")

    monkeypatch.setattr(door_steps, "describe", describe)
    return runs


def container(monkeypatch, state):
    """`state[0]` is what the container's check answers."""
    monkeypatch.setattr(dependencies, "_container_check", lambda trace: state[0])


DOWN = dependencies.Verdict("down", "docker_unavailable")


def cloud(monkeypatch, stand):
    """The description set up by `described` goes to a cloud recipient."""
    roles = ModelRoles.from_env(stand.env)
    roles.harness_recipients["harness_review"] = {**roles.harness_recipients["harness_review"], "free": False}
    monkeypatch.setattr(ModelRoles, "from_env", classmethod(lambda cls, env=None: roles))


def left_described(stand, monkeypatch, service):
    """A described file with its five pictures unread: the wait for them was over at once."""
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1")
    digest = partly_read(stand, service)
    wait_for(lambda: stand.row(digest)["describe"] == "done")
    monkeypatch.delenv("KWIZ_PICTURES_WAIT_MS")
    return digest


def left_failed(stand, monkeypatch, service):
    """The same, and its description failed for good: `described(..., failing=1)`."""
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1")
    digest = partly_read(stand, service)
    wait_for(lambda: stand.row(digest)["describe"] == "failed")
    monkeypatch.delenv("KWIZ_PICTURES_WAIT_MS")
    return digest


def consistent(stand, digest):
    """The note, its receipt and its asset belong to one another and nothing else of the file is on the disk."""
    row = stand.row(digest)
    note, saved = json.loads(row["note"]), json.loads(row["provenance"])
    assert hashlib.sha256(note["markdown"].encode()).hexdigest() == note["sha256"] == row["note_sha256"]
    files = {name: data for name, data in stand.files().items() if name.startswith(digest)}
    epoch = saved.get("base_epoch", saved["epoch"])
    assert set(files) == {f"{digest}.{epoch}.json", f"{digest}.{epoch}.assets/picture-1.png"}
    assert hashlib.sha256(files[f"{digest}.{epoch}.json"]).hexdigest() == saved["comparison_receipt_sha256"]
    assert files[f"{digest}.{epoch}.assets/picture-1.png"] == f"asset of {epoch}".encode()
    assert row["epoch"] == saved["epoch"]
    return row


def partly_read(stand, service, name="a.docx", text="fictional"):
    """A file whose five pictures met a closed endpoint."""
    path, digest = stand.source(name, text)
    stand.page.down()
    stand.submit(service, path, digest)
    wait_for(lambda: stand.row(digest)["convert"] == "done")
    assert stand.lost(digest) == {"model_unreachable": 5}
    return digest


def frozen(stand, digest):
    return stand.row(digest), stand.files()


# --- test 4: the outage and the way back ------------------------------------------------------------------------------------------

def test_4_one_request_to_a_closed_endpoint_then_the_note_and_after_it_opens_the_pictures(stand, monkeypatch, caplog):
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)
    tried, real = [], model_roles.Role.ask
    monkeypatch.setattr(model_roles.Role, "ask", lambda self, *a, **k: (tried.append(1), real(self, *a, **k))[1])
    with stand.door() as service:
        digest = partly_read(stand, service)
        assert len(tried) == 1            # one picture was asked; the other four were recorded without a request
        first = consistent(stand, digest)
        wait_for(lambda: service._dep[PAGES_ROW].down)
        seen = json.loads((stand.instance / "dependencies.json").read_text())
        assert seen[PAGES_ROW]["state"] == "down"
        # The description's model is up; the description waits for the pictures, uses no start and stands in no queue.
        sleep(0.3)
        assert stand.row(digest)["describe"] == "waiting" and runs == []
        assert stand.query("SELECT COUNT(*) FROM attempts WHERE step = 'describe'")[0][0] == 0
        row = rows_of(service, digest)
        assert (row["unread_pages"], row["position"], row["final"]) == ("first", None, False)
        assert [(g["stage"], g["state"], g["count"]) for g in groups(service, "pages_waiting")] == [("describe", "held", 1)]
        assert groups(service) == [] and service.queue_view(10, "look")["entries"] == []
        with pytest.raises(DoorError) as refused:
            service.again(digest, 0, OPERATION, step="describe")
        assert refused.value.code == "epoch_not_final"
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        row = consistent(stand, digest)
        assert row["epoch"] > first["epoch"] and row["convert_jobs_not_run"] is None
        assert "Picture 5: Visible words." in json.loads(row["note"])["markdown"]
        assert runs == [row["epoch"]]     # described once, from the note with the pictures
        assert not service._dep[PAGES_ROW].down and groups(service, "pages_waiting") == []
    assert stand.outcomes() == ["published"]
    held = [line for line in caplog.text.splitlines() if "reason=pages_waiting" in line]
    assert len(held) == 1 and "[UNITS_HELD]" in held[0]
    assert released(caplog) == ["read"]


def released(caplog):
    """Why the descriptions that waited for pictures went on."""
    return [line.split("cause=")[1].split()[0] for line in caplog.text.splitlines() if "[UNITS_RELEASED]" in line and "cause=" in line]


def test_5_with_the_description_model_down_the_reading_runs_and_the_description_is_held(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    state = [DOWN]
    container(monkeypatch, state)
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: groups(service, "docker_unavailable"))      # its own reason is shown while both are away
        stand.page.up()
        wait_for(lambda: stand.read_whole(digest))
        sleep(0.2)
        assert stand.row(digest)["describe"] == "waiting" and runs == []
        state[0] = dependencies.UP
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert runs == [consistent(stand, digest)["epoch"]] and stand.outcomes() == ["published"]


def test_the_page_row_holds_no_unit_and_a_new_file_is_converted_without_a_request_while_it_is_down(stand):
    with stand.door() as service:
        partly_read(stand, service)
        other = partly_read(stand, service, "b.docx", "another")
        assert stand.row(other)["convert"] == "done" and stand.page.asked == 0


def test_a_model_that_lists_its_models_and_does_not_read_is_not_down(stand):
    stand.page.status = 503
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        assert stand.lost(digest) == {"model_unavailable": 5} and stand.page.asked >= 5
        assert not service._dep[PAGES_ROW].down


# --- test 5: what costs the file nothing ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("what, expected", [("no_gain", "no_gain"), ("fails", "failed"), ("raises", "failed"), ("other_reader", "other_reader")])
def test_5_a_reading_that_brings_nothing_leaves_every_byte_and_the_description_then_finishes(stand, monkeypatch, what, expected):
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        before = frozen(stand, digest)
        assert before[0]["describe"] == "waiting"
        real, wrote = docling_comparison.prepare_office, []

        def prepare(trial, path, kind, digest_, epoch, *args, **kwargs):
            answer = real(trial, path, kind, digest_, epoch, *args, **kwargs)
            wrote.append(f"{digest_}.{epoch}.json" in stand.files())      # the reading's own files were there
            if what == "fails":
                raise docling_comparison.ComparisonError("handoff", "comparison_result_invalid")
            if what == "raises":
                raise MemoryError()
            return answer

        monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
        if what == "other_reader":
            convert = door_steps.convert
            monkeypatch.setattr(door_steps, "convert", lambda *a, **k: door_steps.replace(convert(*a, **k), route="docx"))
        if what == "no_gain":
            stand.page.status = 503
        after = []
        real_end = later_reading.end

        def end(store, item_id, number, outcome, unread, **facts):
            after.append(frozen(stand, digest))      # before the description may start again
            return real_end(store, item_id, number, outcome, unread, **facts)

        monkeypatch.setattr(later_reading, "end", end)
        stand.page.up()
        # Test 5b: three readings that bring nothing, and then one description of what is there.
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.outcomes() == [expected] * 3 and wrote == [True] * 3 and after == [before] * 3
        assert runs == [before[0]["epoch"]]
        consistent(stand, digest)
        assert rows_of(service, digest)["unread_pages"] == "person" and groups(service)[0]["count"] == 1


def test_5_the_note_is_never_absent_while_a_gain_is_published(stand):
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        absent, stop = [], threading.Event()

        def look():
            while not stop.is_set():
                reply = service.get(digest, 0, "look")
                if reply["note"] is None or reply["stages"]["convert"]["state"] != "done":
                    absent.append(reply)

        reader = threading.Thread(target=look)
        reader.start()
        stand.page.up()
        try:
            wait_for(lambda: stand.read_whole(digest))
            sleep(0.1)
        finally:
            stop.set()
            reader.join()
        assert not absent
        consistent(stand, digest)


def test_the_model_goes_down_again_in_the_middle_a_partial_gain_is_kept_and_the_rest_is_read_later(stand):
    with stand.door() as service:
        digest = partly_read(stand, service)
        stand.page.on_ask = lambda number: setattr(stand.page, "status", 503) if number == 3 else None
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["published"])
        row = consistent(stand, digest)
        assert stand.lost(digest) == {"model_unavailable": 3}
        stand.page.on_ask, stand.page.status = lambda number: None, 200
        wait_for(lambda: stand.read_whole(digest))
        assert consistent(stand, digest)["epoch"] > row["epoch"]


def held_reading(stand, monkeypatch):
    """The next conversion waits in the middle until `go` is set; `inside` says it is there."""
    real, inside, go = docling_comparison.prepare_office, threading.Event(), threading.Event()

    def prepare(*args, **kwargs):
        if not inside.is_set():
            inside.set()
            go.wait(20)
        return real(*args, **kwargs)

    monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
    return inside, go


@pytest.mark.parametrize("step", ["full", "describe"])
def test_a_persons_start_that_is_queued_while_a_reading_runs_wins(stand, monkeypatch, step):
    """The side before the publishing transaction: the reading is dropped with only its own files, and the request opens on the old epoch."""
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "600000")
    runs = described(monkeypatch, stand, failing=1)
    with stand.door() as service:
        digest = left_failed(stand, monkeypatch, service)
        before = frozen(stand, digest)
        monkeypatch.setattr(service, "_describe_refusal", lambda item: None)
        inside, go = held_reading(stand, monkeypatch)
        ended = []
        real_end = later_reading.end
        monkeypatch.setattr(later_reading, "end", lambda *a, **k: (ended.append(frozen(stand, digest)), real_end(*a, **k))[1])
        stand.page.up()
        assert inside.wait(20)
        answer = service.again(digest, 0, OPERATION, step=step)["again"]
        assert answer == {"from": before[0]["epoch"], "outcome": "queued", "step": step}
        go.set()
        wait_for(lambda: stand.outcomes() == ["superseded"])
        assert ended == [before]
        wait_for(lambda: stand.row(digest)["describe"] == "done" and stand.row(digest)["epoch"] != before[0]["epoch"])
        row = consistent(stand, digest)
        restarts = stand.events("restarted")
        assert len(restarts) == 1 and row["epoch"] == restarts[0][0] == runs[-1]


@pytest.mark.parametrize("step", ["full", "describe"])
def test_a_persons_start_right_after_a_published_reading_opens_on_top_of_it(stand, monkeypatch, step):
    runs = described(monkeypatch, stand, "described_capped", failing=1)
    with stand.door() as service:
        digest = left_failed(stand, monkeypatch, service)
        monkeypatch.setattr(service, "_describe_refusal", lambda item: None)
        real, asked = later_reading.publish, []

        def publish(*args, **kwargs):
            real(*args, **kwargs)
            # The request arrives between the commit and the removal of the earlier epochs' files. The worker holds the condition, and
            # its own thread may enter again. A description alone is refused while the new one is due; the person asks for the whole.
            asked.append(service.again(digest, 0, OPERATION)["again"])

        if step == "full":
            monkeypatch.setattr(later_reading, "publish", publish)
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["published"])
        number = stand.events("pages_reading_started")[0][0]
        if step == "describe":
            wait_for(lambda: stand.row(digest)["describe"] == "done")
            asked.append(service.again(digest, 0, OPERATION, step=step)["again"])
        assert asked[0]["from"] == number
        wait_for(lambda: stand.row(digest)["epoch"] != number and stand.row(digest)["describe"] == "done")
        row = consistent(stand, digest)
        assert row["epoch"] == stand.events("restarted")[-1][0] == runs[-1] and stand.read_whole(digest)


def test_a_second_version_of_the_file_is_another_item_and_is_not_touched(stand):
    with stand.door() as service:
        first = partly_read(stand, service, "a.docx", "version one")
        second = partly_read(stand, service, "a2.docx", "version two")
        notes = {digest: stand.row(digest)["note_sha256"] for digest in (first, second)}
        stand.page.up()
        wait_for(lambda: all(stand.read_whole(digest) for digest in notes))
        for digest in notes:
            assert consistent(stand, digest)["note_sha256"] != notes[digest]
        assert len(stand.files()) == 4


# --- the crash at every boundary --------------------------------------------------------------------------------------------------

CHILD = """
import os, sys
sys.path[:0] = PATHS
import test_a2_later_reading as t
from memory_os import dependencies, later_reading
from memory_os.converters import docling_comparison, docling_route
from memory_os.door import Door, DoorError
from memory_os.model_roles import ModelRoles

docling_route.SANDBOX = SANDBOX
dependencies._container_check = lambda trace: dependencies.UP
docling_comparison.prepare_office = t.convert_stub()
real = docling_comparison.prepare_office
die = lambda *a, **k: os._exit(70)

if POINT == "after_start":
    later_reading.LaterReading._convert = die
if POINT == "during":
    docling_comparison.prepare_office = lambda *a, **k: (real(*a, **k), die())
if POINT == "before_commit":
    later_reading.publish = die
if POINT == "inside_transaction":
    events = t.DoorStore._finished_events
    t.DoorStore._finished_events = lambda *a, **k: (events(*a, **k), die())
if POINT == "after_commit":
    docling_route.prune = die
if POINT == "before_the_end_is_written":
    later_reading.end = die
if POINT == "stopped":
    docling_comparison.prepare_office = lambda *a, **k: (real(*a, **k), service.request_stop(), os._exit(71))
service = Door(INSTANCE, roles=ModelRoles.from_env(ENV))
service.start()
service.worker.join(30)
"""


@pytest.mark.parametrize("waiting", [False, True])
@pytest.mark.parametrize("point", ["after_start", "during", "before_commit", "inside_transaction", "after_commit", "before_the_end_is_written", "stopped"])
def test_5_a_crash_at_every_boundary_costs_nothing(stand, runtime, monkeypatch, point, waiting):  # noqa: F811
    if waiting:
        runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == ("waiting" if waiting else "skipped"))
    before = frozen(stand, digest)
    if point == "before_the_end_is_written":
        stand.page.status = 503
    stand.page.up()
    values = {"POINT": point, "PATHS": [entry for entry in sys.path if entry], "SANDBOX": str(runtime.sandbox), "INSTANCE": str(stand.instance), "ENV": stand.env}
    script = "".join(f"{name} = {value!r}\n" for name, value in values.items()) + CHILD
    died = subprocess.run([sys.executable, "-B", "-c", script], env=dict(os.environ), timeout=60, capture_output=True, text=True)
    assert died.returncode == (71 if point == "stopped" else 70), died.stderr[-2000:]
    started = stand.events("pages_reading_started")
    assert len(started) == 1
    number = started[0][0]
    if point == "after_commit":
        row = stand.row(digest)
        assert row["epoch"] == number and row["note_sha256"] != before[0]["note_sha256"] and row["describe"] == "waiting"
        assert before[1].items() <= stand.files().items()       # the old files are still there; the start removes them
    else:
        assert stand.row(digest) == before[0]
        assert {name: data for name, data in stand.files().items() if f".{number}." not in name} == before[1]
        assert (stand.files() == before[1]) == (point in ("after_start", "before_the_end_is_written"))
    # The service starts again with the page model and Docker down: only the clean-up acts. After a published reading nothing keeps the
    # description from its start, so without the second it may begin before this short start of the service ends.
    stand.page.down()
    state = [DOWN]
    if waiting:
        container(monkeypatch, state)
    with stand.door() as service:
        row = consistent(stand, digest)
        if point != "after_commit":
            assert row["note"] == before[0]["note"] and row["epoch"] == before[0]["epoch"] and stand.files() == before[1]
        if waiting:
            assert row["describe"] == "waiting"
    assert stand.outcomes() == {"after_commit": ["published"], "stopped": ["stopped"]}.get(point, ["lost"])
    # And with everything up the pictures and the description arrive.
    state[0] = dependencies.UP
    stand.page.status = 200
    stand.page.up()
    with stand.door() as service:
        wait_for(lambda: stand.read_whole(digest) and stand.row(digest)["describe"] == ("done" if waiting else "skipped"))
        consistent(stand, digest)
        if waiting:
            assert runs == [stand.row(digest)["epoch"]]      # described once, with the pictures


def test_an_error_after_the_commit_never_deletes_the_published_files(stand, monkeypatch):
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        real, failed = service.store._refresh_skipped, []

        def refresh(item_id):
            if stand.read_whole(digest) and not failed:
                failed.append(1)
                raise RuntimeError("fictional failure after the commit")
            return real(item_id)

        monkeypatch.setattr(service.store, "_refresh_skipped", refresh)
        stand.page.up()
        wait_for(lambda: failed and stand.row(digest)["describe"] == "skipped")
        consistent(stand, digest)
        assert stand.read_whole(digest) and stand.outcomes() == ["published"]


def test_a_publishing_transaction_that_fails_rolls_back_and_the_reading_ends(stand, monkeypatch):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "600000")
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        before = frozen(stand, digest)

        def broken(*args, **kwargs):
            raise sqlite3.OperationalError("fictional")

        monkeypatch.setattr(service.store, "_finished_events", broken)
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["failed"])
        assert frozen(stand, digest) == before and not service.aborted


# --- tests 6 and 7: the bound, the cloud, the files of the earlier release ----------------------------------------------------------

def groups(service, reason="pages_unread"):
    return [group for group in door_health.summary(service)["groups"] if group["reason"] == reason]


def rows_of(service, digest):
    return service.lookup([digest], "look")["rows"][0]


def test_6_a_file_that_takes_the_endpoint_down_has_one_start_given_back_and_three_counted_across_restarts_then_waits_for_a_person(stand, monkeypatch):
    with stand.door() as service:
        digest = partly_read(stand, service)
        assert groups(service) == [] and rows_of(service, digest)["unread_pages"] == "due"
    real = docling_comparison.prepare_office
    stand.page.status = 503
    stand.page.on_ask = lambda number: threading.Thread(target=stand.page.down).start()     # the picture takes the endpoint down
    for expected in (1, 2, 3, 4):
        wait_for(lambda: stand.page.server is None)
        stand.page.up()
        with stand.door() as service:
            wait_for(lambda: len(stand.outcomes()) == expected)
    assert [fields.get("given_back", False) for _, _, fields in stand.events("pages_reading_ended")] == [True, False, False, False]
    stand.page.on_ask = lambda number: None
    wait_for(lambda: stand.page.server is None)
    stand.page.up()
    with stand.door() as service:
        sleep(0.4)
        assert len(stand.events("pages_reading_started")) == 4 and docling_comparison.prepare_office is real
        assert [(g["stage"], g["state"], g["count"]) for g in groups(service)] == [("convert", "failed", 1)]
        assert rows_of(service, digest)["unread_pages"] == "person"
        # A person's start opens the bound again.
        stand.page.status = 200
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.read_whole(digest))
        assert groups(service) == [] and "unread_pages" not in rows_of(service, digest)


def test_the_second_reading_waits_a_minute_also_after_a_restart(stand, monkeypatch):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "60000")
    stand.page.status = 503
    with stand.door() as service:
        digest = partly_read(stand, service)
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["no_gain"])
    with stand.door() as service:
        sleep(0.3)
        assert stand.outcomes() == ["no_gain"] and len(stand.events("pages_reading_started")) == 1
        entry = service.store.unread[stand.row(digest)["item_id"]]
        assert 50 < later_reading.wait(entry) <= 60


def test_5b_with_a_cloud_description_the_file_waits_and_is_described_once(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    cloud(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        sleep(0.3)
        assert runs == [] and rows_of(service, digest)["unread_pages"] == "first"
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.read_whole(digest) and runs == [stand.row(digest)["epoch"]]


@pytest.mark.parametrize("recipient", ["local", "cloud"])
def test_a_failed_description_is_started_again_by_a_reading_only_where_it_costs_nothing(stand, monkeypatch, recipient):
    runs = described(monkeypatch, stand, failing=1)
    if recipient == "cloud":
        cloud(monkeypatch, stand)
    with stand.door() as service:
        digest = left_failed(stand, monkeypatch, service)
        assert rows_of(service, digest)["unread_pages"] == ("due" if recipient == "local" else "person")
        stand.page.up()
        if recipient == "local":
            wait_for(lambda: stand.row(digest)["describe"] == "done")
            assert stand.read_whole(digest) and len(runs) == 2
        else:
            sleep(0.4)
            assert stand.events("pages_reading_started") == [] and groups(service)[0]["count"] == 1 and len(runs) == 1


@pytest.mark.parametrize("recipient, starts", [("cloud", 3), ("local", 5)])
def test_a_reading_gives_no_new_set_of_paid_starts_to_a_description_that_is_being_tried(stand, monkeypatch, recipient, starts):
    """The wait is over, the description fails twice, then the pictures are read. The count goes on where a start costs money."""
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1")
    monkeypatch.setenv("KWIZ_RETRY_SECOND_MS", "600000")
    described(monkeypatch, stand)
    if recipient == "cloud":
        cloud(monkeypatch, stand)
    runs = []

    def failing(item, *args, **kwargs):
        runs.append(item["epoch"])
        if len(runs) == 4:
            monkeypatch.setenv("KWIZ_RETRY_SECOND_MS", "60")
        return door_steps.StepResult("failed", "model_timeout")

    monkeypatch.setattr(door_steps, "describe", failing)
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: len(runs) == 2)
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "failed")
        row = stand.row(digest)
        assert stand.read_whole(digest) and stand.outcomes() == ["published"] and row["describe_reason"] == "attempts_exhausted"
        assert len(runs) == starts and runs == [0, 0] + [row["epoch"]] * (starts - 2)


@pytest.mark.parametrize("still_set_up", [True, False])
def test_5d_a_described_file_is_read_again_only_by_a_person(stand, monkeypatch, still_set_up):
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = left_described(stand, monkeypatch, service)
        before = frozen(stand, digest)
        assert len(runs) == 1
    if not still_set_up:
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
        stand.env = config(stand.root, stand.page.port)
    stand.page.up()
    with stand.door() as service:
        sleep(0.5)
        assert stand.events("pages_reading_started") == [] and frozen(stand, digest) == before
        assert groups(service)[0]["count"] == 1 and rows_of(service, digest)["unread_pages"] == "person"
        if not still_set_up:      # nothing would describe the file again: the press does not cost it its description
            with pytest.raises(DoorError) as refused:
                service.again(digest, 0, OPERATION)
            assert refused.value.code == "model_not_configured" and frozen(stand, digest) == before
            return
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.read_whole(digest) and stand.row(digest)["describe"] == "done")
        assert groups(service) == [] and len(runs) == 2


# --- 5b and 5g: how long a description waits ------------------------------------------------------------------------------------------

def test_5b_a_page_model_that_stays_away_holds_the_description_for_its_time_also_across_a_restart(stand, monkeypatch, caplog):
    caplog.set_level("INFO")
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "2500")
    runs, begun = described(monkeypatch, stand), []
    with stand.door() as service:
        digest = partly_read(stand, service)
        begun.append(monotonic())
        sleep(0.8)
        assert runs == []
    with stand.door() as service:
        turns, real = [], service.store.due
        monkeypatch.setattr(service.store, "due", lambda **options: (turns.append(1), real(**options))[1])
        monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "600000")      # nothing but the end of the wait wakes the worker
        wait_for(lambda: runs)
        assert 2.2 < monotonic() - begun[0] < 4.5 and len(turns) < 12
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert runs == [0] and stand.events("pages_reading_started") == []
        assert rows_of(service, digest)["unread_pages"] == "person"
    assert released(caplog) == ["time"]


def test_5b_both_models_away_for_longer_one_reading_goes_before_the_description(stand, monkeypatch):
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "300")
    runs = described(monkeypatch, stand)
    state = [DOWN]
    container(monkeypatch, state)
    with stand.door() as service:
        digest = partly_read(stand, service)
        sleep(0.8)
        assert runs == [] and stand.row(digest)["describe"] == "waiting"
        monkeypatch.setattr(service._reading, "wake", lambda at: None)       # the container's own recheck is what wakes the worker
        stand.page.up()
        state[0] = dependencies.UP
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.read_whole(digest) and runs == [stand.row(digest)["epoch"]] and stand.outcomes() == ["published"]


def test_5b_after_the_time_one_reading_that_brings_nothing_is_enough(stand, monkeypatch):
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "300")
    runs = described(monkeypatch, stand)
    state = [DOWN]
    container(monkeypatch, state)
    with stand.door() as service:
        digest = partly_read(stand, service)
        sleep(0.5)
        monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "600000")
        monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1000")                   # over since the first conversion, not since the reading
        sleep(0.6)
        stand.page.status = 503
        stand.page.up()
        state[0] = dependencies.UP
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.outcomes() == ["no_gain"] and runs == [0]


@pytest.mark.parametrize("what", ["cloud", "none"])
def test_5b_without_a_local_page_model_nothing_waits(stand, monkeypatch, what):
    runs = described(monkeypatch, stand)
    if what == "cloud":
        made_cloud(stand)
        with stand.door() as service:
            assert service.roles.effective.jobs["read_pages"]
            digest = partly_read(stand, service)
            wait_for(lambda: stand.row(digest)["describe"] == "done")
            assert runs == [0] and rows_of(service, digest)["unread_pages"] == "person"
            stand.page.up()
            sleep(0.4)
            assert stand.page.asked == 0 and stand.events("pages_reading_started") == []      # nothing is paid for by itself
        return
    without_pages(stand)
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        assert runs == [0]


@pytest.mark.parametrize("change", ["removed", "made cloud", "forbidden", "only down"])
def test_5g_a_page_model_that_is_no_longer_local_ends_the_wait_and_one_that_is_down_does_not(stand, monkeypatch, caplog, change):
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        sleep(0.2)
        assert runs == []
    if change == "removed":
        without_pages(stand)
    if change in ("made cloud", "forbidden"):
        made_cloud(stand)
    if change == "forbidden":
        # A cloud model on an instance that forbids them: the service does not start, and the file keeps its wait. The owner takes the
        # page model out of the models file, and the next start describes the file.
        before = frozen(stand, digest)
        monkeypatch.setenv("KOS_LOCAL_MODELS_ONLY", "1")
        with pytest.raises(ModelConfigRefused):
            with stand.door():
                pass
        assert frozen(stand, digest) == before and runs == []
        path = Path(stand.env["KOS_MODELS_CONFIG"])
        without_pages(stand)
        path.write_text(path.read_text().split(CLOUD_PAGES[:20])[0])
    with stand.door() as service:
        if change != "only down":
            wait_for(lambda: stand.row(digest)["describe"] == "done")
            assert runs == [0] and released(caplog) == ["no_reading_left"]
        else:
            sleep(0.5)
            assert runs == [] and rows_of(service, digest)["unread_pages"] == "first" and released(caplog) == []


def test_5g_a_clock_that_was_set_back_does_not_lengthen_the_wait(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "1500")
    with stand.door() as service:
        digest = partly_read(stand, service)
        real = later_reading.now
        monkeypatch.setattr(later_reading, "now", lambda: real()._replace(wall=real().wall - timedelta(days=3)))
        sleep(0.5)
        assert runs == []
        with service.changed:
            service.changed.notify_all()
        wait_for(lambda: runs, 4)
        assert stand.outcomes() == [] and digest


def test_5b_enrich_again_on_a_finished_file_goes_at_once_and_no_reading_comes_in_between(stand, monkeypatch):
    runs = described(monkeypatch, stand, failing=1)
    state = [dependencies.UP]
    container(monkeypatch, state)
    with stand.door() as service:
        digest = left_failed(stand, monkeypatch, service)
        monkeypatch.setattr(service, "_describe_refusal", lambda item: None)
        state[0] = DOWN
        with service.changed:
            service._apply_checks([(row, DOWN, "failure") for row in service._rows if row.name == dependencies.CONTAINER])
        service.again(digest, 0, OPERATION, step="describe")
        wait_for(lambda: stand.row(digest)["describe"] == "waiting")
        stand.page.up()
        sleep(0.4)
        assert stand.events("pages_reading_started") == [] and "unread_pages" not in rows_of(service, digest)
        assert groups(service, "pages_waiting") == []
        state[0] = dependencies.UP
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert len(runs) == 2 and stand.events("pages_reading_started") == [] and not stand.read_whole(digest)


# --- 5a, 5c: what a reading loses, and what cannot be judged ----------------------------------------------------------------------------

def test_5a_a_reading_that_gains_two_pictures_and_loses_one_is_not_published(stand, monkeypatch, caplog):
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={1: "read", 2: "read", 3: "read"}))
    stand.page.down()
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        before = frozen(stand, digest)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={1: "model_refused", 2: "read", 3: "read"}))
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.outcomes() == ["loss"] * 3 and runs == [before[0]["epoch"]]
        assert "Picture 1: Visible words." in json.loads(stand.row(digest)["note"])["markdown"]
        assert consistent(stand, digest)["provenance"] == before[0]["provenance"] and stand.files() == before[1]
    lines = [line for line in caplog.text.splitlines() if "[PAGES_READING_ENDED]" in line]
    assert len(lines) == 3 and all("outcome=loss" in line and "gained=2" in line and "lost=1" in line for line in lines)
    assert released(caplog) == ["no_reading_left"]


def test_5a_a_part_gained_is_published_and_the_description_waits_on(stand, monkeypatch):
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={5: "model_unreachable"}))
        monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "1200")
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["published"])
        sleep(0.3)
        assert stand.lost(digest) == {"model_unreachable": 1} and stand.row(digest)["describe"] == "waiting" and runs == []
        assert rows_of(service, digest)["unread_pages"] == "first"
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        assert stand.read_whole(digest) and runs == [stand.row(digest)["epoch"]]


@pytest.mark.parametrize("what", ["absent", "damaged", "earlier reader"])
def test_5c_a_note_whose_receipt_cannot_be_judged_is_described_at_once_and_read_by_a_person(stand, monkeypatch, what):
    runs = described(monkeypatch, stand)
    state = [DOWN]
    container(monkeypatch, state)
    with stand.door() as service:
        digest = partly_read(stand, service)
    receipt = next((stand.instance / "docling").glob("*.json"))
    kept = receipt.read_bytes()
    if what == "absent":
        receipt.unlink()
    elif what == "damaged":
        receipt.write_bytes(kept + b" ")
    else:
        saved = json.loads(stand.row(digest)["provenance"])
        del saved["comparison_receipt_sha256"]
        stand.write("UPDATE items SET provenance = ?", (json.dumps(saved),))
    monkeypatch.setattr(door_steps, "describe", lambda item, *a, **k: (runs.append(item["epoch"]), door_steps.StepResult(
        "done", "described", door_steps._note(json.loads(item["note"])["markdown"] + "\nDescribed.\n"), model="m-local"))[1])
    stand.page.up()
    state[0] = dependencies.UP
    with stand.door() as service:
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        sleep(0.2)
        assert runs == [0] and stand.events("pages_reading_started") == [] and rows_of(service, digest)["unread_pages"] == "person"


@pytest.mark.parametrize("what", ["versions", "pictures", "held"])
def test_5c_a_conversion_that_cannot_be_compared_is_the_last_one(stand, monkeypatch, what):
    runs = described(monkeypatch, stand)
    change = {"versions": lambda report: report.update(versions={"docling": "3"}), "pictures": lambda report: report["office"]["slots"].pop(),
              "held": lambda report: report.update(status="held")}[what]
    with stand.door() as service:
        digest = partly_read(stand, service)
        before = frozen(stand, digest)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(change=change))
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        sleep(0.2)
        assert stand.outcomes() == ["not_comparable"] and runs == [0] and stand.files() == before[1]
        assert rows_of(service, digest)["unread_pages"] == "person"


def test_a_file_whose_receipt_shows_nothing_left_by_an_outage_waits_for_nothing(stand, monkeypatch, caplog):
    """The counts find the file, the receipt decides: what an earlier release counted for a scan that its second reader had read."""
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)

    def scans(report):
        for slot in report["office"]["slots"]:
            slot["outcome"] = "read"

    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(change=scans))
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        stand.page.up()
        sleep(0.3)
        assert runs == [0] and stand.events("pages_reading_started") == []
    assert "reason=pages_waiting" not in caplog.text and "[PAGES_RECEIPT_READ]" in caplog.text


# --- 5f: a description that an earlier release ended because Docker was stopped ----------------------------------------------------------

@pytest.mark.parametrize("pages", ["up", "down"])
def test_5f_a_description_ended_by_an_earlier_release_is_opened_after_the_pictures(stand, monkeypatch, pages):
    runs = described(monkeypatch, stand)
    container(monkeypatch, [DOWN])
    with stand.door() as service:
        digest = partly_read(stand, service)
    with closing(DoorStore(stand.instance)) as store:
        store.finish_description(store.item(digest), "u2", "skipped", "model_not_configured", None, None, 1, check="image_missing")
        store.db.execute("UPDATE events SET fields = json_remove(fields, '$.daemon') WHERE change = 'description_skipped'")
        store.db.commit()
    container(monkeypatch, [dependencies.UP])
    if pages == "up":
        stand.page.up()
    else:
        monkeypatch.setenv("KWIZ_PICTURES_WAIT_MS", "2500")
    with stand.door() as service:
        if pages == "down":
            sleep(0.6)
            assert runs == [] and stand.row(digest)["describe"] == "skipped" and rows_of(service, digest)["unread_pages"] == "due"
            # It waits for its pictures like the others of the group, and nobody is sent to look for an image.
            assert [(group["stage"], group["state"], group["count"]) for group in groups(service, "pages_waiting")] == [("describe", "held", 1)]
            assert groups(service, "model_not_configured") == []
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        sleep(0.2)
        assert runs == [stand.row(digest)["epoch"]] and stand.read_whole(digest) == (pages == "up")


@pytest.mark.parametrize("reason, by_itself", [("model_unreachable", True), ("model_timeout", True), ("model_refused", False), ("a_reason_of_tomorrow", False)])
def test_7_a_file_stored_by_the_earlier_release(stand, reason, by_itself):
    with stand.door() as service:
        digest = partly_read(stand, service)
    stand.write("UPDATE items SET convert_jobs_not_run = ?", (json.dumps([{"job": "read_pages", "reason": reason, "units": 5}]),))
    stand.page.up()
    with stand.door() as service:
        if not by_itself:
            sleep(0.4)
            assert stand.events("pages_reading_started") == [] and groups(service)[0]["count"] == 1
            service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.read_whole(digest))
        assert groups(service) == []
        consistent(stand, digest)


@pytest.mark.parametrize("reasons, counted", [
    (["picture_beside"], 0), (["frame_limit"], 0), (["frame_bytes_limit"], 0), (["text_incomplete"], 0), (["no_ocr"], 0),
    (["region_geometry_unsupported"], 0), (["model_not_configured"], 1), (["egress_not_allowed"], 1), (["picture_beside", "model_refused"], 1), (["model_budget"], 1)])
def test_the_group_leaves_out_what_another_conversion_cannot_change(stand, reasons, counted):
    with stand.door() as service:
        digest = partly_read(stand, service)
    stand.write("UPDATE items SET convert_jobs_not_run = ?", (json.dumps([{"job": "read_pages", "reason": reason, "units": 1} for reason in reasons]),))
    with stand.door() as service:
        wait_for(lambda: stand.row(digest)["describe"] != "waiting")       # until then the file is in no group
        assert sum(group["count"] for group in groups(service)) == counted


# --- B3 and what the feed and the status say ------------------------------------------------------------------------------------------

def shelf(stand, monkeypatch, service):
    """Three files whose descriptions are due, three with pictures to read, all held; then nothing is down but no turn was taken."""
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=0))
    plain = []
    for name in ("p1", "p2", "p3"):
        path, digest = stand.source(name + ".docx", "nothing lost " + name)
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        plain.append(digest)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
    return plain, [partly_read(stand, service, f"{n}.docx", f"file {n}") for n in ("r1", "r2", "r3")]


def test_10_new_files_first_then_readings_and_descriptions_take_turns_and_the_positions_agree(stand, monkeypatch):
    described(monkeypatch, stand)
    state = [DOWN]
    container(monkeypatch, state)
    taken, start = [], later_reading.LaterReading.start
    with stand.door() as service:
        plain, unread = shelf(stand, monkeypatch, service)
        real = service.store.started
        monkeypatch.setattr(service.store, "started", lambda item, unit, step: (taken.append((item["sha256"], step)), real(item, unit, step))[1])

        def read(self, at):
            answer = start(self, at)
            if answer is not None:
                taken.append((answer[0]["sha256"], "read"))
            return answer

        monkeypatch.setattr(later_reading.LaterReading, "start", read)
        new = [stand.source(name + ".docx", "a new file " + name) for name in ("n1", "n2")]
        with service.changed:
            # One moment in which everything may start: what the queue says is what the worker then does.
            rows = [service._reading.row, *(row for row in service._rows if row.name == dependencies.CONTAINER)]
            service._apply_checks([(row, dependencies.UP, "recheck") for row in rows])
            for path, digest in new:
                assert service.store.receive(path, digest, "docx")[0] == "accepted"
            entries = service.queue_view(20, "look")["entries"]
            positions = [rows_of(service, entry["sha256"])["position"] for entry in entries]
            state[0] = dependencies.UP
            stand.page.up()
        expected = [(digest, "convert") for _, digest in new] + [one for pair in zip(unread, plain) for one in ((pair[0], "read"), (pair[1], "describe"))]
        assert [entry["sha256"] for entry in entries] == [digest for digest, _ in expected]
        assert positions == list(range(1, 9)) == [entry["position"] for entry in entries]
        wait_for(lambda: all(stand.row(digest).get("describe") == "done" for digest in [*plain, *unread, *(digest for _, digest in new)]))
        assert taken[:8] == expected
        assert [step for _, step in taken].count("read") == 3 and [step for _, step in taken].count("describe") == 8


def test_a_new_file_waits_for_one_reading_only(stand, monkeypatch):
    described(monkeypatch, stand)
    with stand.door() as service:
        first = partly_read(stand, service)
        second = partly_read(stand, service, "b.docx", "another")
        inside, go = held_reading(stand, monkeypatch)
        stand.page.up()
        assert inside.wait(20)                                    # the reading of the first file runs
        path, new = stand.source("new.docx", "a new file")
        stand.submit(service, path, new)
        go.set()
        wait_for(lambda: all(stand.row(d).get("describe") == "done" for d in (first, second, new)))
    units = [(change, fields.get("step")) for _, change, fields in stand.events() if change == "pages_reading_started"
             or change == "step_started" and not (fields["step"] == "convert" and fields["epoch"])]
    assert units[:4] == [("step_started", "convert"), ("step_started", "convert"), ("pages_reading_started", None), ("step_started", "convert")]


def test_the_fewest_readings_go_first():
    entry = lambda item, receipt, starts: later_reading.Unread(item, "", 1, receipt, 1, 1, 0, True, "waiting", False, starts, None, False, None, "")   # noqa: E731
    entries = [entry("a", 1, 2), entry("b", 9, 0), entry("c", 3, 0)]
    assert [found.item_id for found in sorted(entries, key=later_reading.rank)] == ["c", "b", "a"]


def test_a_file_that_waits_for_a_reading_stays_final_and_the_counts_say_so(stand):
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        assert service.get(digest, 0, "look")["final"] is True
        with service.changed:
            service._reading.saw(PAGES_ROW, "up")
            row, counts = rows_of(service, digest), service.items(0, 10, "look")["counts"]
        assert row["final"] is True and row["activity"] == "waiting" and row["position"] == 1
        assert counts["final"] == 1 and counts["waiting"] == 1 and counts["failed"] == 0


def test_the_feed_hides_the_readings_and_shows_a_published_one_as_a_start_under_its_number(stand):
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        stand.page.up()
        wait_for(lambda: stand.read_whole(digest) and stand.row(digest)["describe"] == "skipped")
        feed = service.changes(0, 1000, digest, "look")["items"]
        number = stand.events("pages_reading_started")[0][0]
        assert not [event for event in feed if event["change"].startswith("pages_reading")]
        again = [event for event in feed if event["change"] == "started_again"]
        assert [(event["epoch"], event["seq"] > number) for event in again] == [(number, True)]
        after = [event for event in feed if event["seq"] > again[0]["seq"]]
        assert [event["change"] for event in after] == ["step_started", "converted", "note_written", "step_finished",
                                                        "step_started", "description_skipped", "step_finished"]
        assert {event["epoch"] for event in after} == {number} == {stand.row(digest)["epoch"]}
        assert stand.row(digest)["publication_seq"] == [event["seq"] for event in after if event["change"] == "note_written"][-1]


def test_a_scheduled_retry_of_the_description_survives_a_reading_that_ended_and_a_restart(stand, monkeypatch):
    described(monkeypatch, stand)
    container(monkeypatch, [DOWN])
    with stand.door() as service:
        digest = partly_read(stand, service)
    with closing(DoorStore(stand.instance)) as store:
        item = store.item(digest)
        store.schedule_retry(item, "describe", "model_timeout", "2999-01-01T00:00:00+00:00", 1)
        number = later_reading.begin(store, item, "u")
        later_reading.end(store, item["item_id"], number, "no_gain", 5)
        assert list(store.scheduled_retries()) == [item["item_id"]]


def test_the_set_in_memory_equals_the_store_after_every_change(stand):
    with stand.door() as service:
        digest = partly_read(stand, service)
        with service.changed:
            assert service.store.unread == later_reading.load(service.store.db) != {}
        stand.page.status = 503
        stand.page.up()
        wait_for(lambda: stand.outcomes())
        with service.changed:
            assert service.store.unread == later_reading.load(service.store.db)
            assert service.store.unread[stand.row(digest)["item_id"]].starts >= 1
        stand.page.status = 200
        wait_for(lambda: stand.read_whole(digest))
        with service.changed:
            assert service.store.unread == later_reading.load(service.store.db) == {}


def test_the_log_tells_the_reading(stand, caplog):
    caplog.set_level("INFO")
    with stand.door() as service:
        digest = partly_read(stand, service)
        stand.page.up()
        wait_for(lambda: stand.read_whole(digest))
        wait_for(lambda: "[PAGES_READ]" in caplog.text)
    lines = [line for line in caplog.text.splitlines() if "[PAGES_READ" in line]
    assert "PAGES_READING_STARTED" in lines[0] and "reading=" in lines[0] and "from_epoch=0" in lines[0]
    assert "[PAGES_READ]" in lines[1] and "unread=0" in lines[1] and "unread_before=5" in lines[1]


@pytest.mark.parametrize("waits_for", ["its minute", "the page model"])
def test_the_worker_sleeps_until_a_reading_is_due_and_then_wakes_by_itself(stand, monkeypatch, waits_for):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "1500")
    monkeypatch.setenv("KWIZ_DEPENDENCY_RECHECK_MS", "1500" if waits_for == "the page model" else "60")
    stand.page.status = 503
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        if waits_for == "its minute":
            stand.page.up()
            wait_for(lambda: stand.outcomes() == ["no_gain"])
        turns, real = [], service.store.due
        monkeypatch.setattr(service.store, "due", lambda **options: (turns.append(1), real(**options))[1])
        stand.page.status = 200
        sleep(0.8)
        assert len(turns) <= 2 and not stand.read_whole(digest)      # nothing turns while the time has not come
        stand.page.up()
        wait_for(lambda: stand.read_whole(digest), 5)                # and nothing but the clock wakes the worker


def test_a_file_that_can_never_be_read_holds_neither_the_loop_nor_the_queue(stand, monkeypatch):
    """Its original is gone, so each of its readings fails at once. The others are read, a new file is converted, and it waits for a person."""
    with stand.door() as service:
        lost = partly_read(stand, service, "gone.docx", "the original goes away")
        good = partly_read(stand, service, "good.docx", "a good one")
        (stand.root / "gone.docx").unlink()
        before = stand.row(lost)
        stand.page.up()
        wait_for(lambda: stand.read_whole(good))
        path, new = stand.source("new.docx", "a new file")
        stand.submit(service, path, new)
        wait_for(lambda: stand.read_whole(new))
        wait_for(lambda: rows_of(service, lost)["unread_pages"] == "person")
        assert stand.outcomes().count("failed") == 3 and not service.aborted
        after = stand.row(lost)
        assert (after["note"], after["epoch"], after["provenance"]) == (before["note"], before["epoch"], before["provenance"])
        turns, real = [], service.store.due
        monkeypatch.setattr(service.store, "due", lambda **options: (turns.append(1), real(**options))[1])
        sleep(0.5)
        assert turns == [] and service.worker_state["state"] == "idle"


def test_a_row_that_cannot_be_understood_stops_neither_the_start_nor_the_others(stand):
    with stand.door() as service:
        broken = partly_read(stand, service, "a.docx", "one")
        good = partly_read(stand, service, "b.docx", "two")
    stand.write("UPDATE items SET convert_jobs_not_run = 'not json' WHERE sha256 = ?", (broken,))
    stand.page.up()
    with stand.door() as service:
        wait_for(lambda: stand.read_whole(good))
        assert not service.aborted


def test_a_comparison_that_raises_ends_the_readings_of_the_file_and_not_the_worker(stand, monkeypatch, caplog):
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        before = frozen(stand, digest)

        def broken(*args):
            raise KeyError("fictional")

        monkeypatch.setattr(later_reading.page_outcomes, "compare", broken)
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        sleep(0.3)
        assert stand.outcomes() == ["not_comparable"] and runs == [0] and stand.files() == before[1] and not service.aborted
        assert rows_of(service, digest)["unread_pages"] == "person"
        path, new = stand.source("new.docx", "a new file")
        stand.submit(service, path, new)
        wait_for(lambda: stand.read_whole(new))
    assert any("UNIT_FAILED" in line and "stage=comparison" in line and "error_class=KeyError" in line for line in caplog.messages)
    assert not any("WORK_ABORTED" in line for line in caplog.messages)


def test_a_decision_that_raises_ends_the_reading_and_not_the_worker(stand, monkeypatch):
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "600000")
    with stand.door() as service:
        digest = partly_read(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "skipped")
        before = frozen(stand, digest)

        def broken(*args):
            raise ValueError("fictional")

        monkeypatch.setattr(later_reading, "stored_route", broken)
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["failed"])
        assert frozen(stand, digest) == before and not service.aborted
        path, new = stand.source("new.docx", "a new file")
        stand.submit(service, path, new)
        wait_for(lambda: stand.read_whole(new))


def test_what_a_turn_decides_about_a_reading_agrees_at_every_moment_around_its_time(stand, monkeypatch):
    """With one reading of the clock per turn, a turn checks, starts or sleeps for a time that is ahead: never none of them."""
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "60000")
    stand.page.status = 503
    with stand.door() as service:
        digest = partly_read(stand, service)
        stand.page.up()
        wait_for(lambda: stand.outcomes() == ["no_gain"])
        with service.changed:
            reading, entry = service._reading, service.store.unread[stand.row(digest)["item_id"]]
            base = later_reading.now()
            due = later_reading.wait(entry, base)
            for offset in (-1, -0.001, -0.000001, 0, 0.000001, 0.001, 1):
                turn = later_reading.Now(base.steady + due + offset, base.wall + timedelta(seconds=due + offset))
                for state, age in (("up", 0), ("up", 10 ** 6), ("down", 0), ("down", 10 ** 6)):
                    reading._seen = {row.name: (state, turn.steady - age) for row in reading.needs}
                    checks, ready, wake = reading.checks([], turn), reading.ready(turn), reading.wake(turn)
                    if offset < -0.00001:
                        assert (checks, ready) == ([], []) and wake > 0
                    elif offset > 0:
                        assert checks or ready or wake > 0, (offset, state, age)
                        assert bool(checks) == (age > 0) and (not ready or state == "up")
