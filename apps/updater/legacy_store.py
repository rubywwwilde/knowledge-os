"""Detached first upgrade of ordinary, single-workspace stores. The old roots are read only."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import time
from contextlib import closing, contextmanager
from pathlib import Path

import store_copy as sc

# Use the same migrations as the server. Building this layer starts no listener, worker or watcher.
_HISTORY = """
import * as NodeServices from "@effect/platform-node/NodeServices"
import { Effect, Layer } from "effect"
import { SyncHistory } from "./src/SyncHistory.ts"
const layer = SyncHistory.layerChecked(process.argv[1]).pipe(Layer.provide(NodeServices.layer))
await Effect.runPromise(Effect.scoped(Layer.build(layer)))
"""
_PYTHON = """
import runpy, sys
sys.path.insert(0, sys.argv.pop(1))
runpy.run_module(sys.argv.pop(1), run_name="__main__")
"""
_PROTECTED = (".kwiz-stamp", ".kwiz-setup.json", ".kwiz-restoring", ".kwiz-conversion.json")


def _overlap(a, b):
    return sc._inside(a, b) or sc._inside(b, a)


def _watched(data):
    path = data / "watched-folders.json"
    if path.is_symlink():
        raise RuntimeError("symbolic_link")
    if not path.exists():
        return []
    obj = sc.read_json(path)
    if not isinstance(obj, dict) or not isinstance(obj.get("folders"), list):
        raise RuntimeError("watched_registry_unreadable")
    # Same required fields and optional flag as WatchedFolders.ts. A malformed
    # entry would make the server discard the entire list on startup.
    for folder in obj["folders"]:
        if (not isinstance(folder, dict) or not isinstance(folder.get("folderId"), str)
                or "directory" not in folder or not isinstance(folder["directory"], (str, type(None)))
                or ("asked" in folder and not isinstance(folder["asked"], bool))
                or not isinstance(folder.get("path"), str)
                or "\0" in folder["path"] or not Path(folder["path"]).is_absolute()):
            raise RuntimeError("watched_registry_unreadable")
    return obj["folders"]


def _validate(ctx):
    roots = ctx["roots"]
    data, blob, graph = (Path(roots[k]) for k in sc.ROLES)
    if any(ctx["env"].get(key) for key in ("KWIZ_PROFILE", "KWIZ_CONVERSION", "KWIZ_UPDATER_STATE")):
        raise RuntimeError("managed_store")
    for name, value in roots.items():
        root = Path(value)
        if not root.is_absolute() or root.is_symlink() or root == root.parent:
            raise RuntimeError("unsafe_root")
        if not root.is_dir() and not (name == "graph" and not root.exists() and not ctx["env"].get("GRAPH_DATA_DIR")):
            raise RuntimeError("store_missing")
        if any((root / marker).exists() for marker in (*_PROTECTED, sc.STORE_FILE)):
            raise RuntimeError("managed_store")
    if (data == blob or data == graph or sc._inside(data, blob) or sc._inside(data, graph)
            or _overlap(blob, graph)):
        raise RuntimeError("unsafe_root")
    if (data / "workspaces.json").exists() or (data / "workspaces").exists():
        raise RuntimeError("unsupported_workspaces")
    if sc.missing_histories(data):
        raise RuntimeError("history_missing")
    protected = [ctx["home"], ctx["source"], ctx["clone"], ctx["plist"]]
    if any(_overlap(path, root) for root in roots.values() for path in protected):
        raise RuntimeError("store_overlap")
    for entry in _watched(data):
        if any(_overlap(entry["path"], place) for place in [*protected, *roots.values()]):
            raise RuntimeError("watched_overlap")
    if ctx["release"] == "d01c2d5" and any(p.exists() for p in (data / "mdfy-pipeline", data / "search", graph / "graph.sqlite")):
        raise RuntimeError("unexpected_legacy_data")
    if ctx["release"] == "edc0298" and (data / "mdfy-pipeline").exists() and not (data / "mdfy-pipeline/door.sqlite3").is_file():
        raise RuntimeError("pipeline_store_missing")
    for path in (data / "sync.sqlite", data / "mdfy-pipeline/door.sqlite3", graph / "graph.sqlite"):
        if path.is_file() and not path.stat().st_size:
            raise RuntimeError("empty_database")
    # Legacy archive, migrated generation, its ordinary backup and scratch space for SQLite.
    size = sc.total_bytes(sc.scan(roots))
    base = ctx["home"]
    while not base.exists():
        base = base.parent
    if shutil.disk_usage(base).free < 4 * size + (64 << 20):
        raise RuntimeError("insufficient_space")


def _python(apps, component):
    return apps / ("search" if component == "search" else "mdfy-pipeline") / ".venv/bin/python"


def preflight(ctx):
    """Never connect to a live database, even in read-only mode. SQLite can create sidecars."""
    try:
        _validate(ctx)
    except sc.CopyError as error:
        raise RuntimeError(error.reason) from None
    except OSError:
        raise RuntimeError("source_unreadable") from None
    apps = ctx["clone"] / "apps"
    for component in ("mdfy-pipeline", "search", "graph"):
        if not os.access(_python(apps, component), os.X_OK) or not (apps / component / "src").is_dir():
            raise RuntimeError("migration_runtime_missing")
    if not (apps / "server/src/SyncHistory.ts").is_file() or not shutil.which("lsof"):
        raise RuntimeError("migration_runtime_missing")


def _idle(roots):
    """An unadopted store has no marker. Hold the history read-only as the witness for the lsof listing."""
    history = Path(roots["data"]) / "sync.sqlite"
    witness = sc.one_form(history.resolve())
    stores = tuple(map(sc.one_form, roots.values()))
    end = time.monotonic() + 15
    with history.open("rb"):
        while True:
            try:
                probe = subprocess.run(["lsof", "-nP", "-u", str(os.getuid()), "-F", "pn"],
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60,
                                       env={"PATH": os.environ.get("PATH", os.defpath), "LC_ALL": "en_US.UTF-8"})
            except (OSError, subprocess.TimeoutExpired):
                raise RuntimeError("stop_not_proved") from None
            own, seen, busy = False, False, False
            for line in probe.stdout.decode("utf-8", "surrogateescape").splitlines():
                if line.startswith("p"):
                    own = line[1:] == str(os.getpid())
                elif line.startswith("n/"):
                    name = sc.one_form(line[1:])
                    if own:
                        seen |= name == witness
                    elif any(name == root or name.startswith(root + "/") for root in stores):
                        busy = True
            if probe.returncode or not seen:
                raise RuntimeError("stop_not_proved")
            if not busy:
                return
            if time.monotonic() >= end:
                raise RuntimeError("store_in_use")
            time.sleep(.25)


def _fingerprint(roots):
    return hashlib.sha256(json.dumps(sc.scan(roots), sort_keys=True).encode()).hexdigest()


def unchanged(ctx, info):
    """A final pre-commit observation while the previous service remains disarmed."""
    try:
        _idle(ctx["roots"])
        if _fingerprint(ctx["roots"]) != info["source_fingerprint"]:
            raise RuntimeError("store_changed")
    except (sc.CopyError, OSError):
        raise RuntimeError("store_changed") from None


def _step(ctx, component, argv):
    apps = ctx["clone"] / "apps"
    if component == "history":
        cmd = [ctx["old"]["ProgramArguments"][0], "--input-type=module", "-e", _HISTORY, *argv]
    else:
        module = {"mdfy-pipeline": "memory_os.cli", "graph": "kos_graph", "search": "kos_search.cli"}[component]
        cmd = [_python(apps, component), "-IB", "-c", _PYTHON, apps / component / "src", module, *argv]
    ctx["emit"]("LEGACY_SCHEMA_STARTED", module=component)
    try:
        subprocess.run(cmd, cwd=apps / "server", check=True, timeout=1800, pass_fds=(ctx["lock_fd"],),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       env={"HOME": str(ctx["run"]), "TMPDIR": str(ctx["run"]), "PATH": os.defpath,
                            "LANG": "en_US.UTF-8", "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError("migration_failed_" + component) from None
    ctx["emit"]("LEGACY_SCHEMA_FINISHED", module=component)


@contextmanager
def _read(file):
    """Only for the disposable generation, never the source or the sealed backup."""
    if not file.is_file():
        raise RuntimeError("database_missing")
    # Apple SQLite may need to initialize missing WAL sidecars on a restored
    # database. Allow that, respect any existing WAL, and prohibit SQL writes.
    with closing(sqlite3.connect(file.as_uri() + "?mode=rw", uri=True)) as db:
        db.execute("PRAGMA query_only=ON")
        yield db


def _rows(db, query):
    """Stable digest of ordered rows including BLOBs without logging the source text."""
    digest = hashlib.sha256()
    for row in db.execute(query):
        digest.update(repr(row).encode("utf-8") + b"\n")
    return digest.hexdigest()


def _inventory(roots):
    """Only opens fresh generation files. The before image is the hash-verified restored copy."""
    data = Path(roots["data"])
    graph = Path(roots["graph"]) / "graph.sqlite"
    door = data / "mdfy-pipeline/door.sqlite3"
    # Only the local watch cache establishes that this machine has scanned
    # a real folder. File placements can also be virtual or synced remotely.
    cache = data / "watched-files.sqlite"
    if cache.exists():
        known = {entry["folderId"] for entry in _watched(data)}
        with _read(cache) as db:
            if any(key not in known for (key,) in db.execute("SELECT DISTINCT folder_id FROM files")):
                raise RuntimeError("watched_registry_incomplete")
    notes, facts, noted = None, {}, set()
    with _read(data / "sync.sqlite") as db:
        stores = db.execute("SELECT store_id, backend_id FROM stores").fetchall()
        if len(stores) != 1 or not all(stores[0]) or db.execute("PRAGMA foreign_key_check").fetchone():
            raise RuntimeError("unsupported_history")
        if db.execute("SELECT 1 FROM events WHERE store_id != ? OR seq_num < 1 OR "
                      "parent_seq_num != seq_num - 1 OR NOT json_valid(args) LIMIT 1", (stores[0][0],)).fetchone():
            raise RuntimeError("invalid_history")
        history = _rows(db, "SELECT * FROM events ORDER BY store_id, seq_num")
        head = db.execute("SELECT COALESCE(MAX(seq_num), 0) FROM events").fetchone()[0]
        if head != db.execute("SELECT COUNT(*) FROM events").fetchone()[0]:
            raise RuntimeError("invalid_history")
        latest, versions = {}, []
        for (payload,) in db.execute("SELECT args FROM events WHERE name='v1.FileVersionStarted' ORDER BY seq_num"):
            event = json.loads(payload)
            if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not event["id"]:
                raise RuntimeError("invalid_history")
            digest = event["contentId"].removeprefix("sha256:")
            latest[event["id"]] = digest
            versions.append((event["id"], digest))
    if door.exists():
        with _read(door) as db:
            notes = _rows(db, "SELECT sha256, note, previous_note FROM items ORDER BY item_id")
            noted = {r[0] for r in db.execute("SELECT sha256 FROM items WHERE note IS NOT NULL")}
    if graph.exists():
        with _read(graph) as db:
            for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='meta'"):
                if not name.replace("_", "").isalnum():
                    raise RuntimeError("unknown_graph_table")
                # Preserve duplicates and ignore physical row order across schema migration.
                table = '"' + name + '"'
                fields = db.execute("PRAGMA table_info(" + table + ")").fetchall()
                order = ",".join(str(i + 1) for i in range(len(fields)))
                facts[name] = _rows(db, "SELECT * FROM " + table + " ORDER BY " + order)
            facts["meta"] = _rows(db, "SELECT * FROM meta WHERE key!='schema_version' ORDER BY key")
    return {"history": history, "stores": stores, "head": head, "notes": notes, "facts": facts,
            "noted": len(noted), "versions": len(versions),
            "uncovered": sum(1 for file, digest in versions if latest[file] != digest and digest not in noted)}


def _verify_blob(target, digest):
    """Only open a regular file directly under the selected blob root."""
    try:
        if not stat.S_ISREG(target.lstat().st_mode):
            raise RuntimeError("invalid_source_blob")
        fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as blob:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise RuntimeError("invalid_source_blob")
            found = hashlib.sha256()
            for chunk in iter(lambda: blob.read(1 << 20), b""):
                found.update(chunk)
            if found.hexdigest() != digest:
                raise RuntimeError("source_blob_mismatch")
    except OSError:
        raise RuntimeError("source_blob_unavailable") from None


def rebind_blob_sources(roots, *, apply=False):
    """Check or repair a stopped single-library pilot. The caller owns exclusive access.

    Pipeline.ts submits BlobStore.pathOf(contentId). A previous move can leave an
    absolute source from an even older installation. Never probe that path.
    Only the selected generation's verified blob can supply the bytes.
    """
    data, blob = Path(roots["data"]), Path(roots["blob"])
    pipeline = data / "mdfy-pipeline"
    door = pipeline / "door.sqlite3"
    for root in (data, blob, pipeline):
        if not root.is_absolute() or root == root.parent or root.resolve() != root or not root.is_dir():
            raise RuntimeError("unsafe_root")
    if (data / "workspaces.json").exists() or (data / "workspaces").exists():
        raise RuntimeError("unsupported_workspaces")
    if any((data / mark).exists() for mark in _PROTECTED):
        raise RuntimeError("managed_store")
    if any(Path(str(door) + suffix).is_symlink() for suffix in ("", "-wal", "-journal", "-shm")) or not door.is_file():
        raise RuntimeError("unsafe_pipeline_store")
    mode = "rw" if apply else "ro"
    with closing(sqlite3.connect(door.as_uri() + "?mode=" + mode, uri=True)) as db, db:
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        changes = []
        checked = 0
        for digest, source in db.execute("SELECT sha256, source FROM items"):
            if (not isinstance(digest, str) or not sc.HEX.fullmatch(digest)
                    or not isinstance(source, str) or "\0" in source or not os.path.isabs(source)
                    or ".." in Path(source).parts or os.path.basename(source) != digest):
                raise RuntimeError("invalid_blob_source")
            target = blob / digest
            _verify_blob(target, digest)
            checked += 1
            if source != str(target):
                changes.append((str(target), digest, source))
        if apply and changes:
            result = db.executemany("UPDATE items SET source = ? WHERE sha256 = ? AND source = ?", changes)
            if result.rowcount != len(changes):
                raise RuntimeError("store_changed")
    return {"checked": checked, "changed": len(changes)}


def _migrate(ctx, roots, record):
    data, graph = Path(roots["data"]), Path(roots["graph"])
    pipeline, search = data / "mdfy-pipeline", data / "search"
    before = _inventory(roots)
    _step(ctx, "history", [data / "sync.sqlite"])
    pipeline.mkdir(exist_ok=True)
    _step(ctx, "mdfy-pipeline", ["migrate", "--instance", pipeline])
    # First upgrades have no workspace registry. Bind every app submission to
    # this generation, including submissions predating the previous root.
    counts = rebind_blob_sources(roots, apply=True)
    ctx["emit"]("LEGACY_BLOB_SOURCES_VERIFIED", **counts)
    _step(ctx, "graph", ["prepare", "--data", graph])
    with _read(pipeline / "door.sqlite3") as db:
        (publisher,) = db.execute("SELECT publisher_id FROM publication_stream").fetchone()
    _step(ctx, "search", ["prepare", "--publisher-id", publisher, "--index", search])
    with _read(search / "index.sqlite3") as db:
        if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or dict(db.execute("SELECT * FROM meta")).get("publisher_id") != publisher:
            raise RuntimeError("search_check_failed")
    if sc.schema_differences(roots, sc.named_schemas(ctx["clone"])):
        raise RuntimeError("incompatible_schema")
    after = _inventory(roots)
    if (before["history"] != after["history"] or before["stores"] != after["stores"] or
            (before["notes"] is not None and before["notes"] != after["notes"]) or
            any(after["facts"].get(table) != digest for table, digest in before["facts"].items())):
        raise RuntimeError("migration_changed_data")
    for key in ("models.toml", "watched-folders.json"):
        if key in record["files"]["data"] and sc.sha256_file(data / key) != record["files"]["data"][key]["sha256"]:
            raise RuntimeError("migration_changed_settings")
    return {"history_head": before["head"], "versions": before["versions"], "notes": before["noted"],
            "history_without_notes": before["uncovered"]}


def stage(ctx):
    """Capture and restore with the ordinary updater's file format. Only the restored roots are migrated."""
    try:
        old = ctx["roots"]
        _idle(old)
        _validate(ctx)
        fingerprint = _fingerprint(old)
        backup_dir = ctx["run"] / "legacy"
        backup_dir.mkdir(mode=0o700)
        ctx["emit"]("LEGACY_COPY_STARTED")
        capture = sc.make_copy(old, backup_dir, ctx["id"], ctx["release"], {}, str(ctx["plist"]), launch=ctx.get("old"))
        folder = Path(capture["folder"])
        digest = sc.sha256_file(folder / sc.COPY_FILE)
        record = sc.read_copy(folder, digest)
        if not sc.copy_complete(record, data_root=folder / "data"):
            ctx["losses"] = record["originals"]["files"]        # for the person: the log gets no names
            raise RuntimeError("incomplete_backup")
        sc.verify_copy(folder, record)
        ctx["emit"]("LEGACY_COPY_VERIFIED", digest=digest, originals=record["counts"]["originals_checked"])
        new = {role: str(ctx["generation"] / role) for role in sc.ROLES}
        ctx["emit"]("LEGACY_RESTORE_STARTED")
        sc.restore_files(folder, record, new, {})
        counts = _migrate(ctx, new, record)
        counts["originals_checked"] = record["counts"]["originals_checked"]
        ctx["backups"].mkdir(mode=0o700)
        ctx["emit"]("LEGACY_STORE_VERIFIED", **counts)
        return {"roots": new, "backup": str(folder), "digest": digest, "counts": counts,
                "source_fingerprint": fingerprint, "release": ctx["release"]}
    except sc.CopyError as error:
        raise RuntimeError(error.reason) from None
    except (sqlite3.Error, OSError, KeyError, ValueError, TypeError):
        raise RuntimeError("legacy_store_unreadable") from None
