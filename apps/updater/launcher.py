"""The launcher the LaunchAgent calls instead of `node` (SPEC-324, B3 and B5). Standard library only.

    launcher.py --state DIR [--port N] [--trial] -- COMMAND ARGS...

- While the "update incomplete" marker exists and no live updater holds the updater lock, it refuses to start the server
  (`START_REFUSED reason=update_incomplete`), runs recovery with the kept updater copy and starts the server only after
  it. A live updater (it holds the lock) is the one that started this launcher through `launchctl bootstrap`: the server
  starts beside it and the updater checks it (`START_DEFERRED`). A recovery that another process is running is waited for.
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
    details = " ".join(f"{key}={value}" for key, value in facts.items())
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


def read_release(state: Path) -> dict:
    try:
        value = json.loads((state / "release.json").read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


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


def run_recovery(state: Path) -> int:
    """Recovery with the kept updater copy of the interrupted update; the launcher's own agent is never booted out."""
    update_id = (state / MARKER).read_text().strip()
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


def generation_environment(state: Path) -> dict:
    """The server's environment: the launch agent's own, with the three roots and the profile of the current data generation
    when a restore has switched it (SPEC-324, B5). Nothing else changes."""
    env = dict(os.environ)
    release = read_release(state)
    if isinstance(release.get("commit"), str):
        env["KWIZ_RELEASE_COMMIT"] = release["commit"]
    if isinstance(release.get("manifest_digest"), str):
        env["KWIZ_RELEASE_MANIFEST_DIGEST"] = release["manifest_digest"]
    env["KWIZ_UPDATER_STATE"] = str(state)   # the server's Operations view and the update pause read it
    try:
        pointer = json.loads((state / "generation.json").read_text())
        profile_path = Path(pointer["profile"])
        profile = json.loads(profile_path.read_text())
        env.update(KWIZ_PROFILE=str(profile_path), DATA_DIR=profile["data"], BLOB_DIR=profile["blob"], GRAPH_DATA_DIR=profile["graph"])
    except (OSError, ValueError, KeyError):
        pass
    return env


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
    except OSError:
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
    if (state / MARKER).exists():
        update_id = (state / MARKER).read_text().strip()
        deadline = time.time() + args.recovery_wait
        while (state / MARKER).exists():
            holder = lock_info(state)
            if holder is not None and holder.get("kind") == "update":
                # The updater that holds the lock started this launcher itself (`launchctl bootstrap`) and checks the server.
                log(9, "START_DEFERRED", update=update_id, reason="update_running")
                break
            if holder is not None and time.time() < deadline:
                time.sleep(1)    # another recovery is running; its end settles the marker
                continue
            log(10, "START_REFUSED", update=update_id, reason="update_incomplete")
            code = run_recovery(state)
            if code == 3 and time.time() < deadline:
                continue
            if code != 0 or (state / MARKER).exists():
                log(10, "START_REFUSED", update=update_id, reason="recovery_failed")
                write_json(state / STATUS, {"stopped": True, "reason": "update_incomplete", "at": time.time()})
                # Exit 0: launchd must not restart a launcher that cannot start the server; "Status" shows why.
                return 0
            break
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
    ever_listened = False
    while child.poll() is None:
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
