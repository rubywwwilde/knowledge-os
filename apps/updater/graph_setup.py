"""First graph of a confirmed, already active ordinary installation (SPEC-356).

The picker holds the checkout and LaunchAgents locks. The installed updater lock
also excludes restore and update. Only the installed Python opens a graph writer.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid
from contextlib import closing
from pathlib import Path

import discovery
import legacy_upgrade as bridge
import ops
import store_copy
import updater
from legacy_upgrade import require

MENTIONS = "mention-types.json"
KEY_FILE = "access-setup"       # SPEC-362: the SHA-256 of this run's key, for the server to read while the run lasts
REASONS = {"graph_busy", "graph_target_changed", "incomplete_backup", "owner_invalid",
           "graph_existing", "assertion_conflict", "other_graph", "setup_incomplete",
           "graph_export_failed", "graph_unavailable", "mention_conflict", "graph_scheduled"}


def _reason(error):
    reason = str(error)
    return reason if reason in REASONS else "graph_unavailable"


def _plain(path):
    if os.path.lexists(path):
        require(not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1, "graph_target_changed")


def _verify_checkout(root, target):
    """Both graphical routes import the writer from the installed working tree."""
    options = ("-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null")
    diff = (*options, "diff", "--quiet", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none")
    bridge.git(root, *diff, "--cached", target, "--")
    bridge.git(root, *diff, target, "--")
    require(not bridge.git(root, *options, "ls-files", "--others", "--exclude-standard", "-z"),
            "graph_target_changed")


def _active(ctx):
    import upgrade_picker

    try:
        record = ctx["record"]
        require(record["phase"] == "done" and record == json.loads(discovery._read(ctx["home"] / "bridge.json"))
                and ctx["clone"] == bridge.APP and record["target"] == bridge.revision(bridge.APP)
                and not os.path.lexists(ctx["state"] / updater.MARKER), "graph_target_changed")
        raw = bridge.proposed(ctx)
        require(discovery._read(ctx["plist"]) == raw, "graph_target_changed")
        upgrade_picker._verify_commit(ctx, raw)
        config = bridge.read_plist(raw)
        env = config["EnvironmentVariables"]
        require("KWIZ_PROFILE" not in env, "graph_target_changed")
        ctx.setdefault("lock_fd", ctx["graph_locks"][0])
        bridge.verify_launcher(ctx, config)
        status = bridge.legacy_launch._status(ctx["port"])
        manifest = bridge.legacy_launch._manifest(ctx, record["info"])
        worker = ops.Ops(ctx["state"])
        require(worker.kind == "ordinary" and worker.clone == bridge.APP
                and status["release"] == {"commit": ctx["target"], "manifestDigest": bridge.digest(manifest)}
                and {"pipeline", "search", "graph"} <= status["services"].keys()
                and worker.healthy(status, 0, bridge.legacy_launch.settled_reason(status["services"])), "graph_target_changed")
        # Rechecked after consent and after the potentially long backup verification.
        _verify_checkout(bridge.APP, record["target"])
        return env, worker
    except Exception as error:
        raise RuntimeError("incomplete_backup" if str(error) == "incomplete_backup" else "graph_target_changed") from None


def _backup(ctx, worker, *, verify):
    """The ordinary copy, not the old archive. Rehash its files after consent."""
    try:
        info = ctx["record"]["info"]
        installed = store_copy.Context(ctx["state"], ctx["clone"])
        receipt = info["whole_store_copy"]
        key, digest = receipt["id"], receipt["digest"]
        folder = ctx["backups"] / key
        require(installed.backups == ctx["backups"] and folder.parent == ctx["backups"]
                and folder.resolve(strict=True) == folder and re.fullmatch(r"[0-9a-f]{64}", digest),
                "incomplete_backup")
        copy = (worker._verified_update_copy(key, digest) if verify else store_copy.read_copy(folder, digest))
        head = info["counts"]["history_head"]
        require(copy["id"] == key and copy["install"] == installed.install and copy["release"] == ctx["target"]
                and copy["roots"] == installed.roots == info["roots"] and store_copy.copy_complete(copy)
                and copy["history_heads"] == {"-": head}
                and copy["counts"]["originals_checked"] == info["counts"]["originals_checked"]
                and "graph.sqlite" in copy["files"]["graph"], "incomplete_backup")
        with tempfile.TemporaryDirectory() as scratch, closing(store_copy.open_duplicate(
                folder / "graph/graph.sqlite", Path(scratch))) as db:
            store_id, = db.execute("SELECT value FROM meta WHERE key='store_id'").fetchone()
        require(store_id, "incomplete_backup")
        if verify:
            bridge.emit(ctx, "GRAPH_BACKUP_VERIFIED", copy_id=key, history_head=head)
        return store_id, head
    except Exception:
        raise RuntimeError("incomplete_backup") from None


def _leave_hash(state, digest):
    """Only the hash, mode 600, made fresh: a file left by a cut run is removed first, and it opens nothing, for nobody has its key."""
    path = state / KEY_FILE
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as file:
        file.write(digest + "\n")


def _run(ctx, forms=None):
    state = ctx["state"]
    require(state.is_dir() and state.resolve() == state, "graph_target_changed")
    _plain(state / updater.LOCK)
    for role, root in ctx["record"]["info"]["roots"].items():
        require(Path(root).resolve(strict=True) == Path(root), "graph_target_changed")
        if role in ("data", "graph"):
            name = "graph.sqlite" if role == "graph" else "sync.sqlite"
            for suffix in ("", "-wal", "-shm", "-journal"):
                _plain(Path(root) / (name + suffix))
    lock = updater.UpdaterLock(state)
    require(lock.acquire("update"), "graph_busy")
    try:
        env, worker = _active(ctx)
        store_id, head = _backup(ctx, worker, verify=forms is not None)
        if forms is not None:
            # Verifying a large copy may have taken minutes.
            _active(ctx)
        roots = ctx["record"]["info"]["roots"]
        request = dict(graph=roots["graph"], data=roots["data"], store_id=store_id, head=head, port=ctx["port"],
                       mentions=env.get("MEMORY_OS_MENTION_TYPES_FILE"), interval=env.get("MEMORY_OS_GRAPH_INTERVAL_MINUTES"),
                       operation=ctx["operation_id"], run=str(uuid.uuid4()), forms=forms)
        python = bridge.legacy_store._python(ctx["clone"] / "apps", "graph")
        key = "kos_agent_" + secrets.token_urlsafe(32)         # for this run's /mcp alone; never printed, logged or written
        # No identity in arguments or files. No shell or inherited provider configuration.
        command = ("import sys; sys.path[:0]=['apps/updater','apps/graph/src']; "
                   "from graph_setup import _worker; _worker()")
        if forms:
            bridge.emit(ctx, "GRAPH_SETUP_STARTED", run_id=request["run"], mode="separate_user_types")
        try:
            _leave_hash(state, hashlib.sha256(key.encode()).hexdigest())
            result = subprocess.run([python, "-IB", "-c", command], cwd=ctx["clone"], input=json.dumps(request).encode(),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180,
                                    pass_fds=(*ctx["graph_locks"], lock.handle.fileno()),
                                    env={"PATH": os.defpath, "LANG": "en_US.UTF-8", "HOME": str(ctx["run"]),
                                         "TMPDIR": str(ctx["run"]), "no_proxy": "*", "KOS_GRAPH_MCP_KEY": key})
        finally:
            (state / KEY_FILE).unlink(missing_ok=True)         # whichever way the run ends
        require(result.returncode == 0, "setup_incomplete" if forms else "graph_unavailable")
        answer = json.loads(result.stdout)
        if "reason" in answer:
            raise RuntimeError(answer["reason"])
        require(answer["state"] in (("done",) if forms else ("fresh", "existing")), "graph_unavailable")
        if forms:
            bridge.emit(ctx, "GRAPH_SETUP_VERIFIED", run_id=request["run"], **answer)
        return answer["state"]
    finally:
        lock.release()


def eligibility(ctx):
    try:
        return _run(ctx)
    except Exception as error:
        ctx["graph_reason"] = _reason(error)
        return "blocked"


def setup(ctx, name: str, aliases: list[str]) -> None:
    try:
        require(isinstance(aliases, list), "owner_invalid")
        forms = [name, *aliases]
        require(all(isinstance(s, str) and any(c.isalpha() for c in s)
                    and not any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in s) for s in forms),
                "owner_invalid")
        _run(ctx, [s.strip() for s in forms])
    except subprocess.TimeoutExpired:
        raise RuntimeError("setup_incomplete") from None
    except Exception as error:
        raise RuntimeError(_reason(error)) from None


def _publish(path, document):
    """Link the completed file exclusively. A concurrent creation must win."""
    try:
        raw = (json.dumps(document, ensure_ascii=False) + "\n").encode()
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temp:
            try:
                temp.write(raw)
                temp.flush()
                os.fsync(temp.fileno())
                os.link(temp.name, path)
            finally:
                os.unlink(temp.name)
        with closing(os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb")) as check:
            require(check.read() == raw, "graph_export_failed")
        fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError:
        raise RuntimeError("graph_export_failed") from None


def _fresh(store, client, path, request):
    from kos_graph import guard
    from kos_graph.extraction.index import ObjectIndex

    require(store.meta("store_id") == request["store_id"], "graph_target_changed")
    guard.binding_mode(store)
    owner = ObjectIndex(store).owner()
    if store.marker:
        guard.open_test_lake(client, store, test_lake=True)
        require(owner and path.is_file() and json.loads(path.read_bytes()).get("roots"), "setup_incomplete")
        require(request["forms"] is None, "graph_existing")
        return False
    require(not owner and not any(store.info()["counts"].values())
            and set(row["key"] for row in store.q("SELECT key FROM meta")) == {"store_id", "schema_version", "created_at"},
            "setup_incomplete")
    require(request["mentions"] == str(path) and not os.path.lexists(path), "mention_conflict")
    require(request["interval"] is None or re.fullmatch("0+", request["interval"]), "graph_scheduled")
    client.inbox_list()
    types = client.list_types()
    require(not any(t["name"] in guard.MARKER_TYPES for t in types), "other_graph")
    require(not any(t["name"] == "Assertion" and not t["id"].startswith("system:") for t in types), "assertion_conflict")
    with closing(store_copy.open_live(Path(request["data"]) / "sync.sqlite")) as history:
        count, head = history.execute("SELECT COUNT(*), COALESCE(MAX(seq_num), 0) FROM events").fetchone()
        require(count == head == request["head"], "incomplete_backup")
    return True


class _FirstMark:
    """Admit only the next marker write, then wait for that exact event on disk.

    The server compares expectedHistoryHead under the writer permits. An MCP
    acknowledgement alone does not mean synchronization has finished.
    """

    def __init__(self, request, transport):
        self.transport = transport
        self.history = Path(request["data"]) / "sync.sqlite"
        self.head = request["head"]
        self.run = request["run"]
        self.remaining = ["create_type", "create_object"]

    def initialize(self):
        self.transport.initialize()

    def close(self):
        self.transport.close()

    def call(self, tool, arguments):
        if tool not in ("create_type", "create_object"):
            return self.transport.call(tool, arguments)
        require(self.remaining and self.remaining.pop(0) == tool, "setup_incomplete")
        result = self.transport.call(tool, {**arguments, "expectedHistoryHead": self.head})
        deadline = time.monotonic() + 15
        with closing(store_copy.open_live(self.history)) as db:
            while True:
                rows = db.execute("SELECT seq_num, name, args FROM events WHERE seq_num > ? LIMIT 2",
                                  (self.head,)).fetchall()
                if rows:
                    break
                require(time.monotonic() < deadline, "setup_incomplete")
                time.sleep(0.05)
        require(len(rows) == 1 and rows[0][:2] == (self.head + 1, "v1.ObjectCreated"), "setup_incomplete")
        event = json.loads(rows[0][2])
        require(event["id"] == result["id"] and event["name"] == arguments["name"]
                and event["client"] == "kos-graph/" + self.run and event["channel"] == "mcp"
                and event["typeId"] == arguments.get("typeId", "system:type"), "setup_incomplete")
        self.head += 1
        return result


def _graph(request, transport=None):
    from kos_graph import guard, log, registry, registry_show
    from kos_graph.extraction.index import ObjectIndex, normalise
    from kos_graph.lake import HttpTransport, LakeClient
    from kos_graph.store import MIGRATIONS, Store

    graph, run = Path(request["graph"]), request["run"]
    path = graph / MENTIONS
    require(graph.resolve(strict=True) == graph and (graph / "graph.sqlite").is_file(), "graph_target_changed")
    for file in ("graph.sqlite", "graph.sqlite-shm", "graph.sqlite-wal", "graph.sqlite-journal", "graph.lock", MENTIONS):
        _plain(graph / file)
    # Store.open as a writer can migrate an old database. Only the original,
    # already migrated database may reach it, even after an interrupted setup.
    with closing(store_copy.open_live(graph / "graph.sqlite")) as db:
        meta = dict(db.execute("SELECT key, value FROM meta"))
        require(meta.get("store_id") == request["store_id"] and meta.get("schema_version") == str(len(MIGRATIONS)),
                "graph_target_changed")
    url = f"http://127.0.0.1:{request['port']}/mcp"
    guard.check_workspace(url, graph)
    forms = request["forms"]
    if forms is not None:
        transport = _FirstMark(request, transport if transport is not None else HttpTransport(url, run))
    log.setup(run, command="installer", operation_id=request["operation"])
    with closing(LakeClient(url, run, transport=transport)) as client, closing(Store.open(graph, write=forms is not None)) as store:
        if not _fresh(store, client, path, request):
            return {"state": "existing"}
        if forms is None:
            return {"state": "fresh"}
        reg = registry.compose_for_store(store, [], False, writing=False).registry
        document = {"run_id": run, **registry_show.describe(reg, store.schema_version)}
        require(document["roots"], "graph_export_failed")
        try:
            marker, how = guard.mark_with_files(client, store, separate_user_types=True)
            require(not transport.remaining, "setup_incomplete")
            require(how == "new" and guard.binding_mode(store) == {"mode": guard.SEPARATE}, "setup_incomplete")
            guard.open_test_lake(client, store, test_lake=True)
            with store.tx():
                index = ObjectIndex(store)
                require(index.owner() is None, "setup_incomplete")
                index.add_object("person", forms[0], forms[1:], run=run, owner=True)
            owner = ObjectIndex(store).owner()
            require(owner and owner.name == forms[0] and set(map(normalise, owner.forms())) == set(map(normalise, forms)),
                    "setup_incomplete")
            _publish(path, document)
            return dict(state="done", mode=guard.SEPARATE, mark=how, marker=marker,
                        marker_type=store.meta(guard.MARK_TYPE_ID), marker_object=store.meta(guard.MARK_OBJECT_ID),
                        owner_created=True, roots=len(document["roots"]),
                        lake_writes=sum(len(client.timings[tool]) for tool in ("create_type", "create_object")))
        except Exception as error:
            if store.meta(guard.PENDING) or store.marker:
                raise RuntimeError("graph_export_failed" if str(error) == "graph_export_failed" else "setup_incomplete") from None
            raise


def _worker():
    import urllib.request
    from kos_graph.errors import StoreRefused, TestLakeRefused

    class LocalOnly(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    # A redirect or the machine's HTTP proxy must never choose another workspace.
    urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({}), LocalOnly()))
    try:
        answer = _graph(json.load(sys.stdin))
    except StoreRefused as error:
        answer = {"reason": "graph_busy" if error.reason == "in_use" else "graph_unavailable"}
    except TestLakeRefused as error:
        answer = {"reason": error.reason if error.reason in REASONS else "setup_incomplete"}
    except Exception as error:
        answer = {"reason": _reason(error)}
    print(json.dumps(answer))
