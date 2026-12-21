"""The commands the updater's `MacPlatform` runs against one installed copy (SPEC-324, B5): snapshot, verify, store state,
restore into a new data generation, client count, process check, post-update check and removal of superseded Lake copies.

Standard library only. It is copied beside the launcher into the state directory and called as
`python3 ops.py --state <state> <command> [args]`. Settings come from `<state>/ops.json`:
`clone`, `profile` (the first generation's profile file), `backup_index`, `python` (the pipeline module's interpreter),
`server_url`, `tmpdir`, `max_age_seconds`, `web_dir` (optional). The current generation is `<state>/generation.json`
(`{"generation": N, "profile": path}`); a restore writes it last. Nothing here calls a model or reads secrets."""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

ROOTS = ("data", "blob", "graph")


def _read(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def _write_atomic(path: Path, value, mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(value, indent=2))
        handle.flush()
        os.fsync(handle.fileno())
    os.chmod(name, mode)
    os.replace(name, path)


def connect_ro(path: Path) -> sqlite3.Connection:
    """A normal read-only open: it reads through the WAL and the shared-memory file, so a store a server has open, or one that a
    killed server left with a WAL, is read as it is. `immutable=1` would skip the WAL and show a stale file."""
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=10)


class Ops:
    def __init__(self, state: Path):
        self.state = state
        self.settings = _read(state / "ops.json") or {}
        self.clone = Path(self.settings["clone"])
        pointer = _read(state / "generation.json") or {"generation": 1, "profile": self.settings["profile"]}
        self.generation = int(pointer["generation"])
        self.profile_path = Path(pointer["profile"])
        self.profile = json.loads(self.profile_path.read_text())

    # -- the environment of a maintenance run ------------------------------------------------------------------------
    def agent_environment(self) -> dict:
        """The environment the agent itself runs the server with: the `EnvironmentVariables` of the plist the launcher and the profile
        come from. The protected profile binds more than the three data roots (the Web root, the temporary folder), so a maintenance run
        starts from the whole of it and no variable can be missing; `agent.json` names the plist (written by the updater)."""
        pointer = _read(self.state / "agent.json") or _read(self.state / "launcher-config.json") or {}
        try:
            import plistlib
            values = plistlib.loads(Path(pointer["plist"]).read_bytes()).get("EnvironmentVariables", {})
            return {str(k): str(v) for k, v in values.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def env(self, profile_path: Path | None = None) -> dict:
        profile_path = profile_path or self.profile_path
        profile = json.loads(profile_path.read_text())
        env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG") if k in os.environ}
        env.update(self.agent_environment())
        for name in ("KWIZ_CONVERSION", "KWIZ_READBACK", "PORT", "KWIZ_UPDATER_LOG"):
            env.pop(name, None)   # a maintenance run is the profile's offline mode, not a server
        env.update(KWIZ_PROFILE=str(profile_path), DATA_DIR=profile["data"], BLOB_DIR=profile["blob"],
                   GRAPH_DATA_DIR=profile["graph"], PIPELINE_DISABLED="true", SEARCH_DISABLED="true")
        if self.settings.get("tmpdir"):
            env["TMPDIR"] = self.settings["tmpdir"]
        elif "TMPDIR" not in env:
            env["TMPDIR"] = tempfile.gettempdir()
        return env

    def backup_parent(self) -> Path:
        return Path(self.profile["backups"][int(self.settings.get("backup_index", 0))])

    def _backup(self, *arguments: str, profile_path: Path | None = None) -> dict:
        script = self.clone / "apps" / "server" / "src" / "KwizBackup.py"
        done = subprocess.run([self.settings["python"], "-IB", str(script), *arguments], cwd=self.clone,
                              env=self.env(profile_path), capture_output=True, text=True, check=False)
        lines = [line for line in done.stdout.splitlines() if line.startswith("{")]
        record = json.loads(lines[-1]) if lines else {}
        if done.returncode != 0 or record.get("outcome") != "complete":
            raise SystemExit("backup_failed")
        return record

    def _library(self):
        spec = importlib.util.spec_from_file_location("kwiz_backup", self.clone / "apps" / "server" / "src" / "KwizBackup.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules.setdefault("kwiz_backup", module)
        spec.loader.exec_module(module)  # the module only defines functions; its __main__ block does not run
        return module

    # -- the store, read without the server ---------------------------------------------------------------------------
    def store_state(self) -> dict:
        library = self._library()
        schemas, head = {}, 0
        roots = {"sync.sqlite": self.profile["data"], "graph.sqlite": self.profile["graph"],
                 "door.sqlite3": str(Path(self.profile["data"]) / "mdfy-pipeline")}
        for name, folder in roots.items():
            path = Path(folder) / name
            if not path.exists():
                continue
            db = connect_ro(path)
            try:
                schemas[name] = library.shape(db)
                if name == "sync.sqlite":
                    head = db.execute("SELECT COALESCE(MAX(seq_num), 0) FROM events").fetchone()[0]
            finally:
                db.close()
        return {"history_head": head, "schemas": schemas, "generation": self.generation}

    def snapshot(self) -> dict:
        record = self._backup("snapshot", str(self.settings.get("backup_index", 0)))
        state = self.store_state()
        return {"id": record["snapshot_id"], "digest": record["manifest_sha256"], "counts": record["counts"],
                "history_head": record["counts"].get("events", state["history_head"]), "schemas": state["schemas"],
                "generation": self.generation, "captured": record.get("captured")}

    def _manifest(self, snapshot_id: str, digest: str) -> dict:
        return self._library().receipt(self.backup_parent() / snapshot_id, digest)

    def verify(self, snapshot_id: str, digest: str) -> bool:
        try:
            self._manifest(snapshot_id, digest)
            return True
        except BaseException:  # noqa: BLE001 - KwizBackup's own refusal is an exception of any kind
            return False

    def age(self, snapshot_id: str) -> float:
        manifest = json.loads((self.backup_parent() / snapshot_id / "manifest.json").read_text())
        captured = datetime.fromisoformat(manifest["captured"].replace("Z", "+00:00"))
        return max(0.0, (datetime.now(UTC) - captured).total_seconds())

    # -- generations ---------------------------------------------------------------------------------------------------
    def restore(self, snapshot_id: str, digest: str, allow_stale: bool) -> int:
        """Writes the snapshot into new empty roots of generation N+1 under a profile that differs only in the three roots,
        then switches the pointer. The old generation is left as it is."""
        # A failed attempt leaves its roots as they are (KwizBackup's rule): the next attempt takes the next number.
        taken = [int(p.name[1:]) for p in (self.state / "generations").glob("g[0-9]*") if p.name[1:].isdigit()]
        generation = max([self.generation, *taken]) + 1
        base = self.state / "generations" / f"g{generation}"
        profile = dict(self.profile)
        for key in ROOTS:
            path = base / key
            path.mkdir(parents=True, mode=0o700)
            os.chmod(path, 0o700)
            profile[key] = str(path)
        profile_path = base / "profile.json"
        _write_atomic(profile_path, profile)
        arguments = ["restore", str(self.settings.get("backup_index", 0)), snapshot_id, digest,
                     str(int(self.settings.get("max_age_seconds", 86400)))]
        if allow_stale:
            arguments.append("--allow-stale")
        self._backup(*arguments, profile_path=profile_path)
        _write_atomic(self.state / "generation.json", {"generation": generation, "profile": str(profile_path)})
        return generation

    # -- the running copy ----------------------------------------------------------------------------------------------
    def _get(self, path: str, timeout: float = 5.0):
        with urllib.request.urlopen(self.settings.get("server_url", "http://127.0.0.1:8100") + path, timeout=timeout) as answer:
            return json.loads(answer.read())

    def clients(self) -> int:
        """The Web clients now connected. A count that cannot be read is an error, never zero: only a server that is not running
        at all (the connection is refused and none of its processes is left) has none."""
        try:
            return int(self._get("/operations/status")["clients"])
        except urllib.error.URLError as error:
            if isinstance(error.reason, ConnectionRefusedError) and self.processes() == 0:
                return 0
            raise SystemExit("clients_unknown")
        except (OSError, ValueError, KeyError, TypeError):
            raise SystemExit("clients_unknown")

    def processes(self) -> int:
        done = subprocess.run(["pgrep", "-f", str(self.clone / "apps")], capture_output=True, text=True, check=False)
        mine = {str(os.getpid()), str(os.getppid())}
        return len([p for p in done.stdout.split() if p not in mine])

    def built(self) -> bool:
        """What the install builds is there: the Web build, and the Python environment of every module that has a lock."""
        web = Path(self.settings.get("web_dir") or self.clone / "apps" / "web" / "dist")
        if not (web / "index.html").is_file():
            return False
        modules = [self.clone / "apps" / "mdfy-pipeline", *sorted(p.parent for p in (self.clone / "apps").glob("*/uv.lock"))]
        return all((module / ".venv" / "bin" / "python").exists() for module in modules)

    NOT_RUNNING = frozenset({"disabled", "pipeline_disabled", "not_configured", "model_not_configured"})

    def healthy(self, status: dict, snapshot_events: int) -> bool:
        """"Complete health" (SPEC-324, B5) is that every service reports and the start events are read: each service has either
        a phase or the code that says why it has none (disabled, not configured), and a service that has a phase is past
        starting and has its start count. The migrations are finished and the history holds the snapshot's."""
        services = status.get("services") or {}
        if not services:
            return False
        for service in services.values():
            phase, reason = service.get("phase"), service.get("reason")
            if reason in self.NOT_RUNNING or service.get("state") == "disabled":
                continue   # documented: the service is switched off or has nothing configured to run
            # Anything else must be `ready` with its start count read: a child that is down, starting, stopping or unknown fails.
            if phase != "ready" or not isinstance(service.get("starts"), int):
                return False
        state = self.store_state()
        pinned = self._library().SCHEMAS
        if any(pinned.get(name) != shape for name, shape in state["schemas"].items()):
            return False
        return state["history_head"] >= snapshot_events

    def post_check(self, snapshot_id: str) -> bool:
        """No model call. Waits, up to `check_wait_seconds`, for the server to listen, the migrations to finish and a complete
        health read (every service reporting, the start events read); then the history must hold the snapshot's counts. A missing
        Web build or Python environment fails it at once."""
        manifest = json.loads((self.backup_parent() / snapshot_id / "manifest.json").read_text())
        events = int(manifest["counts"].get("events", 0))
        if not self.built():
            return False
        deadline = time.monotonic() + float(self.settings.get("check_wait_seconds", 600))
        while True:
            try:
                if self.healthy(self._get("/operations/status", 10.0), events):
                    return True
            except (OSError, ValueError, sqlite3.Error):
                pass
            if time.monotonic() > deadline:
                return False
            time.sleep(1.0)

    def remove_superseded(self) -> int:
        """The Lake table files an update left beside the new ones (`state<fingerprint>@6.db` in each store's folder): all but
        the newest by modification time, with their WAL and shared-memory files. The list is made afresh here, after the check
        has passed."""
        data = Path(self.profile["data"])
        removed = 0
        for folder in sorted(data.glob("lake/*/*")):
            if not folder.is_dir() or folder.is_symlink():
                continue
            files = sorted((p for p in folder.glob("state*@6.db") if p.is_file() and not p.is_symlink()), key=lambda p: p.stat().st_mtime)
            for old in files[:-1]:
                for companion in (old, old.with_name(old.name + "-wal"), old.with_name(old.name + "-shm"), old.with_name(old.name + "-journal")):
                    companion.unlink(missing_ok=True)
                removed += 1
        return removed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="ops")
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("command")
    parser.add_argument("arguments", nargs="*")
    args = parser.parse_args(argv)
    ops = Ops(args.state.resolve())
    name, rest = args.command, args.arguments
    if name == "snapshot":
        print(json.dumps(ops.snapshot()))
    elif name == "verify_snapshot":
        return 0 if ops.verify(rest[0], rest[1]) else 1
    elif name == "store_state":
        print(json.dumps(ops.store_state()))
    elif name == "snapshot_age":
        print(ops.age(rest[0]))
    elif name == "restore":
        print(ops.restore(rest[0], rest[1], "--allow-stale" in rest[2:]))
    elif name == "client_count":
        print(ops.clients())
    elif name == "processes":
        print(ops.processes())
    elif name == "post_check":
        return 0 if ops.post_check(rest[0]) else 1
    elif name == "remove_superseded":
        print(ops.remove_superseded())
    elif name in ("pause", "resume"):
        # The server and the worker read these markers (UpdatePause.ts, door.py): no upload, graph run or unit starts. Running
        # units end as on a requested stop when the agent is closed next.
        marker = ops.state / "intake-paused"   # outside every protected store: a file inside one would fail the backup
        marker.touch() if name == "pause" else marker.unlink(missing_ok=True)
    else:
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except SystemExit as stop:
        if isinstance(stop.code, str):
            print(stop.code, file=sys.stderr)
            sys.exit(1)
        raise
