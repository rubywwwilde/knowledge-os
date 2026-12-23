"""Copy, check and write back the whole store of an ordinary install (SPEC-329, step 1). Standard library only, Python 3.9 or newer.

It reads a store only when its program is stopped (the caller proves that, see `ops.py`), never changes or deletes what it reads,
and never says a copy is whole when it is not: each file is hashed while it is read and again from the copy after a flush to the
device, each copied database is opened and checked on a scratch duplicate, and the originals of every workspace are counted.

A store is three folders ("roots", `data`, `blob`, `graph`); a root may lie inside another (the blobs inside `DATA_DIR`).
A copy is a folder `<ID>` of the backup folder: `<role>/<relative path>` for every file, and `copy.json` with its digest beside it.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
import uuid
from datetime import datetime, timezone
from pathlib import Path
from xml.parsers.expat import ExpatError

ROLES = ("data", "blob", "graph")
STORE_FILE = "knowledge-os-store.json"
COPY_FILE = "copy.json"
DIGEST_FILE = "copy.json.sha256"
HEX = re.compile(r"[0-9a-f]{64}")
PARTIAL = re.compile(r"\d{8}T\d{6}-[0-9a-f]{6}\.partial")
DATABASE = re.compile(r"\.(sqlite3?|db)$")
SIDECARS = ("-wal", "-journal")        # copied with their database
SKIPPED = ("-shm",)                    # the shared-memory index: rebuilt by the first open
LIMIT_LISTED = 1000
# What the program writes by name. A file under the roots that is none of these, or under none of the known folders, is copied and named.
KNOWN_NAMES = frozenset({
    "sync.sqlite", "graph.sqlite", "door.sqlite3", "upload-names.sqlite", "watched-files.sqlite", "watched-folders.json", "models.toml",
    "mention-types.json", "workspaces.json", "answer_spend.sqlite3", "index.sqlite3", STORE_FILE, ".kwiz-stamp"})
KNOWN_FOLDERS = frozenset({"lake", "search", "mdfy-pipeline", "workspaces", "incoming", "diagnostics", "logs", "tmp"})


class CopyError(Exception):
    """A refusal with its code and, where a file is meant, its path (never a content)."""

    def __init__(self, reason: str, detail: str | None = None):
        super().__init__(reason if detail is None else reason + ": " + detail)
        self.reason = reason
        self.detail = detail


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def flush_to_device(fd: int) -> None:
    """A flush the device has acknowledged (`F_FULLFSYNC` on macOS), else the ordinary one."""
    try:
        import fcntl
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    except (ImportError, AttributeError, OSError):
        os.fsync(fd)


def one_form(path) -> str:
    """A path in one Unicode form, for comparing only: macOS keeps a letter such as «й» as it was made, in one character or in two, while a
    person types it in one. What is stored or opened stays as it was given."""
    return unicodedata.normalize("NFC", str(path))


def below(path, folder) -> str | None:
    """What `path` has below `folder`, as written; empty for the folder itself, None when it is not inside."""
    parts, start = str(path).rstrip("/").split("/"), str(folder).rstrip("/").split("/")
    return "/".join(parts[len(start):]) if [one_form(p) for p in parts[:len(start)]] == [one_form(p) for p in start] else None


def write_atomic(path: Path, data: bytes, mode: int = 0o600) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        os.write(fd, data)
        flush_to_device(fd)
    finally:
        os.close(fd)
    os.replace(temporary, path)
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


# ---- the schemas the installed code names ---------------------------------------------------------------------------

def named_schemas(clone: Path) -> dict:
    """`SCHEMAS` of `KwizBackup.py` by file name, read from its text: that program does not import under Python 3.9, and the names are
    the installed code's own."""
    tree = ast.parse((Path(clone) / "apps" / "server" / "src" / "KwizBackup.py").read_text())
    constants = {}
    table = None
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            if node.targets[0].id == "SCHEMAS":
                table = node.value
            else:
                try:
                    constants[node.targets[0].id] = ast.literal_eval(node.value)
                except ValueError:
                    pass
    return {constants[key.id]: ast.literal_eval(value) for key, value in zip(table.keys, table.values)}


def shape_of(db: sqlite3.Connection) -> str:
    schema = db.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name").fetchall()
    text = json.dumps((db.execute("PRAGMA user_version").fetchone(), schema))
    return hashlib.sha256(text.encode()).hexdigest()


def open_duplicate(source: Path, scratch: Path) -> sqlite3.Connection:
    """A database and its journal files copied into a scratch folder and opened there: the original is never opened."""
    scratch.mkdir(parents=True, exist_ok=True)
    target = scratch / source.name
    shutil.copyfile(source, target)
    for suffix in SIDECARS:
        side = source.with_name(source.name + suffix)
        if side.is_file():
            shutil.copyfile(side, target.with_name(target.name + suffix))
    return sqlite3.connect(target, timeout=5)


def open_live(path: Path) -> sqlite3.Connection:
    """A read-only connection to a database its server has open: it reads through the WAL, where a plain file copy could be torn."""
    path = Path(path).resolve()
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)
    try:
        db.execute("PRAGMA schema_version").fetchone()
    except sqlite3.OperationalError:
        # The Python of macOS cannot open a database of a server that has closed it cleanly read-only: its WAL is gone, and with it nothing
        # is left to read but the file. With a WAL that holds something the failure stands.
        db.close()
        wal = path.with_name(path.name + "-wal")
        if wal.exists() and wal.stat().st_size:
            raise
        db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=10)
    return db


def schema_differences(roots: dict, schemas: dict, live: bool = False) -> list:
    """Each store file of the roots whose shape is not the one the installed code names: `[(role/relative path, file name)]`. `live`: the
    app is running on these roots."""
    found = []
    with tempfile.TemporaryDirectory(prefix="kwiz-schema-") as scratch:
        for role, root in roots.items():
            base = Path(root)
            for path in sorted(base.rglob("*")) if base.is_dir() else []:
                if path.name in schemas and path.is_file() and not path.is_symlink():
                    try:
                        db = open_live(path) if live else open_duplicate(path, Path(scratch) / role)
                        try:
                            same = shape_of(db) == schemas[path.name]
                        finally:
                            db.close()
                    except sqlite3.Error:
                        same = False
                    if not same:
                        found.append((f"{role}/{path.relative_to(base).as_posix()}", path.name))
    return found


# ---- reading a store ----------------------------------------------------------------------------------------------------

def nested(roots: dict) -> dict:
    """role -> the paths of the other roots that lie inside it."""
    inside = {}
    for role, root in roots.items():
        inside[role] = [Path(other) for other_role, other in roots.items() if other_role != role and below(other, root)]
    return inside


def scan(roots: dict) -> dict:
    """role -> {"files": {relative path: {size, mtime_ns, ino}}, "folders": [...]}. A symbolic link, or a folder that cannot be listed, ends
    the scan with its path: skipping it could lose originals. A root that is not there is empty. The `-shm` files are not listed."""
    def unreadable(error):
        raise CopyError("folder_unreadable", str(error.filename))
    inside = nested(roots)
    found = {}
    for role, root in roots.items():
        files, folders, others = {}, [], {one_form(other) for other in inside[role]}
        base = Path(root)
        if base.is_dir():
            for directory, names, names_of_files in os.walk(base, followlinks=False, onerror=unreadable):
                here = Path(directory)
                names[:] = sorted(n for n in names if one_form(here / n) not in others)
                for name in list(names) + sorted(names_of_files):
                    path = here / name
                    if os.path.islink(path):
                        raise CopyError("symbolic_link", str(path))
                    relative = path.relative_to(base).as_posix()
                    if name in names:
                        folders.append(relative)
                    elif name.endswith(SKIPPED):
                        continue
                    elif os.path.isfile(path):
                        stat = os.lstat(path)
                        files[relative] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "ino": stat.st_ino}
                    else:
                        raise CopyError("special_file", str(path))
        found[role] = {"files": files, "folders": folders}
    return found


def total_bytes(found: dict) -> int:
    return sum(item["size"] for entry in found.values() for item in entry["files"].values())


def unknown_files(found: dict) -> list:
    result = []
    for role, entry in found.items():
        for relative in entry["files"]:
            parts = relative.split("/")
            name = re.sub(r"(-wal|-journal)$", "", parts[-1])
            if role == "blob" and len(parts) == 1 and HEX.fullmatch(name):
                continue
            if name in KNOWN_NAMES or (len(parts) > 1 and parts[0] in KNOWN_FOLDERS):
                continue
            result.append(f"{role}/{relative}")
    return sorted(result)


def kept_apart(roots: dict, plist: str | None) -> list:
    """What is not in a copy, by path or name and never by value."""
    result = [{"kind": "launch_agent", "path": plist}] if plist else []
    try:
        text = (Path(roots["data"]) / "models.toml").read_text()
    except OSError:
        text = ""
    for key_file in sorted(set(re.findall(r'file\s*=\s*"([^"]+)"', text))):
        result.append({"kind": "key_file", "path": key_file})
    for item in sorted(set(re.findall(r'keychain\s*=\s*"([^"]+)"', text))):
        result.append({"kind": "keychain_item", "name": item})
    return result + [{"kind": "model_weights"}, {"kind": "docling_runtime"}, {"kind": "container_image"}]


# ---- the originals ------------------------------------------------------------------------------------------------------

def workspaces_in(data_folder: Path) -> list:
    folder = Path(data_folder) / "workspaces"
    return sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []


def check_originals(folder: Path, hashes: dict, workspaces: list) -> dict:
    """Every file version of every history and every item of every pipeline must have its blob with the bytes its name says.

    The files are read from the copy `folder` (`<role>/<relative>`); `hashes[role][relative]` is each one's SHA-256 as copied. A workspace
    is `None` (the default one: `sync.sqlite` in the data root, the blobs in the blob root) or an ID under `workspaces/`.
    Gives `{checked, missing, damaged, unreadable}`: the names are `role/relative path`."""
    missing, damaged, unreadable, checked = set(), set(), [], set()
    folder = Path(folder)
    with tempfile.TemporaryDirectory(prefix="kwiz-originals-") as scratch:
        for workspace in workspaces:
            prefix = "" if workspace is None else f"workspaces/{workspace}/"
            blobs = ("blob", "") if workspace is None else ("data", f"workspaces/{workspace}/blobs/")
            wanted = set()
            for relative, query in ((prefix + "sync.sqlite", "SELECT args FROM events WHERE name = 'v1.FileVersionStarted'"),
                                    (prefix + "mdfy-pipeline/door.sqlite3", "SELECT sha256 FROM items")):
                path = folder / "data" / relative
                if not path.is_file():
                    continue
                try:
                    db = open_duplicate(path, Path(scratch) / (workspace or "default"))
                    try:
                        if "items" in query and not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'items'").fetchone():
                            continue
                        for (value,) in db.execute(query):
                            if "args" in query:
                                value = json.loads(value).get("contentId", "")
                                value = value.removeprefix("sha256:") if isinstance(value, str) else ""
                            if isinstance(value, str) and HEX.fullmatch(value):
                                wanted.add(value)
                    finally:
                        db.close()
                except (sqlite3.Error, ValueError, AttributeError):
                    unreadable.append(f"data/{relative}")
            for digest in sorted(wanted):
                name = f"{blobs[0]}/{blobs[1]}{digest}"
                checked.add(name)
                found = hashes.get(blobs[0], {}).get(blobs[1] + digest)
                if found is None:
                    missing.add(name)
                elif found != digest:
                    damaged.add(name)
    return {"checked": len(checked), "missing": sorted(missing), "damaged": sorted(damaged), "unreadable": unreadable}


# ---- making a copy ------------------------------------------------------------------------------------------------------

def new_copy_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + "-" + uuid.uuid4().hex[:6]


def copy_one(source: Path, target: Path) -> str:
    """Copies a file, hashing what is read, flushes it to the device and reads it again: the digest, or `copy_mismatch`."""
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with open(source, "rb") as reading:
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            for chunk in iter(lambda: reading.read(1 << 20), b""):
                digest.update(chunk)
                os.write(fd, chunk)
            flush_to_device(fd)
        finally:
            os.close(fd)
    if sha256_file(target) != digest.hexdigest():
        raise CopyError("copy_mismatch", str(source))
    return digest.hexdigest()


def make_copy(roots: dict, backup_dir: Path, install: str, release: str | None, schemas: dict, plist: str | None = None) -> dict:
    """The copy into `<ID>.partial`, then `copy.json` and its digest, then the rename. Gives the record, with `complete`: false when
    originals are missing or damaged, or a database could not be read for them.

    Refusals, the `.partial` removed: `symbolic_link`, `copy_mismatch`, `integrity_failed`, `store_changed`, `insufficient_space`.
    The roots are never changed."""
    backup_dir = Path(backup_dir)
    before = scan(roots)
    if shutil.disk_usage(backup_dir).free < int(total_bytes(before) * 1.05) + 1:
        raise CopyError("insufficient_space")
    copy_id = new_copy_id()
    partial, final = backup_dir / (copy_id + ".partial"), backup_dir / copy_id
    started = utc_now()
    hashes: dict = {role: {} for role in roots}
    try:
        partial.mkdir(mode=0o700)
        for role, entry in before.items():
            (partial / role).mkdir()
            for relative in entry["folders"]:
                (partial / role / relative).mkdir(parents=True, exist_ok=True)
            for relative in sorted(entry["files"]):
                hashes[role][relative] = copy_one(Path(roots[role]) / relative, partial / role / relative)
        with tempfile.TemporaryDirectory(prefix="kwiz-integrity-") as scratch:
            for role, entry in before.items():
                for relative in entry["files"]:
                    if DATABASE.search(relative):
                        try:
                            db = open_duplicate(partial / role / relative, Path(scratch) / role)
                            try:
                                ok = db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
                            finally:
                                db.close()
                        except sqlite3.Error:
                            ok = False
                        if not ok:
                            raise CopyError("integrity_failed", f"{role}/{relative}")
        if scan(roots) != before:
            raise CopyError("store_changed")
        workspaces = [None, *workspaces_in(partial / "data")]
        originals = check_originals(partial, hashes, workspaces)
        record = {
            "format": 1, "id": copy_id, "install": install, "release": release, "roots": {k: str(v) for k, v in roots.items()},
            "started": started, "finished": utc_now(), "schemas": schemas,
            "counts": {"files": sum(len(v) for v in hashes.values()), "bytes": total_bytes(before), "unknown": 0,
                       "originals_checked": originals["checked"], "originals_missing": len(originals["missing"]),
                       "originals_damaged": len(originals["damaged"])},
            "files": {role: {relative: {"size": before[role]["files"][relative]["size"], "sha256": digest}
                             for relative, digest in sorted(items.items())} for role, items in hashes.items()},
            "folders": {role: entry["folders"] for role, entry in before.items()},
            "unknown": unknown_files(before),
            "originals": {"missing": originals["missing"][:LIMIT_LISTED], "damaged": originals["damaged"][:LIMIT_LISTED],
                          "unreadable": originals["unreadable"]},
            "workspaces": workspaces, "kept_apart": kept_apart(roots, plist),
        }
        with tempfile.TemporaryDirectory(prefix="kwiz-heads-") as heads_scratch:
            record["history_heads"] = {("-" if key is None else key): number
                                       for key, number in history_counts({"data": str(partial / "data")}, workspaces, Path(heads_scratch)).items()}
        record["counts"]["unknown"] = len(record["unknown"])
        raw = json.dumps(record, indent=1, sort_keys=True).encode()
        write_atomic(partial / COPY_FILE, raw)
        write_atomic(partial / DIGEST_FILE, hashlib.sha256(raw).hexdigest().encode())
        os.rename(partial, final)
        directory = os.open(backup_dir, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        record["complete"] = not (originals["missing"] or originals["damaged"] or originals["unreadable"])
        record["folder"] = str(final)
        return record
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def remove_partials(backup_dir: Path) -> int:
    """The unfinished copies this program left: only folders named as `new_copy_id` names them. A person's `Film.partial` is not ours."""
    removed = 0
    for path in Path(backup_dir).glob("*.partial"):
        if PARTIAL.fullmatch(path.name) and path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, ignore_errors=True)
            removed += 1
    return removed


# ---- reading copies -----------------------------------------------------------------------------------------------------

def read_copy(folder: Path) -> dict:
    """`copy.json` of a copy whose digest agrees: else `copy_unreadable` / `copy_damaged`."""
    folder = Path(folder)
    try:
        raw = (folder / COPY_FILE).read_bytes()
        recorded = (folder / DIGEST_FILE).read_text().strip()
    except OSError:
        raise CopyError("copy_unreadable", COPY_FILE)
    if hashlib.sha256(raw).hexdigest() != recorded:
        raise CopyError("copy_damaged", COPY_FILE)
    try:
        record = json.loads(raw)
    except ValueError:
        raise CopyError("copy_damaged", COPY_FILE)
    if not isinstance(record, dict) or record.get("format") != 1 or not isinstance(record.get("files"), dict):
        raise CopyError("copy_unreadable", COPY_FILE)
    return record


def list_copies(backup_dir: Path) -> list:
    """The copies of a folder, oldest first: ID, date, size, release, originals missing. `.partial` folders are never listed."""
    found = []
    for path in sorted(Path(backup_dir).iterdir()) if Path(backup_dir).is_dir() else []:
        if path.name.endswith(".partial") or not path.is_dir() or path.is_symlink():
            continue
        try:
            record = read_copy(path)
        except CopyError:
            continue
        found.append({"id": record["id"], "date": record["finished"], "bytes": record["counts"]["bytes"], "release": record.get("release"),
                      "originals_missing": record["counts"]["originals_missing"] + record["counts"]["originals_damaged"], "path": str(path)})
    return sorted(found, key=lambda item: item["date"])


def verify_copy(folder: Path, record: dict) -> list:
    """Every file of `copy.json` read again with its checksum (`copy_damaged` with the first path). Gives the files the folder holds
    that `copy.json` does not name (a `.DS_Store`): the caller names them, and they are left out."""
    folder = Path(folder)
    for role, items in record["files"].items():
        for relative, item in items.items():
            path = folder / role / relative
            if not path.is_file() or path.is_symlink() or path.stat().st_size != item["size"] or sha256_file(path) != item["sha256"]:
                raise CopyError("copy_damaged", f"{role}/{relative}")
    extra = []
    for role in record["files"]:
        base = folder / role
        for path in sorted(base.rglob("*")) if base.is_dir() else []:
            relative = path.relative_to(base).as_posix()
            if path.is_file() and relative not in record["files"][role]:
                extra.append(f"{role}/{relative}")
    return extra


# ---- writing a copy into new folders ------------------------------------------------------------------------------------

def remap(value: str, old: dict, new: dict) -> str | None:
    """The same place under the new roots for a path inside an old root (the deepest root wins), else None."""
    best = None
    for role, root in old.items():
        if below(value, root) is not None and (best is None or below(root, old[best])):
            best = role
    if best is None:
        return None
    return "/".join(part for part in (new[best].rstrip("/"), below(value, old[best])) if part)


def restore_files(folder: Path, record: dict, new_roots: dict, store_files: dict) -> int:
    """Writes the copy's files into the new roots (not there yet or empty), each hashed again after writing. The store file of the copy is
    not carried: `store_files[role]` is written in its place. Gives the number of files."""
    count = 0
    for root in new_roots.values():
        base = Path(root)
        if base.exists() and any(base.iterdir()):
            raise CopyError("new_folder_not_empty", str(base))
    for root in new_roots.values():
        Path(root).mkdir(parents=True, exist_ok=True, mode=0o700)
    for role, items in record["files"].items():
        base = Path(new_roots[role])
        for relative in record["folders"].get(role, []):
            (base / relative).mkdir(parents=True, exist_ok=True)
        for relative, item in sorted(items.items()):
            if relative == STORE_FILE:
                continue
            if copy_one(Path(folder) / role / relative, base / relative) != item["sha256"]:
                raise CopyError("copy_mismatch", f"{role}/{relative}")
            count += 1
    for role, content in store_files.items():
        write_atomic(Path(new_roots[role]) / STORE_FILE, json.dumps(content, sort_keys=True).encode())
    return count


def rewrite_paths(new_roots: dict, old_roots: dict, record: dict) -> dict:
    """Where a path is stored (SPEC-329, B3): `items.source` of each pipeline's database, when the name is the item's SHA-256 and the blob
    is there; the setting values of `workspaces.json`. `watched-folders.json` and `models.toml` stay as they are (a path of `models.toml`
    inside an old root is named). Gives `rewritten`, `left` and `models_paths`."""
    rewritten = left = 0
    data = Path(new_roots["data"])
    for workspace in record.get("workspaces", [None]):
        door = data / ("" if workspace is None else f"workspaces/{workspace}/") / "mdfy-pipeline" / "door.sqlite3"
        if not door.is_file():
            continue
        db = sqlite3.connect(door, timeout=30)
        try:
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'items'").fetchone():
                continue
            for digest, source in db.execute("SELECT sha256, source FROM items").fetchall():
                target = remap(source, old_roots, new_roots) if isinstance(source, str) else None
                if target is not None and target.rsplit("/", 1)[-1] == digest and os.path.isfile(target):
                    db.execute("UPDATE items SET source = ? WHERE sha256 = ? AND source = ?", (target, digest, source))
                    rewritten += 1
                else:
                    left += 1
            db.commit()
        finally:
            db.close()
    registry = data / "workspaces.json"
    document = read_json(registry) if registry.is_file() else None
    if isinstance(document, dict):
        changed = False
        for entry in document.get("workspaces", []):
            for key, value in list((entry.get("settings") or {}).items()):
                target = remap(value, old_roots, new_roots) if isinstance(value, str) else None
                if target is not None:
                    entry["settings"][key] = target
                    changed = True
                    rewritten += 1
        if changed:
            write_atomic(registry, json.dumps(document, indent=2).encode())
    named = []
    try:
        text = (data / "models.toml").read_text()
        named = sorted({p for p in re.findall(r'"(/[^"]+)"', text) if remap(p, old_roots, new_roots) is not None})
    except OSError:
        pass
    return {"rewritten": rewritten, "left": left, "models_paths": named}


def room_for_restore(record: dict, new_roots: dict) -> bool:
    """Room in the volume of each new root for the files that go there (plus 5 %)."""
    needed: dict = {}
    for role, items in record["files"].items():
        probe = Path(new_roots[role]).parent
        while not probe.exists() and probe != probe.parent:
            probe = probe.parent
        device = probe.stat().st_dev
        needed.setdefault(device, [probe, 0])
        needed[device][1] += sum(item["size"] for item in items.values())
    return all(shutil.disk_usage(path).free >= int(size * 1.05) + 1 for path, size in needed.values())


# ======================================================================================================================
# The commands (SPEC-329): setup, backup, restore, back, new-store, and the recovery of a cut one. The machine is reached through `platform`
# (the updater's `Platform`) and `hooks` (what a test replaces); every event goes through `emit(importance, block, **facts)`.
#
# One operation at a time is open, and the marker names it: `<update id>` or `restore-<name>`. A recovery acts on the journal the marker
# names and on no other. `generation.json` (the pointer) alone says which folders are in use; `stores.json` lists every store there was,
# the latest in use last, and is read only to name folders, never to start on them. Only the holder of the updater's lock writes these.
# ======================================================================================================================
import contextlib
import errno
import http.client
import shlex
import signal
import socket
import subprocess
import urllib.request

SETUP = "setup.json"
POINTER = "generation.json"
STORES = "stores.json"
LAST_COPY = "last-copy.json"
MARKER = "update-incomplete"
PACKAGE = "package"               # in the folder of the commands: where Update looks for a new version
RELEASE = "release.json"          # the release of the last update, for the page
PAUSE = "intake-paused"
STATUS = "status.json"
RESTORES = "restores"
STOP_WAIT_S = 60.0
CHECK_WAIT_S = 600.0


class Refusal(Exception):
    """A command that did not begin or did not finish: `code` is the exit code (2 refused before closing the app, 1 failed)."""

    def __init__(self, reason: str, detail: str | None = None, code: int = 2, port: int | None = None, early: bool = False):
        super().__init__(reason if detail is None else f"{reason}: {detail}")
        self.reason, self.detail, self.code, self.port, self.early = reason, detail, code, port, early


def port_of(error: BaseException) -> int | None:
    """The port a refusal names, if it names one."""
    port = getattr(error, "port", None)
    return port if isinstance(port, int) else None


def reason_of(error: BaseException) -> tuple:
    """`(reason, detail)` of any failure, so that a command ends in a sentence and never in a traceback."""
    if isinstance(error, (Refusal, CopyError)):
        return error.reason, error.detail
    if isinstance(error, KeyboardInterrupt):
        return "interrupted", None
    if isinstance(error, ValueError) and str(error) == "plist_unreadable":
        return "launch_label_unknown", None
    if isinstance(error, OSError):
        if error.errno == errno.ENOSPC:
            return "insufficient_space", str(error.filename) if error.filename else "the disk filled up"
        return "io_error", (error.strerror or type(error).__name__) + (f": {error.filename}" if error.filename else "")
    if isinstance(error, sqlite3.Error):
        return "database_unreadable", str(error)
    if isinstance(getattr(error, "reason", None), str):
        return error.reason, None   # a step of the updater
    return "unexpected", type(error).__name__


AGAIN = "Run the command again; if it comes back, send the updater's log to whoever helps you."
# What a person reads for each code: what happened and what to do next. `{}` is the detail (a path, a program); without it the detail stands
# beside the code in the brackets. Used by `setup`, `store`, Update and Status.
MESSAGES = {
    # any command
    "busy": "Another command of the updater is running. Wait until it ends, then run this one again.",
    "update_running": "An update is already running. Wait until it ends.",
    "store_running": "A `store` command is running. Wait until it ends, then start the update again.",
    "recover_running": "An interrupted operation is being put right. Wait a minute, then start the update again.",
    "update_incomplete": "An earlier update or restore has not ended yet. Double-click Status to see what it waits for.",
    "unknown_words": "The command does not know the words after it: {}. Nothing was changed. Type it again without them.",
    "not_set_up": "This install is not set up for copies and updates. Run `setup` first, as the install guide says.",
    "arguments_missing": "The command needs --plist and --backups. Copy it from the install guide with both.",
    "interrupted": "The command was stopped before its end. Run it again when you like.",
    "io_error": "A file or a disk could not be read or written. Check that the disks are connected, then run the command again.",
    "insufficient_space": "There is not enough free space. Free some space on the disk, then try again.",
    "database_unreadable": "A database of the app could not be read. " + AGAIN,
    "unexpected": "Something went wrong that this program did not expect. " + AGAIN,
    "clients_still_open": "A browser tab of the app was still open after the longest wait. Close every tab, then try again.",
    "clients_unknown": "The app did not say how many browser tabs are open on port {port}. Wait until it has started, or double-click Status, then try again. "
                       "If PORT was changed in the LaunchAgent, load the agent again.",
    "launch_label_unknown": "The LaunchAgent file cannot be read, or names no Label, so nothing was changed. Repair the file, then run the command again.",
    "app_not_started": "The app could not be started. Double-click Status, or log out and in.",
    # where the data is
    "store_missing": "{} is not there. Connect the disk with the app's data, then try again.",
    "pointer_unreadable": "The record of the folders in use cannot be read, so the app does not start. Run `store restore` with the ID of the last copy.",
    "repeating_failure": "The app failed at the start several times and was stopped. Open the log named in the install guide, or ask whoever helps you.",
    # setup
    "protected_profile": "This install has a protected profile and its own copies. `setup` is not for it.",
    "data_dir_not_set": "The LaunchAgent does not name DATA_DIR. Add it as the install guide says, then run `setup` again.",
    "app_never_started": "The app has not made its data yet. Start it once, then run `setup` again.",
    "store_from_earlier_build": "{} was made by another version of the app. Start the installed version once and run `setup` again, or copy the data by hand as the guide says.",
    "backup_folder_unsuitable": "This folder cannot hold the copies: it belongs to another install, or overlaps the app's data, its code or a watched folder. Choose another one.",
    "backup_folder_missing": "The folder for the copies, {}, is not there or cannot be written. Connect its disk, or run `setup` with another folder.",
    "launch_config_failed": "The LaunchAgent could not be changed, and it is as it was before. " + AGAIN,
    "launch_change_declined": "The change of the LaunchAgent was not confirmed, so nothing was changed.",
    # copies
    "stop_not_proved": "It could not be proved that the app is closed, so nothing was copied or switched. Run the command again.",
    "store_in_use": "{} still has the app's data open. Quit it, then run the command again.",
    "port_in_use": "Another program answers on port {port}. Quit it, or give the app another port in the LaunchAgent and load it again. Then run the command again.",
    "store_changed": "A file changed while it was copied. Close every program that uses the app's data, then run the command again.",
    "copy_mismatch": "{} was not written correctly. Check that disk, then run the command again.",
    "integrity_failed": "The database {} is damaged, so no copy was made of it. Keep the earlier copies and ask whoever helps you.",
    "symbolic_link": "{} is a link, and a copy cannot hold one. Remove it from the app's data, then run the command again.",
    "special_file": "{} is not an ordinary file. Remove it from the app's data, then run the command again.",
    "folder_unreadable": "The folder {} cannot be opened. Give your user the right to read it, then run the command again.",
    # restore, back, new-store
    "copy_not_found": "There is no copy with the ID {}. Run `store restore` alone to see the copies.",
    "copy_unreadable": "This is not a copy of this app, or its record cannot be read. Run `store restore` alone to see the copies.",
    "copy_damaged": "This copy is damaged at {}. Choose another copy; run `store restore` alone to see them.",
    "copy_newer_than_app": "This copy was made by a newer version of the app. Update the app first, then restore it.",
    "former_store_newer": "The former data was last used by a newer version of the app. Update the app first, then run `store back`.",
    "place_missing": "{} is not there. Connect its disk, or name another place with --to and a folder.",
    "place_unsuitable": "{} overlaps the app's data, its code, its copies or a watched folder. Name another folder with --to.",
    "new_folder_not_empty": "The new folder {} is not empty. Run the command again: it takes the next name.",
    "restore_check_failed": "The app did not pass its check on the other data. " + AGAIN,
    "restore_check_failed:server_not_answering": "The app did not answer on port {port} within 10 minutes; the former data is in use again. " + AGAIN,
    "restore_check_failed:server_not_answering:early": "The app did not answer on port {port}: the launcher gave up starting it; the former data is in use again. " + AGAIN,
    "restore_check_failed:port_in_use": "Another program answers on port {port}, not the app; the former data is in use again. Quit that program, or give the "
                                        "app another port in the LaunchAgent and load it again, then run the command again.",
    "no_former_store": "There is no former data to go back to: no other folders were used before these.",
    "no_former_store_after_failed_update": "There is no former data to go back to: an update failed, and a newer version had written in those folders.",
    # an update
    "declined": "The update was not confirmed, so nothing was changed.",
    "package_empty": "There is no new version yet. Put its files into {} (the folder opens now), then double-click Update again.",
    "already_installed": "This version, or a newer one, is already installed. Nothing was changed.",
    "manifest": "The folder for a new version does not hold a whole one. Put the files themselves there, not the folder they came in, or ask for them again.",
    "checksum_mismatch": "The files of the new version are damaged. Ask for them again.",
    "prerequisite_missing": "This update is made for another installed version. Ask for one that fits yours.",
    "download": "A file the update needs could not be downloaded whole. Check the network, then start the update again.",
    "stash_on_another_device": "The updater's state folder and the app's code are on different disks. Ask whoever installed the app.",
    "processes_remain": "The app did not close within a minute. Restart the Mac, then start the update again.",
    "quiesce_failed": "The app could not be closed for the update. Start the update again.",
    "snapshot_failed": "The copy before the update could not be made. Run `store backup` to see why, then start the update again.",
    "snapshot_unverified": "The copy before the update did not pass its check. Check the backup disk, then start the update again.",
    "install": "The new version could not be built. Check the network and the free space, then start the update again.",
    "check_failed": "The new version did not pass its check. Keep using the installed one and send the updater's log to whoever helps you.",
    "restore_failed": "The copy made before the update could not be put back yet. Double-click Status to try again.",
}


def sentence(reason: str, detail: str | None = None, port: int | None = None, early: bool = False) -> str:
    """One plain sentence or two for a code, with the code in brackets for support. `port` is the one the command used, where a sentence names it."""
    early_key = f"{reason}:{detail}:early"
    text = (MESSAGES.get(early_key) if early else None) or MESSAGES.get(f"{reason}:{detail}") or MESSAGES.get(reason) or MESSAGES.get(reason.split("_")[0]) or MESSAGES["unexpected"]
    if "{port}" in text:
        text = text.replace("{port}", str(port)) if port else text.replace(" on port {port}", "").replace("{port}", "the app's port")
    if f"{reason}:{detail}" in MESSAGES or (early and early_key in MESSAGES):
        return text + f" ({reason}: {detail})"
    if "{}" in text:
        return text.replace("{}", detail or "Something the app needs") + f" ({reason})"
    return text + (f" ({reason}: {detail})" if detail else f" ({reason})")


class Talk:
    """What a command says: each line is printed at once (a restore says what will be different before it begins) and kept."""

    def __init__(self, printer=None):
        self.lines, self.printer = [], printer

    def __call__(self, *lines: str) -> None:
        for line in lines:
            self.lines.append(line)
            if self.printer is not None:
                self.printer(line)


class Interrupts:
    """From the closing of the app to the end of a command: a closed Terminal (SIGHUP) is ignored and the command goes on to its end; the
    first Ctrl-C or SIGTERM ends the current step as a failure, and `hold()` keeps the steps that put things right from being cut."""

    def __enter__(self):
        self.before = {}
        for number, handler in ((signal.SIGHUP, signal.SIG_IGN), (signal.SIGINT, self._stop), (signal.SIGTERM, self._stop)):
            try:
                self.before[number] = signal.signal(number, handler)
            except ValueError:   # not the main thread: the caller handles its own signals
                pass
        return self

    def _stop(self, *_):
        self.hold()
        raise KeyboardInterrupt

    def hold(self) -> None:
        for number in self.before:
            signal.signal(number, signal.SIG_IGN)

    def __exit__(self, *_):
        for number, handler in self.before.items():
            signal.signal(number, handler if handler is not None else signal.SIG_DFL)


WAIT_NOTE_EVERY_S = 30.0     # a wait says so at least this often
DEFAULT_PORT = 8100          # the server's own default


def agent_port(plist, setup_port=None) -> tuple:
    """`(port, source)` of the server the LaunchAgent starts: `PORT` of the plist's `EnvironmentVariables` (`plist`), 8100 when the plist
    has none (`default`); when the plist cannot be read, or its `PORT` is not a number from 1 to 65535, the port `setup` recorded
    (`setup`), then 8100 (`default`). The recorded port is a fallback only: the plist is what the app starts with."""
    def valid(value) -> int | None:
        text = str(value) if value is not None else ""
        return int(text) if text.isascii() and text.isdigit() and 1 <= int(text) <= 65535 else None
    try:
        values = read_plist_roots(Path(plist))
    except (OSError, ValueError, TypeError, AttributeError):
        values = None
    if values is not None:
        if "PORT" not in values:
            return DEFAULT_PORT, "default"
        if valid(values["PORT"]):
            return valid(values["PORT"]), "plist"
    recorded = valid(setup_port)
    return (recorded, "setup") if recorded else (DEFAULT_PORT, "default")


class Waits:
    """What a command says of each wait, at once: for what, on which port if it asks one, since when and for how long at most, and again
    every `WAIT_NOTE_EVERY_S` seconds (`wait(...)` as a `with`; `tick()` in the wait's loop). The same goes to the log (`WAIT_STARTED`,
    `WAIT_ENDED`). The time limits are those of the waits themselves; nothing here ends a wait."""

    def __init__(self, talk, emit=None, port: int | None = None, clock=time.monotonic):
        self.talk, self.emit, self.port, self.clock = talk, emit, port, clock

    def wait(self, what: str, limit_s: float, port: bool = False) -> "Wait":
        return Wait(self, what, limit_s, self.port if port else None)


def _span(seconds: float) -> str:
    seconds = int(seconds)
    return f"{seconds // 60} min" if seconds >= 120 and seconds % 60 == 0 else f"{seconds} s"


class Wait:
    def __init__(self, owner: Waits, what: str, limit_s: float, port: int | None):
        self.owner, self.what, self.limit_s, self.port = owner, what, limit_s, port
        self.outcome = None

    def __enter__(self):
        self.began, self.noted = self.owner.clock(), self.owner.clock()
        self.at = time.strftime("%H:%M:%S")
        where = f" on port {self.port}" if self.port else ""
        self.owner.talk(f"waiting for {self.what}{where}: began {self.at}, at most {_span(self.limit_s)}")
        if self.owner.emit:
            self.owner.emit(8, "WAIT_STARTED", what=self.what.replace(" ", "_").replace(",", ""), **({"port": self.port} if self.port else {}), limit_s=int(self.limit_s))
        return self

    def tick(self) -> None:
        now = self.owner.clock()
        if now - self.noted >= WAIT_NOTE_EVERY_S:
            self.noted = now
            self.owner.talk(f"still waiting for {self.what}: {_span(now - self.began)} of at most {_span(self.limit_s)} (since {self.at})")

    def __exit__(self, kind, error, _trace):
        if self.outcome is None:
            self.outcome = "ok" if error is None else "interrupted" if isinstance(error, KeyboardInterrupt) else "failed"
        if self.owner.emit:
            self.owner.emit(8, "WAIT_ENDED", what=self.what.replace(" ", "_").replace(",", ""), waited_s=int(self.owner.clock() - self.began),
                            outcome=self.outcome)
        return False


class Hooks:
    """What touches the machine beyond the platform: the proof of a stop, the check of a started server. Tests replace them."""

    def __init__(self, state: Path, clone: Path, port: int | None, label: str | None):
        self.state, self.clone, self.port, self.label = Path(state), Path(clone), port, label
        self.waits: Waits | None = None   # set by a command that says what it waits for
        self.stopped_early = False        # the last check ended because the launcher gave up starting the app

    def agent_unloaded(self) -> bool:
        if not self.label:
            return True
        done = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{self.label}"], capture_output=True, text=True, check=False)
        return done.returncode != 0

    def port_closed(self) -> bool:
        if not self.port:
            return True
        with socket.socket() as probe:
            probe.settimeout(0.5)
            return probe.connect_ex(("127.0.0.1", self.port)) != 0

    def open_files(self, roots: list) -> dict:
        import importlib
        return importlib.import_module("ops").Ops.open_files(None, roots)   # a plain function of the roots

    def server_answers(self, wait: float = CHECK_WAIT_S, workspaces: list | None = None) -> bool:
        """The server answers `/operations/status` of the default workspace and of every registered one (`/w/<id>/...`). A service that is
        not ready is not a failure here (SPEC-329, B3 step 5): only a workspace that does not answer is. Ends early when the launcher has
        given up starting the server."""
        if not self.port:
            return False   # nothing to ask: the check never passes by asking nothing
        paths = ["/operations/status"] + [f"/w/{name}/operations/status" for name in (workspaces or [])]
        end = time.time() + wait
        with (self.waits.wait("the app to answer after its start", wait, port=True) if self.waits else contextlib.nullcontext()) as note:
            while time.time() < end:
                try:
                    for path in paths:
                        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=10) as answer:
                            json.loads(answer.read())
                    return True
                except (OSError, ValueError, http.client.HTTPException):   # a program that does not speak HTTP is a failed answer, not a crash
                    if (read_json(self.state / STATUS) or {}).get("stopped"):
                        self.stopped_early = True
                        if note:
                            note.outcome = "launcher_stopped"
                        return False
                    if note:
                        note.tick()
                    time.sleep(1)
            if note:
                note.outcome = "timeout"
            return False

    def serves(self, roots: dict, wait: float = 15.0) -> bool:
        """The running server holds the history of these roots open: an app that answers from other folders does not pass the check."""
        history = one_form(Path(roots["data"]).resolve() / "sync.sqlite")
        end = time.time() + wait
        while True:
            if any(one_form(item["path"]) == history for item in self.open_files([roots["data"]])["others"]):
                return True
            if time.time() >= end:
                return False
            time.sleep(1)

    def contained(self, commit: str | None, within: str = "HEAD") -> bool:
        """The installed code (or `within`) contains the release a copy or a former store came from."""
        if not commit:
            return True
        done = subprocess.run(["git", "-C", str(self.clone), "merge-base", "--is-ancestor", commit, within], capture_output=True, check=False)
        return done.returncode == 0

    def release(self) -> str | None:
        done = subprocess.run(["git", "-C", str(self.clone), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
        return done.stdout.strip() or None if done.returncode == 0 else None


# ---- the pointer and the list of stores ---------------------------------------------------------------------------------

def _roots_ok(roots) -> bool:
    return isinstance(roots, dict) and set(roots) == set(ROLES) and all(isinstance(r, str) and r for r in roots.values())


def valid_pointer(value) -> dict | None:
    if isinstance(value, dict) and value.get("kind") == "ordinary" and _roots_ok(value.get("roots")) and isinstance(value.get("generation"), int):
        return value
    return None


def known_stores(state: Path) -> list:
    """Every store this install has used, `{generation, roots}`, the latest in use last."""
    document = read_json(Path(state) / STORES)
    entries = document.get("stores", []) if isinstance(document, dict) else []
    return [item for item in entries if isinstance(item, dict) and _roots_ok(item.get("roots")) and isinstance(item.get("generation"), int)]


def write_pointer(state: Path, pointer: dict) -> None:
    """The list first, then the pointer: a store in use is always in the list."""
    stores = [item for item in known_stores(state) if item["roots"] != pointer["roots"]]
    stores.append({"generation": pointer["generation"], "roots": pointer["roots"]})
    write_atomic(Path(state) / STORES, json.dumps({"format": 1, "stores": stores}, indent=2, sort_keys=True).encode())
    write_atomic(Path(state) / POINTER, json.dumps(pointer, indent=2, sort_keys=True).encode())


def pointer_text(state: Path) -> str | None:
    """The pointer's own bytes, readable or not (latin-1 keeps any byte): what an undone switch puts back. None: there is no file."""
    try:
        return (Path(state) / POINTER).read_bytes().decode("latin-1")
    except OSError:
        return None


class Context:
    """What the state folder says: `setup` (None: not set up) and `pointer` (None: missing or unreadable)."""

    def __init__(self, state: Path, clone: Path):
        self.state, self.clone = Path(state), Path(clone)
        setup = read_json(self.state / SETUP)
        self.setup = setup if isinstance(setup, dict) and isinstance(setup.get("install"), str) and isinstance(setup.get("backups"), str) else None
        self.pointer = valid_pointer(read_json(self.state / POINTER))

    @property
    def ready(self) -> bool:
        return self.setup is not None and self.pointer is not None

    @property
    def roots(self) -> dict:
        return dict(self.pointer["roots"])

    @property
    def install(self) -> str:
        return self.setup["install"]

    @property
    def backups(self) -> Path:
        return Path(self.setup["backups"])

    def next_generation(self) -> int:
        return max([0, *([self.pointer["generation"]] if self.pointer else []), *(item["generation"] for item in known_stores(self.state))]) + 1


def workspace_ids(data_root) -> list:
    """The IDs of the registered workspaces other than the default (`workspaces.json`)."""
    document = read_json(Path(data_root) / "workspaces.json")
    entries = document.get("workspaces", []) if isinstance(document, dict) else []
    return [entry["id"] for entry in entries if isinstance(entry, dict) and isinstance(entry.get("id"), str)]


def store_file_content(install: str, role: str) -> dict:
    return {"format": 1, "install": install, "role": role}


def missing_store_files(install: str, roots: dict) -> list:
    """The store file of each root that is not there or is not this install's: the paths."""
    return [str(Path(root) / STORE_FILE) for role, root in roots.items() if read_json(Path(root) / STORE_FILE) != store_file_content(install, role)]


def disks_missing(state: Path) -> list:
    """The store files that are not where an install that was set up needs them: of each root of the pointer and of the backup folder.
    The recovery of an update touches nothing until this is empty (SPEC-329, B4)."""
    ctx = Context(state, Path("."))
    if not ctx.ready:
        return []
    return missing_store_files(ctx.install, ctx.roots) + (
        [] if read_json(ctx.backups / STORE_FILE) == store_file_content(ctx.install, "backup") else [str(ctx.backups / STORE_FILE)])


def update_room(state: Path) -> str | None:
    """The plan's room check: a copy in the backup folder and a second store beside the present one, each the store's size plus 5 %, both
    counted when they share a disk. The reason of a refusal, or None."""
    ctx = Context(state, Path("."))
    need = int(total_bytes(scan(ctx.roots)) * 1.05) + 1
    wanted: dict = {}
    for place in (ctx.backups, Path(ctx.roots["data"]).parent):
        wanted.setdefault(os.stat(place).st_dev, [place, 0])[1] += need
    return "insufficient_space" if any(shutil.disk_usage(place).free < size for place, size in wanted.values()) else None


def _inside(path: Path, folder: Path) -> bool:
    return below(os.path.realpath(path), os.path.realpath(folder)) is not None


def backup_folder_problem(backups: Path, roots: dict, state: Path, clone: Path, watched: list | None = None) -> str | None:
    """Why a folder cannot hold copies: it holds or lies in a root, the state folder, the clone or a watched folder."""
    if not Path(backups).is_dir() or not os.access(backups, os.W_OK):
        return "backup_folder_missing"
    for other in [*roots.values(), str(state), str(clone), *(watched or [])]:
        if _inside(backups, Path(other)) or _inside(Path(other), backups):
            return "backup_overlap"
    return None


def watched_paths(data_root) -> list:
    """The folders the person watches, in every workspace (`watched-folders.json`; `asked` is false once they stopped)."""
    data = Path(data_root)
    found: list = []
    for path in [data / "watched-folders.json", *(data / "workspaces" / name / "watched-folders.json" for name in workspace_ids(data))]:
        document = read_json(path)
        for entry in document.get("folders", []) if isinstance(document, dict) else []:
            if isinstance(entry, dict) and isinstance(entry.get("path"), str) and entry.get("asked", True):
                found.append(entry["path"])
    return found


def outer(roots: dict) -> list:
    """The roots that do not lie inside another: what a person names and deletes."""
    return [r for role, r in roots.items() if not any(o != role and below(r, roots[o]) for o in roots)]


def history_counts(roots: dict, workspaces: list, scratch: Path | None = None) -> dict:
    """The number of events of each workspace's history. Without `scratch` the app may be running: the database is read in place, read-only."""
    counts = {}
    for workspace in workspaces:
        path = Path(roots["data"]) / ("" if workspace is None else f"workspaces/{workspace}/") / "sync.sqlite"
        if path.is_file():
            db = open_live(path) if scratch is None else open_duplicate(path, scratch / ((workspace or "default") + "-" + uuid.uuid4().hex[:6]))
            try:
                counts[workspace] = db.execute("SELECT count(*) FROM events").fetchone()[0]
            finally:
                db.close()
    return counts


def events_in(roots: dict) -> int | None:
    """All events of a store, or None when it cannot be read (its disk is away)."""
    try:
        if not Path(roots["data"]).is_dir():
            return None
        return sum(history_counts(roots, [None, *workspace_ids(roots["data"])]).values())
    except (OSError, sqlite3.Error):
        return None


# ---- setup ----------------------------------------------------------------------------------------------------------------

def read_plist_roots(plist: Path) -> dict:
    import plistlib
    try:
        values = plistlib.loads(Path(plist).read_bytes()).get("EnvironmentVariables", {})
    except ExpatError as error:   # a file cut in the middle of a tag: the `ValueError` every caller handles
        raise ValueError("plist_unreadable") from error
    return {str(k): str(v) for k, v in values.items()}


def setup_store(clone: Path, state: Path, plist: Path, backups: Path, emit, install_launcher=None, commands: Path | None = None) -> dict:
    """B0. Refusals before any change: `protected_profile`, `data_dir_not_set`, `app_never_started`, `store_from_earlier_build`
    (with the store's name), `backup_folder_unsuitable`; on an install that is set up also `store_missing` and `pointer_unreadable`.

    Run again, it changes the backup folder, the launcher and the commands, and never the pointer: the LaunchAgent still names the first
    folders after a restore, and going back to them would hide everything entered since. Gives `{install, roots}`."""
    def refuse(reason, detail=None):
        emit(10, "SETUP_REFUSED", reason=reason, **({"detail": detail} if detail else {}))
        return Refusal(reason, detail)
    env = read_plist_roots(plist)
    if env.get("KWIZ_PROFILE"):
        raise refuse("protected_profile")
    if not env.get("DATA_DIR"):
        raise refuse("data_dir_not_set")
    existing = Context(state, clone)
    if existing.setup is not None and existing.pointer is None:
        raise refuse("pointer_unreadable")
    install = existing.install if existing.setup else (existing.pointer or {}).get("install") or uuid.uuid4().hex
    if existing.pointer is not None:
        roots = existing.roots
        away = missing_store_files(install, roots) if existing.setup is not None else [root for root in roots.values() if not Path(root).is_dir()]
        if away:
            raise refuse("store_missing", away[0])
    else:
        data = env["DATA_DIR"].rstrip("/")
        roots = {"data": data, "blob": env.get("BLOB_DIR") or data + "/blobs", "graph": env.get("GRAPH_DATA_DIR") or data + "/graph"}
        if not (Path(data) / "sync.sqlite").is_file() or not all(Path(root).is_dir() for root in roots.values()):
            raise refuse("app_never_started")
    difference = schema_differences(roots, named_schemas(clone))
    if difference:
        raise refuse("store_from_earlier_build", difference[0][0])
    problem = backup_folder_problem(backups, roots, state, clone, watched_paths(roots["data"]))
    if problem == "backup_folder_missing":
        raise refuse(problem, str(backups))
    if problem:
        raise refuse("backup_folder_unsuitable", problem)
    mark = Path(backups) / STORE_FILE
    if mark.exists() and read_json(mark) != store_file_content(install, "backup"):
        raise refuse("backup_folder_unsuitable", "other_install")   # two installs never write into one folder
    if install_launcher is not None:
        install_launcher()      # it can refuse, and nothing of the store handling is written before it has passed
    Path(state).mkdir(parents=True, exist_ok=True)
    if existing.pointer is None:   # the pointer first: it holds the install's ID, so a setup that was cut goes on with the same one
        write_pointer(state, {"generation": 1, "kind": "ordinary", "roots": roots, "install": install, "previous": None})
    if existing.setup is None:
        for role, root in roots.items():
            write_atomic(Path(root) / STORE_FILE, json.dumps(store_file_content(install, role), sort_keys=True).encode())
    write_atomic(mark, json.dumps(store_file_content(install, "backup"), sort_keys=True).encode())
    port = env.get("PORT")
    write_atomic(Path(state) / SETUP, json.dumps({"format": 1, "install": install, "backups": str(backups), "plist": str(plist),
                 "port": int(port) if port and port.isdigit() else None,
                 "commands": str(commands or (existing.setup or {}).get("commands") or Path(state) / "commands")}, sort_keys=True).encode())
    emit(9, "SETUP_FINISHED", install=install, roots=len(roots), again=existing.ready)
    return {"install": install, "roots": roots}


# ---- stopping and starting --------------------------------------------------------------------------------------------------

def prove_stopped(roots: dict, hooks: Hooks, wait: float = STOP_WAIT_S) -> None:
    """The agent is unloaded, the port closed, and one list of open files shows under the roots only the store files this program holds. A
    list that does not show those proves nothing: `stop_not_proved`. A root that is not there needs no proof, and neither does a folder at
    its place that is not a store. Within `wait` seconds, else the one that is in the way is named: `store_in_use` with the program that
    holds a file, or with the app itself while its agent is loaded, else `port_in_use` with the port that still answers."""
    end = time.time() + wait
    present = [r for r in roots.values() if (Path(r) / STORE_FILE).is_file()]
    waits = getattr(hooks, "waits", None)
    note = None
    try:
        while True:
            proof = hooks.open_files(present) if present else {"ok": True, "others": []}
            if not proof["ok"]:
                raise Refusal("stop_not_proved", None, 1)
            unloaded, closed = hooks.agent_unloaded(), hooks.port_closed()
            if unloaded and closed and not proof["others"]:
                return
            if time.time() >= end:
                if note:
                    note.outcome = "timeout"
                names = sorted({item["command"] for item in proof["others"]})
                if names:
                    raise Refusal("store_in_use", ", ".join(names), 1, port=hooks.port)
                if not unloaded:
                    raise Refusal("store_in_use", "The app itself", 1, port=hooks.port)
                raise Refusal("port_in_use", str(hooks.port), 1, port=hooks.port)
            if waits and note is None:   # said once, at the first look that did not pass: a store that is closed already needs no line
                note = waits.wait("the app to close", wait, port=True)
                note.__enter__()
            if note:
                note.tick()
            time.sleep(0.5)
    finally:
        if note:
            note.__exit__(*sys.exc_info())


def start_app(platform, talk) -> None:
    """Starts the app and says so when it did not start: a person who reads "failed" must know whether the app is there."""
    if platform.bootstrap() is False:
        talk("the app could not be started again: double-click Status, or log out and in")


# ---- backup -----------------------------------------------------------------------------------------------------------------

def capture(ctx: Context, hooks: Hooks) -> dict:
    """The copy of a closed store, by `store backup` and by an update alike: made, the store looked at again, and written down for
    Operations (`last-copy.json`). The app is already closed and that is proved. Gives the record of `make_copy`."""
    remove_partials(ctx.backups)
    record = make_copy(ctx.roots, ctx.backups, ctx.install, hooks.release(), named_schemas(ctx.clone), (ctx.setup or {}).get("plist"))
    try:
        prove_stopped(ctx.roots, hooks, 5.0)
    except Refusal as error:
        shutil.rmtree(record["folder"], ignore_errors=True)
        if error.reason == "port_in_use":
            raise   # another program took the port while the copy was written: said as it is, with its port
        raise CopyError("store_changed", error.detail)
    counts = record["counts"]
    write_atomic(ctx.state / LAST_COPY, json.dumps({
        "format": 1, "id": record["id"], "install": ctx.install, "finished": record["finished"], "complete": record["complete"],
        "originals_missing": counts["originals_missing"], "originals_damaged": counts["originals_damaged"], "bytes": counts["bytes"],
        "source": "whole_store_copy"}, sort_keys=True).encode())
    return record


def run_backup(ctx: Context, platform, hooks: Hooks, emit, talk=None) -> tuple:
    """B1. Gives `(exit code, lines)`: 0 copy made, 3 copy made but originals missing or damaged, 1 no copy (the app runs again),
    2 refused before closing the app. Always starts the app again once it has been closed."""
    talk = talk or Talk()

    def refuse(reason, detail=None):
        emit(10, "COPY_FAILED", reason=reason, stage="before", **({"detail": detail} if detail else {}))
        talk(sentence(reason, detail))
        return 2, talk.lines
    if ctx.setup is None:
        return refuse("not_set_up")
    if ctx.pointer is None:
        return refuse("pointer_unreadable")
    try:
        missing = missing_store_files(ctx.install, ctx.roots)
        if missing:
            return refuse("store_missing", missing[0])
        problem = backup_folder_problem(ctx.backups, ctx.roots, ctx.state, ctx.clone, watched_paths(ctx.roots["data"]))
        if problem:
            return refuse(problem, str(ctx.backups)) if problem == "backup_folder_missing" else refuse("backup_folder_unsuitable", problem)
        if read_json(ctx.backups / STORE_FILE) != store_file_content(ctx.install, "backup"):
            return refuse("backup_folder_missing", str(ctx.backups))
        try:
            if shutil.disk_usage(ctx.backups).free < int(total_bytes(scan(ctx.roots)) * 1.05) + 1:
                return refuse("insufficient_space")
        except CopyError:
            pass   # a link, a special file or an unreadable folder is found again by the copy itself, which ends with its path (B1)
    except OSError as error:
        return refuse(*reason_of(error))
    record = None
    with Interrupts() as signals:
        try:
            platform.bootout()
            prove_stopped(ctx.roots, hooks)
            talk("writing the copy of the store, then checking it: this takes longer the bigger the store is")
            record = capture(ctx, hooks)
        except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001 - whatever went wrong, the app starts again and the reason is said
            signals.hold()
            reason, detail, port = *reason_of(error), port_of(error)
            emit(10, "COPY_FAILED", reason=reason, **({"detail": detail} if detail else {}), **({"port": port} if port else {}))
            talk(sentence(reason, detail, port), "no copy was made; the app is started again")
        finally:
            signals.hold()
            start_app(platform, talk)
    if record is None:
        return 1, talk.lines
    counts, originals = record["counts"], record["originals"]
    emit(9, "COPY_FINISHED", copy=record["id"], files=counts["files"], bytes=counts["bytes"], unknown=counts["unknown"],
         originals_missing=counts["originals_missing"], damaged=counts["originals_damaged"])
    talk(f"copy {record['id']}: {counts['files']} files, {counts['bytes']} bytes", f"folder: {record['folder']}")
    if record["unknown"]:
        talk("files that are not known store files were copied: " + ", ".join(record["unknown"][:20]))
    if not record["complete"]:
        talk(f"this copy is NOT complete: {counts['originals_missing']} originals missing, {counts['originals_damaged']} damaged, "
             f"{len(originals['unreadable'])} databases unreadable")
        talk(*("  " + name for name in (originals["missing"] + originals["damaged"] + originals["unreadable"])[:50]))
        return 3, talk.lines
    talk("complete: every original is in the copy and its checksum agrees")
    return 0, talk.lines


# ---- a switch to another store: restore, back, new-store ----------------------------------------------------------------------

def _entry_path(state: Path, name: str) -> Path:
    return Path(state) / RESTORES / (name + ".json")


def _write_entry(state: Path, name: str, entry: dict) -> None:
    write_atomic(_entry_path(state, name), json.dumps(entry, sort_keys=True).encode())


def _close_update(state: Path, update_id: str) -> None:
    """The failed update a restore has settled (B4): its journal ends, so that nothing rolls it back later."""
    path = Path(state) / "updates" / update_id / "journal.json"
    journal = read_json(path)
    if isinstance(journal, dict) and journal.get("state") != "rolled_back":
        journal.setdefault("history", []).append([journal.get("state"), "rolled_back", "closed_by_restore"])
        journal["state"] = "rolled_back"
        write_atomic(path, json.dumps(journal, sort_keys=True).encode())


def settle(state: Path, name: str, emit) -> dict:
    """Brings the switch `name` to an end, from any point it can have been cut at; the app is closed. Safe to run again.

    `prepared`: nothing was switched, the entry is dropped. `switched`: the former pointer goes back, byte for byte, unless the app has
    taken in something meanwhile: then the store that is left becomes the former pointer's `previous`, so `store back` opens it, and `left`
    names it. A final stage: only the last steps are done again. Gives `{stage, left}`."""
    state = Path(state)
    entry = read_json(_entry_path(state, name))
    left = None
    if isinstance(entry, dict):
        if entry["stage"] == "prepared":
            entry["stage"] = "dropped"
        elif entry["stage"] == "switched":
            now = events_in(entry["pointer"]["roots"])
            changes = None if now is None or entry.get("events") is None else now - entry["events"]
            text = entry["former"]
            try:
                former = valid_pointer(json.loads(text)) if text is not None else None
            except ValueError:
                former = None
            if former is not None:
                if changes != 0:
                    earlier = former.get("previous") or {}
                    left = {"roots": entry["pointer"]["roots"], "changes": changes, "why": "undone", "at": utc_now(),
                            "earlier": earlier.get("roots") if earlier.get("roots") != entry["pointer"]["roots"] else None}
                    former = {**former, "left": left, "previous": {key: entry["pointer"].get(key) for key in ("generation", "roots", "release")}}
                write_pointer(state, former)
            elif text is None:
                (state / POINTER).unlink(missing_ok=True)
            else:
                write_atomic(state / POINTER, text.encode("latin-1"))
            if entry.get("release_file"):
                write_atomic(state / RELEASE, entry["release_file"].encode())
            entry["stage"], entry["changes"] = "reverted", changes
        _write_entry(state, name, entry)
        if entry["stage"] == "done":
            if entry.get("command") == "new-store":
                (state / LAST_COPY).unlink(missing_ok=True)
            if entry.get("closes_update"):
                _close_update(state, entry["closes_update"])
    (state / PAUSE).unlink(missing_ok=True)
    closes = entry.get("closes_update") if isinstance(entry, dict) and entry["stage"] != "done" else None
    if closes:
        write_atomic(state / MARKER, closes.encode())   # the failed update is still open
    else:
        (state / MARKER).unlink(missing_ok=True)
    return {"stage": entry["stage"] if isinstance(entry, dict) else "none", "left": left}


def new_roots_for(old: dict, generation: int, to: Path | None) -> tuple:
    """`(generation, roots)`: `knowledge-os-g<N>` beside each root that stands alone; a root inside another keeps its place inside the new
    outer one. A folder an earlier attempt left (failed, or cut) is not used and not deleted: the next number is taken."""
    while True:
        new = _new_roots(old, generation, to)
        if not any(Path(path).exists() for path in new.values()):
            return generation, new
        generation += 1


def _new_roots(old: dict, generation: int, to: Path | None) -> dict:
    new, names = {}, {}
    for role in ROLES:
        root = Path(old[role])
        around = next((r for r, other in old.items() if r != role and below(root, other)), None)
        if around is None:
            parent = Path(to) if to is not None else root.parent
            if not parent.is_dir():
                raise Refusal("place_missing", str(parent))
            new[role] = str(parent / (f"knowledge-os-g{generation}" if role == "data" else f"knowledge-os-g{generation}-{role}"))
        else:
            names[role] = (around, below(root, old[around]))
    for role, (around, relative) in names.items():
        new[role] = str(Path(new[around]) / relative)
    return new


def check_store(ctx: Context, hooks: Hooks, roots: dict, record: dict | None, answered=lambda: None) -> tuple:
    """Step 5: every workspace answers, from these folders; every database has the installed code's schemas; each history is at least the
    copy's head."""
    if not hooks.server_answers(workspaces=workspace_ids(roots["data"])):
        # Something that listens and is not the app (it holds no history of these folders open) is another program's; nothing listening, or
        # the app itself answering with an error, is the app that does not answer.
        return False, "server_not_answering" if hooks.port_closed() or hooks.serves(roots, 5.0) else "port_in_use"
    answered()
    if not hooks.serves(roots):
        return False, "app_on_another_store"
    difference = schema_differences(roots, named_schemas(ctx.clone), live=True)
    if difference:
        return False, "schema:" + difference[0][0]
    heads = (record or {}).get("history_heads", {})
    got = history_counts(roots, [None if key == "-" else key for key in heads])
    if any(got.get(None if key == "-" else key, -1) < number for key, number in heads.items()):
        return False, "history_behind"
    return True, None


def switch_store(ctx: Context, platform, hooks: Hooks, emit, talk, command: str, roots: dict, generation: int, build=lambda: None,
                 record: dict | None = None, closes: str | None = None) -> dict:
    """Steps 2 to 5 of B3 for any other store: stop and prove, `build()` the folders, pause, switch the pointer, start, check. Whatever goes
    wrong, a signal included, ends in `settle`, and the app starts on the store the pointer then names. Gives the new pointer."""
    state, name = ctx.state, uuid.uuid4().hex[:12]
    last = known_stores(state)
    former_roots = ctx.roots if ctx.pointer else last[-1]["roots"] if last else {}
    former = ctx.pointer or ({**last[-1]} if last else {})
    # The release that last ran on the store that is left: after the code was put back by hand, that is the one of the last update, not HEAD.
    ran, installed = hooks.release(), (read_json(state / RELEASE) or {}).get("commit")
    if installed and ran and installed != ran and hooks.contained(ran, installed):
        ran = installed
    pointer = {"generation": generation, "kind": "ordinary", "roots": roots, "install": ctx.install, "release": None,
               "previous": {"generation": former["generation"], "roots": former_roots, "release": ran} if former and not closes else None}
    if closes:
        # Newer code has written in the former store: there is none to go back to (B3), and it is named.
        pointer.update(after_failed_update=True, left={"roots": former_roots, "why": "failed_update", "at": utc_now()})
    entry = {"kind": "restore", "command": command, "stage": "prepared", "at": utc_now(), "former": pointer_text(state), "pointer": pointer,
             "closes_update": closes}

    def answered():
        if command == "new-store":   # the first start of an empty store writes its own first events: they are nobody's work
            entry["events"] = events_in(roots)
            _write_entry(state, name, entry)
    _write_entry(state, name, entry)                   # the entry first: a marker always finds its entry
    write_atomic(state / MARKER, ("restore-" + name).encode())
    with Interrupts() as signals:
        try:
            platform.bootout()
            prove_stopped(former_roots, hooks)
            build()
            pointer["release"] = hooks.release()       # the code that is going to run on it
            (state / PAUSE).touch()                    # no unit starts before the check has passed
            (state / STATUS).unlink(missing_ok=True)   # why the app was down before is no reason to end the check early
            named = (read_json(state / RELEASE) or {}).get("commit")
            if named and pointer["release"] and named != pointer["release"]:     # what the page shows is the code that runs
                entry["release_file"] = (state / RELEASE).read_text()
                write_atomic(state / RELEASE, json.dumps({"commit": pointer["release"], "manifest_digest": None}).encode())
            entry.update(stage="switched", events=events_in(roots))
            _write_entry(state, name, entry)
            write_pointer(state, pointer)
            if platform.bootstrap() is False:
                raise Refusal("app_not_started", None, 1)
            passed, reason = check_store(ctx, hooks, roots, record, answered)
            if not passed:
                raise Refusal("restore_check_failed", reason, 1, port=getattr(hooks, "port", None), early=bool(getattr(hooks, "stopped_early", False)))
            signals.hold()
            entry["stage"] = "done"
            _write_entry(state, name, entry)
            settle(state, name, emit)
            return pointer
        except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001 - every failure takes the one way back
            signals.hold()
            reason, detail, port, early = *reason_of(error), port_of(error), bool(getattr(error, "early", False))
            if entry["stage"] == "switched":
                platform.bootout()
            try:
                settled = settle(state, name, emit)
            except Exception as problem:   # noqa: BLE001 - the marker stays: the launcher, Status or the next command tries again
                talk("the former store could not be put back now, double-click Status to try again: " + sentence(*reason_of(problem)))
                start_app(platform, talk)
                raise Refusal(reason, detail, 1, port=port, early=early)
            start_app(platform, talk)
            if entry["stage"] == "switched":
                talk("the failed update is open again, as it was before this command" if closes else "the app is on the former store again" if ctx.pointer
                     else "the record of the folders in use is as it was before: unreadable")
            if settled["left"]:
                talk(*left_lines(settled["left"]))
            if any(Path(root).exists() for root in roots.values()) and not settled["left"] and command != "back":
                talk("not in use, delete by hand when you like: " + ", ".join(outer(roots)))
            raise Refusal(reason, detail, 1, port=port, early=early)


def left_lines(left: dict) -> list:
    """Work that is not in the store in use, in words: never dropped without them."""
    where = ", ".join(outer(left["roots"]))
    if left.get("why") == "failed_update":
        return [f"an update failed ({str(left.get('at'))[:10]}) and the copy made before it was put back; what was entered after it had started is only in " + where]
    lines = [("changes were made in the new store before the switch was undone" if left.get("changes") else
              "whether the new store took in changes before the switch was undone could not be read") + "; they are only in " + where,
             "`store back` opens that store; run again, it returns"]
    if left.get("earlier"):
        lines.append("the store used before that stays in " + ", ".join(outer(left["earlier"])))
    return lines


def notices(state: Path) -> list:
    """What Status says about folders: work that is not in the store in use, and folders an undone command left."""
    state = Path(state)
    pointer = valid_pointer(read_json(state / POINTER))
    lines = left_lines(pointer["left"]) if pointer and isinstance(pointer.get("left"), dict) else []
    kept = [item["roots"] for item in (pointer, (pointer or {}).get("previous"), (pointer or {}).get("left")) if isinstance(item, dict)]
    for path in sorted((state / RESTORES).glob("*.json")) if (state / RESTORES).is_dir() else []:
        entry = read_json(path) or {}
        roots = (entry.get("pointer") or {}).get("roots")
        if entry.get("stage") in ("dropped", "reverted") and entry.get("command") != "back" and entry.get("changes") in (None, 0) and roots \
                and roots not in kept and any(Path(root).exists() for root in roots.values()):
            lines.append("left by a restore that did not finish, not in use: " + ", ".join(outer(roots)))
    return lines


def recover_restore(state: Path, name: str, platform, emit) -> dict:
    """The recovery of a cut `restore`, `back` or `new-store`, by the launcher (its `platform` is `Quiet`), by Status or by the next
    command. The app is closed first: it may still run on the store that is undone. The caller starts it again."""
    platform.bootout()
    settled = settle(state, name, emit)
    if settled["stage"] in ("dropped", "reverted"):
        emit(10, "RESTORE_FAILED", reason="interrupted", stage=settled["stage"], **({"left": outer(settled["left"]["roots"])[0]} if settled["left"] else {}))
    return settled


# ---- restore, back, new-store ------------------------------------------------------------------------------------------------

def describe_copy(record: dict) -> list:
    counts = record["counts"]
    lines = [f"copy {record['id']}: made {record['finished']}, release {record.get('release')}, {counts['files']} files, {counts['bytes']} bytes",
             f"originals missing {counts['originals_missing']}, damaged {counts['originals_damaged']}"]
    lines += ["  missing: " + name for name in record["originals"]["missing"][:20]]
    lines += ["  damaged: " + name for name in record["originals"]["damaged"][:20]]
    return lines


WHAT_COMES_BACK = (
    "After this restore the app is as it was when the copy was made:",
    "  - changes and uploads made since then are not there (they stay in the present folders);",
    "  - files deleted since then come back, and so do consents withdrawn since then: withdraw them again;",
    "  - changes that other devices have not sent yet may be lost;",
    "  - files in watched folders that changed since then come in again.")


def _finish(emit, talk, error: BaseException, code: int) -> tuple:
    reason, detail, port = *reason_of(error), port_of(error)
    emit(10, "RESTORE_FAILED", reason=reason, **({"detail": detail} if detail else {}), **({"port": port} if port else {}))
    talk(sentence(reason, detail, port, bool(getattr(error, "early", False))))
    return code, talk.lines


def run_restore(ctx: Context, platform, hooks: Hooks, emit, copy_id: str | None, from_dir: Path | None, to: Path | None,
                wait_clients=lambda: None, talk=None, closing: dict | None = None) -> tuple:
    """B3 `store restore`: with nothing, lists the copies; with an ID or `--from DIR`, restores. `--from` takes the folder of one copy,
    also from another install, reads it only and skips only the lookup by ID. An unreadable pointer is no hindrance: the restore writes a
    new one. `closing` (`{id, commit, code}`): the failed update this restore settles, whose earlier code `code()` puts back first (B4).
    Gives `(code, lines)`."""
    talk = talk or Talk()
    started = False
    try:
        if ctx.setup is None:
            raise Refusal("not_set_up")
        if copy_id is None and from_dir is None:
            copies = list_copies(ctx.backups)
            talk(*(f"{c['id']}  {c['date']}  {c['bytes']} bytes  release {c['release']}  originals missing {c['originals_missing']}" for c in copies))
            if not copies:
                talk("no copies in " + str(ctx.backups))
            return 0, talk.lines
        if from_dir is not None:
            folder = Path(from_dir)
        else:
            found = [c for c in list_copies(ctx.backups) if c["id"] == copy_id]
            if not found:
                raise Refusal("copy_not_found", copy_id)
            folder = Path(found[0]["path"])
        record = read_copy(folder)
        talk(*describe_copy(record))
        talk(*WHAT_COMES_BACK)
        last = known_stores(ctx.state)
        present = ctx.roots if ctx.pointer else last[-1]["roots"] if last else record["roots"]
        if ctx.pointer is None:
            talk("the record of the folders in use cannot be read; this restore writes a new one")
        away = missing_store_files(ctx.install, present)
        if to is None and away:
            raise Refusal("place_missing", away[0])
        if to is not None:
            if not Path(to).is_dir():
                raise Refusal("place_missing", str(to))
            watched = [] if missing_store_files(ctx.install, present) else watched_paths(present["data"])
            if any(_inside(Path(to), Path(other)) for other in (ctx.backups, folder, ctx.state, ctx.clone, *present.values(), *watched)):
                raise Refusal("place_unsuitable", str(to))
        talk("checking the copy: every file against its checksum")
        extra = verify_copy(folder, record)
        if extra:
            talk("files the copy does not name were left out: " + ", ".join(extra[:20]))
        if not hooks.contained(record.get("release"), closing["commit"] if closing else "HEAD"):
            raise Refusal("copy_newer_than_app", record.get("release"))
        generation, planned = new_roots_for(present, ctx.next_generation(), to)
        if not room_for_restore(record, planned):
            raise Refusal("insufficient_space")
        wait_clients()
        outcome: dict = {}

        def build():
            if closing:
                closing["code"]()
            talk("writing the files of the copy into the new folders")
            outcome["written"] = restore_files(folder, record, planned, {role: store_file_content(ctx.install, role) for role in ROLES})
            outcome["paths"] = rewrite_paths(planned, record["roots"], record)

        started = True
        switch_store(ctx, platform, hooks, emit, talk, "restore", planned, generation, build, record, closing["id"] if closing else None)
    except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001
        return _finish(emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
    paths = outcome["paths"]
    emit(9, "RESTORE_FINISHED", generation=generation, rewritten=paths["rewritten"], left=paths["left"], extra=len(extra))
    talk(f"restored into generation {generation}: {outcome['written']} files; paths rewritten {paths['rewritten']}, left {paths['left']}",
         "new folders: " + ", ".join(outer(planned)), "the former folders are kept; nothing was deleted: " + ", ".join(outer(present)),
         *("a path inside the old root in models.toml: " + p for p in paths["models_paths"]))
    return 0, talk.lines


def run_back(ctx: Context, platform, hooks: Hooks, emit, wait_clients=lambda: None, talk=None) -> tuple:
    """`store back`: the store used before the last restore, or the one whose switch was undone while it held new work."""
    talk = talk or Talk()
    started = False
    try:
        if ctx.setup is None:
            raise Refusal("not_set_up")
        if ctx.pointer is None:
            raise Refusal("pointer_unreadable")
        previous = ctx.pointer.get("previous")
        if not previous:
            # After a failed update the former folders hold the store that newer code wrote in: there is none to go back to (B3).
            raise Refusal("no_former_store_after_failed_update" if ctx.pointer.get("after_failed_update") else "no_former_store")
        if not hooks.contained(previous.get("release")):
            raise Refusal("former_store_newer", previous.get("release"))
        lost = missing_store_files(ctx.install, previous["roots"])
        if lost:
            raise Refusal("store_missing", lost[0])
        wait_clients()
        started = True
        pointer = switch_store(ctx, platform, hooks, emit, talk, "back", previous["roots"], ctx.next_generation())
    except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001
        return _finish(emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
    emit(9, "STORE_SWITCHED_BACK", generation=pointer["generation"])
    talk("switched back to " + ", ".join(outer(previous["roots"])),
         "the store used until now is kept in " + ", ".join(outer(ctx.roots)) + ": run `store back` again to return to it")
    return 0, talk.lines


def run_new_store(ctx: Context, platform, hooks: Hooks, emit, to: Path | None = None, wait_clients=lambda: None, talk=None) -> tuple:
    """`store new-store`: new empty folders with only `models.toml`. It deletes nothing and names what to delete by hand."""
    talk = talk or Talk()
    started = False
    try:
        if ctx.setup is None:
            raise Refusal("not_set_up")
        if ctx.pointer is None:
            raise Refusal("pointer_unreadable")
        away = missing_store_files(ctx.install, ctx.roots)
        if away:
            raise Refusal("store_missing", away[0])
        generation, new = new_roots_for(ctx.roots, ctx.next_generation(), to)
        wait_clients()

        def build():
            for root in new.values():
                Path(root).mkdir(parents=True, exist_ok=True, mode=0o700)
            models = Path(ctx.roots["data"]) / "models.toml"
            if models.is_file():
                shutil.copyfile(models, Path(new["data"]) / "models.toml")
            for role in ROLES:
                write_atomic(Path(new[role]) / STORE_FILE, json.dumps(store_file_content(ctx.install, role), sort_keys=True).encode())

        started = True
        switch_store(ctx, platform, hooks, emit, talk, "new-store", new, generation, build)
    except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001
        return _finish(emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
    emit(9, "NEW_STORE_CREATED", generation=generation)
    old = [folder for item in known_stores(ctx.state) if item["roots"] != new for folder in outer(item["roots"]) if Path(folder).exists()]
    talk("a new empty store is in use: " + ", ".join(outer(new)), "nothing was deleted; delete by hand when sure: " + ", ".join(old),
         "and, when the test is over: the test copies in " + str(ctx.backups) + ", the test folder you added, and the logs")
    return 0, talk.lines


# ---- what setup leaves beside the state ---------------------------------------------------------------------------------------

def write_ops_settings(clone: Path, state: Path) -> None:
    """`ops.json` for an ordinary install: kept if it is already there."""
    path = Path(state) / "ops.json"
    if path.is_file():
        return
    port = (read_json(Path(state) / SETUP) or {}).get("port") or 8100   # the server's own default port
    write_atomic(path, json.dumps({"clone": str(clone), "profile": "", "python": sys.executable,
                                   "server_url": f"http://127.0.0.1:{port}"}, indent=2).encode())


def command_files(source: Path) -> list:
    """The files of the small folder, as the version in `source` has them: Update, Status, `store` and every program they use."""
    programs = sorted(p.name for p in Path(source).glob("*.py") if not p.name.startswith("test_") and p.name != "build_package.py")
    return [name for name in ("Update.command", "Status.command", "store", *programs) if (Path(source) / name).is_file()]


def package_folder(folder: Path) -> str:
    """Where Update looks for a new version: the path that stands in `update.conf`, else the folder `package` beside it."""
    try:
        words = shlex.split((Path(folder) / "update.conf").read_text(), comments=True)
    except (OSError, ValueError):
        words = []
    return next((w.split("=", 1)[1] for w in words if w.startswith("KWIZ_PACKAGE=") and w != "KWIZ_PACKAGE="), str(Path(folder) / PACKAGE))


def write_command_folder(source: Path, folder: Path, config) -> str:
    """The small folder: `command_files`, `update.conf` bound to the Python that ran setup, and the folder for a new version, whose path is
    given back. `setup` may run from this very folder. An accepted package replaces the files (`updater.swap_commands`), not the settings."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in command_files(source):
        if (Path(source) / name).resolve() != (folder / name).resolve():
            write_atomic(folder / name, (Path(source) / name).read_bytes(), 0o644 if name.endswith(".py") else 0o755)
    package = package_folder(folder)
    if package == str(folder / PACKAGE):
        Path(package).mkdir(exist_ok=True)
    values = {"KWIZ_CLONE": config.clone, "KWIZ_STATE": config.state, "KWIZ_PLIST": config.plist, "KWIZ_PACKAGE": package, "KWIZ_PYTHON": sys.executable}
    write_atomic(folder / "update.conf", "".join(f"{key}={shlex.quote(str(value))}\n" for key, value in values.items()).encode(), 0o644)
    return package


class Quiet:
    """The platform of a recovery that runs inside the launcher: the launcher is the agent itself, so it never boots anything out or in."""

    def bootstrap(self): return True
    def bootout(self): pass
