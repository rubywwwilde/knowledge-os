"""Independent SPEC-003 probe using the real root startup and real loopback service."""

import argparse
from contextlib import closing, contextmanager
import http.client
import json
import os
from pathlib import Path
import re
import signal
import socket
import sqlite3
import subprocess
import sys
from time import monotonic, sleep, time
from urllib.parse import quote, urlsplit
from uuid import uuid4

import yaml

from check_http_service import fixture, sha, write_profile
from service_env import clean_environment

SCENARIOS = Path(__file__).resolve().parent
REPO = SCENARIOS.parents[2]


def until(find, label, seconds=30):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        value = find()
        if value:
            return value
        sleep(0.04)
    raise AssertionError(f"Timed out: {label}")


def request(port, method, route, body=None, token=None, expected=200):
    headers = {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if body is not None:
        headers["Content-Type"] = "application/json"
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=4)) as connection:
        connection.request(method, route, None if body is None else json.dumps(body), headers)
        response = connection.getresponse()
        data = response.read()
        assert response.status == expected, (method, route, response.status)
        return data


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def listener(pid, port):
    result = subprocess.run(
        ["/usr/sbin/lsof", "-nP", "-a", "-p", str(pid), "-iTCP", "-sTCP:LISTEN"],
        capture_output=True, text=True,
    )
    return result.stdout.count("LISTEN") == 1 and f"127.0.0.1:{port} (LISTEN)" in result.stdout


def listening(port):
    with socket.socket() as sock:
        sock.settimeout(0.25)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def atomic_json(path, value):
    pending = path.with_suffix(".tmp")
    pending.write_text(json.dumps(value))
    pending.replace(path)


def json_lines(path):
    if not path.exists():
        return []
    rows = []
    for line in path.read_text().splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def sql_rows(path, sql, params=()):
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        try:
            return [dict(row) for row in db.execute(sql, params)]
        except sqlite3.OperationalError as error:
            if "no such table:" in str(error):
                return []
            raise


def record(evidence, label, **fields):
    with (evidence / "observed.jsonl").open("a") as target:
        print(json.dumps({"label": label, **fields}), file=target)
    print(label, flush=True)


def version_id(digest):
    return f"sha256:{digest}"


# The variables a driver passes from its own environment when it means to run against a model: each by name.
MODEL_VARIABLES = (
    "OPENAI_API_KEY", "MEMORY_OS_PAGE_MODEL", "MEMORY_OS_PAGE_ENDPOINT", "MEMORY_OS_TEXT_MODEL",
    "MEMORY_OS_TEXT_ENDPOINT", "MEMORY_OS_VISUAL_LANGUAGE", "MEMORY_OS_WHISPER_MODEL", "MEMORY_OS_WHISPER_GPU",
    "MEMORY_OS_SPEECH_TEXT_MODEL", "MEMORY_OS_SPEECH_TEXT_ENDPOINT", "MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256",
    "MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_ALLOWED_SHA256", "MEMORY_OS_ALLOWED_PAGES",
    "MEMORY_OS_ALLOWED_MODEL",
)


class Host:
    # Variables of the caller's environment that reach the host; none unless a driver that means to run against a
    # model sets `Host.allow = MODEL_VARIABLES`.
    allow = ()

    def __init__(self, root, name, *, controlled=False, persisted=None):
        self.root = root / name
        self.root.mkdir()
        self.control = self.root / "controls"
        self.control.mkdir(mode=0o700)
        self.data = (persisted or self.root) / "data"
        self.blobs = (persisted or self.root) / "blobs"
        self.data.mkdir(exist_ok=True)
        self.blobs.mkdir(exist_ok=True)
        self.instance = self.data / "mdfy-pipeline"
        self.port = free_port()
        self.out = self.root / "stdout"
        self.err = self.root / "stderr"
        self.process = None
        self.owned = None
        self.controlled = controlled

    @contextmanager
    def run(self):
        # No provider key and no `MEMORY_OS_*` setting of the developer reaches the host or its service.
        environment = clean_environment(allow=self.allow)
        for name in ("WEB_DIR", "ALLOWED_HOST"):
            environment.pop(name, None)
        preload = f"--import={SCENARIOS / 'host_acceptance_driver.mjs'}"
        environment.update(
            DATA_DIR=str(self.data), BLOB_DIR=str(self.blobs), PORT=str(self.port),
            PIPELINE_ACCEPTANCE_DIR=str(self.control),
            NODE_OPTIONS=preload, PYTHONDONTWRITEBYTECODE="1",
        )
        if self.controlled:
            shim = self.root / "bin"
            shim.mkdir()
            executable = shim / "uv"
            executable.write_text(f"#!{sys.executable}\n"
                                  f"import runpy, sys\nsys.path.insert(0, {str(SCENARIOS)!r})\nsys.argv.insert(1, '--child')\n"
                                  f"runpy.run_path({str(Path(__file__).resolve())!r}, run_name='__main__')\n")
            executable.chmod(0o700)
            environment["PATH"] = f"{shim}:{environment['PATH']}"
        with self.out.open("wb") as out, self.err.open("wb") as err:
            self.process = subprocess.Popen(
                ["pnpm", "start"], cwd=REPO, env=environment, stdout=out, stderr=err, start_new_session=True,
            )
            try:
                until(self.online, "root pnpm start", seconds=35)
                yield self
            finally:
                self.stop()

    def online(self):
        assert self.process.poll() is None, "Host exited"
        return listening(self.port)

    def ready(self, after=None):
        """The worker the host owns now; with `after`, the one that replaced the worker with that pid."""
        path = self.control / "ready.json"
        self.owned = until(lambda: next(iter(
            [found for found in [json.loads(path.read_text())] if after is None or found["pid"] != after]
        ), None) if path.is_file() else None, "owned child ready", 35 if after is None else 60)
        self.pipeline_port = urlsplit(self.owned["origin"]).port
        assert self.pipeline_port != self.port
        assert urlsplit(self.owned["origin"]).hostname == "127.0.0.1"
        return self.owned

    def stop(self, *, assert_clean=False):
        if self.process is None:
            return
        port = getattr(self, "pipeline_port", None)
        path = self.control / "ready.json"
        owned = self.owned or (json.loads(path.read_text()) if path.is_file() else {})
        process_rows = subprocess.run(
            ["/bin/ps", "-axo", "pid=,pgid="], capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        owned_groups = {self.process.pid, owned.get("launcherPid")}
        descendants = {int(pid) for line in process_rows for pid, group in [line.split()]
                       if int(group) in owned_groups}
        started = monotonic()
        if self.process.poll() is None:
            # Signal the actual runtime, letting its scope and pnpm unwind normally.
            listening_pid = subprocess.run(
                ["/usr/sbin/lsof", "-t", "-nP", f"-iTCP:{self.port}", "-sTCP:LISTEN"],
                capture_output=True, text=True,
            ).stdout.splitlines()
            node_pid = next((int(pid) for pid in listening_pid if int(pid) in descendants), self.process.pid)
            os.kill(owned.get("nodePid", node_pid), signal.SIGTERM)
        try:
            self.process.wait(timeout=15)
            if assert_clean:
                until(lambda: not listening(self.port) and (port is None or not listening(port))
                      and not any(alive(pid) for pid in descendants),
                      "owned processes and listeners stopped", max(0.1, 15 - (monotonic() - started)))
        finally:
            if self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
                self.process.wait(timeout=5)
            for name in ("pid", "launcherPid"):
                if name in owned and alive(owned[name]):
                    os.kill(owned[name], signal.SIGKILL)
        self.process = None
        self.shutdown_pids = sorted(descendants)
        return monotonic() - started

    def browse(self, path):
        return json.loads(request(self.port, "GET", f"/folders/browse?path={quote(str(path))}"))

    def own_object(self):
        """One invented object, over MCP: a new, empty library whose pipeline is on takes no folder before its owner and graph are
        set up (apps/server/src/FirstFolder.ts), and these checks need no graph."""
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "MCP-Protocol-Version": "2025-06-18"}
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)) as connection:
            def post(message):
                connection.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", **message}), headers)
                response = connection.getresponse()
                return response, response.read()
            started, _ = post({"id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "scenario", "version": "1"}}})
            headers["Mcp-Session-Id"] = started.getheader("mcp-session-id")
            post({"method": "notifications/initialized"})
            _, made = post({"id": 2, "method": "tools/call",
                            "params": {"name": "create_object", "arguments": {"name": "An invented book"}}})
            assert json.loads(made)["result"]["isError"] is False

    def watch(self, folder):
        if not (self.data / "watched-folders.json").exists():
            self.own_object()
        return json.loads(request(self.port, "POST", "/folders", {"path": str(folder)}))

    def content(self, digest):
        return request(self.port, "GET", f"/content/{version_id(digest)}")

    def lake(self, name):
        data = self.data / "sync.sqlite"
        rows = sql_rows(data, "SELECT args FROM events WHERE name = ? ORDER BY seq_num", (name,))
        return [json.loads(row["args"]) for row in rows]

    def versions(self, digest):
        return [row for row in self.lake("v1.FileVersionStarted") if row["contentId"] == version_id(digest)]

    def wait_version(self, digest):
        return until(lambda: self.versions(digest), f"Lake version {digest}")

    def pass_finished(self, digest):
        rows = sql_rows(self.data / "watched-files.sqlite", "SELECT * FROM files WHERE content_id = ?",
                        (version_id(digest),))
        return rows[0] if rows else None

    def pipeline(self, route, *, expected=200):
        return json.loads(request(self.pipeline_port, "GET", route, token=self.owned["token"], expected=expected))

    def item(self, digest, *, expected=200):
        return self.pipeline(f"/v1/notes/{digest}", expected=expected)

    def feed(self, ref=None):
        events = []
        cursor = 0
        while True:
            path = f"/v1/changes?limit=2&after_event={cursor}"
            page = self.pipeline(path + (f"&item={ref}" if ref else ""))
            events.extend(page["items"])
            if not page["more_items"]:
                return events
            assert page["next_event"] > cursor
            cursor = page["next_event"]

    def events(self):
        return json_lines(self.control / "driver.jsonl")

    def traces(self):
        return [row for row in json_lines(self.err) if "block" in row]

    def trace(self, block, digest=None):
        def matching():
            return next((row for row in self.traces() if row["block"] == block
                         and (digest is None or row.get("digest") == digest)), None)
        return until(matching, f"trace {block} {digest}")

    def result(self, digest, *, success=None):
        def matching():
            for event in self.events():
                result = event.get("result")
                if result and result.get("digest") == digest and (success is None or result["ok"] == success):
                    return result
        return until(matching, f"host result {digest}")

    def issue(self, method, digest, baseline=None):
        commands = self.control / "commands"
        name = uuid4().hex
        atomic_json(commands / (name + ".request"), {"method": method, "contentId": version_id(digest),
                                                  **({"baseline": baseline} if baseline is not None else {})})
        answer = commands / (name + ".answer")
        return lambda: json.loads(answer.read_text()) if answer.exists() else None

    def hold(self, boundary):
        (self.control / f"hold-{boundary}").touch()

    def release(self, boundary):
        (self.control / f"hold-{boundary}").unlink()

    def boundaries(self, boundary):
        events = json_lines(self.control / "child.jsonl")
        return sum(1 for event in events if event.get("boundary") == boundary)


def child_shim(arguments):
    # Intercept exactly the documented launch in the isolated host PATH: the environment sync, which has
    # nothing to do here, then the migration and the service start after it (both under the same control).
    if arguments == ["sync", "--locked"]:
        return
    assert arguments[:5] == ["run", "--locked", "--no-sync", "memory-os", arguments[4]]
    assert arguments[4] in {"migrate", "serve"} and arguments[5] == "--instance"
    assert len(arguments) == 7
    instance = Path(arguments[6]).resolve()
    control = Path(os.environ["PIPELINE_ACCEPTANCE_DIR"])
    trace = os.open(control / "child.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    os.set_inheritable(trace, True)
    # The test control dir is read-only in the child. QA receives observations via the
    # preopened, dedicated trace descriptor, whose messages never contain source bytes.
    command = ["sandbox-exec", "-p", write_profile(instance, "door.sqlite3"),
               sys.executable, "-B", str(Path(__file__).resolve()), "--controlled-worker",
               str(instance), str(trace), arguments[4]]
    os.execvp(command[0], command)


def controlled_worker(instance, trace, command="serve"):
    from memory_os.cli import main
    from memory_os.door import DoorHooks

    control = Path(os.environ["PIPELINE_ACCEPTANCE_DIR"])

    def log(fields):
        os.write(trace, (json.dumps(fields) + "\n").encode())

    def observe(name, stopping):
        log({"boundary": name})
        marker = control / f"hold-{name}"
        deadline = monotonic() + 60
        while marker.exists() and not stopping.is_set() and monotonic() < deadline:
            stopping.wait(0.025)
        if marker.exists() and not stopping.is_set():
            raise RuntimeError("Acceptance worker barrier timed out")

    native_connect = sqlite3.connect

    def account(statement):
        verb = statement.split()[0].rstrip(";").upper()
        if verb in {"SELECT", "BEGIN", "COMMIT", "ROLLBACK"}:
            return
        if verb == "PRAGMA" and "=" not in statement:
            return
        if "%PDF-" in statement or verb not in {"CREATE", "INSERT", "UPDATE", "PRAGMA"}:
            log({"sql": "unexpected", "head": " ".join(statement.split()[:6]) if verb == "ALTER" else None})
            return
        # The head of a schema statement (no values) names what it does, for the checks that name statements.
        log({"sql": verb, "head": " ".join(statement.split()[:6])} if verb in {"CREATE", "PRAGMA"} else {"sql": verb})

    def connect(*args, **kwargs):
        db = native_connect(*args, **kwargs)
        db.set_trace_callback(account)
        return db

    sqlite3.connect = connect
    adapter = DoorHooks(pre_take=lambda stop: observe("pre_take", stop),
                        post_start=lambda stop: observe("post_start", stop),
                        wait_entered=lambda stop: observe("wait_entered", stop))
    return main([command, "--instance", instance], hooks=adapter)


def write_placement(staging, directory, name, fixture_name):
    source, digest, sentence = fixture(staging, fixture_name)
    # Make the finished synthetic file eligible for the normal settle check.
    earlier = time() - 8
    os.utime(source, (earlier, earlier))
    path = directory / name
    source.replace(path)
    return path, digest, sentence


def same_note(host, result, digest, sentence, baseline=None):
    assert result["ok"] and result["digest"] == digest, result
    item = host.item(digest)
    assert item["final"] and item["epoch"] == result["epoch"] and item["item_id"] == result["itemId"]
    markdown = item["note"]["markdown"]
    assert result["markdown"] == markdown
    _, header, body = re.split(r"^---$", markdown, maxsplit=2, flags=re.M)
    assert yaml.safe_load(header)["sha256"] == digest and yaml.safe_load(header)["kind"] == "pdf"
    assert body == f"\n\n{sentence}\n"
    assert sha(markdown.encode()) == item["note"]["sha256"] == result["markdownSha256"]
    assert sha(body[2:].encode()) == result["bodySha256"]
    assert host.blobs / digest == Path(item["source"])
    assert sha(host.content(digest)) == digest
    events = host.feed(digest)
    done = [event for event in events if event.get("epoch") == result["epoch"]]
    assert [event["change"] for event in done] == ["step_started", "converted", "note_written", "step_finished",
                                                   "step_started", "description_skipped", "step_finished"]
    done = done[:4]  # the conversion unit; the description unit that follows it is skipped (no text role)
    assert done[0]["unit"] == done[-1]["unit"] == result["unit"]
    assert done[2]["note_sha256"] == result["markdownSha256"] and done[-1]["outcome"] == "done"
    if baseline is not None:
        assert result["epoch"] > baseline
        restarts = [event for event in events if event["change"] == "started_again" and event["seq"] > baseline]
        assert restarts[0]["seq"] == result["epoch"]
    return events


def create_sources(root, label):
    inbox = root / (label + "-incoming")
    staging = root / (label + "-staging")
    inbox.mkdir()
    staging.mkdir()
    return inbox, staging


def ac1(root):
    with Host(root, "normal").run() as host:
        ready = host.ready()
        assert host.browse(root)["path"] == str(root)
        assert listener(ready["pid"], host.pipeline_port)
        status = host.pipeline("/v1/status")
        assert status["workers"] == [{"state": "idle"}]
        assert status["models"] == {"text": False, "page": False, "flag": False}
        host.trace("READY_VALIDATED")
        elapsed = host.stop(assert_clean=True)
        assert elapsed < 15
        record(root, "AC-1 normal startup", pids=host.shutdown_pids, elapsed=elapsed)

    refused = Host(root, "contended")
    refused.instance.mkdir()
    fixed_token = uuid4().hex + uuid4().hex
    with (refused.root / "independent.log").open("wb") as log:
        owner = subprocess.Popen(
            [sys.executable, "-B", "-m", "memory_os.cli", "serve", "--instance", str(refused.instance)],
            stdout=subprocess.PIPE, stderr=log, env=clean_environment(MEMORY_OS_DOOR_TOKEN=fixed_token),
        )
        try:
            from check_http_service import line
            ready = line(owner.stdout)
            owner_port = urlsplit(ready["url"]).port
            with refused.run() as host:
                error = host.trace("STARTUP_FAILED")
                assert error["reason"] == "instance_in_use", error
                inbox, staging = create_sources(root, "contended")
                host.watch(inbox)
                source, digest, _ = write_placement(staging, inbox, "first", "contended")
                assert len(host.wait_version(digest)) == 1 and host.content(digest) == source.read_bytes()
                # The offer stays in the intake while the independent owner holds the instance: the refused start
                # is retried on the backoff schedule and no outcome is given.
                host.trace("HANDOFF_ENQUEUED", digest)
                until(lambda: len([row for row in host.traces() if row["block"] == "STARTUP_FAILED"]) >= 2,
                      "refused start retried", seconds=30)
                assert [row["delay_ms"] for row in host.traces() if row["block"] == "CHILD_RESTART_SCHEDULED"][:2] \
                    == [1000, 2000]
                assert not [event for event in host.events() if event.get("result", {}).get("digest") == digest]
                assert owner.poll() is None and listener(owner.pid, owner_port)
                report = json.loads(request(owner_port, "GET", "/v1/status", token=fixed_token))
                assert report["not_final"] == report["queued"] == 0
                # The owner leaves: the host's next start takes the instance and converts the version.
                owner.send_signal(signal.SIGTERM)
                owner.wait(timeout=10)
                success = host.result(digest, success=True)
                assert host.trace("RECONCILED")["versions"] >= 1
            record(root, "AC-1 contested startup", independent_pid=owner.pid, result=success)
        finally:
            if owner.poll() is None:
                owner.send_signal(signal.SIGTERM)
                owner.wait(timeout=10)
            owner.stdout.close()


def ac2_and_3(root):
    inbox, staging = create_sources(root, "two-versions")
    with Host(root, "two-versions", controlled=True).run() as host:
        host.ready()
        host.watch(inbox)
        host.hold("post_start")
        source, first, first_sentence = write_placement(staging, inbox, "placement", "first-version")
        first_bytes = source.read_bytes()
        first_row = host.wait_version(first)
        until(lambda: host.boundaries("post_start"), "first durable start")
        until(lambda: host.pass_finished(first), "first watch pass finished")
        assert host.content(first) == first_bytes
        initial_archive = (host.blobs / first).stat()
        assert not host.item(first)["final"]
        source, second, second_sentence = write_placement(staging, inbox, "placement", "second-version")
        second_bytes = source.read_bytes()
        second_row = host.wait_version(second)
        assert first_row[0]["id"] == second_row[0]["id"]
        until(lambda: host.pipeline("/v1/status")["queued"] == 1, "second submission pending during first conversion")
        pending = host.item(second)
        assert not pending["final"] and pending["item_id"] is None
        assert host.content(second) == second_bytes
        assert host.boundaries("post_start") == 1
        host.release("post_start")
        first_result = host.result(first, success=True)
        second_result = host.result(second, success=True)
        first_events = same_note(host, first_result, first, first_sentence)
        second_events = same_note(host, second_result, second, second_sentence)
        assert host.content(first) == first_bytes and host.content(second) == second_bytes
        confirmed_archive = (host.blobs / first).stat()
        assert (initial_archive.st_ino, initial_archive.st_mtime_ns) == (
            confirmed_archive.st_ino, confirmed_archive.st_mtime_ns)
        rows = sql_rows(host.instance / "door.sqlite3", "SELECT sha256, source FROM items ORDER BY receipt")
        assert rows == [{"sha256": item, "source": str(host.blobs / item)} for item in (first, second)]
        activity = [event["sql"] for event in json_lines(host.control / "child.jsonl") if "sql" in event]
        # The v6 store additionally creates the private speech staging table, the status indexes (5 CREATE, again at the
        # service's own open after the `migrate` step's, with one more PRAGMA),
        # adds the three note columns (3 unexpected ALTER) and fills them once (1 UPDATE), and commits its schema version.
        # Each of the two items also has a skipped description unit (4 INSERT and 1 UPDATE each: three events, one attempt).
        # Document receipts and notes still have the same writes.
        assert sorted(activity) == sorted(["CREATE"] * 17 + ["PRAGMA"] * 6 + ["INSERT"] * 22 + ["UPDATE"] * 7 + ["unexpected"] * 5), \
            {verb: activity.count(verb) for verb in sorted(set(activity))}
        # The migration to schema 6 by its statements: the three columns added, the status indexes created, the version set.
        heads = [event["head"] for event in json_lines(host.control / "child.jsonl") if event.get("head")]
        assert sorted(head for head in heads if head.startswith("ALTER TABLE items ADD COLUMN")) == sorted(
            f"ALTER TABLE items ADD COLUMN {name}" for name in
            ("previous_note", "previous_epoch", "note_sha256", "note_bytes", "previous_note_sha256")), heads
        for index in ("attempts_released", "due_convert", "due_describe", "failed_convert", "failed_describe"):
            assert any(head.startswith(f"CREATE INDEX IF NOT EXISTS {index}") for head in heads), index
        assert "PRAGMA user_version = 6;" in " ".join(heads) or any(head.startswith("PRAGMA user_version = 6") for head in heads), heads
        # The migrate step's own lines reach the server log through the host's relay, with their keys: a real line
        # from the store, written by the CLI's `migrate` command, not a stub's.
        relayed = {row["block"]: row for row in host.traces() if row.get("source") == "python" and str(row["block"]).startswith("MIGRATION_")}
        assert relayed["MIGRATION_STARTED"]["from_version"] == 0 and relayed["MIGRATION_STARTED"]["items"] == 0, relayed
        assert relayed["MIGRATION_FINISHED"]["to_version"] == 6 and relayed["MIGRATION_FINISHED"]["items"] == 0, relayed
        assert isinstance(relayed["MIGRATION_FINISHED"]["elapsed_ms"], int) and relayed["MIGRATION_STARTED"].get("operation"), relayed
        for stored in host.instance.iterdir():
            assert first_bytes not in stored.read_bytes() and second_bytes not in stored.read_bytes()

        feed_before = host.feed()
        offers_before = [line for line in host.traces() if line["block"] == "OFFER"]
        remembered = until(lambda: host.pass_finished(second), "second completed watch pass")
        times = source.stat()
        os.utime(source, ns=(times.st_atime_ns, times.st_mtime_ns))
        until(lambda: (row := host.pass_finished(second)) and row["read_at"] > remembered["read_at"],
              "unchanged pass after touching source metadata")
        assert host.feed() == feed_before
        assert [line for line in host.traces() if line["block"] == "OFFER"] == offers_before
        moved = source.with_name("moved")
        source.rename(moved)
        until(lambda: any(row["path"] == "moved" for row in host.lake("v1.FilePlacementStarted")), "placement-only move")
        assert host.feed() == feed_before
        non_pdf = inbox / "plain"
        non_pdf.write_bytes(b"Fictional readable non-PDF\n")
        earlier = time() - 8
        os.utime(non_pdf, (earlier, earlier))
        non_pdf_digest = sha(non_pdf.read_bytes())
        host.wait_version(non_pdf_digest)
        # A file of no supported kind is handed over like any other and ends as an item that says so (SPEC-022).
        skipped = host.result(non_pdf_digest, success=False)
        assert skipped["reason"] == "unsupported_source"
        plain_item = host.item(non_pdf_digest)
        assert plain_item["kind"] == "unknown" and plain_item["final"] and plain_item["note"] is None
        assert plain_item["stages"]["convert"]["state"] == "skipped"
        gained = host.feed()[len(feed_before):]
        assert [e["change"] for e in gained] == ["received", "step_started", "skipped", "step_finished"]
        assert host.feed()[:len(feed_before)] == feed_before
        record(root, "AC-2 exact host versions", first=first_result, second=second_result,
               first_events=first_events, second_events=second_events, sql_writes=activity)

        again = until(host.issue("again", first), "explicit first-version result")
        fresh = same_note(host, again, first, first_sentence, baseline=first_result["epoch"])
        assert again["baseline"] == first_result["epoch"]
        assert again["unit"] != first_result["unit"]
        assert again["markdownSha256"] == first_result["markdownSha256"]
        assert fresh[:len(first_events)] == first_events and host.feed(second) == second_events
        record(root, "AC-3 explicit prior version", result=again, events=fresh)

        previous_waits = host.boundaries("wait_entered")
        host.hold("post_start")
        _, stopping, _ = write_placement(staging, inbox, "stopping", "host-shutdown")
        host.wait_version(stopping)
        until(lambda: host.boundaries("post_start") > 3 and host.boundaries("wait_entered") > previous_waits,
              "active host poll during conversion")
        elapsed = host.stop(assert_clean=True)
        assert elapsed < 15
        record(root, "AC-1 active shutdown", pids=host.shutdown_pids, elapsed=elapsed)


def reconstruct(host, digest, *, successful):
    traces = host.traces()
    assert traces and all(row.get("timestamp") and row.get("function") and row.get("block")
                          and 1 <= row.get("importance", 0) <= 10 for row in traces)
    operational = "\n".join(json.dumps(row) for row in traces)
    assert host.owned["token"] not in operational
    assert str(host.root.parent) not in operational
    assert "Fictional PDF fixture " not in operational
    outcome = next(row for row in traces if row.get("digest") == digest and row["block"] == "OUTCOME")
    operation = outcome["operation_id"]
    chain = [row for row in traces if row.get("operation_id") == operation]
    blocks = [row["block"] for row in chain]
    assert all(block in blocks for block in ("HANDOFF_ENQUEUED", "SUBMITTED", "CANDIDATE_SELECTED",
                                             "SUBMISSION_ACKNOWLEDGED", "OUTCOME"))
    submit = next(row for row in chain if row["block"] == "RESPONSE_READ" and row["route"] == "submit")
    service_submit = [row for row in traces if row.get("operation") == submit["responseOperation"]]
    assert "SOURCE_VERIFIED" in [row["block"] for row in service_submit]
    conversion = next(row for row in traces if row.get("source") == "python"
                      and row.get("sha256") == digest and row["block"] == "READER_RETURNED")
    commit = next(row for row in traces if row.get("operation") == conversion["operation"]
                  and row["block"] == "RESULT_COMMITTED")
    reader = [row for row in traces if row.get("operation_id") == conversion["reader_operation"]]
    reader_blocks = [row["block"] for row in reader]
    assert reader_blocks[:2] == ["STARTED", "VALIDATED"]
    if successful:
        assert outcome["ok"] and commit["outcome"] == "done"
        assert commit["unit"] == outcome["unit"] and commit["note_sha256"] == outcome["markdown_sha256"]
        expected = ["SOURCE_OPENED", "SOURCE_READ", "IDENTITY_VERIFIED", "ROUTE_SELECTED",
                    "EXTRACTION_STARTED", "DOCUMENT_OPENED", "TEXT_EXTRACTED", "NOTE_RENDERED",
                    "SOURCE_CONFIRMED", "FINISHED"]
        assert all(block in reader_blocks for block in expected)
        assert all(reader_blocks.index(a) < reader_blocks.index(b) for a, b in zip(expected, expected[1:]))
        assert reader[-1]["outcome"] == "success" and reader[-1]["reader"] == "pdfium"
    else:
        assert not outcome["ok"] and commit["outcome"] == "failed" and commit["note_sha256"] == "-"
        detail = [row for row in reader if row["block"] == "FAILED"]
        assert len(detail) == 1 and reader_blocks[reader_blocks.index("FAILED") - 1] == "EXTRACTION_STARTED"
        assert detail[0]["stage"] == "extract" and detail[0]["error_class"] == "PdfiumError"
        assert detail[0]["reason"] == outcome["reason"] == commit["reason"]
    return {"operation": operation, "response_operation": submit["responseOperation"],
            "reader_operation": conversion["reader_operation"], "unit": commit["unit"],
            "response_reason": outcome.get("reason"), "reader_blocks": reader_blocks}


def bad_handoffs(root):
    inbox, staging = create_sources(root, "bad-handoff")
    with Host(root, "bad-handoff", controlled=True).run() as host:
        host.ready()
        host.watch(inbox)
        before, digest, _ = fixture(staging, "expected-version")
        host.hold(digest)
        earlier = time() - 8
        os.utime(before, (earlier, earlier))
        before.replace(inbox / "expected")
        host.wait_version(digest)
        until(lambda: any(event.get("label") == "before-submit" and event.get("digest") == digest
                          for event in host.events()), "host prefix accepted")
        replacement, altered, _ = fixture(staging, "mismatch-replacement")
        blob = host.blobs / digest
        replacement.replace(blob)
        host.release(digest)
        result = host.result(digest, success=False)
        assert result["reason"] == "source_digest_mismatch", result
        mismatch_trace = host.trace("FAILED", digest)
        assert mismatch_trace["reason"] == "source_digest_mismatch"
        mismatch_op = mismatch_trace["operation_id"]
        assert [row["route"] for row in host.traces() if row.get("operation_id") == mismatch_op
                and row["block"] == "REQUEST_SENT"] == ["submit"]
        assert host.item(digest, expected=404)["errors"][0]["code"] == "item_not_found"
        received = until(lambda: host.item(altered) if host.pipeline("/v1/status")["queued"] == 0 else None,
                         "replacement entered service")
        assert received["sha256"] == altered and len(host.versions(digest)) == 1
        assert sha((inbox / "expected").read_bytes()) == digest

        broken = inbox / "damaged"
        broken.write_bytes(b"%PDF-1.4\nfictional malformed input")
        os.utime(broken, (earlier, earlier))
        bad_digest = sha(broken.read_bytes())
        host.wait_version(bad_digest)
        damaged = host.result(bad_digest, success=False)
        assert damaged["reason"] == "malformed_pdf", damaged
        failed = host.item(bad_digest)
        assert failed["final"] and failed["note"] is None and failed["reason"] == "malformed_pdf"
        assert host.content(bad_digest) == broken.read_bytes()
        failure_trace = reconstruct(host, bad_digest, successful=False)
        assert failure_trace["response_reason"] == "malformed_pdf"
        _, good_digest, good_sentence = write_placement(staging, inbox, "later", "after-failure")
        recovered = host.result(good_digest, success=True)
        same_note(host, recovered, good_digest, good_sentence)
        success_trace = reconstruct(host, good_digest, successful=True)
        record(root, "AC-4 digest mismatch and malformed", mismatch=result, damaged=damaged,
               failed_trace=failure_trace, later=recovered, success_trace=success_trace)


def backlog(root):
    """New files appear while a conversion runs, none waits for it, and all are converted after it."""
    inbox, staging = create_sources(root, "backlog")
    separate = root / "backlog-separate"
    separate.mkdir()
    with Host(root, "backlog", controlled=True).run() as host:
        host.ready()
        host.watch(inbox)
        host.hold("post_start")
        _, first_digest, _ = write_placement(staging, inbox, "0-in-flight", "backlog-first")
        host.wait_version(first_digest)
        until(lambda: host.boundaries("post_start"), "a conversion started and held")
        digests = [write_placement(staging, inbox, f"fill-{i:02}", f"backlog-{i:02}")[1] for i in range(20)]
        # Every new file reaches the Lake while the first conversion is held: the pass never waits for it.
        for digest in digests:
            host.wait_version(digest)
            assert sha(host.content(digest)) == digest
        assert host.watch(separate)["folderId"]
        for digest in digests:
            host.trace("HANDOFF_ENQUEUED", digest)
        rows = host.traces()
        assert not [row for row in rows if row["block"] in {"ADMISSION_SUSPENDED", "ADMISSION_STOPPED"}]
        assert not [row for row in rows if row.get("reason") in {"watch_interrupted", "admission_timeout", "queue_busy"}]
        assert not [event for event in host.events() if event.get("result", {}).get("digest") in digests]
        host.release("post_start")
        for digest in [first_digest, *digests]:
            assert host.result(digest, success=True)["ok"]
        once = [event["change"] for event in host.feed(digests[-1])]
        assert once.count("received") == 1 and "submitted_again" not in once and "started_again" not in once
        record(root, "AC-1 backlog converts after the folder was never blocked", versions=len(digests) + 1)


def child_exit(root):
    """A worker killed in the middle of a run is restarted, and every current version is converted."""
    inbox, staging = create_sources(root, "child-exit")
    with Host(root, "child-exit", controlled=True).run() as host:
        child = host.ready()
        host.watch(inbox)
        host.hold("post_start")
        digests = [write_placement(staging, inbox, f"file-{i:02}", f"child-exit-{i:02}")[1] for i in range(6)]
        for digest in digests:
            host.wait_version(digest)
        until(lambda: host.boundaries("post_start"), "a conversion started and held")
        os.kill(child["pid"], signal.SIGKILL)
        assert host.trace("CHILD_EXIT")["signal"] == "SIGKILL"
        assert host.trace("CHILD_RESTART_SCHEDULED")["delay_ms"] == 1000
        host.release("post_start")
        host.ready(after=child["pid"])
        until(lambda: len([row for row in host.traces() if row["block"] == "READY_VALIDATED"]) >= 2,
              "the worker restarted", seconds=40)
        reconciled = until(lambda: ([row for row in host.traces() if row["block"] == "RECONCILED"] or [None])[-1],
                           "reconciliation after the restart", seconds=40)
        assert reconciled["versions"] == len(digests)
        assert reconciled["final"] + reconciled["observed"] + reconciled["submitted"] + reconciled["lookup_failed"] \
            == len(digests) and reconciled["lookup_failed"] == 0
        for digest in digests:
            assert host.result(digest, success=True)["ok"]
            assert [event["change"] for event in host.feed(digest)].count("received") == 1
        record(root, "AC-3 child exit", reconciled=reconciled, versions=len(digests))


def ac5(root):
    inbox, staging = create_sources(root, "recovery")
    original = Host(root, "recovery", controlled=True)
    with original.run() as host:
        child = host.ready()
        host.watch(inbox)
        _, retained, retained_sentence = write_placement(staging, inbox, "retained", "recovery-retained")
        finished = host.result(retained, success=True)
        history = same_note(host, finished, retained, retained_sentence)
        baseline = finished["epoch"]
        start_boundaries = host.boundaries("pre_take")
        host.hold("pre_take")
        _, lost, lost_sentence = write_placement(staging, inbox, "lost", "recovery-lost")
        host.wait_version(lost)
        until(lambda: host.boundaries("pre_take") > start_boundaries, "worker held before receipt")
        submit_ack = host.trace("SUBMISSION_ACKNOWLEDGED", lost)
        assert submit_ack["outcome"] == "queued"
        queued = host.item(lost)
        assert queued["item_id"] is None and queued["final"] is False
        answer = host.issue("again", retained)
        again_ack = host.trace("RESTART_ACKNOWLEDGED", retained)
        assert again_ack["baseline"] == baseline and again_ack["outcome"] == "queued"
        assert host.pipeline("/v1/status")["queued"] == 2
        assert host.feed(retained) == history
        assert not sql_rows(host.instance / "door.sqlite3", "SELECT * FROM items WHERE sha256 = ?", (lost,))
        os.kill(child["pid"], signal.SIGKILL)
        again_result = until(answer, "interrupted explicit result")
        # An explicit restart that was lost stays lost: it ends with a retryable result and is never repeated.
        assert not again_result["ok"] and again_result["retryable"] and again_result["baseline"] == baseline
        assert again_result["reason"] in {"child_exited", "transport_failed"}
        assert host.trace("CHILD_EXIT")["signal"] == "SIGKILL"
        suspended = host.trace("OBSERVATION_SUSPENDED", lost)
        assert suspended["reason"] == "child_exited"
        assert not [event for event in host.events() if event.get("result", {}).get("digest") == lost]
        retained_id = version_id(retained)
        lost_id = version_id(lost)
        assert sha(host.content(retained)) == retained and sha(host.content(lost)) == lost
        # The lost submission is recovered by itself: at the new worker's start the host finds the version in
        # the Lake and the service has no item for it.
        host.release("pre_take")
        host.ready(after=child["pid"])
        reconciled = until(lambda: ([row for row in host.traces() if row["block"] == "RECONCILED"] or [None])[-1],
                           "reconciliation at the new worker's start", seconds=40)
        assert reconciled["versions"] == 2 and reconciled["submitted"] >= 1 and reconciled["lookup_failed"] == 0
        recovered_submit = host.result(lost, success=True)
        lost_history = same_note(host, recovered_submit, lost, lost_sentence)
        assert [event["change"] for event in lost_history].count("received") == 1
        # Reconciliation counted the retained item as final and did not repeat the lost restart.
        assert host.feed(retained) == history and host.item(retained)["epoch"] == baseline

    with Host(root, "recovery-reopen", persisted=original.root).run() as reopened:
        reopened.ready()
        reconciled = until(lambda: ([row for row in reopened.traces() if row["block"] == "RECONCILED"] or [None])[-1],
                           "reconciliation after a host restart", seconds=40)
        assert reconciled["versions"] == 2 and reconciled["final"] == 2 and reconciled["submitted"] == 0
        current = reopened.item(retained)
        assert current["final"] and current["epoch"] == baseline
        assert reopened.feed(retained) == history
        assert len(reopened.versions(lost)) == len(reopened.versions(retained)) == 1
        assert reopened.browse(inbox)["path"] == str(inbox)
        assert not [row for row in reopened.traces() if row["block"] == "OFFER"], "Automatic replay of a restart detected"
        # The restart that was lost is requested again by hand, from its baseline, as before.
        retried = until(reopened.issue("recover", retained, baseline), "recover lost restart")
        recovered_history = same_note(reopened, retried, retained, retained_sentence, baseline)
        assert retried["baseline"] == baseline
        lookup = reopened.trace("LOOKUP_RESOLVED", retained)
        chain = [event for event in reopened.traces() if event.get("operation_id") == lookup["operation_id"]]
        index = next(i for i, event in enumerate(chain) if event["block"] == "RETRY_RESTART")
        assert lookup["found"] is True and chain.index(lookup) < index and lookup["epoch"] == baseline
        calls = [event["route"] for event in chain if event["block"] == "REQUEST_SENT"]
        assert calls[:2] == ["read", "again"] and calls.count("again") == 1
        assert recovered_history[:len(history)] == history
        assert [event["change"] for event in recovered_history].count("started_again") == 1
        assert len(reopened.versions(lost)) == len(reopened.versions(retained)) == 1
        record(root, "AC-4 recovery by reconciliation", lost_content_id=lost_id, retained_content_id=retained_id,
               baseline=baseline, interrupted_again=again_result, recovered_submit=recovered_submit,
               recovered_again=retried, reconciled_after_restart=reconciled)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--only", choices=("startup", "versions", "failures", "drain", "exit", "recovery"))
    options = parser.parse_args()
    evidence = options.evidence.resolve()
    evidence.mkdir()
    cases = [
        ("startup", ac1), ("versions", ac2_and_3), ("failures", bad_handoffs),
        ("drain", backlog), ("exit", child_exit), ("recovery", ac5),
    ]
    for label, check in cases:
        if options.only is None or options.only == label:
            check(evidence)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child_shim(sys.argv[2:])
    elif sys.argv[1:2] == ["--controlled-worker"]:
        raise SystemExit(controlled_worker(sys.argv[2], int(sys.argv[3]), *sys.argv[4:5]))
    else:
        main()
