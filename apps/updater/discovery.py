"""Read-only inventory of the current user's Knowledge OS LaunchAgents."""
from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import legacy_upgrade as bridge


SCOPE = ("Current user's ~/Library/LaunchAgents/*.plist only, including inactive definitions. "
         "Direct Node and installed launcher commands only. Manual starts, other wrappers and other "
         "locations are outside this inventory. Running confirms listener ownership. Revision describes "
         "checkout HEAD only. Code in memory, other edits, active data and upgrade eligibility are unchecked.")
ENTRY = Path("apps/server/src/main.ts")
MAX_BYTES = 1 << 20


class DiscoveryError(RuntimeError):
    def __init__(self, reason, operation_id):
        super().__init__(reason)
        self.operation_id = operation_id


def log(operation_id, event, *, importance=8, **fields):
    """Only internal codes, counts and correlation IDs belong in this trace."""
    facts = " ".join(f"{key}={value}" for key, value in fields.items())
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"[IMP:{importance}][discovery][{event}]",
          f"operation_id={operation_id}", facts, file=sys.stderr, flush=True)


@contextmanager
def _agents(*, allow_absent=False):
    # Keep enumeration and every plist open relative to the same directory.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    library = Path.home().resolve(strict=True) / "Library"
    try:
        parent = os.open(library, flags)
        try:
            directory = os.open("LaunchAgents", flags, dir_fd=parent)
        finally:
            os.close(parent)
    except FileNotFoundError:
        # An explicit external LaunchAgent does not need a default directory.
        # Permission errors, redirected directories and failed enumeration still refuse.
        if not allow_absent:
            raise
        yield library / "LaunchAgents", None, []
        return
    try:
        yield library / "LaunchAgents", directory, sorted(os.listdir(directory))
    finally:
        os.close(directory)


def _snapshot(path, directory=None, *, owned=False):
    # Never follow a replacement link or block on a pipe. Check the descriptor we actually read.
    if directory is None and path.resolve(strict=True) != path:
        raise ValueError("linked_metadata")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or ((owned or directory is not None) and info.st_uid != os.getuid()):
            raise ValueError("unsafe_file")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("oversize_file")
        return data, (info.st_dev, info.st_ino, info.st_ctime_ns)
    finally:
        os.close(fd)


def _read(path, directory=None):
    return _snapshot(path, directory)[0]


def _run(*command):
    # No inherited Git overrides, tracing, hooks from the user's global config or PATH lookups in a checkout.
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "en_US.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_NO_LAZY_FETCH": "1"}
    return subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", timeout=5)


def _revision(root):
    # rev-parse also understands linked worktrees. Never ask Git for a diff or a worktree scan here.
    try:
        mode = (root / ".git").lstat().st_mode
        if (stat.S_ISREG(mode) or stat.S_ISDIR(mode)) and bridge.store_copy.apple_git():
            result = _run("/usr/bin/git", "--no-optional-locks", "-C", str(root),
                          "rev-parse", "--show-toplevel", "--verify", "HEAD")
            top, revision = result.stdout.splitlines()
            if (not result.returncode and Path(top).samefile(root)
                    and re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", revision)):
                return revision
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _pilot_patch(root, revision):
    if revision != bridge.PILOT:
        return None
    try:
        actual = {name: bridge.digest(_read(root / name)) for name in bridge.BROKERS}
        return actual == bridge.BROKERS
    except (OSError, ValueError, RuntimeError):
        return None


def _recognize(config):
    """Use the server entry and both manifests. Neither a version nor a local naming convention selects a row."""
    if not config.get("Label") or not any(key in config for key in ("Program", "ProgramArguments", "BundleProgram")):
        raise ValueError("invalid_job")
    args = config.get("ProgramArguments", [])
    if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
        raise ValueError("invalid_arguments")
    if len(args) == 7 and args[2] == "--state" and args[4] == "--":
        if (not re.fullmatch(r"python(?:3(?:\.\d+)?)?", Path(args[0]).name, re.I)
                or Path(args[1]) != Path(args[3]) / "launcher.py"):
            return None
        form = "managed"
    elif len(args) == 2:
        form = "direct"
    else:
        return None
    if (config.get("Program", args[0]) != args[0] or "RootDirectory" in config
            or Path(args[-2]).name != "node" or Path(args[-1]).name != ENTRY.name):
        return None
    cwd = config.get("WorkingDirectory")
    entry = Path(args[-1])
    if cwd is not None:
        entry = bridge.absolute(cwd) / entry
    if not entry.is_absolute():
        return None
    entry = entry.resolve(strict=True)
    if entry.parts[-4:] != ENTRY.parts or not entry.is_file():
        return None
    root = entry.parents[3]
    for name, expected in (("package.json", "knowledge-os"), ("apps/server/package.json", "@knowledge-os/server")):
        package = json.loads(_read(root / name))
        if not isinstance(package, dict) or package.get("name") != expected:
            return None
    label = config.get("Label")
    env = config.setdefault("EnvironmentVariables", {})
    if (not isinstance(label, str) or not label or "/" in label or not label.isprintable()
            or not isinstance(env, dict) or not all(isinstance(value, str) for value in env.values())):
        raise ValueError("invalid_job")
    port = env.get("PORT", "8100")
    if not re.fullmatch("[0-9]{1,5}", port) or not 1 <= int(port) <= 65535:
        raise ValueError("invalid_port")
    revision = _revision(root)
    return dict(label=label, checkout=str(root), port=int(port), launchForm=form, revision=revision,
                pilotPatch=_pilot_patch(root, revision), pid=None, listenerPid=None)


def _listener(row, args):
    query = _run("/usr/sbin/lsof", "-nP", "-t", f"-iTCP:{row['port']}", "-sTCP:LISTEN")
    listener = query.stdout.strip()
    if query.returncode or not re.fullmatch("[1-9][0-9]*", listener):
        return "listener_unconfirmed"
    if row["launchForm"] == "direct":
        if int(listener) != row["pid"]:
            return "listener_mismatch"
    elif int(listener) == row["pid"]:
        return "launcher_waits"         # no server yet: the launcher answers with the page that says what is missing
    else:
        process = _run("/bin/ps", "-ww", "-p", listener, "-o", "ppid=,command=")
        if process.returncode or process.stdout.strip().split(None, 1) != [str(row["pid"]), " ".join(args[-2:])]:
            return "server_child_mismatch"
    row["listenerPid"] = int(listener)
    return None


def _status(row, config):
    try:
        job = _run("/bin/launchctl", "print", f"{bridge.DOMAIN}/{row['label']}")
        if job.returncode:
            if job.returncode == 113 or "Could not find service" in job.stderr:
                return "inactive", "not_loaded"
            return "unconfirmed", "service_query_failed"
        out = job.stdout
        program = bridge.field(out, "program")
        if (bridge.absolute(bridge.field(out, "path")) != Path(row["plist"])
                or (program and program != config["ProgramArguments"][0])
                or "WorkingDirectory" not in config):
            return "unconfirmed", "service_mismatch"
        bridge.matches(out, config)
        pid = bridge.field(out, "pid")
        state = bridge.field(out, "state")
        if not pid and state in {"not running", "exited", "waiting", "spawn scheduled"}:
            return "inactive", "idle"
        if state != "running" or not re.fullmatch("[1-9][0-9]*", pid):
            return "unconfirmed", "service_state_unknown"
        row["pid"] = int(pid)
        reason = _listener(row, config["ProgramArguments"])
        return ("unconfirmed", reason) if reason else ("running", None)
    except RuntimeError:
        return "unconfirmed", "service_mismatch"
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unconfirmed", "listener_query_failed" if row["pid"] else "service_query_failed"


def inventory(*, definitions=None, allow_absent=False):
    """The local picker can bind to the exact bytes read here. Never return these to CLI or MCP."""
    operation_id = uuid.uuid4().hex
    log(operation_id, "DISCOVERY_STARTED")
    installations = []
    skipped = 0
    try:
        with _agents(allow_absent=allow_absent) as (folder, directory, names):
            for name in names:
                if not name.endswith(".plist"):
                    continue
                try:
                    path = str(folder / name)
                    path.encode("utf-8")
                    snapshot = _snapshot(name, directory)
                    config = bridge.read_plist(snapshot[0])
                    row = _recognize(config)
                    if definitions is not None and (row is not None or config == bridge.idle(config.get("Label"))):
                        definitions[Path(path)] = snapshot
                except (OSError, ValueError, RuntimeError, TypeError) as error:
                    skipped += 1
                    log(operation_id, "ENTRY_SKIPPED", error=type(error).__name__, skipped=skipped)
                    continue
                if row is None:
                    continue
                row["plist"] = path
                installations.append(row)
                log(operation_id, "INSTALLATION_FOUND", importance=9, row=len(installations),
                    form=row["launchForm"], port=row["port"], revision=row["revision"], pilotPatch=row["pilotPatch"])
                row["status"], row["reason"] = _status(row, config)
                log(operation_id, "SERVICE_CHECKED", importance=9, row=len(installations), status=row["status"],
                    reason=row["reason"], pid=row["pid"], listenerPid=row["listenerPid"])
    except (OSError, ValueError, RuntimeError) as error:
        log(operation_id, "DISCOVERY_FAILED", importance=10, reason="launch_agents_unreadable",
            error=type(error).__name__)
        raise DiscoveryError("launch_agents_unreadable", operation_id) from None
    log(operation_id, "DISCOVERY_FINISHED", importance=9, installations=len(installations), skippedErrors=skipped)
    return dict(operationId=operation_id, scope=SCOPE, installations=installations, skippedErrors=skipped)
