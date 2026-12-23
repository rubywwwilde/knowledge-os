"""The launcher the LaunchAgent calls instead of `node` (SPEC-324, B3 and B5). Standard library only.

    launcher.py --state DIR [--port N] [--trial] -- COMMAND ARGS...

- While the "update incomplete" marker exists and no live updater holds the updater lock, it refuses to start the server
  (`START_REFUSED reason=update_incomplete`), runs recovery with the kept updater copy and starts the server only after
  it. A live updater (it holds the lock) is the one that started this launcher through `launchctl bootstrap`: the server
  starts beside it and the updater checks it (`START_DEFERRED`). A recovery that another process is running is waited for.
- On an install that was set up (SPEC-329) it watches the command it started beside: when the lock is free and the marker still stands, the
  command has died; the server is stopped and the launcher begins again, so the switch or the update is undone at once and not at the
  next login, after days of work in a store that is going to be left.
- It runs the server as its own child and forwards SIGTERM. A server that exits before it ever listened counts as a
  failed start in a private file; after the bound (5 with one reason within 30 minutes) the launcher writes
  `status.json` and exits 0, so that `KeepAlive` on a failed exit only stops restarting it.
- A server that exits 0 after SIGTERM, or after any graceful stop, ends the launcher with 0.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

MARKER = "update-incomplete"
FAILURES = "start-failures.json"
STATUS = "status.json"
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


def installed_commit(state: Path) -> str | None:
    """The commit of the code in the clone, whoever put it there: a first install, `git` by hand or an update."""
    try:
        clone = json.loads((state / "launcher-config.json").read_text())["clone"]
        done = subprocess.run(["git", "-C", str(clone), "rev-parse", "--verify", "HEAD"], capture_output=True, text=True, check=False, timeout=10,
                              env={"PATH": os.environ.get("PATH", "") + ":/usr/bin:/bin", "HOME": os.environ.get("HOME", "/")})
        return done.stdout.strip() if done.returncode == 0 else None
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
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
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        try:
            import store_copy
            settled = store_copy.recover_restore(state, update_id[len("restore-"):], store_copy.Quiet(), log)
            if settled["left"]:
                notify("The last change of the store was undone. What was entered meanwhile is kept in another folder: open Status.")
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


def moved_types_file(env: dict, roots: dict) -> str | None:
    """The LaunchAgent's list of mention types at the same place in the store in use, when it lies in one of the LaunchAgent's own three
    roots: that store may be another one since, and the first folders deleted. None when it stays as it is written."""
    types, data = env.get("MEMORY_OS_MENTION_TYPES_FILE"), env.get("DATA_DIR", "").rstrip("/")
    if not types or not data:
        return None
    import store_copy   # beside this file, on every install with an ordinary pointer
    own = {"data": data, "blob": env.get("BLOB_DIR") or data + "/blobs", "graph": env.get("GRAPH_DATA_DIR") or data + "/graph"}
    return store_copy.remap(types, own, roots)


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
        types = moved_types_file(env, roots)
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


def disk_of(path: str) -> str:
    """The disk a missing store file lies on, by the name Finder shows; the folder itself on the internal disk."""
    parts = path.split("/")
    return f"The disk {parts[2]}" if parts[1:2] == ["Volumes"] and len(parts) > 3 else "The folder " + str(Path(path).parent)


def wait_for_store(state: Path, pointer: dict, look_s: float, stop, recovering: bool = False) -> bool:
    """`store_missing`: no server, nothing created. Looks every `look_s` seconds, one notice for each path that is missing; True when the files are back,
    False when asked to stop. Status names the missing path. `recovering`: the wait is for the recovery of an update, which also needs
    the copy's disk, and it is logged as `RECOVERY_WAITING`."""
    told = None
    while True:
        absent = missing_store_files(state, pointer, with_copies=recovering)
        if not absent:
            if told is not None:
                (state / STATUS).unlink(missing_ok=True)
                log(9, "STORE_RETURNED")
            return True
        if absent[0] != told:
            told = absent[0]
            log(10, "RECOVERY_WAITING" if recovering else "START_REFUSED", reason="store_missing", path=absent[0])
            write_json(state / STATUS, {"stopped": True, "reason": "store_missing", "path": absent[0], "at": time.time()})
            notify(disk_of(absent[0]) + " is not there; the app starts by itself when it is back.")
        until = time.time() + look_s
        while True:                  # in short steps: a command that closes the app does not wait for the next look
            if stop():
                return False
            if time.time() >= until:
                break
            time.sleep(min(0.25, look_s))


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
    asked = {"stop": False}
    signal.signal(signal.SIGTERM, lambda *_: asked.update(stop=True))
    signal.signal(signal.SIGINT, lambda *_: asked.update(stop=True))
    look_s = float(os.environ.get("KWIZ_STORE_LOOK_S", "10"))
    beside_a_command = False
    deadline = time.time() + args.recovery_wait
    while (state / MARKER).exists():
        if asked["stop"]:
            return 0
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
            # The recovery of an update touches nothing until the store's disk and the copy's disk are both there (SPEC-329, B4, D6).
            try:
                waiting_pointer = read_pointer(state)
            except PointerUnreadable:
                waiting_pointer = None
            if waiting_pointer is not None and missing_store_files(state, waiting_pointer, with_copies=True):
                if not wait_for_store(state, waiting_pointer, look_s, lambda: asked["stop"], recovering=True):
                    return 0
                continue
        log(10, "START_REFUSED", update=update_id, reason="update_incomplete")
        code = run_recovery(state)
        if code == 3 and time.time() < deadline:
            time.sleep(1)
            continue
        if code == 0 and (not (state / MARKER).exists() or (state / MARKER).read_text().strip() != update_id):
            continue         # settled; or a restore that was closing a failed update is undone, and that update is next
        log(10, "START_REFUSED", update=update_id, reason="recovery_failed")
        write_json(state / STATUS, {"stopped": True, "reason": "update_incomplete", "at": time.time()})
        # Exit 0: launchd must not restart a launcher that cannot start the server; "Status" shows why.
        return 0
    try:
        pointer = read_pointer(state)
    except PointerUnreadable as problem:
        log(10, "START_REFUSED", reason="pointer_unreadable", detail=str(problem))
        write_json(state / STATUS, {"stopped": True, "reason": "pointer_unreadable", "at": time.time()})
        return 0   # exit 0: launchd must not restart a launcher that cannot start the server; Status shows why
    if pointer is not None and set_up:
        if not wait_for_store(state, pointer, look_s, lambda: asked["stop"]):
            return 0
        try:
            pointer = read_pointer(state)   # a restore may have switched the pointer while the disk was away
        except PointerUnreadable:
            return 0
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
    child = subprocess.Popen(command, start_new_session=False, env=env)
    holder["child"] = child
    if stopping:
        forward(signal.SIGTERM, None)
    if asked["stop"]:
        stopping = True
        forward(signal.SIGTERM, None)
    ever_listened = False
    dead_since, next_look = None, time.time() + 1
    while child.poll() is None:
        if beside_a_command and set_up and not stopping and time.time() >= next_look:
            next_look = time.time() + 1
            if not (state / MARKER).exists():
                beside_a_command = False                   # the command has ended well
            elif lock_info(state) is not None:
                dead_since = None
            elif dead_since is None:
                dead_since = time.time()
            else:
                log(10, "COMMAND_DIED", update=(state / MARKER).read_text().strip())
                child.send_signal(signal.SIGTERM)
                try:
                    child.wait(timeout=60)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                if stopping:
                    return 0
                os.execv(sys.executable, [sys.executable, *sys.argv])   # the same process for launchd, from the top: it recovers, then starts
        if not ever_listened and listening(args.port):
            ever_listened = True
            clear_failures(state)
            log(9, "SERVER_LISTENING", pid=child.pid)
        time.sleep(0.1)
    code = child.returncode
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
