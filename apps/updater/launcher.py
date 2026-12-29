"""The launcher the LaunchAgent calls instead of `node` (SPEC-324, B3 and B5). Standard library only.

    launcher.py --state DIR [--port N] [--trial] -- COMMAND ARGS...

- While the "update incomplete" marker exists and no live updater holds the updater lock, it refuses to start the server
  (`START_REFUSED reason=update_incomplete`), runs recovery with the kept updater copy and starts the server only after
  it. A live updater (it holds the lock) is the one that started this launcher through `launchctl bootstrap`: the server
  starts beside it and the updater checks it (`START_DEFERRED`). A recovery that another process is running is waited for.
- It watches the command it started beside (SPEC-329): when the lock is free and the marker still stands, the command has died; the server
  is stopped and the launcher begins again, so the switch or the update is undone at once and not at the next login. Until then the server
  takes in nothing (`intake-paused`, SPEC-348), so nobody is to wait for that login.
- It watches the disk with the data folder while the server runs (T-436). When that disk goes away, the server's open databases stay dead
  even after it is back: the server is stopped and the launcher begins again (`STORE_LOST`), so it waits for the disk as at any start. A
  server that needs a new process for its disk's sake asks for one with the exit code 75 (`START_ASKED`, apps/server/src/StorageWatch.ts).
  Each new beginning within the window waits longer than the one before, and too many that the server asked for end as a repeating failure.
- While it waits for the store it answers on the app's port what is wrong, unless an updater is at work.
- A recovery waits for the disk of the copies only when it puts the copy back (`store_copy.recovery_needs_copy`). launchd starts this launcher as a
  plain Python, which macOS refuses a removable disk without asking anybody. So it asks the agent of the daily copies, which may read that
  disk, to make the recovery (care.py), and goes on as soon as anybody has settled the update (`wait_for_recovery`).
- It runs the server as its own child and forwards SIGTERM. A server that exits before it ever listened counts as a
  failed start in a private file; after the bound (5 with one reason within 30 minutes) the launcher writes
  `status.json` and exits 0, so that `KeepAlive` on a failed exit only stops restarting it. A start that failed on a full disk, or on folders
  the app may not write to, is no such failure: the launcher waits for room or rights and starts it again.
- A server that exits 0 after SIGTERM, or after any graceful stop, ends the launcher with 0.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import html
import http.server
import importlib.util
import json
import logging
import os
import plistlib
import re
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
from pathlib import Path
from xml.parsers.expat import ExpatError

MARKER = "update-incomplete"
FAILURES = "start-failures.json"
STATUS = "status.json"
STORE_FILE = "knowledge-os-store.json"
BEGIN_AGAIN = 75                       # the server's exit code that asks for a new server at once (apps/server/src/Shutdown.ts)
AGAIN = "KWIZ_LAUNCHER_AGAIN"          # what the launcher tells itself across a new beginning, in the same process
RESERVE = int(os.environ.get("KWIZ_STORE_RESERVE_BYTES") or 64 * 1024 * 1024)      # as apps/server/src/Intake.ts keeps free
MARKS = {"data": "operations/last-run.json", "blob": "incoming/last-run.json"}     # in folders a copy of the store knows
MARK_EVERY_S = 3600
NEXT_STEP = ("Find the cause in the log (see the code above), fix it, then log out and in again (or run Update): the next start is one attempt. "
             "No automatic rollback is offered after a completed update; to go back, restore the earlier release and its backup.")
logger = logging.getLogger("kwiz.launcher")


def log(importance: int, block: str, **facts) -> None:
    details = " ".join(f"{key}={json.dumps(str(value), ensure_ascii=False) if ' ' in str(value) else value}" for key, value in facts.items())
    logger.info("[IMP:%d][launcher][%s] update=%s %s", importance, block, facts.get("update", "-"), details)


def configure_log() -> None:
    path = Path(os.path.expanduser(os.environ.get("KWIZ_UPDATER_LOG") or "~/Library/Logs/Knowledge OS/updater.log"))
    path.parent.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.handlers = [handler]
    logger.setLevel(logging.INFO)
    logger.propagate = False


def read_failures(state: Path) -> list[dict]:
    try:
        return json.loads((state / FAILURES).read_text())
    except (OSError, ValueError):
        return []


def write_json(path: Path, value) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value))
    os.replace(temporary, path)


def record_failure(state: Path, reason: str, bound: int, window_seconds: float, now: float) -> bool:
    """Counts a failed start before listen; true when `bound` consecutive failures with one reason fall inside the window."""
    failures = read_failures(state)
    if failures and failures[-1]["reason"] != reason:
        failures = []
    failures.append({"reason": reason, "at": now})
    failures = [item for item in failures if now - item["at"] <= window_seconds]
    write_json(state / FAILURES, failures)
    return len(failures) >= bound


def clear_failures(state: Path) -> None:
    for name in (FAILURES, STATUS):
        try:
            (state / name).unlink()
        except FileNotFoundError:
            pass


def listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.2):
            return True
    except OSError:
        return False


def lock_info(state: Path) -> dict | None:
    """Who holds the updater lock: `{"pid", "kind"}`, or None when nobody does (the same lock `updater.py` takes)."""
    try:
        probe = open(state / "updater.lock", "a+")
    except OSError:
        return None
    try:
        try:
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            probe.seek(0)
            try:
                return json.loads(probe.read() or "{}") or {"kind": "update"}
            except ValueError:
                return {"kind": "update"}
        return None
    finally:
        probe.close()


STORE_CODE = ("Quiet", "installed_commit", "missing_active_histories", "recover_restore", "recovery_failed", "recovery_needs_copy", "remap")     # what this launcher asks of it


def store_code(state: Path):
    """`store_copy.py` beside this file. An update that was cut, or the updater of an earlier version that ended one, can have left another
    version's there: one that does not load, or lacks what this launcher asks of it, is passed over for the one in the clone. None when
    neither loads; one that lacks something when neither is of this version."""
    whole = lambda code: all(hasattr(code, name) for name in STORE_CODE)     # noqa: E731
    if whole(sys.modules.get("store_copy")):
        return sys.modules["store_copy"]
    places, found = [Path(__file__).resolve().with_name("store_copy.py")], None
    try:
        places.append(Path(json.loads((state / "launcher-config.json").read_text())["clone"]) / "apps" / "updater" / "store_copy.py")
    except (OSError, ValueError, KeyError, TypeError):
        pass
    for place in places:
        try:
            spec = importlib.util.spec_from_file_location("store_copy", place)
            code = sys.modules["store_copy"] = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(code)
        except Exception:   # noqa: BLE001 - half a file, or none
            sys.modules.pop("store_copy", None)
            continue
        if whole(code):
            return code
        found = found or code
    log(9, "STORE_CODE", reason="of_another_version" if found else "unreadable")
    return found


def installed_commit(state: Path) -> str | None:
    """The commit of the code in the clone, whoever put it there: a first install, `git` by hand or an update. It is a label: whatever goes
    wrong here, the app starts without it."""
    try:
        clone = json.loads((state / "launcher-config.json").read_text())["clone"]
        code = store_code(state)   # it reads git's own files, so a Mac without git is not asked to install it at every start
        return code.installed_commit(clone)
    except Exception:   # noqa: BLE001
        return None


def read_release(state: Path) -> dict:
    """The release that runs. `release.json` is the last update's: it gives the manifest digest while the code is still that update's, and
    the commit only where the clone cannot be read. It is not written here: `store back` learns from it who last ran on a store."""
    try:
        value = json.loads((state / "release.json").read_text())
        value = value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        value = {}
    commit = installed_commit(state)
    return value if commit is None or commit == value.get("commit") else {"commit": commit}


def record_stop(state: Path, env: dict, code: str, failed_starts: int) -> None:
    """A diagnostics record of a stop before the server ever listened, in the format the server's export reads."""
    release = read_release(state).get("commit")
    record = {"at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "release": release if isinstance(release, str) and re.fullmatch(r"[0-9a-f]{7,40}", release) else None,
              "stage": "launcher", "code": code if re.fullmatch(r"[a-z][a-z0-9_]{0,63}", code) else "unexpected",
              "class": "permanent", "errorClass": "launcher_exit",
              "counts": {"failed_starts": failed_starts}, "attempts": 0, "dependencies": {}}
    try:
        path = state / "launcher-diagnostics.jsonl"   # never in the workspace: the protected inventory refuses what the app did not write
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600), "a") as handle:
            handle.write(json.dumps(record) + "\n")
        # Bounded like the server's own file: the newest 200 records within 1 MB.
        lines = path.read_text().splitlines()[-200:]
        while len(lines) > 1 and sum(len(line) + 1 for line in lines) > 1_000_000:
            lines = lines[1:]
        temporary = path.with_name(path.name + ".tmp")
        temporary.write_text("\n".join(lines) + "\n")
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    except OSError:
        pass


def take_lock(state: Path, kind: str):
    """The updater's lock for a recovery the launcher runs itself, or None. It goes with the process, or when the handle is closed."""
    handle = open(state / "updater.lock", "a+")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(json.dumps({"pid": os.getpid(), "kind": kind}))
    handle.flush()
    return handle


def open_operation(state: Path) -> tuple:
    """What the marker names and how far it is: `("restore" | "update", stage or None)`."""
    try:
        name = (state / MARKER).read_text().strip()
        if name.startswith("restore-"):
            return "restore", json.loads((state / "restores" / (name[len("restore-"):] + ".json")).read_text()).get("stage")
        return "update", json.loads((state / "updates" / name / "journal.json").read_text()).get("state")
    except (OSError, ValueError, AttributeError):
        return "restore" if (state / MARKER).exists() and (state / MARKER).read_text().startswith("restore-") else "update", None


def open_journal(state: Path) -> tuple:
    """`(what the marker names, the bytes of that update's journal)`, None for what is not there: it changes when anybody works on the update."""
    try:
        name = (state / MARKER).read_text().strip()
    except OSError:
        return None, None
    try:
        return name, (state / "updates" / name / "journal.json").read_bytes()
    except OSError:
        return name, None


def notify(text: str) -> None:
    subprocess.run(["osascript", "-e", f'display notification {json.dumps(text, ensure_ascii=False)} with title "Knowledge OS"'], capture_output=True, check=False)


def run_recovery(state: Path) -> int:
    """Recovery with the kept updater copy of the interrupted update; the launcher's own agent is never booted out."""
    update_id = (state / MARKER).read_text().strip()
    if update_id.startswith("restore-"):
        # A cut store command has no kept updater copy: it is settled here, with the code beside the launcher (SPEC-329, AC-6).
        lock = take_lock(state, "recover")
        if lock is None:
            return 3
        try:
            code = store_code(state)
            settled = code.recover_restore(state, update_id[len("restore-"):], code.Quiet(), log)
            if settled["left"]:
                notify("The last change of the store was undone. What the other store recorded meanwhile is kept in its folder: open Status.")
            return 0
        except Exception as error:   # noqa: BLE001 - no server on a store that could not be put right; Status shows it
            log(10, "RECOVERY_FAILED", reason=type(error).__name__)
            return 2
        finally:
            lock.close()
    copy = state / "updates" / update_id / "updater.py"
    config = state / "launcher-config.json"
    try:
        settings = json.loads(config.read_text())
    except (OSError, ValueError):
        return 2
    if "clone" not in settings or not copy.exists():
        return 2
    command = [sys.executable, str(copy), "recover", "--clone", settings["clone"], "--state", str(state), "--no-reload"]
    if settings.get("plist"):
        command += ["--plist", settings["plist"]]
    return subprocess.run(command, check=False).returncode


class PointerUnreadable(Exception):
    """The pointer to the current data generation cannot be read (SPEC-329, D5): the server must not start on the first folders."""


def read_pointer(state: Path) -> dict | None:
    """The pointer, None when there is none and none is expected. A file that cannot be read, or lacks what it names, is
    `PointerUnreadable`; on an install that was set up a missing file is unreadable too."""
    set_up = (state / "setup.json").exists()
    try:
        pointer = json.loads((state / "generation.json").read_text())
        if pointer.get("kind") == "ordinary":
            roots = pointer["roots"]
            if not all(isinstance(roots.get(role), str) and roots[role] for role in ("data", "blob", "graph")):
                raise ValueError("roots")
        else:
            int(pointer["generation"])
            Path(pointer["profile"])
        return pointer
    except FileNotFoundError:
        if set_up:
            raise PointerUnreadable("missing")
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise PointerUnreadable("unreadable")


def refuse_missing_history(state: Path, pointer: dict | None) -> bool:
    """Refuse before the server can silently create an empty history. Recovery may still restore a good copy first."""
    if not (state / "setup.json").is_file() or not pointer or pointer.get("kind") != "ordinary":
        return False
    code = store_code(state)
    missing = code.missing_active_histories(state, pointer) if hasattr(code, "missing_active_histories") else []    # an earlier version did not look
    if not missing:
        return False
    log(10, "START_REFUSED", reason="history_missing", path=missing[0])
    write_json(state / STATUS, {"stopped": True, "reason": "history_missing", "path": missing[0], "at": time.time()})
    return True


def moved_types_file(state: Path, env: dict, roots: dict) -> str | None:
    """The LaunchAgent's list of mention types at the same place in the store in use, when it lies in one of the LaunchAgent's own three
    roots: that store may be another one since, and the first folders deleted. None when it stays as it is written."""
    types, data = env.get("MEMORY_OS_MENTION_TYPES_FILE"), env.get("DATA_DIR", "").rstrip("/")
    if not types or not data:
        return None
    own = {"data": data, "blob": env.get("BLOB_DIR") or data + "/blobs", "graph": env.get("GRAPH_DATA_DIR") or data + "/graph"}
    code = store_code(state)
    return code.remap(types, own, roots) if code else None


def generation_environment(state: Path) -> dict:
    """The server's environment: the launch agent's own, with the three roots (and the profile, or the list of mention types that lies in
    them) of the current data generation when a restore has switched it (SPEC-324, B5). A pointer that cannot be read raises `PointerUnreadable`."""
    env = dict(os.environ)
    release = read_release(state)
    if isinstance(release.get("commit"), str):
        env["KWIZ_RELEASE_COMMIT"] = release["commit"]
    if isinstance(release.get("manifest_digest"), str):
        env["KWIZ_RELEASE_MANIFEST_DIGEST"] = release["manifest_digest"]
    env["KWIZ_UPDATER_STATE"] = str(state)   # the server's Operations view and the update pause read it
    pointer = read_pointer(state)
    if pointer is None:
        return env
    if pointer.get("kind") == "ordinary":
        roots = pointer["roots"]
        types = moved_types_file(state, env, roots)
        if types is not None:
            env["MEMORY_OS_MENTION_TYPES_FILE"] = types
        env.update(DATA_DIR=roots["data"], BLOB_DIR=roots["blob"], GRAPH_DATA_DIR=roots["graph"])
        return env
    try:
        profile_path = Path(pointer["profile"])
        profile = json.loads(profile_path.read_text())
        env.update(KWIZ_PROFILE=str(profile_path), DATA_DIR=profile["data"], BLOB_DIR=profile["blob"], GRAPH_DATA_DIR=profile["graph"])
    except (OSError, ValueError, KeyError):
        raise PointerUnreadable("profile_unreadable")
    return env


def trouble(role: str, reason: str, path, free: int | None = None) -> dict:
    return {"role": role, "reason": reason, "path": str(path), "free": free}


def store_file_trouble(path: Path) -> str:
    """Why a store file does not name this install: `missing`, `another` when it names another one, `closed` when the app may not read it."""
    try:
        path.read_bytes()
        return "another"
    except FileNotFoundError:
        return "missing"
    except PermissionError:
        return "closed"
    except OSError:
        return "unreadable"


def free_bytes(root: str) -> int | None:
    """By `df`: `os.statvfs` counts the blocks of a very large disk in 32 bits on a Mac, and would call it full."""
    done = subprocess.run(["df", "-Pk", root], capture_output=True, text=True, check=False)
    sizes = re.search(r"\s(\d+)\s+(\d+)\s+(-?\d+)\s+\d+%", done.stdout)
    return int(sizes[3]) * 1024 if sizes and int(sizes[1]) else None


def room_and_rights(roots: dict) -> list:
    """What keeps a server from starting on folders that are there: no rights to write, or no room."""
    found = []
    for role in ("data", "blob"):
        root = roots.get(role)
        if not root or not os.path.isdir(root):
            continue
        if not os.access(root, os.R_OK | os.W_OK | os.X_OK):
            found.append(trouble(role, "closed", root))
            continue
        free = free_bytes(root)
        if free is not None and free < RESERVE:
            found.append(trouble(role, "full", root, free))
    return found


def read_mark(role: str, root: str) -> dict | None:
    try:
        value = json.loads((Path(root) / MARKS[role]).read_text())
        return value if isinstance(value.get("run"), str) and isinstance(value.get("count"), int) else None
    except (OSError, ValueError, AttributeError):
        return None


def mark(state: Path, pointer: dict, marks: dict) -> None:
    """Writes in the store which run of the app is on it, and counts on every hour. After an absence a copy of the disk from before the last
    count is told from the disk itself, though the two have the same folders. A folder that does not hold the last count is not written to."""
    if missing_store_files(state, pointer):
        return
    for role, name in MARKS.items():
        root = pointer["roots"][role]
        last = marks.get(role)
        if last is not None and (last["root"] != root or read_mark(role, root) != {"run": last["run"], "count": last["count"]}):
            continue
        value = {"run": last["run"] if last else uuid.uuid4().hex, "count": last["count"] + 1 if last else 1}
        path = Path(root) / name
        try:
            path.parent.mkdir(mode=0o700, exist_ok=True)
            write_json(path, value)
            with open(path, "rb") as handle:                     # on the disk itself before it is relied on
                try:
                    fcntl.fcntl(handle, fcntl.F_FULLFSYNC)
                except (AttributeError, OSError):
                    os.fsync(handle.fileno())
            marks[role] = {"root": root, **value}
        except OSError:                                          # a full disk: the last count stands
            with contextlib.suppress(OSError):
                path.with_name(path.name + ".tmp").unlink()


def older_stores(pointer: dict, marks: dict) -> list:
    """The folders that hold less than the app has left in them in this run: an older copy of the store, which is not to be written to."""
    found = []
    for role, last in marks.items():
        if pointer["roots"].get(role) != last["root"]:
            continue                                             # another store was chosen meanwhile
        now = read_mark(role, last["root"])
        if now is None or now["run"] != last["run"] or now["count"] < last["count"]:
            found.append(trouble(role, "older", last["root"]))
    return found


def missing_store_files(state: Path, pointer: dict | None, with_copies: bool = False) -> list:
    """Set-up install: the store file of each root must be there and name this install (SPEC-329, B0). The paths that are not. With
    `with_copies` the backup folder's file too: the recovery of an update needs the copy's disk as well (B4)."""
    try:
        setup = json.loads((state / "setup.json").read_text())
    except (OSError, ValueError):
        return []
    if not pointer or pointer.get("kind") != "ordinary":
        return []
    places = [(role, Path(root)) for role, root in pointer["roots"].items()]
    if with_copies and isinstance(setup.get("backups"), str):
        places.append(("backup", Path(setup["backups"])))
    found = []
    for role, root in places:
        try:
            same = json.loads((root / "knowledge-os-store.json").read_text()) == {"format": 1, "install": setup.get("install"), "role": role}
        except (OSError, ValueError):
            same = False
        if not same:
            found.append(str(root / "knowledge-os-store.json"))
    return found


def hold_data(pointer: dict | None) -> int | None:
    """The store file of the data folder, held open beside the server: a handle whose disk went away stays dead when the disk is back, as the
    server's own on its databases do, so an absence of a second or during sleep is seen too. None when it cannot be opened: then the
    disk is not watched."""
    if pointer is None or pointer.get("kind") != "ordinary":
        return None
    try:
        return os.open(Path(pointer["roots"]["data"]) / STORE_FILE, os.O_RDONLY)
    except OSError:
        return None


def is_dead(handle: int) -> bool:
    try:
        os.fstat(handle)   # asks the system only: nothing is read, so a disk at rest is not woken
        return False
    except OSError:
        return True


def disk_name(path: str) -> str | None:
    parts = path.split("/")
    return parts[2] if parts[1:2] == ["Volumes"] and len(parts) > 2 else None


WHAT = {"data": "the app's data", "blob": "your original files", "graph": "the graph"}
SAID = {
    "missing": "{place} is not there. The app goes on by itself when it is back.",
    "another": "Something else is in the place of {place}. The app writes nothing there. It goes on by itself when the right one is back.",
    "older": "An older copy of the library is in the place of {place}. The app writes nothing to it. It goes on by itself when the right disk is back.",
    "closed": "The app is not allowed to use {place}. Allow it again, and the app goes on by itself.",
    "full": "The disk of {place} is full. Make room on it, and the app goes on by itself.",
    "unreadable": "{place} cannot be read now. The app goes on by itself when it can.",
}


def said(item: dict) -> str:
    name = disk_name(item["path"])
    place = (f"the disk “{name}” with " if name else "the folder with ") + WHAT.get(item["role"], "the copies")
    text = SAID[item["reason"]].format(place=place)
    return text[0].upper() + text[1:]


class Page:
    """What a browser gets on the app's port while the launcher waits and no server runs: an open page asks `/configuration/storage` as it asks the
    server (apps/web/src/storageTrouble.ts), any other address gets a page that says the same and asks again. Every answer is a 503.
    An updater at work must find the port closed, as it is without a server: then there is no page. `lines`: what the page says in place of the
    sentences about `troubles`, for a launcher that waits with the recovery of an update."""

    def __init__(self, state: Path, port: int | None, troubles: list, lines: list | None = None):
        self.troubles, self.lines = troubles, lines
        self.server = None
        if port is None or lines is None and (state / MARKER).exists() or lock_info(state) is not None:
            return
        page, names = self, {"localhost", "127.0.0.1", "::1", os.environ.get("ALLOWED_HOST", "").lower()} - {""}

        class Handler(http.server.BaseHTTPRequestHandler):
            timeout = 5

            def answer(self):
                if lock_info(state) is not None:
                    self.close_connection = True
                    return page.close()
                hosts = [urllib.parse.urlsplit("//" + self.headers.get("Host", "")).hostname]
                if self.headers.get("Origin"):
                    hosts.append(urllib.parse.urlsplit(self.headers["Origin"]).hostname)
                if any(host not in names for host in hosts):     # as the server refuses (apps/server/src/LocalOnly.ts)
                    return self.give(403, "text/plain", "Knowledge OS answers only requests from pages and programs on this machine.")
                if self.path.split("?")[0].endswith("/configuration/storage"):
                    return self.give(503, "application/json", json.dumps({
                        "troubles": [{"role": "originals" if item["role"] == "blob" else item["role"], "reason": item["reason"],
                                      "disk": disk_name(item["path"]), "freeBytes": item["free"]} for item in page.troubles if item["role"] != "backup"],
                        "restart": "by_itself"}, ensure_ascii=False))
                lines = page.lines or [said(item) for item in page.troubles] or ["The app is starting again by itself. This takes a moment."]
                # It asks again by itself, and stays while nothing answers: an updater at work, or the app before it listens.
                return self.give(503, "text/html", '<!doctype html><meta charset="utf-8"><title>Knowledge OS</title>'
                                 '<script>setInterval(() => fetch(location.href, {cache: "no-store"}).then(() => location.reload(), () => {}), 10000)</script>'
                                 '<body style="font:16px system-ui;max-width:40em;margin:15vh auto;padding:0 1em">'
                                 + "".join(f"<p>{html.escape(line)}</p>" for line in lines))

            def give(self, status: int, kind: str, text: str):
                body = text.encode()
                self.send_response(status)
                for name, value in (("Content-Type", kind + "; charset=utf-8"), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")):
                    self.send_header(name, value)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = answer

            def log_message(self, *_):
                pass

        try:
            self.server = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)
        except OSError:                                          # another program has the port: the server's start will say so
            return
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True).start()

    def close(self) -> None:
        server, self.server = self.server, None
        if server is not None:
            server.shutdown()
            server.server_close()


def disk_of(path: str) -> str:
    """The disk a missing store file lies on, by the name Finder shows; the folder itself on the internal disk."""
    parts = path.split("/")
    return f"The disk {parts[2]}" if parts[1:2] == ["Volumes"] and len(parts) > 3 else "The folder " + str(Path(path).parent)


def store_troubles(state: Path, pointer: dict | None, with_copies: bool = False) -> list:
    roles = {str(Path(root) / STORE_FILE): role for role, root in pointer["roots"].items()} if pointer and "roots" in pointer else {}
    return [trouble(roles.get(path, "backup"), store_file_trouble(Path(path)), path) for path in missing_store_files(state, pointer, with_copies)]


def look_at_store(state: Path, pointer: dict | None, marks: dict, tried: dict | None) -> list:
    """What keeps the server from starting on this store. Room and rights only for a start that has failed (`tried`, its folders): a server
    that can start is never held back."""
    return store_troubles(state, pointer) or (older_stores(pointer, marks) if pointer and "roots" in pointer else []) or (room_and_rights(tried) if tried else [])


def told_as(item: dict) -> str:
    """The code of a trouble with the store, in the log and in `status.json`."""
    return {"closed": "store_closed", "older": "store_older", "full": "store_full"}.get(item["reason"], "store_missing")


def tell_of_store(item: dict) -> None:
    notify(disk_of(item["path"]) + " is not there; the app starts by itself when it is back." if told_as(item) == "store_missing" else said(item))


def wait_for_store(state: Path, pointer: dict | None, look_s: float, stop, port: int | None = None, marks: dict | None = None,
                   tried: dict | None = None) -> bool:
    """`store_missing`, `store_closed`, `store_older` or `store_full`: no server, nothing created. Looks every `look_s` seconds, one notice for each path
    that is missing; True when all is well again, False when asked to stop. Status names the path, and the app's port says it (`Page`)."""
    told, page = None, None
    try:
        while True:
            found = look_at_store(state, pointer, marks or {}, tried)
            if not found:
                if told is not None:
                    (state / STATUS).unlink(missing_ok=True)
                    log(9, "STORE_RETURNED")
                return True
            if page is None or page.server is None:
                page = Page(state, port, found)
            page.troubles = found
            if (found[0]["path"], found[0]["reason"]) != told:
                told = (found[0]["path"], found[0]["reason"])
                log(10, "START_REFUSED", reason=told_as(found[0]), path=told[0])
                write_json(state / STATUS, {"stopped": True, "reason": told_as(found[0]), "path": told[0], "at": time.time()})
                tell_of_store(found[0])
            if not wait(look_s, stop):   # in short steps: a command that closes the app does not wait for the next look
                return False
    finally:
        if page is not None:
            page.close()


def copy_needed(state: Path) -> bool:
    """Does the recovery of the open update put its copy back? By the updater's own rule. Yes where that rule cannot be asked."""
    code = store_code(state)
    try:
        return code.recovery_needs_copy(state, json.loads(open_journal(state)[1] or b"null"))
    except Exception:   # noqa: BLE001 - store code of another version, or a journal that cannot be read
        return True


def recovery_troubles(state: Path, pointer: dict, needed: bool | None = None) -> list:
    """What the recovery of the open update needs and cannot read: first the store, then the copies, when it needs those at all. It touches nothing
    until all is there (SPEC-329, B4, D6). `needed`: the answer of `copy_needed` where it is known already."""
    found = store_troubles(state, pointer, with_copies=True)
    store = [item for item in found if item["role"] != "backup"]
    return store or (found if found and (copy_needed(state) if needed is None else needed) else [])


def recovery_failed(state: Path) -> bool:
    code = store_code(state)
    try:
        return code.recovery_failed(json.loads(open_journal(state)[1] or b"null"))
    except Exception:   # noqa: BLE001 - as in `copy_needed`
        return False


STATUS_FILE = "the file “Состояние” in the folder “Knowledge OS” of your home folder"


def said_of_recovery(item: dict, failed: bool) -> list:
    """What the page says while the recovery of an update waits: what for, and what the person can do."""
    if item["role"] != "backup":
        return [said(item), f"The last update was cut, and the app goes back to the version before it then. If this page stays, open {STATUS_FILE}."]
    name = disk_name(item["path"])
    place = f"the disk “{name}”" if name else "the folder with the copies"
    began = f"The last update was cut. Before the app opens, it puts back the copy of your library that was made for that update. The copy is on {place}."
    if failed:
        return [began, f"That did not go well. Open {STATUS_FILE}: it tries once more and says what is in the way."]
    if item["reason"] in ("missing", "another"):
        return [began, f"{place[0].upper() + place[1:]} is not there. Connect it, and the app goes on by itself. If this page stays, open {STATUS_FILE}."]
    return [began, f"The app is trying to read it. If this page is still here in a few minutes, open {STATUS_FILE}: it puts the copy back, or says what is in the way."]


def ask_the_schedule(state: Path) -> None:
    """One look of the agent that makes the daily copies. It runs as `Knowledge OS.app`, which macOS lets at the disk the person has chosen for the
    copies, and makes the recovery that needs it (`take_back` in care.py). Without that agent nothing happens."""
    try:
        plist = json.loads((state / "launcher-config.json").read_text())["plist"]
        label = plistlib.loads(Path(plist).read_bytes())["Label"]
        done = subprocess.run(["launchctl", "kickstart", f"gui/{os.getuid()}/{label}.backup"], capture_output=True, timeout=30, check=False)
    except (OSError, ValueError, KeyError, TypeError, ExpatError, subprocess.SubprocessError):
        return
    log(9, "SCHEDULE_ASKED", loaded=done.returncode == 0)


ASKED_AT, NOTICE_AT = (0, 6), 12        # looks in one state of the disks


def wait_for_recovery(state: Path, pointer: dict, look_s: float, stop, port: int) -> str:
    """The recovery of an update waits until it can read what it needs (`recovery_troubles`). `ready`: it can. `again`: somebody else has worked on the
    update meanwhile, so look at it anew; another program at work on it is waited for, with the port closed. `stop`: asked to.

    A copy this program may not read is left to the agent of the daily copies. That one is asked when the wait begins and when the disks of this Mac
    change, and once more a minute later: the first look may be the end of one that began before the disk was there. A notice comes only when
    that has not helped."""
    opened, failed, needed = open_journal(state), recovery_failed(state), None
    page = told = disks = None
    looks, next_look = 0, 0.0
    try:
        while not stop():
            busy = lock_info(state) is not None
            if not (state / MARKER).exists() or not busy and open_journal(state) != opened:
                (state / STATUS).unlink(missing_ok=True)
                log(9, "RECOVERY_SETTLED")
                return "again"
            if busy:
                page = page and page.close()
            elif time.monotonic() >= next_look:
                next_look = time.monotonic() + look_s
                found = recovery_troubles(state, pointer, needed)
                if not found:
                    if told is not None:
                        (state / STATUS).unlink(missing_ok=True)
                        log(9, "STORE_RETURNED")
                    return "ready"
                first = found[0]
                copies = first["role"] == "backup"
                needed = True if copies else None
                lines = said_of_recovery(first, failed)
                if page is None or page.server is None:
                    page = Page(state, port, found, lines)
                page.troubles, page.lines = found, lines
                if (first["path"], first["reason"]) != told:
                    told = (first["path"], first["reason"])
                    log(10, "RECOVERY_WAITING", reason=told_as(first), path=told[0])
                    write_json(state / STATUS, {"stopped": True, "reason": "copy_waited_for" if copies else told_as(first), "path": told[0], "at": time.time()})
                    if not copies:
                        tell_of_store(first)
                now = (told, sorted(os.listdir("/Volumes")) if os.path.isdir("/Volumes") else [])
                looks, disks = looks + 1 if now == disks else 0, now
                if copies and looks in ASKED_AT and not failed:
                    ask_the_schedule(state)
                if copies and looks == NOTICE_AT:
                    notify(f"The last update was cut, and the app needs the copy made for it to open again. Open {STATUS_FILE}.")
            time.sleep(0.25)
        return "stop"
    finally:
        if page is not None:
            page.close()


def wait(seconds: float, stop) -> bool:
    """False when asked to stop meanwhile."""
    until = time.monotonic() + seconds
    while not stop():
        left = until - time.monotonic()
        if left <= 0:
            return True
        time.sleep(min(0.25, left))
    return False


def begun_before() -> dict:
    """What the launcher told itself at its last new beginning: when it began again (`at`), when the server asked for it (`asked`), what it had left
    in the store (`marks`), and the folders of a start that failed on them (`tried`)."""
    try:
        value = json.loads(os.environ.pop(AGAIN, "") or "{}")
    except ValueError:
        value = {}
    return {"at": [], "asked": [], "marks": {}, "tried": None, **value}


def pause_before(begun: list, window: float, now: float) -> float:
    """The first new beginning is at once, the next ones within the window wait 10 s, 20 s, 40 s and at most 5 minutes: a disk that comes and
    goes makes no loop of starts."""
    recent = len([at for at in begun if 0 <= now - at <= window])
    return 0.0 if recent < 2 else min(300.0, float(os.environ.get("KWIZ_BEGIN_AGAIN_S", "10")) * 2 ** (recent - 2))


def visible_files(state: Path) -> None:
    """The files a person opens (`~/Knowledge OS`), where one is missing. The updater makes them at its end, but one of an earlier version, which
    has put this launcher in its place, does not know them. Nothing that goes wrong with them keeps the app from running."""
    try:
        commands = Path(json.loads((state / "setup.json").read_text()).get("commands") or state / "commands")
        subprocess.run([sys.executable, "-B", str(commands / "care.py"), "refresh", "--state", str(state)], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60, check=False)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        pass


def trial(command: list[str], port: int, listen_wait: float, state: Path) -> int:
    """The trial of the one-time install step: starts the command once, waits for it to listen, stops it with SIGTERM and
    needs a clean exit. 0 only when all three happened."""
    holder: dict = {}
    stop = {"flag": False}

    def forward(signum, _frame):
        stop["flag"] = True
        child = holder.get("child")
        if child is not None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)
    try:
        if refuse_missing_history(state, read_pointer(state)):
            return 1
        child = subprocess.Popen(command, env=generation_environment(state))
    except (OSError, PointerUnreadable):
        log(10, "LAUNCHER_TRIAL", ok=False, reason="spawn_failed")
        return 1
    holder["child"] = child
    deadline = time.time() + listen_wait
    listened = False
    while child.poll() is None and time.time() < deadline and not stop["flag"]:
        if listening(port):
            listened = True
            break
        time.sleep(0.1)
    if child.poll() is None:
        child.send_signal(signal.SIGTERM)
        try:
            child.wait(timeout=30)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()
            log(10, "LAUNCHER_TRIAL", ok=False, reason="not_stopped")
            return 1
    ok = listened and child.returncode == 0
    log(9 if ok else 10, "LAUNCHER_TRIAL", ok=ok, listened=listened, code=child.returncode)
    return 0 if ok else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8100")))
    parser.add_argument("--trial", action="store_true")
    parser.add_argument("--bound", type=int, default=int(os.environ.get("KWIZ_SUPERVISOR_FAILED_STARTS", "5")))
    parser.add_argument("--window", type=float, default=float(os.environ.get("KWIZ_SUPERVISOR_WINDOW_MS", str(30 * 60_000))) / 1000)
    parser.add_argument("--listen-wait", type=float, default=30.0)
    parser.add_argument("--recovery-wait", type=float, default=600.0)
    parser.add_argument("rest", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    configure_log()
    state: Path = args.state
    command = args.rest[1:] if args.rest[:1] == ["--"] else args.rest
    if args.trial:
        return trial(command, args.port, args.listen_wait, state)
    set_up = (state / "setup.json").exists()
    before = begun_before()
    asked = {"stop": False}
    signal.signal(signal.SIGTERM, lambda *_: asked.update(stop=True))
    signal.signal(signal.SIGINT, lambda *_: asked.update(stop=True))
    look_s = float(os.environ.get("KWIZ_STORE_LOOK_S", "10"))
    beside_a_command = False
    own = Path(__file__).read_bytes()
    deadline = time.time() + args.recovery_wait
    while (state / MARKER).exists():
        waiting_pointer = None
        if asked["stop"]:
            return 0
        before["marks"] = {}     # a recovery may put an earlier copy in the place of the store: that one is right then
        update_id = (state / MARKER).read_text().strip()
        kind, stage = open_operation(state)
        holder = lock_info(state)
        if holder is not None and holder.get("kind") in ("update", "store") and stage != "rollback_failed":
            # The updater (or a store command: a restore, `back`, `new-store`) that holds the lock started this launcher itself
            # (`launchctl bootstrap`) and checks the server; its own recovery must not run beside it.
            log(9, "START_DEFERRED", update=update_id, reason="update_running")
            beside_a_command = True
            break
        if holder is not None and time.time() < deadline:
            time.sleep(1)    # another recovery is running, or an update that failed to return is ending
            continue
        if holder is None and set_up and kind == "update":
            try:
                waiting_pointer = read_pointer(state)
            except PointerUnreadable:
                waiting_pointer = None
            if waiting_pointer is not None:
                ended = wait_for_recovery(state, waiting_pointer, look_s, lambda: asked["stop"], args.port)
                if ended == "stop":
                    return 0
                deadline = time.time() + args.recovery_wait
                if ended == "again":
                    continue
        log(10, "START_REFUSED", update=update_id, reason="update_incomplete")
        code = run_recovery(state)
        if code == 3 and time.time() < deadline:
            time.sleep(1)
            continue
        if code == 0 and (not (state / MARKER).exists() or (state / MARKER).read_text().strip() != update_id):
            continue         # settled; or a restore that was closing a failed update is undone, and that update is next
        if code == 0 and waiting_pointer is not None and not recovery_failed(state) and recovery_troubles(state, waiting_pointer):
            continue         # a disk has left in the meantime, before anything was touched
        if not (state / MARKER).exists():
            try:
                if refuse_missing_history(state, read_pointer(state)):
                    return 0
            except PointerUnreadable:
                pass
        log(10, "START_REFUSED", update=update_id, reason="recovery_failed")
        write_json(state / STATUS, {"stopped": True, "reason": "update_incomplete", "at": time.time()})
        # Exit 0: launchd must not restart a launcher that cannot start the server; "Status" shows why.
        return 0
    if not asked["stop"] and Path(__file__).read_bytes() != own:
        # The recovery has put the launcher of the version it went back to in this file's place: that one belongs to the files beside it.
        os.execv(sys.executable, [sys.executable, *sys.argv])
    try:
        pointer = read_pointer(state)
    except PointerUnreadable as problem:
        log(10, "START_REFUSED", reason="pointer_unreadable", detail=str(problem))
        write_json(state / STATUS, {"stopped": True, "reason": "pointer_unreadable", "at": time.time()})
        return 0   # exit 0: launchd must not restart a launcher that cannot start the server; Status shows why
    if pointer is not None and set_up:
        if not wait_for_store(state, pointer, look_s, lambda: asked["stop"], port=args.port, marks=before["marks"], tried=before["tried"]):
            return 0
        try:
            pointer = read_pointer(state)   # a restore may have switched the pointer while the disk was away
        except PointerUnreadable:
            return 0
        if refuse_missing_history(state, pointer):
            return 0
    elif not wait_for_store(state, None, look_s, lambda: asked["stop"], port=args.port, tried=before["tried"]):
        return 0
    delay = pause_before(before["at"], args.window, time.time())
    if delay:
        page = Page(state, args.port, [])
        try:
            if not wait(delay, lambda: asked["stop"]):
                return 0
        finally:
            page.close()
    bound = args.bound
    previous = (state / STATUS)
    if previous.exists():
        # A start after a stop for a repeating failure is the resume: exactly one new start, which stops again at once
        # if it fails before it listens.
        try:
            resumed = json.loads(previous.read_text()).get("reason") == "repeating_failure"
        except (OSError, ValueError):
            resumed = False
        previous.unlink()
        if resumed:
            bound = 1
            log(9, "SERVICE_RESUMED")
    if set_up and not beside_a_command:
        visible_files(state)         # also those of an update that was cut right after its end
    started = time.time()
    holder: dict = {}
    stopping = False

    def forward(signum, _frame):
        nonlocal stopping
        stopping = True
        child = holder.get("child")
        if child is not None:
            try:
                child.send_signal(signum)
            except ProcessLookupError:
                pass

    # The handlers stand before the child exists: a SIGTERM that comes first is held, then given to the child at once.
    signal.signal(signal.SIGTERM, forward)
    signal.signal(signal.SIGINT, forward)
    env = generation_environment(state)
    env["KWIZ_LAUNCHER_BEGINS_AGAIN"] = "1"
    held = hold_data(pointer) if set_up else None
    child = subprocess.Popen(command, start_new_session=False, env=env)
    holder["child"] = child
    if stopping:
        forward(signal.SIGTERM, None)
    if asked["stop"]:
        stopping = True
        forward(signal.SIGTERM, None)
    ever_listened = False
    dead_since, next_look = None, time.time() + 1
    marks, next_mark = {}, 0.0

    def begin_again(told: dict | None = None) -> int:
        """The same process for launchd, from the top: it recovers or waits, then starts."""
        if child.poll() is None:
            child.send_signal(signal.SIGTERM)
            try:
                child.wait(timeout=60)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        if stopping:
            return 0
        if told is not None:
            # A server that did not come to listen has emptied the folder with the originals' mark, and left the data's as it was.
            kept = marks if ever_listened else {role: last for role, last in before["marks"].items() if role == "data"}
            os.environ[AGAIN] = json.dumps({"at": [*before["at"], time.time()][-20:], "asked": before["asked"][-20:], "marks": kept, **told})
        os.execv(sys.executable, [sys.executable, *sys.argv])

    while child.poll() is None:
        if held is not None and not stopping and is_dead(held):
            log(10, "STORE_LOST", path=pointer["roots"]["data"])
            return begin_again({})
        if held is not None and ever_listened and not stopping and time.monotonic() >= next_mark:
            next_mark = time.monotonic() + MARK_EVERY_S
            mark(state, pointer, marks)
        if beside_a_command and not stopping and time.time() >= next_look:
            next_look = time.time() + 1
            if not (state / MARKER).exists():
                beside_a_command = False                   # the command has ended well
                if set_up and kind == "update" and not (state / "updates" / update_id / "care.py").exists():
                    visible_files(state)
            elif lock_info(state) is not None:
                dead_since = None
            elif dead_since is None:
                dead_since = time.time()
            else:
                log(10, "COMMAND_DIED", update=(state / MARKER).read_text().strip())
                return begin_again()
        if not ever_listened and listening(args.port):
            ever_listened = True
            clear_failures(state)
            log(9, "SERVER_LISTENING", pid=child.pid)
        time.sleep(0.1)
    code = child.returncode
    roots = pointer["roots"] if pointer and "roots" in pointer else {"data": env.get("DATA_DIR"), "blob": env.get("BLOB_DIR")}
    ill = [] if stopping or code == 0 else room_and_rights(roots)
    if code == BEGIN_AGAIN and not stopping:
        times = [*before["asked"], time.time()]
        log(9, "START_ASKED", times=len(times))
        if ill or len([at for at in times if time.time() - at <= args.window]) < args.bound:
            return begin_again({"asked": before["asked"] if ill else times, "tried": roots})
        ever_listened = False      # its disk is well and it still cannot store: a failure that a person has to look at
        bound = 1
    elif ill and not ever_listened:
        log(10, "SERVER_FAILED_ON_STORE", reason="store_" + ill[0]["reason"], path=ill[0]["path"])
        return begin_again({"tried": roots})
    if ever_listened or stopping or code == 0:
        log(8, "SERVER_EXITED", code=code, stopping=stopping)
        return 0 if (stopping or code == 0) else code
    reason = "exit_" + str(code if code >= 0 else "signal_" + str(-code))
    stopped = record_failure(state, reason, bound, args.window, time.time())
    log(10, "SERVER_FAILED_BEFORE_LISTEN", reason=reason, after_s=int(time.time() - started))
    if stopped:
        write_json(state / STATUS, {"stopped": True, "reason": "repeating_failure", "code": reason, "at": time.time(),
                                    "next_step": NEXT_STEP})
        record_stop(state, env, reason, bound)
        log(10, "SERVICE_STOPPED_REPEATING", reason=reason)
        return 0
    return code if code != 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
