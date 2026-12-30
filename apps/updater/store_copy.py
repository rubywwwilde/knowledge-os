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
import stat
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
COPY_ID = re.compile(r"(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)-[0-9a-f]{6}")
DATABASE = re.compile(r"\.(sqlite3?|db)$")
SIDECARS = ("-wal", "-journal")        # copied with their database
SKIPPED = ("-shm",)                    # the shared-memory index: rebuilt by the first open
# What the program writes by name. A file under the roots that is none of these, or under none of the known folders, is copied and named.
KNOWN_NAMES = frozenset({
    "sync.sqlite", "graph.sqlite", "door.sqlite3", "upload-names.sqlite", "watched-files.sqlite", "watched-folders.json", "models.toml",
    "mention-types.json", "workspaces.json", "answer_spend.sqlite3", "index.sqlite3", "enrich-again-mcp.sqlite3", "graph.lock", STORE_FILE, ".kwiz-stamp"})
KNOWN_FOLDERS = frozenset({"lake", "search", "mdfy-pipeline", "workspaces", "incoming", "diagnostics", "operations", "logs", "tmp"})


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


def flush_folder(folder) -> None:
    """What was renamed in this folder is on the disk itself. On macOS `os.fsync` of a folder does not make that sure: after a power loss the
    former file can stand there again, though the program had gone on by then."""
    fd = os.open(folder, os.O_RDONLY)
    try:
        flush_to_device(fd)
    finally:
        os.close(fd)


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
    flush_folder(path.parent)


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


def store_mark(roots: dict) -> str:
    """One value for a store that no program holds open: which files it has, how large each is and in which second it was last written. A version
    of the app that has run on the store leaves another one. What Finder leaves there does not count, nor does a journal without content."""
    lines = sorted(f"{role}/{one_form(relative)} {item['size']} {item['mtime_ns'] // 10 ** 9}" for role, entry in scan(roots).items()
                   for relative, item in entry["files"].items()
                   if relative.rsplit("/", 1)[-1] != ".DS_Store" and (item["size"] or not relative.endswith(SIDECARS)))
    return hashlib.sha256("\n".join(lines).encode(errors="surrogateescape")).hexdigest()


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
    """What is not in a copy, by path or name and never by value: the LaunchAgent, and what the models file of each workspace names."""
    result = [{"kind": "launch_agent", "path": plist}] if plist else []
    for workspace, path in models_files(roots["data"]).items():
        try:
            result += [{"workspace": workspace or "-", **need} for need, _ in model_needs(path)]
        except (OSError, ValueError):
            result.append({"kind": "models_file_unreadable", "workspace": workspace or "-", "path": str(path)})
    return result + [{"kind": "model_weights"}, {"kind": "docling_runtime"}, {"kind": "container_image"}]


# The settings of the LaunchAgent that a copy holds by value (SPEC-357): how the app works, and never a key. Another Mac starts with them.
SETTINGS_KEPT = frozenset({
    "ALLOWED_HOST", "KOS_LOCAL_MODELS_ONLY", "KOS_MODELS_CONFIG", "PIPELINE_DISABLED", "SEARCH_DISABLED", "SEARCH_EMBEDDING_MODEL", "KWIZ_PICTURES_WAIT_MS",
    *("MEMORY_OS_" + name for name in (
        "DSH_PROFILE", "DSH_PILOT_CAP_USD", "VISUAL_LANGUAGE", "HARNESS_NOTE_FORMAT", "GRAPH_INTERVAL_MINUTES", "MENTION_TYPES_FILE", "WHISPER_MODEL",
        "WHISPER_GPU", "LOCAL_DOCUMENT_PANDOC", "DOCLING_PYTHON", "DOCLING_TOKENIZER", "DOCLING_TIMEOUT_SECONDS", "GRANITE_PYTHON", "GRANITE_WEIGHTS"))})


def described_agent(plist, launch: dict | None = None) -> dict | None:
    """The LaunchAgent as `copy.json` has it: its label, the port, the values of `SETTINGS_KEPT`, and of every other variable the name only, since
    any of them may be a key. `launch`: its content while the file does not have it yet (a first upgrade). None when it cannot be read."""
    import plistlib
    try:
        document = plistlib.loads(Path(plist).read_bytes()) if launch is None else launch
        values = {str(name): str(value) for name, value in document.get("EnvironmentVariables", {}).items()}
        return {"label": str(document["Label"]), "port": port_number(values.get("PORT", DEFAULT_PORT)),
                "settings": {name: value for name, value in values.items() if name in SETTINGS_KEPT}, "others": sorted(set(values) - SETTINGS_KEPT)}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, ExpatError):
        return None


# ---- what a models file names outside the store -----------------------------------------------------------------------------

TOML_SPACE, TOML_GAP = re.compile(r"(?:[ \t]|#[^\n]*)*"), re.compile(r"(?:\s|#[^\n]*)*")
TOML_STRING, TOML_BARE = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'[^'\n]*'"), re.compile(r"[A-Za-z0-9_-]+")
TOML_OTHER = re.compile(r"[A-Za-z0-9_+.:-]+")


def read_plain_toml(text: str) -> dict:
    """TOML for a Python before 3.11 (the one of macOS is 3.9): tables, arrays of tables, dotted and quoted keys, strings on one line, numbers,
    truth values, arrays and inline tables. A date stays as its text; any other form, such as a string over several lines, is a `ValueError`."""
    document: dict = {}
    at = 0

    def fail():
        raise ValueError(f"models file: line {text.count(chr(10), 0, at) + 1}")

    def skip(pattern):
        nonlocal at
        at = pattern.match(text, at).end()

    def match(pattern):
        nonlocal at
        found = pattern.match(text, at)
        if found:
            at = found.end()
            return found.group()
        return None

    def take(mark):
        nonlocal at
        if not text.startswith(mark, at):
            return False
        at += len(mark)
        return True

    def need(mark):
        if not take(mark):
            fail()

    def string():
        if text.startswith(('"""', "'''"), at):
            fail()
        found = match(TOML_STRING)
        if found is None or found[0] == "'":
            return found if found is None else found[1:-1]
        long = lambda escape: json.dumps(chr(int(escape[1][1:], 16)))[1:-1] if len(escape[1]) == 9 else escape[0]   # noqa: E731 - JSON has no \U
        return json.loads(re.sub(r"\\(U[0-9a-fA-F]{8}|.)", long, found), strict=False)

    def key():
        parts = []
        while True:
            skip(TOML_SPACE)
            part = string()
            part = match(TOML_BARE) if part is None else part
            if part is None:
                fail()
            parts.append(part)
            skip(TOML_SPACE)
            if not take("."):
                return parts

    def inner(table, parts):
        for part in parts:
            table = table.setdefault(part, {})
            table = table[-1] if isinstance(table, list) and table else table
            if not isinstance(table, dict):
                fail()
        return table

    def pair(table):
        parts = key()
        need("=")
        skip(TOML_SPACE)
        table = inner(table, parts[:-1])
        if parts[-1] in table:
            fail()
        table[parts[-1]] = value()

    def value():
        if take("["):
            items = []
            while True:
                skip(TOML_GAP)
                if take("]"):
                    return items
                items.append(value())
                skip(TOML_GAP)
                if not take(","):
                    need("]")
                    return items
        if take("{"):
            table: dict = {}
            skip(TOML_SPACE)
            if take("}"):
                return table
            while True:
                pair(table)
                skip(TOML_SPACE)
                if take("}"):
                    return table
                need(",")
        found = string()
        if found is not None:
            return found
        word = match(TOML_OTHER)
        if word is None:
            fail()
        if word in ("true", "false"):
            return word == "true"
        for kind in (int, float):
            try:
                return kind(word)
            except ValueError:
                pass
        return word

    table = document
    while True:
        skip(TOML_GAP)
        if at == len(text):
            return document
        if take("[["):
            parts = key()
            need("]]")
            tables = inner(document, parts[:-1]).setdefault(parts[-1], [])
            if not isinstance(tables, list):
                fail()
            table = {}
            tables.append(table)
        elif take("["):
            table = inner(document, key())
            need("]")
        else:
            pair(table)
        skip(TOML_SPACE)
        if at < len(text) and text[at] not in "\r\n":
            fail()


def read_toml(path: Path) -> dict:
    """`OSError` or `ValueError` when the file cannot be read."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        import tomllib
    except ImportError:
        return read_plain_toml(text)
    return tomllib.loads(text)


def models_files(data_root) -> dict:
    """The models file of each workspace that has one, the default workspace (None) first."""
    paths = {name: models_file(data_root, name) for name in (None, *workspaces_in(Path(data_root)))}
    return {name: path for name, path in paths.items() if path.is_file()}


def models_file(data_root, workspace: str | None) -> Path:
    return (Path(data_root) if workspace is None else Path(data_root) / "workspaces" / workspace) / "models.toml"


PLAIN_NAME = re.compile(r"[a-z][a-z0-9_]{0,29}")                    # a provider's and a job's, as the pipeline takes them (`model_config.py`)
VARIABLE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")                # and a variable's
# As variables are written. A key can have the wider form, so a name of that form is not repeated. The limit: a key typed there that has only
# capitals, digits and underscores looks like a variable's name, and is named as one.
QUOTED_VARIABLE = re.compile(r"[A-Z_][A-Z0-9_]{0,63}")


def key_reference(key) -> tuple:
    """`(what may be said of it, where the key is looked for)` of a provider's `key`, None for one that is not in the pipeline's form. A person
    who types the key itself at the place of a name must not find it in a copy or in the Terminal, so a doubtful name is not repeated."""
    text = lambda value: isinstance(value, str) and value != "" and "\0" not in value     # noqa: E731
    named = lambda name: {"name": name} if QUOTED_VARIABLE.fullmatch(name) else {}      # noqa: E731
    if isinstance(key, dict) and set(key) == {"env"} and text(key["env"]) and VARIABLE.fullmatch(key["env"]):
        return {"kind": "environment", **named(key["env"])}, {"name": key["env"]}
    if isinstance(key, dict) and set(key) == {"file", "var"} and text(key["file"]) and key["file"].startswith("/") and text(key["var"]) and VARIABLE.fullmatch(key["var"]):
        return {"kind": "key_file", "path": key["file"], **named(key["var"])}, {"path": key["file"], "name": key["var"]}
    item = key.get("keychain") if isinstance(key, dict) and set(key) == {"keychain"} else None
    if isinstance(item, dict) and set(item) == {"service", "account"} and all(map(text, item.values())):
        return {"kind": "keychain_item"}, item
    return {"kind": "key_reference_invalid"}, {}


def model_needs(path: Path) -> list:
    """What a models file names outside the store: `(need, place)` for each. The need is what a copy stores and a person reads: the `kind`, the
    `provider`, the `jobs` that use it, and the `path` or the `name` where it is no secret. The place is only for looking there."""
    document = read_toml(path)
    tables = lambda name: {key: body for key, body in (document.get(name) if isinstance(document.get(name), dict) else {}).items() if isinstance(body, dict)}   # noqa: E731
    providers, jobs, used = tables("providers"), tables("jobs"), {}
    for job, body in jobs.items():
        followed = {job}
        while isinstance(body.get("same_as"), str) and body["same_as"] in jobs and body["same_as"] not in followed:
            followed.add(body["same_as"])
            body = jobs[body["same_as"]]
        for use in body.get("use") if isinstance(body.get("use"), list) else []:
            if PLAIN_NAME.fullmatch(job):
                used.setdefault(str(use).partition(":")[0], set()).add(job)
    needs = []
    for name, body in providers.items():
        found = [key_reference(body["key"])] if "key" in body else []
        if "weights" in body:
            weights = body["weights"]
            found.append(({"kind": "weights_file", "path": weights}, {"path": weights}) if isinstance(weights, str) and weights.startswith("/") else
                         ({"kind": "weights_path_invalid"}, {}))
        needs += [({**need, "provider": name if PLAIN_NAME.fullmatch(name) else None, "jobs": sorted(used.get(name, ()))}, place) for need, place in found]
    return needs


def named_provider(need: dict) -> str:
    return f"the provider {need['provider']}" if need["provider"] else "a provider whose name is not valid either"


def plain_key_lines(record: dict) -> list:
    """Of a copy's record: where a person may have typed a key itself at the place of its reference. A models file is copied as it is, so the
    key is then in the copy, though every other key stays out of it. The key is not repeated."""
    return [f"the key reference of {named_provider(need)} in {models_file(record['roots']['data'], None if need['workspace'] == '-' else need['workspace'])} is not valid. "
            f"If the key itself stands there, it is in the copy {record['id']} in plain text. Move the key to a key file, the Keychain or the LaunchAgent, name that place "
            "in the models file and make a new copy. The copies made before that keep the key until you delete them"
            for need in record.get("kept_apart") or [] if need["kind"] == "key_reference_invalid"]


SECURITY = "/usr/bin/security"


def why_absent(need: dict, place: dict, environ: dict) -> str | None:
    """Why something a models file names is of no use on this Mac, None when it is there. The rules are the pipeline's own (`model_config.py`); a
    key's value is never shown, and the Keychain is not asked for it."""
    provider = named_provider(need)
    if need["kind"] in ("key_reference_invalid", "weights_path_invalid"):
        return f"the {'key reference' if need['kind'] == 'key_reference_invalid' else 'path of the model file'} of {provider} is not valid"
    if need["kind"] == "environment":
        name = f"the variable {need['name']}" if "name" in need else f"the variable that `env` of {provider} names"
        return None if environ.get(place["name"]) else f"{name} is not in the LaunchAgent"
    if need["kind"] == "keychain_item":
        try:
            found = subprocess.run([SECURITY, "find-generic-password", "-s", place["service"], "-a", place["account"]], stdin=subprocess.DEVNULL,
                                   capture_output=True, check=False, timeout=5).returncode == 0
        except (OSError, subprocess.SubprocessError):
            found = False
        return None if found else f"the Keychain has no item with the service and the account that stand there for {provider}"
    path = place["path"]
    if need["kind"] == "weights_file":
        return None if os.path.exists(path) else f"the model's file {path} is not there"
    try:
        facts = os.lstat(path)
        if not stat.S_ISREG(facts.st_mode) or facts.st_uid != os.getuid() or facts.st_mode & 0o077:
            return f"the key file {path} must be an ordinary file of yours with mode 600"
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return f"the key file {path} is not there"
    value = next((line.partition("=")[2].strip() for line in lines if "=" in line and line.partition("=")[0].strip() == place["name"]), "")
    if value and value != '""':
        return None
    return f"the key file {path} has no line {need['name']}=..." if "name" in need else f"the key file {path} has no line for the name that `var` of {provider} gives"


DIRECTION_MARKS = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")      # they would turn the rest of the line round


def on_one_line(name) -> str:
    """A name from the data as a line of a window or of the Terminal can hold it: no line break, control character or direction mark, and
    nothing that cannot be encoded."""
    return "".join("?" if character in DIRECTION_MARKS else {"Cs": "?", "Cc": " ", "Zl": " ", "Zp": " "}.get(unicodedata.category(character), character)
                   for character in str(name))


def workspace_label(data_root, workspace: str | None) -> str:
    """What a person calls a workspace: the name it has in the web app."""
    if workspace is None:
        return 'the main workspace ("Knowledge OS")'
    document = read_json(Path(data_root) / "workspaces.json")
    entries = document.get("workspaces") if isinstance(document, dict) else None
    named = next((entry.get("name") for entry in entries or [] if isinstance(entry, dict) and entry.get("id") == workspace), None)
    return f'the workspace "{on_one_line(named or workspace)}"'


def absent_lines(data_root, environ: dict) -> list:
    """For a store that has come to this Mac: each key and model file its workspaces name and do not find here, with the jobs that wait for it."""
    lines = []
    for workspace, path in models_files(data_root).items():
        label = workspace_label(data_root, workspace)
        try:
            needs = model_needs(path)
        except (OSError, ValueError):
            lines.append(f"  {label}: {path} could not be read, so its keys were not looked for; the Models page says what the app makes of it")
            continue
        for need, place in needs:
            why = why_absent(need, place, environ) if need["jobs"] else None       # a provider no job uses keeps nothing waiting
            if why:
                lines.append(f"  {label}: {why}. Jobs that need it: {', '.join(need['jobs'])}. Named in {path}")
    if lines:
        lines = ["NOT FOUND ON THIS MAC, and the models file names it:", *lines,
                 "put each one back at its place: the jobs then go on by themselves. After a change in a "
                 "models file or in the LaunchAgent, log out and in"]
    return lines


GRAPH_KEY_JOBS = {"key_missing": {"extract_graph"}, "harness_key_missing": {"extract_graph_harness"},
                  "key_file_unsafe": {"extract_graph", "extract_graph_harness"}}       # whose key the graph's reason speaks of (`GraphRun.ts`)


def graph_key_absent(data_root, workspace: str | None, environ: dict, reason: str) -> bool:
    """Whether the key a workspace's graph says it waits for is really not to be had on this Mac. A models file that names no key for that
    job, as for a local model, has none to wait for. True where there is no file that can tell."""
    path = models_files(data_root).get(workspace)
    if path is None:
        return True
    try:
        needs = [(need, place) for need, place in model_needs(path) if "weights" not in need["kind"] and GRAPH_KEY_JOBS[reason] & set(need["jobs"])]
    except (OSError, ValueError):
        return True
    return any(why_absent(need, place, environ) for need, place in needs)


# ---- the originals ------------------------------------------------------------------------------------------------------

def workspaces_in(data_folder: Path) -> list:
    folder = Path(data_folder) / "workspaces"
    return sorted(p.name for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []


def missing_histories(data_root: str | Path, *, record: dict | None = None) -> list[str]:
    """Paths missing from an ordinary store after setup, or from a copy and its receipt.

    Setup requires the default history. Workspaces.ts registers a workspace only after starting it.
    An unregistered folder and a pipeline that has not run yet need no database.
    """
    data = Path(data_root)
    required = {"-": "sync.sqlite"}
    registry = data / "workspaces.json"
    missing = []
    try:
        entries = json.loads(registry.read_text())["workspaces"]
        if not isinstance(entries, list):
            raise ValueError
        for entry in entries:
            key = entry["id"]
            if not isinstance(key, str) or not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", key) or key in required:
                raise ValueError
            required[key] = f"workspaces/{key}/sync.sqlite"
    except FileNotFoundError:
        pass  # The default workspace has no registry until another workspace is created.
    except (OSError, ValueError, TypeError, KeyError):
        missing.append(str(registry))
    for key, relative in required.items():
        path = data / relative
        if not path.is_file():
            missing.append(str(path))
        elif record is not None:
            files = record["files"].get("data")
            heads = record.get("history_heads")
            if (not isinstance(files, dict) or relative not in files or not isinstance(heads, dict)
                    or type(heads.get(key)) is not int or heads[key] < 0):
                missing.append(str(path))
    return missing


def original_place(workspace: str | None) -> tuple:
    """`(role, folder in that root)` of a workspace's originals: the blob root for the default one (None), else `workspaces/<ID>/blobs/`."""
    return ("blob", "") if workspace is None else ("data", f"workspaces/{workspace}/blobs/")


def naming_databases(data: Path, workspace: str | None) -> list:
    """The databases of a workspace that name originals: its history and its pipeline's items, those that are there."""
    home = Path(data) if workspace is None else Path(data) / "workspaces" / workspace
    return [path for path in (home / "sync.sqlite", home / "mdfy-pipeline" / "door.sqlite3") if path.is_file()]


def wanted_originals(path: Path, opened, wanted: set) -> None:
    """Adds the SHA-256 of every original a database names: of each file version of a history, of each item of a pipeline. `opened(path)`
    gives the connection. `sqlite3.Error` or `ValueError` when it cannot be read to its end."""
    with contextlib.closing(opened(path)) as db:
        history = path.name == "sync.sqlite"
        if not history and not db.execute("SELECT 1 FROM sqlite_schema WHERE name = 'items'").fetchone():
            return
        for (value,) in db.execute("SELECT args FROM events WHERE name = 'v1.FileVersionStarted'" if history else "SELECT sha256 FROM items"):
            try:
                if history:
                    value = json.loads(value).get("contentId", "")
                    value = value.removeprefix("sha256:") if isinstance(value, str) else ""
            except (AttributeError, TypeError):
                value = None
            if not isinstance(value, str) or not HEX.fullmatch(value):
                raise ValueError("original_id_unreadable")
            wanted.add(value)


def name_losses(data: Path, workspace: str | None, lost: dict, opened) -> list:
    """What a person needs to know a lost original by: the name of each file that holds it, its place (the watched folder's path, None for an
    upload) and the workspace. `lost` is `{sha256: "missing" | "damaged"}`. One entry for every such file, since several can hold the same
    content; `name` is None where the history cannot say it. `live_first` gives their order."""
    names, places, versions, folders, trashed = {}, {}, {}, {}, set()
    home = Path(data) if workspace is None else Path(data) / "workspaces" / workspace
    document = read_json(home / "watched-folders.json")
    for entry in document.get("folders") or [] if isinstance(document, dict) else []:
        if isinstance(entry, dict) and isinstance(entry.get("path"), str):
            folders[entry.get("folderId")] = entry["path"]
    try:
        with contextlib.closing(opened(home / "sync.sqlite")) as db:
            for event, args in db.execute("SELECT name, args FROM events WHERE name IN ('v1.ObjectCreated', 'v1.ObjectRenamed', 'v1.ObjectTrashed', "
                                          "'v1.ObjectRestored', 'v1.FileVersionStarted', 'v1.FilePlacementStarted') ORDER BY seq_num"):
                entry = json.loads(args)
                file = entry.get("id")
                if event == "v1.FileVersionStarted":
                    versions.setdefault(file, []).append(str(entry.get("contentId")).removeprefix("sha256:"))
                elif event == "v1.FilePlacementStarted":
                    places[file] = "/".join(str(part) for part in (folders.get(entry.get("folderId")), entry.get("path")) if part)
                elif event == "v1.ObjectTrashed":
                    trashed.add(file)
                elif event == "v1.ObjectRestored":
                    trashed.discard(file)
                elif isinstance(entry.get("name"), str):
                    names[file] = entry["name"]
    except (sqlite3.Error, OSError, ValueError, AttributeError):
        pass            # the copy names an unreadable history by itself
    holders: dict = {}
    for file, digests in versions.items():
        for digest in lost.keys() & digests:
            holders.setdefault(digest, []).append(file)
    (role, folder), label = original_place(workspace), workspace_label(data, workspace)
    return [{"original": f"{role}/{folder}{digest}", "state": state, "name": names.get(file), "place": places.get(file),
             "earlier": file is not None and versions[file][-1] != digest, "trashed": file in trashed, "workspace": label}
            for digest, state in sorted(lost.items()) for file in holders.get(digest, [None])]


def live_first(losses: list) -> list:
    """What a person works with comes before earlier versions, and the trash last: a window names only the first of them."""
    return sorted(losses, key=lambda loss: (loss["trashed"], loss["earlier"]))


def loss_line(loss: dict, limit: int | None = None) -> str:
    """One lost original in words. With a `limit`, for a window: a longer name or place loses its middle, and the file's name in the store is left out."""
    def shown(text):
        text = on_one_line(text)
        return text if limit is None or len(text) <= limit else text[:limit // 2] + "…" + text[-(limit // 2):]
    what = f'"{shown(loss["name"])}", {shown(loss["place"] or "uploaded")}' if loss["name"] else "a file whose name the history does not hold"
    return (f"{loss['state']}: {'an earlier version of ' if loss['earlier'] else ''}{what}, in {loss['workspace']}{', in the trash' if loss['trashed'] else ''}"
            + (f" ({loss['original']})" if limit is None else ""))


# What the page says then: `repeatLead` in apps/web/src/files.ts.
WAY_BACK = ('To bring a file back, upload the same file again in the web app, in the workspace named here. If the page then asks what to do with it, read its first '
            'line, which names the original that came back, and choose "Keep existing" (or Cancel when the file is in the trash). Upload again each lost version '
            'that is named. One upload brings back every file with the same content.')


def loss_lines(originals: dict) -> list:
    """The lost originals of a copy's record in words, and the way out of each kind."""
    named = originals.get("files") or []
    known = {loss["original"] for loss in named}
    lines = ["  " + loss_line(loss) for loss in named]
    lines += [f"  {state}: {name}" for state in ("missing", "damaged") for name in originals.get(state) or [] if name not in known]
    if lines:
        lines.append(WAY_BACK)
    if originals.get("unreadable"):
        lines += ["  unreadable: " + name for name in originals["unreadable"][:20]]
        lines.append("what an unreadable database names is not known: go back to an earlier copy with `store restore`, or ask whoever helps you")
    return lines


def check_originals(folder: Path, hashes: dict, workspaces: list) -> dict:
    """Every file version of every history and every item of every pipeline must have its blob with the bytes its name says.

    The files are read from the copy `folder` (`<role>/<relative>`); `hashes[role][relative]` is each one's SHA-256 as copied. A workspace
    is `None` (the default one: `sync.sqlite` in the data root, the blobs in the blob root) or an ID under `workspaces/`.
    Gives `{checked, missing, damaged, unreadable, files}`: the names are `role/relative path`; `files` says each file that has lost one in a
    person's words."""
    missing, damaged, checked, files = set(), set(), set(), []
    folder = Path(folder)
    unreadable = [Path(path).relative_to(folder).as_posix() for path in missing_histories(folder / "data")]
    with tempfile.TemporaryDirectory(prefix="kwiz-originals-") as scratch:
        for workspace in workspaces:
            opened = lambda path: open_duplicate(path, Path(tempfile.mkdtemp(dir=scratch)))   # noqa: E731
            wanted: set = set()
            for path in naming_databases(folder / "data", workspace):
                try:
                    wanted_originals(path, opened, wanted)
                except (sqlite3.Error, ValueError):
                    unreadable.append(path.relative_to(folder).as_posix())
            role, inside = original_place(workspace)
            lost = {}
            for digest in sorted(wanted):
                name = f"{role}/{inside}{digest}"
                checked.add(name)
                found = hashes.get(role, {}).get(inside + digest)
                if found != digest:
                    lost[digest] = "missing" if found is None else "damaged"
                    (missing if found is None else damaged).add(name)
            if lost:
                files += name_losses(folder / "data", workspace, lost, opened)
    return {"checked": len(checked), "missing": sorted(missing), "damaged": sorted(damaged), "unreadable": unreadable, "files": live_first(files)}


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


def make_copy(roots: dict, backup_dir: Path, install: str, release: str | None, schemas: dict, plist: str | None = None, accepted=(),
              launch: dict | None = None) -> dict:
    """The copy into `<ID>.partial`, then `copy.json` and its digest, then the rename. Gives the record, with `complete`: false when
    originals are missing or damaged, or a database could not be read for them. `accepted`: the losses the person knows of and goes on
    without; those of them this copy has are named in its record. `launch`: see `described_agent`.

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
            "complete": not (originals["missing"] or originals["damaged"] or originals["unreadable"]),
            "originals": {"missing": originals["missing"], "damaged": originals["damaged"], "unreadable": originals["unreadable"],
                          "files": originals["files"],
                          "accepted": [name for name in originals["missing"] + originals["damaged"] if name in accepted]},
            "workspaces": workspaces, "kept_apart": kept_apart(roots, plist), "home": str(Path.home()), "agent": described_agent(plist, launch),
        }
        with tempfile.TemporaryDirectory(prefix="kwiz-heads-") as heads_scratch:
            record["history_heads"] = {("-" if key is None else key): number
                                       for key, number in history_counts({"data": str(partial / "data")}, workspaces, Path(heads_scratch)).items()}
        record["counts"]["unknown"] = len(record["unknown"])
        raw = json.dumps(record, indent=1, sort_keys=True).encode()
        write_atomic(partial / COPY_FILE, raw)
        write_atomic(partial / DIGEST_FILE, hashlib.sha256(raw).hexdigest().encode())
        os.rename(partial, final)
        flush_folder(backup_dir)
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

def read_copy(folder: Path, expected_digest: str | None = None) -> dict:
    """Check the same bytes against the copy's own digest and, for updates, the journal's digest."""
    folder = Path(folder)
    try:
        raw = (folder / COPY_FILE).read_bytes()
        recorded = (folder / DIGEST_FILE).read_text().strip()
    except (FileNotFoundError, NotADirectoryError, UnicodeError):
        raise CopyError("copy_unreadable", COPY_FILE)
    except OSError as error:                                     # the copy may be sound: the disk or the rights are not
        raise CopyError("copy_not_read", reason_of(error)[1])
    if hashlib.sha256(raw).hexdigest() != recorded or (expected_digest is not None and recorded != expected_digest):
        raise CopyError("copy_damaged", COPY_FILE)
    try:
        record = json.loads(raw)
    except ValueError:
        raise CopyError("copy_damaged", COPY_FILE)
    if isinstance(record, dict) and type(record.get("format")) is int and record["format"] != 1:
        raise CopyError("copy_of_another_form", f"format {record['format']}")
    if not isinstance(record, dict) or record.get("format") != 1 or not isinstance(record.get("files"), dict):
        raise CopyError("copy_unreadable", COPY_FILE)
    return record


def copy_complete(record: dict, *, allow_legacy: bool = False, data_root: Path | None = None) -> bool:
    """Older copies stored only the inventory. Require an explicit declaration for a new update."""
    originals, counts = record.get("originals"), record.get("counts")
    if record.get("complete", allow_legacy) is not True or not isinstance(originals, dict) or not isinstance(counts, dict):
        return False
    if any(originals.get(key) != [] for key in ("missing", "damaged", "unreadable")):
        return False
    if data_root is not None and missing_histories(data_root, record=record):
        return False
    return all(type(counts.get(key)) is int and counts[key] == 0 for key in ("originals_missing", "originals_damaged"))


def copy_serves_update(record: dict, *, allow_legacy: bool = False, data_root: Path | None = None) -> bool:
    """What an update may go on with, and go back to: a complete copy, or one that is short only of originals the person has accepted as lost
    before it was made. Such a copy is not called complete for that."""
    if copy_complete(record, allow_legacy=allow_legacy, data_root=data_root):
        return True
    originals, counts = record.get("originals"), record.get("counts")
    if record.get("complete") is not False or not isinstance(originals, dict) or not isinstance(counts, dict) or originals.get("unreadable") != []:
        return False
    lists = [originals.get(key) for key in ("missing", "damaged", "accepted")]
    if not all(isinstance(names, list) for names in lists) or [counts.get("originals_missing"), counts.get("originals_damaged")] != [len(names) for names in lists[:2]]:
        return False
    if data_root is not None and missing_histories(data_root, record=record):
        return False
    return bool(lists[0] or lists[1]) and set(lists[0] + lists[1]) <= set(lists[2])


def list_copies(backup_dir: Path) -> list:
    """The copies of a folder, oldest first: ID, date, size, release, originals missing. A folder named as a copy, or with a copy's record in
    it, whose record does not serve is listed with the `problem` in words and in `reason` as a code, so that it is not looked for in vain and
    not taken for a good one. Any other folder is not the app's: one that this user may not enter, as a disk's own `.Spotlight-V100`, is passed
    over. `.partial` ones too."""
    found = []
    for path in sorted(Path(backup_dir).iterdir()) if os.path.isdir(backup_dir) else []:
        if path.name.endswith(".partial") or not os.path.isdir(path) or os.path.islink(path):
            continue
        try:
            record = read_copy(path)
            found.append({"id": record["id"], "date": record["finished"], "bytes": record["counts"]["bytes"], "release": record.get("release"),
                          "complete": copy_complete(record, allow_legacy=True, data_root=path / "data"), "problem": None, "reason": None,
                          "originals_missing": record["counts"]["originals_missing"] + record["counts"]["originals_damaged"], "path": str(path)})
        except (CopyError, OSError, KeyError, TypeError) as error:
            if COPY_ID.fullmatch(path.name) or os.path.exists(path / COPY_FILE):      # `Path.exists` raises where it may not look, before Python 3.14
                day = COPY_ID.match(path.name)
                reason, detail = ("copy_not_read", reason_of(error)[1]) if isinstance(error, OSError) else reason_of(error)
                found.append({"id": path.name, "date": "{}-{}-{}T{}:{}:{}.000Z".format(*day.groups()) if day else "", "bytes": None, "release": None, "complete": False,
                              "problem": f"CANNOT BE READ NOW ({detail}). Check its disk and your right to read it, then run this again."
                              if reason == "copy_not_read" else "made by another version of the app, whose record this one does not know. Update the app first."
                              if reason == "copy_of_another_form" else
                              f"DAMAGED: its record {COPY_FILE} is missing or was changed, so it cannot be restored. Keep another copy.",
                              "reason": reason if reason in ("copy_not_read", "copy_of_another_form") else "copy_damaged",
                              "originals_missing": None, "path": str(path)})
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
    is there; the setting values of `workspaces.json`. `watched-folders.json` and every `models.toml` stay as they are (a path of a models
    file inside an old root is named, with the file). Gives `rewritten`, `left` and `models_paths`."""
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
    def texts(value):
        return [value] if isinstance(value, str) else [text for item in (value.values() if isinstance(value, dict) else value if isinstance(value, list) else ())
                                                       for text in texts(item)]
    named = []
    for path in models_files(data).values():
        try:
            named += [(str(path), text) for text in sorted(set(texts(read_toml(path)))) if text.startswith("/") and remap(text, old_roots, new_roots) is not None]
        except (OSError, ValueError):
            pass            # named with the keys, after the restore
    return {"rewritten": rewritten, "left": left, "models_paths": named}


def room_for_restore(record: dict, new_roots: dict) -> bool:
    """Room in the volume of each new root for the files that go there (plus 5 %)."""
    needed: dict = {}
    for role, items in record["files"].items():
        probe = Path(new_roots[role]).parent
        while not os.path.exists(probe) and probe != probe.parent:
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
ACCEPTED = "accepted-losses.json"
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


def unnamed(text: str, backups) -> str:
    """`text` for the log, without the place of the copies: it lies on the disk the person has chosen and names it. The Terminal shows it whole."""
    place = Path(backups)
    for path in (place, *([Path(*place.parts[:3])] if place.parts[:2] == ("/", "Volumes") else [])):
        text = text.replace(str(path), "(the copies)")
    return text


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
    "git_missing": "git does not run on this Mac, and without it the versions of the app cannot be compared or changed. Install Apple's command line "
                   "tools: type `xcode-select --install` in Terminal, press Install in the window and wait for its end. Then do this again. "
                   "If the tools are installed already, type `git --version` and send what it says to whoever helps you.",
    "git_failed": "git could not read the app's code in {}. Repair that folder or ask whoever helps you, then do this again.",
    "git": "git could not put the app's code in place. Check the free space and the folder of the app's code, then do this again.",
    "app_not_started": "The app could not be started. Double-click Status, or log out and in.",
    # where the data is
    "store_missing": "{} is not there. Connect the disk with the app's data, then try again.",
    "store_closed": "The app is not allowed to read or write {}. Allow it again: the app then goes on by itself.",
    "store_full": "The disk of {} is full. Make room on it: the app then goes on by itself.",
    "store_older": "The library in {} is an older copy than the one the app last ran on, so the app writes nothing to it. Connect the right disk: the app then goes on by itself. To go on with this copy, log out and in.",
    "pointer_unreadable": "The record of the folders in use cannot be read, so the app does not start. Run `store restore` with the ID of the last copy.",
    "repeating_failure": "The app failed at the start several times and was stopped. Open the log named in the install guide, or ask whoever helps you.",
    # setup
    "protected_profile": "This install has a protected profile and its own copies. `setup` is not for it.",
    "data_dir_not_set": "The LaunchAgent does not name DATA_DIR. Add it as the install guide says, then run `setup` again.",
    "app_never_started": "The app has not made its data in {} yet. Start it once, then run `setup` again.",
    "store_from_earlier_build": "{} was made by another version of the app. Start the installed version once and run `setup` again, or copy the data by hand as the guide says.",
    "backup_folder_unsuitable": "This folder cannot hold the copies: it belongs to another install, or overlaps the app's data, its code or a watched folder. Choose another one.",
    "backup_folder_missing": "The folder for the copies, {}, is not there or cannot be written. Connect its disk, or run `setup` with another folder.",
    "copies_away": "The folder for the copies, {}, is not there or cannot be read. Connect its disk, or restore a copy that stands elsewhere: `store restore --from` and the folder of that copy.",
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
    # a copy that the schedule makes, in its last look before the app is closed
    "graph_running": "The graph is running, and closing the app would cut it. Nothing was closed. Wait until it has finished, then run the command again.",
    "tab_open": "A page of the app is open in a browser. Nothing was closed. Close every tab of the app, then run the command again.",
    "app_not_running": "The app did not answer, so it is not known whether it is at work. Nothing was closed. Check that its page opens, then run the command again.",
    # restore, back, new-store
    "copy_not_found": "There is no copy with the ID {}. Run `store restore` alone to see the copies.",
    "copy_unreadable": "This is not a copy of this app, or its record cannot be read. Run `store restore` alone to see the copies.",
    "copy_not_read": "The copy cannot be read now: {}. Check its disk and your right to read it, then run the command again.",
    "copy_of_another_form": "This copy was made by another version of the app, whose record this one does not know. Update the app first, then restore it.",
    "copy_damaged": "This copy is damaged at {}. Choose another copy; run `store restore` alone to see them.",
    "copy_newer_than_app": "This copy was made by a newer version of the app. Update the app first, then restore it.",
    "copy_version_unknown": "The version of the app that made this copy is not known here. Put its package back first: update the app with it, then restore the copy.",
    "former_store_newer": "The former data was last used by a newer version of the app. Update the app first, then run `store back`.",
    "former_store_version_unknown": "The version of the app that last used the former data is not known here. Put its package back first: update the app with it, then "
                                    "run `store back`.",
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
    "intake_paused": "The app was already paused before this update. Finish the earlier operation before trying again.",
    "history_missing": "A workspace history or its registry is unavailable. Restore access to the original data before starting the app.",
    "snapshot_failed": "The copy before the update could not be made. Run `store backup` to see why, then start the update again.",
    "snapshot_incomplete": "The copy made before the update is not complete, so the update stopped: files are lost that nobody knew of, or a database cannot be "
                           "read. The lines below name them and what to do. For lost files that cannot be brought back, start the update again: it then asks "
                           "whether to go on without them.",
    "originals_lost": "The app's own copies of these files are lost: {}. Nothing was changed. " + WAY_BACK + " Then start the update again; for files that "
                      "cannot be brought back, press \"Go on without them\" when it asks.",
    "snapshot_unverified": "The copy before the update did not pass its check. Check the backup disk, then start the update again.",
    "tool_missing": "The new version is built on this Mac with node, pnpm and uv. Not found: {}. Nothing was changed. If the folder `KWIZ Releases` was "
                    "moved or cleaned, put it back as it was. Otherwise install what is missing as the install guide says. Then start the update again.",
    "tool_broken": "The new version is built on this Mac with node, pnpm and uv, and {} did not start: its files are damaged, or this Mac does not let it "
                   "run. Nothing was changed. If it is in the folder `KWIZ Releases`, put that folder back as it was. Otherwise install it again, at the same "
                   "place, as the install guide says. Then start the update again.",
    "tool_download": "The new version is built with {}, and it could not be fetched or started. Nothing was changed. Check the network, then start the update again.",
    "tool_unsuitable": "The new version needs another {} than this install has. Nothing was changed, and the installed version stays in use. "
                       "Send the updater's log to whoever gave you the new version.",
    "install": "The new version could not be built. Check the network and the free space, then start the update again.",
    "check_failed": "The new version did not pass its check. Keep using the installed one and send the updater's log to whoever helps you.",
    "restore_failed": "The copy made before the update could not be put back yet. Double-click Status to try again.",
    "copy_waited_for": "The last update was cut, and the app opens again when the copy made for it is back. {} is not there, or macOS does not let the "
                       "program that starts the app read it. Connect its disk, then double-click Status.",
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


def port_number(value) -> int | None:
    text = str(value) if value is not None else ""
    return int(text) if text.isascii() and text.isdigit() and 1 <= int(text) <= 65535 else None


def agent_port(plist, setup_port=None) -> tuple:
    """`(port, source)` of the server the LaunchAgent starts: `PORT` of the plist's `EnvironmentVariables` (`plist`), 8100 when the plist
    has none (`default`); when the plist cannot be read, or its `PORT` is not a number from 1 to 65535, the port `setup` recorded
    (`setup`), then 8100 (`default`). The recorded port is a fallback only: the plist is what the app starts with."""
    try:
        values = read_plist_roots(Path(plist))
    except (OSError, ValueError, TypeError, AttributeError):
        values = None
    if values is not None:
        if "PORT" not in values:
            return DEFAULT_PORT, "default"
        if port_number(values["PORT"]):
            return port_number(values["PORT"]), "plist"
    recorded = port_number(setup_port)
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
        self.last_look = None             # of a copy that nobody waits for: what has begun meanwhile and keeps the app from being closed, or None
        self.launch: dict | None = None   # the LaunchAgent while its file does not have it yet (`described_agent`)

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
                    if self.gave_up():
                        if note:
                            note.outcome = "launcher_stopped"
                        return False
                    if note:
                        note.tick()
                    time.sleep(1)
            if note:
                note.outcome = "timeout"
            return False

    def gave_up(self) -> bool:
        """The launcher no longer starts the server: what is waited for cannot come."""
        self.stopped_early = bool((read_json(self.state / STATUS) or {}).get("stopped"))
        return self.stopped_early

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
        """The installed code (or `within`) contains the release a copy or a former store came from. `Refusal` when git is needed and does
        not answer."""
        return not commit or contains_commit(self.clone, commit, within)

    def known(self, commit: str) -> bool:
        """The clone holds this release: one that is not contained came later then."""
        return holds_commit(self.clone, commit)

    def release(self) -> str | None:
        """The installed release: of the clone, else the one the last update wrote down."""
        return installed_commit(self.clone) or (read_json(self.state / RELEASE) or {}).get("commit")


# ---- git, or a Mac without it ---------------------------------------------------------------------------------------------

APPLE_GIT = "/usr/bin/git"
XCODE_SELECT = "/usr/bin/xcode-select"
GIT_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")     # looked in after the command's own PATH: a LaunchAgent's may name none
GIT_WAIT_S = 30
RUNNING_GIT: set = set()                # those that this run has asked already
COMMIT = re.compile(r"[0-9a-f]{40}")


def apple_git() -> bool:
    """`/usr/bin/git` is more than the stand-in every Mac has: without Apple's command line tools that one opens a window that offers them
    and ends with 1, the code of an honest "no". `xcode-select -p` tells the two apart without the window."""
    return not os.path.isfile(XCODE_SELECT) or ends_well([XCODE_SELECT, "-p"])


def ends_well(command: list) -> bool:
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=GIT_WAIT_S, check=False).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def git_program() -> str | None:
    """The git that runs here, None when there is none. One that cannot say its version is none: Apple's, with damaged tools or an unaccepted
    licence behind it, ends with an error for every question, and that can be the code of an honest "no"."""
    for folder in dict.fromkeys([*os.environ.get("PATH", "").split(":"), *GIT_FOLDERS]):
        program = os.path.join(folder, "git")
        if os.path.isabs(folder) and os.path.isfile(program) and os.access(program, os.X_OK) and (program != APPLE_GIT or apple_git()):
            if program not in RUNNING_GIT and ends_well([program, "--version"]):
                RUNNING_GIT.add(program)
            if program in RUNNING_GIT:
                return program
    return None


def ask_git(clone: Path, *words: str, answers: tuple = (0,)) -> subprocess.CompletedProcess:
    """One question to git about the installed code. An exit code that is none of its `answers`, or none in time, is no answer: `git_missing`,
    or `git_failed` with the folder and git's own words."""
    program = git_program()
    if program is None:
        raise Refusal("git_missing")
    try:
        done = subprocess.run([program, "-C", str(clone), *words], stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                              timeout=GIT_WAIT_S, check=False)
    except subprocess.TimeoutExpired:
        raise Refusal("git_failed", f"{clone}: no answer in {GIT_WAIT_S} seconds") from None
    if done.returncode not in answers:
        raise Refusal("git_failed", ": ".join([str(clone), *done.stderr.strip().splitlines()[:1]]))
    return done


def installed_commit(clone: Path) -> str | None:
    """The commit of the code in a clone, whoever put it there. Read from the files where git keeps it, so it is known without git too; git
    is asked only when they do not say."""
    try:
        folder = Path(clone) / ".git"
        if folder.is_file():    # a linked worktree: its own HEAD, and the branches of the clone it belongs to
            folder = Path(clone) / folder.read_text().strip()[len("gitdir: "):]
        head = (folder / "HEAD").read_text().strip()
        if COMMIT.fullmatch(head):
            return head
        name = head[len("ref: "):]
        shared = folder / (folder / "commondir").read_text().strip() if (folder / "commondir").is_file() else folder
        if (shared / name).is_file():
            head = (shared / name).read_text().strip()
        elif (shared / "packed-refs").is_file():
            head = next((line[:40] for line in (shared / "packed-refs").read_text().splitlines() if line[40:] == " " + name), "")
        if COMMIT.fullmatch(head):
            return head
        return ask_git(clone, "rev-parse", "--verify", "HEAD").stdout.strip() or None
    except (OSError, ValueError, Refusal):
        return None


def holds_commit(clone: Path, commit: str) -> bool:
    return ask_git(clone, "cat-file", "-e", commit, answers=(0, 1)).returncode == 0


def contains_commit(clone: Path, commit: str, within: str = "HEAD") -> bool:
    """`within` is `commit` or came after it. Equal ones need no git; anything else does, and no answer is never a "no". A commit that this
    clone does not hold is an answer: nothing here came before or after it."""
    if commit == (installed_commit(clone) if within == "HEAD" else within):
        return True
    if not all(holds_commit(clone, each) for each in (commit, within)):
        return False
    return ask_git(clone, "merge-base", "--is-ancestor", commit, within, answers=(0, 1)).returncode == 0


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
    """The list first, then the pointer: a store in use is always in the list. And before both what was written in the store: it may lie on
    another disk than they do, whose writes nothing here has waited for."""
    for root in pointer["roots"].values():
        with contextlib.suppress(OSError):          # a former store whose disk is away
            flush_folder(root)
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


def missing_active_histories(state: Path, pointer: dict | None) -> list[str]:
    """Guard an existing ordinary installation. Only the first start of an explicit new store may create history."""
    if not (state / SETUP).is_file() or valid_pointer(pointer) is None:
        return []
    if missing_store_files(pointer.get("install"), pointer["roots"]):
        return []  # The existing disk check waits for this store before startup.
    try:
        marker = re.fullmatch(r"restore-([A-Za-z0-9-]+)", (state / MARKER).read_text().strip())
    except (OSError, UnicodeError):
        marker = None
    if marker:
        entry = read_json(_entry_path(state, marker.group(1)))
        if (isinstance(entry, dict) and entry.get("command") == "new-store" and entry.get("stage") == "switched"
                and entry.get("pointer") == pointer):
            return []
    return missing_histories(pointer["roots"]["data"])


def copy_returned(journal: dict, pointer: dict) -> bool:
    """The copy of this update is back already. The pointer is switched before the journal says so, and a cut between them must not write the
    whole store once more: no version has run on a store the journal does not know of."""
    before = (journal.get("snapshot") or {}).get("generation")
    return pointer["generation"] == journal.get("returned") or bool(
        pointer.get("after_failed_update")) and isinstance(before, int) and pointer["generation"] > before


def new_version_ran(journal: dict, roots: dict | None) -> bool:
    """Has the version of this update run on the store? Then its copy goes back. The journal says it from `starting` on. After a power loss the
    journal can be behind what was done, so the store is asked too: it is no longer as it was when the copy was made (`store_mark`). One
    that cannot be read whole counts as changed. A journal without a mark, of an earlier updater, is believed, and so is one of an install
    whose pointer cannot be read (`roots` None)."""
    if any(step[1] == "starting" for step in journal.get("history", [])):
        return True
    mark = (journal.get("snapshot") or {}).get("store")
    try:
        return mark is not None and roots is not None and store_mark(roots) != mark
    except (CopyError, OSError):
        return True


def recovery_needs_copy(state: Path, journal: dict | None) -> bool:
    """Will the recovery of this update put its copy back, so that the disk with the copies has to be there? Not when the new version never ran:
    then the store stays as it is (SPEC-329, B4)."""
    ctx = Context(state, Path("."))
    if not ctx.ready or not isinstance(journal, dict) or journal.get("state") in ("done", "rolled_back", "abandoned") \
            or journal.get("outcome") == "snapshot_failed":
        return False
    return not copy_returned(journal, ctx.pointer) and new_version_ran(journal, ctx.roots)


def recovery_failed(journal: dict | None) -> bool:
    """The last recovery had all it needed and failed. Another try is for a person, who hears what is in the way: each one writes a whole store."""
    return isinstance(journal, dict) and journal.get("state") == "rollback_failed" and journal["history"][-1][2] != "store_missing"


def disks_missing(state: Path, journal: dict | None = None) -> list:
    """The store files that are not where an install that was set up needs them: of each root of the pointer and of the backup folder.
    The recovery of an update touches nothing until this is empty (SPEC-329, B4). `journal`: of the update that is recovered; the backup
    folder is then asked for only when its copy goes back."""
    ctx = Context(state, Path("."))
    if not ctx.ready:
        return []
    found = missing_store_files(ctx.install, ctx.roots)
    if read_json(ctx.backups / STORE_FILE) != store_file_content(ctx.install, "backup") and (journal is None or recovery_needs_copy(state, journal)):
        found.append(str(ctx.backups / STORE_FILE))
    return found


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
    """Why a folder cannot hold copies: it holds or lies in a root, the state folder, the clone or a watched folder, or it is not there."""
    for other in [*roots.values(), str(state), str(clone), *(watched or [])]:
        if _inside(backups, Path(other)) or _inside(Path(other), backups):
            return "backup_overlap"
    return None if os.path.isdir(backups) and os.access(backups, os.R_OK | os.W_OK | os.X_OK) else "backup_folder_missing"


def make_backup_folder(backups: Path) -> bool:
    """`setup` makes the folder a person named, inside one that is there. Never a deeper one, and none in `/Volumes`: a path whose first part is
    missing is a disk that is away or a slip of the pen, and the copies would go to a folder nobody means."""
    try:
        if Path(backups).parent == Path("/Volumes") or os.path.exists(backups):
            return False
        Path(backups).mkdir(mode=0o700)
        return True
    except OSError:
        return False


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
    """Count only existing histories. Absent histories have no entry, unlike an empty history with zero events.
    Without `scratch` the app may be running: the database is read in place, read-only."""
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
        if missing_histories(roots["data"]):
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
    (with the store's name), `backup_folder_unsuitable`, `backup_folder_missing`, `store_missing` with the folder that is not there; on an
    install that is set up also `pointer_unreadable`. A run after one that was cut has the rules of the first.

    Run again, it changes the backup folder, the launcher and the commands, and never the pointer: the LaunchAgent still names the first
    folders after a restore, and going back to them would hide everything entered since. Gives `{install, roots, made}`, `made` being the
    folders that were not there: the backup folder, and the graph's of an app whose graph has not run yet."""
    def refuse(reason, detail=None):
        emit(10, "SETUP_REFUSED", reason=reason, **({"detail": unnamed(detail, backups)} if detail else {}))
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
    if existing.setup is not None:
        roots = existing.roots
        away = missing_store_files(install, roots)
        if away:
            raise refuse("store_missing", away[0])
    else:                           # the first run, or one after a run that was cut: that one may have left the pointer
        data = env["DATA_DIR"].rstrip("/")
        roots = existing.roots if existing.pointer is not None else {
            "data": data, "blob": env.get("BLOB_DIR") or data + "/blobs", "graph": env.get("GRAPH_DATA_DIR") or data + "/graph"}
        if not os.path.isfile(Path(roots["data"]) / "sync.sqlite"):
            raise refuse("app_never_started" if existing.pointer is None else "store_missing", roots["data"])
        # The server makes the folder of the files at every start, and the graph makes its own only when it first runs.
        away = next((path for path in (Path(roots["blob"]), Path(roots["graph"]).parent) if not os.path.isdir(path)), None)
        if away:
            raise refuse("store_missing", str(away))
    difference = schema_differences(roots, named_schemas(clone))
    if difference:
        raise refuse("store_from_earlier_build", difference[0][0])
    problem = backup_folder_problem(backups, roots, state, clone, watched_paths(roots["data"]))
    made = [str(backups)] if problem == "backup_folder_missing" and make_backup_folder(backups) else []
    if problem == "backup_folder_missing" and not made:
        raise refuse(problem, str(backups))
    if problem and not made:
        raise refuse("backup_folder_unsuitable", problem)
    mark = Path(backups) / STORE_FILE
    if mark.exists() and read_json(mark) != store_file_content(install, "backup"):
        raise refuse("backup_folder_unsuitable", "other_install")   # two installs never write into one folder
    if install_launcher is not None:
        try:
            install_launcher()      # it can refuse, and nothing of the store handling is written before it has passed
        except BaseException:
            for folder in made:
                os.rmdir(folder)
            raise
    for root in [root for root in roots.values() if not os.path.isdir(root)]:       # the graph's, before the pointer names it
        Path(root).mkdir(mode=0o700)
        made.append(root)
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
                 "commands": str(commands or (existing.setup or {}).get("commands") or Path(state) / "commands"),
                 "tools": (existing.setup or {}).get("tools") or {}}, sort_keys=True).encode())   # `updater.record_tools`
    emit(9, "SETUP_FINISHED", install=install, roots=len(roots), again=existing.ready)
    return {"install": install, "roots": roots, "made": made}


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
    record = capture_closed(ctx, hooks)
    record_copy(ctx, record)
    return record


def capture_closed(ctx: Context, hooks: Hooks) -> dict:
    """Leave publication to the caller. A first upgrade requires a separate readback before publication."""
    remove_partials(ctx.backups)
    record = make_copy(ctx.roots, ctx.backups, ctx.install, hooks.release(), named_schemas(ctx.clone), (ctx.setup or {}).get("plist"),
                       accepted_losses(ctx.state), hooks.launch)
    try:
        prove_stopped(ctx.roots, hooks, 5.0)
    except Refusal as error:
        shutil.rmtree(record["folder"], ignore_errors=True)
        if error.reason == "port_in_use":
            raise   # another program took the port while the copy was written: said as it is, with its port
        raise CopyError("store_changed", error.detail)
    return record


def record_copy(ctx: Context, record: dict) -> None:
    counts = record["counts"]
    write_atomic(ctx.state / LAST_COPY, json.dumps({
        "format": 1, "id": record["id"], "install": ctx.install, "finished": record["finished"], "complete": record["complete"],
        "originals_missing": counts["originals_missing"], "originals_damaged": counts["originals_damaged"], "bytes": counts["bytes"],
        "source": "whole_store_copy"}, sort_keys=True).encode())
    lost, accepted = record["originals"]["missing"] + record["originals"]["damaged"], accepted_losses(ctx.state)
    if not record["originals"]["unreadable"] and set(accepted) - set(lost):
        accept_losses(ctx.state, [name for name in accepted if name in lost])      # a file that came back and is lost again is a new loss


# ---- originals that are lost: known, accepted, or new -------------------------------------------------------------------------

def accepted_losses(state: Path) -> dict:
    """The lost originals the person has said to go on without, `{role/path: when}` (`accepted-losses.json`)."""
    document = read_json(Path(state) / ACCEPTED)
    names = document.get("originals") if isinstance(document, dict) else None
    return names if isinstance(names, dict) else {}


def accept_losses(state: Path, names: list) -> None:
    known = accepted_losses(state)
    write_atomic(Path(state) / ACCEPTED, json.dumps({"format": 1, "originals": {name: known.get(name) or utc_now() for name in names}}, sort_keys=True).encode())


def last_copy_record(state: Path) -> dict:
    """The last copy's own record; empty when there is none that can be read."""
    ctx = Context(state, Path("."))
    try:
        return read_copy(ctx.backups / read_json(ctx.state / LAST_COPY)["id"])
    except (CopyError, OSError, KeyError, TypeError):
        return {}


def last_copy_originals(state: Path) -> dict:
    return last_copy_record(state).get("originals") or {}


def last_copy_losses(state: Path) -> list:
    return loss_lines(last_copy_originals(state))


def last_copy_keys(state: Path) -> list:
    return plain_key_lines(last_copy_record(state))


def losses_now(state: Path) -> list:
    """The files whose originals are lost at this moment (`name_losses`), while the app may run: each original the databases name is looked for,
    and those the last copy found damaged, or the person has accepted, are read again. Damage that nobody has seen yet is found by the next
    copy, which reads every file."""
    ctx = Context(state, Path("."))
    damaged, data, losses = {*(last_copy_originals(state).get("damaged") or []), *accepted_losses(state)}, Path(ctx.roots["data"]), []
    for workspace in [None, *workspaces_in(data)]:
        wanted: set = set()
        for path in naming_databases(data, workspace):
            with contextlib.suppress(sqlite3.Error, ValueError):       # the copy names a database it cannot read
                wanted_originals(path, open_live, wanted)
        role, inside = original_place(workspace)
        lost = {}
        for digest in wanted:
            path = Path(ctx.roots[role]) / inside / digest
            if not path.is_file():
                lost[digest] = "missing"
            elif f"{role}/{inside}{digest}" in damaged and sha256_file(path) != digest:
                lost[digest] = "damaged"
        losses += name_losses(data, workspace, lost, open_live) if lost else []
    return live_first(losses)


SHOWN = 5                               # a window has no scroll bar: more names would push its buttons off a small screen
LOST_LIST = "Lost files.txt"


def losses_text(losses: list, separator: str = "\n") -> str:
    """The first of them for a window, which must stay readable however many there are. `losses_list` names every one."""
    more = [f"and {len(losses) - SHOWN} more"] if len(losses) > SHOWN else []
    return separator.join([*(loss_line(loss, 60) for loss in losses[:SHOWN]), *more])


def losses_list(new: list, accepted: list) -> str:
    """Every file whose original is lost, as the Terminal and the file `Lost files.txt` name them."""
    lines = ["The app's own copies of these files are lost."]
    for title, losses in (("Nobody has said to go on without these:", new), ("You have said to go on without these:", accepted)):
        lines += ["", f"{title} {len(losses)}", *("  " + loss_line(loss) for loss in losses)] if losses else []
    return "\n".join(lines)


def losses_file(ctx: Context) -> Path:
    """Beside Update, for a person who has double-clicked it and does not look at the Terminal."""
    folder = Path((ctx.setup or {}).get("commands") or ctx.state)
    return (folder if folder.is_dir() else ctx.state) / LOST_LIST


def write_losses(ctx: Context, new: list, accepted: list) -> Path:
    path = losses_file(ctx)
    write_atomic(path, f"{utc_now()[:10]}. {losses_list(new, accepted)}\n\n{WAY_BACK}\n".encode())
    return path


def run_backup(ctx: Context, platform, hooks: Hooks, emit, talk=None) -> tuple:
    """B1. Gives `(exit code, lines)`: 0 copy made, 3 copy made but originals missing or damaged, 1 no copy (the app runs again),
    2 refused before closing the app. Always starts the app again once it has been closed. `hooks.last_look` is asked right before that."""
    talk = talk or Talk()

    def refuse(reason, detail=None):
        emit(10, "COPY_FAILED", reason=reason, stage="before", **({"detail": unnamed(detail, ctx.backups)} if detail else {}))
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
    begun = hooks.last_look() if hooks.last_look else None
    if begun:
        return refuse(begun)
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
            emit(10, "COPY_FAILED", reason=reason, **({"detail": unnamed(detail, ctx.backups)} if detail else {}), **({"port": port} if port else {}))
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
    if record["release"] is None:
        talk(f"the version of the app could not be read in {ctx.clone}, so this copy does not say which version made it")
    if record["unknown"]:
        talk("files that are not known store files were copied: " + ", ".join(record["unknown"][:20]))
    talk(*plain_key_lines(record))
    if not record["complete"]:
        talk(f"this copy is NOT complete: {counts['originals_missing']} originals missing, {counts['originals_damaged']} damaged, "
             f"{len(originals['unreadable'])} databases unreadable. Files that have lost theirs: {len(originals['files'])}")
        talk(*loss_lines(originals))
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
    recorded something meanwhile: then `left` names the store that is left, and it becomes the former pointer's `previous`, so `store back`
    opens it. A restore takes no place that is taken: the `previous` that is there is the library from before the last switch, and nothing in
    the store of an undone restore was entered by anybody (`left_lines`). One that settles a failed update runs the earlier code, which may
    not know the pause: there the store that is left keeps the place. A final stage: only the last steps are done again. Gives
    `{stage, left}`."""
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
                    apart = bool(earlier) and entry.get("command") == "restore" and not entry.get("closes_update")
                    left = {"roots": entry["pointer"]["roots"], "changes": changes, "why": "failed_restore" if apart else "undone", "at": utc_now(),
                            "earlier": earlier.get("roots") if earlier.get("roots") != entry["pointer"]["roots"] else None}
                    former = {**former, "left": left, "previous": earlier if apart else
                              {key: entry["pointer"].get(key) for key in ("generation", "roots", "release")}}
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
    closes = entry.get("closes_update") if isinstance(entry, dict) and entry["stage"] != "done" else None
    if closes:
        (state / PAUSE).touch()                         # the failed update is still open: its copy can still be returned
        write_atomic(state / MARKER, closes.encode())
    else:
        (state / PAUSE).unlink(missing_ok=True)
        (state / MARKER).unlink(missing_ok=True)
    return {"stage": entry["stage"] if isinstance(entry, dict) else "none", "left": left}


def new_roots_for(old: dict, generation: int, to: Path | None) -> tuple:
    """`(generation, roots)`: `knowledge-os-g<N>` beside each root that stands alone; a root inside another keeps its place inside the new
    outer one. A folder an earlier attempt left (failed, or cut) is not used and not deleted: the next number is taken."""
    while True:
        new = _new_roots(old, generation, to)
        if not any(os.path.exists(path) for path in new.values()):
            return generation, new
        generation += 1


def _new_roots(old: dict, generation: int, to: Path | None) -> dict:
    new, names = {}, {}
    for role in ROLES:
        root = Path(old[role])
        around = next((r for r, other in old.items() if r != role and below(root, other)), None)
        if around is None:
            parent = Path(to) if to is not None else root.parent
            if not os.path.isdir(parent):
                raise Refusal("place_missing", str(parent))
            new[role] = str(parent / (f"knowledge-os-g{generation}" if role == "data" else f"knowledge-os-g{generation}-{role}"))
        else:
            names[role] = (around, below(root, old[around]))
    for role, (around, relative) in names.items():
        new[role] = str(Path(new[around]) / relative)
    return new


def wait_for_schemas(roots: dict, schemas: dict, hooks: Hooks) -> str | None:
    """The app answers before it has brought data of an earlier version to its own: looks again every second, until each database has the
    installed code's shape. Gives the first that has not when the time is over or the launcher has given up."""
    missed = 0

    def look(before: list) -> list:
        """A folder that the app removes while it is walked ends the walk on Python 3.9: that look says nothing, and the next one may."""
        nonlocal missed
        try:
            found = schema_differences(roots, schemas, live=True)
        except OSError:
            missed += 1
            if missed == 10:        # one after another: this is no folder of the app's, the disk is away
                raise
            return before
        missed = 0
        return found

    difference, end = look([("data", "")]), time.time() + CHECK_WAIT_S
    if not difference:
        return None
    with (hooks.waits.wait("the app to bring the data to its version", CHECK_WAIT_S) if hooks.waits else contextlib.nullcontext()) as note:
        while difference:
            if hooks.gave_up() or time.time() >= end:
                if note:
                    note.outcome = "launcher_stopped" if hooks.stopped_early else "timeout"
                return difference[0][0]
            if note:
                note.tick()
            time.sleep(1)
            difference = look(difference)
    return None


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
    difference = wait_for_schemas(roots, named_schemas(ctx.clone), hooks)
    if difference:
        return False, "schema:" + difference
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
    entry = {"kind": "restore", "command": command, "copy": (record or {}).get("id"), "stage": "prepared", "at": utc_now(), "former": pointer_text(state),
             "pointer": pointer, "closes_update": closes}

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
            other = bool(named and pointer["release"] and named != pointer["release"])
            if other:
                entry["release_file"] = (state / RELEASE).read_text()
            entry.update(stage="switched", events=events_in(roots))
            _write_entry(state, name, entry)           # before anything it lets `settle` put back
            if other:                                  # what the page shows is the code that runs
                write_atomic(state / RELEASE, json.dumps({"commit": pointer["release"], "manifest_digest": None}).encode())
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
            try:
                if entry["stage"] != "prepared":
                    platform.bootout()                 # also after `done`, whose record may not have been written: `settle` then switches back
                settled = settle(state, name, emit)
            except Exception as problem:   # noqa: BLE001 - the marker stays: the launcher, Status or the next command tries again
                stage = (read_json(_entry_path(state, name)) or {}).get("stage")       # on the disk, which is what the next try goes by
                talk(("the switch has ended and the new store is in use, only its last records are missing" if stage == "done" else
                      "the former store could not be put back now" if stage == "switched" else "the former store is in use, but this command could not be ended"
                      if ctx.pointer else "the record of the folders in use is as it was before, unreadable, and this command could not be ended")
                     + ", double-click Status to try again: " + sentence(*reason_of(problem)))
                start_app(platform, talk)
                raise Refusal(reason, detail, 1, port=port, early=early)
            start_app(platform, talk)
            if settled["stage"] == "done":
                return pointer                         # the switch had ended, and its last steps are done now
            if entry["stage"] != "prepared":
                talk("the failed update is open again, as it was before this command" if closes else "the app is on the former store again" if ctx.pointer
                     else "the record of the folders in use is as it was before: unreadable")
            if settled["left"]:
                talk(*left_lines(settled["left"]))
            if any(os.path.exists(root) for root in roots.values()) and not settled["left"] and command != "back":
                talk("not in use, delete by hand when you like: " + ", ".join(outer(roots)))
            raise Refusal(reason, detail, 1, port=port, early=early)


def left_lines(left: dict) -> list:
    """Work that is not in the store in use, in words: never dropped without them."""
    where = ", ".join(outer(left["roots"]))
    if left.get("why") == "failed_update":
        return [f"An update failed ({str(left.get('at'))[:10]}). The app restored the earlier copy. "
                "Anything saved after reopening goes into the active store. You can check the previous folders for earlier differences at " + where]
    # The app's own first records count too, and what a person enters during the check stays in the page that has it (UpdatePause.ts).
    lines = [("the new store recorded something before the switch was undone; it is" if left.get("changes") else
              "whether the new store recorded something before the switch was undone could not be read; it would be") + " only in " + where]
    if left.get("why") == "failed_restore":
        return [*lines, "`store back` does not open that store: it opens the one in " + ", ".join(outer(left["earlier"]))]
    lines.append("`store back` opens that store; run again, it returns")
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
                and roots not in kept and any(os.path.exists(root) for root in roots.values()):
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

def describe_copy(record: dict, data_root: Path | None = None) -> list:
    counts = record["counts"]
    lines = [f"copy {record['id']}: made {record['finished']}, release {record.get('release')}, {counts['files']} files, {counts['bytes']} bytes",
             f"originals missing {counts['originals_missing']}, damaged {counts['originals_damaged']}"]
    if not copy_complete(record, allow_legacy=True, data_root=data_root):
        lines.append("This copy is NOT complete. Some originals may be unavailable after restore.")
    return lines + loss_lines(record["originals"])


WHAT_COMES_BACK = (
    "After this restore the app is as it was when the copy was made:",
    "  - changes and uploads made since then are not there (they stay in the present folders);",
    "  - files deleted since then come back, and so do consents withdrawn since then: withdraw them again;",
    "  - changes that other devices have not sent yet may be lost;",
    "  - files in watched folders that changed since then come in again.")


def _finish(ctx: Context, emit, talk, error: BaseException, code: int) -> tuple:
    reason, detail, port = *reason_of(error), port_of(error)
    logged = unnamed(detail, ctx.backups) if detail and ctx.setup else detail
    emit(10, "RESTORE_FAILED", reason=reason, **({"detail": logged} if logged else {}), **({"port": port} if port else {}))
    talk(sentence(reason, detail, port, bool(getattr(error, "early", False))))
    return code, talk.lines


def copies_of(ctx: Context) -> list:
    """`list_copies` of this install's folder. Its disk is away, or another one is in its place: that is not a folder without copies. Copies that are
    there need no store file."""
    mark, copies = read_json(ctx.backups / STORE_FILE), list_copies(ctx.backups)
    if mark != store_file_content(ctx.install, "backup") and (mark is not None or not copies):
        raise Refusal("copies_away", str(ctx.backups))
    return copies


def run_restore(ctx: Context, platform, hooks: Hooks, emit, copy_id: str | None, from_dir: Path | None, to: Path | None,
                wait_clients=lambda: None, talk=None, closing: dict | None = None) -> tuple:
    """B3 `store restore`: with nothing, lists the copies; with an ID or `--from DIR`, restores. `--from` takes the folder of one copy,
    also from another install, reads it only and skips only the lookup by ID. An unreadable pointer is no hindrance: the restore writes a
    new one. `wait_clients` is called right before the app is closed, and may refuse. `closing` (`{id, commit, code}`): the failed update this
    restore settles, whose earlier code `code()` puts back first (B4). Gives `(code, lines)`."""
    talk = talk or Talk()
    started = False
    try:
        if ctx.setup is None:
            raise Refusal("not_set_up")
        copies = copies_of(ctx) if from_dir is None else []
        if copy_id is None and from_dir is None:
            talk(*(f"{c['id']}  {c['problem']}" if c["problem"] else
                   f"{c['id']}  {c['date']}  {c['bytes']} bytes  release {c['release']}  originals missing {c['originals_missing']}"
                   + ("" if c["complete"] else "  NOT complete") for c in copies))
            if not copies:
                talk("no copies in " + str(ctx.backups))
            return 0, talk.lines
        if from_dir is not None:
            folder = Path(from_dir)
        else:
            found = [c for c in copies if c["id"] == copy_id]
            if not found:
                raise Refusal("copy_not_found", copy_id)
            folder = Path(found[0]["path"])
        record = read_copy(folder)
        talk(*describe_copy(record, folder / "data"))
        talk(*WHAT_COMES_BACK)
        last = known_stores(ctx.state)
        present = ctx.roots if ctx.pointer else last[-1]["roots"] if last else record["roots"]
        if ctx.pointer is None:
            talk("the record of the folders in use cannot be read; this restore writes a new one")
        away = missing_store_files(ctx.install, present)
        if to is None and away:
            raise Refusal("place_missing", away[0])
        if to is not None:
            if not os.path.isdir(to):
                raise Refusal("place_missing", str(to))
            watched = [] if missing_store_files(ctx.install, present) else watched_paths(present["data"])
            if any(_inside(Path(to), Path(other)) for other in (ctx.backups, folder, ctx.state, ctx.clone, *present.values(), *watched)):
                raise Refusal("place_unsuitable", str(to))
        talk("checking the copy: every file against its checksum")
        extra = verify_copy(folder, record)
        if extra:
            talk("files the copy does not name were left out: " + ", ".join(extra[:20]))
        if not hooks.contained(record.get("release"), closing["commit"] if closing else "HEAD"):
            raise Refusal("copy_newer_than_app" if hooks.known(record["release"]) else "copy_version_unknown", record["release"])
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
        return _finish(ctx, emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
    paths = outcome["paths"]
    emit(9, "RESTORE_FINISHED", generation=generation, rewritten=paths["rewritten"], left=paths["left"], extra=len(extra))
    talk(f"restored into generation {generation}: {outcome['written']} files; paths rewritten {paths['rewritten']}, left {paths['left']}",
         "new folders: " + ", ".join(outer(planned)), "the former folders are kept; nothing was deleted: " + ", ".join(outer(present)),
         *(f"a path inside the old folders in {models}: {path}" for models, path in paths["models_paths"]))
    try:
        environ = read_plist_roots(ctx.setup["plist"])
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        environ = {}
    talk(*absent_lines(planned["data"], environ))
    return 0, talk.lines


def run_back(ctx: Context, platform, hooks: Hooks, emit, wait_clients=lambda: None, talk=None) -> tuple:
    """`store back`: the store used before the last restore, or the one whose switch was undone while it held new work (`settle`)."""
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
            raise Refusal("former_store_newer" if hooks.known(previous["release"]) else "former_store_version_unknown", previous["release"])
        lost = missing_store_files(ctx.install, previous["roots"])
        if lost:
            raise Refusal("store_missing", lost[0])
        wait_clients()
        started = True
        pointer = switch_store(ctx, platform, hooks, emit, talk, "back", previous["roots"], ctx.next_generation())
    except (Exception, KeyboardInterrupt) as error:   # noqa: BLE001
        return _finish(ctx, emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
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
        return _finish(ctx, emit, talk, error, error.code if isinstance(error, Refusal) else 1 if started else 2)
    emit(9, "NEW_STORE_CREATED", generation=generation)
    old = [folder for item in known_stores(ctx.state) if item["roots"] != new for folder in outer(item["roots"]) if os.path.exists(folder)]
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
    """The files of the small folder, as the version in `source` has them: Update, Status, `store` and every program they use, each one after
    those it uses. Written in this order and put back in the other, a folder that was cut has no program that asks an older one, when the update
    goes to a newer version. When it goes to an older one, the older programs come first and the newer ones beside them may ask them."""
    programs = sorted((p.name for p in Path(source).glob("*.py") if not p.name.startswith("test_") and p.name != "build_package.py"),
                      key=lambda name: (name != "store_copy.py", name == "updater.py", name))
    return [name for name in (*programs, "Update.command", "Status.command", "store") if (Path(source) / name).is_file()]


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
