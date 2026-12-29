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
import unicodedata
import http.client
import urllib.error
from xml.parsers.expat import ExpatError
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from itertools import zip_longest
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


def _plist(path) -> dict:
    """A plist as a dict; a file cut in the middle of a tag is a `ValueError`, which the callers handle."""
    import plistlib
    try:
        return plistlib.loads(Path(path).read_bytes())
    except ExpatError as error:
        raise ValueError("plist_unreadable") from error


def connect_ro(path: Path) -> sqlite3.Connection:
    """A normal read-only open: it reads through the WAL and the shared-memory file, so a store a server has open, or one that a
    killed server left with a WAL, is read as it is. `immutable=1` alone would skip the WAL and show a stale file."""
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


def keep_identity(failed: Path, returned: Path, workspaces: list) -> list:
    """After a failed update: which workspaces of the copy in the data folder `returned` stay the same history as in `failed`, the folder the
    newer version ran on.

    The server gives a history whose file was copied new backend IDs, and a browser that synced with the former ones then stops, with the
    change it still holds (apps/server/src/SyncHistory.ts, `layerChecked`; the row of `history_file` names the file). That is right when the
    newer version added something: a browser may have received it. When both files hold the same backend IDs and the same events, no browser
    can be ahead, so the row is made to name the returned file and the server keeps the IDs. It names the file, and is not only taken out,
    so that a copy made of it before a server opened it still gets new IDs. What cannot be read is not the same, and neither is a failed
    store whose own row names another file: it is itself a returned copy that waits for new IDs. It is here and not in `store_copy.py`
    because this file can stand beside a former one."""
    kept = []
    for workspace in workspaces:
        relative = Path("sync.sqlite") if workspace is None else Path("workspaces", workspace, "sync.sqlite")
        try:
            with closing(connect_ro(failed / relative)) as before, \
                    closing(sqlite3.connect((returned / relative).as_uri() + "?mode=rw", uri=True, timeout=30)) as after:
                named = before.execute("SELECT inode FROM history_file").fetchall()
                if named not in ([], [((failed / relative).stat().st_ino,)]):
                    continue
                if any(one != other for question in ("SELECT store_id, backend_id FROM stores ORDER BY store_id",
                                                     "SELECT store_id, seq_num, parent_seq_num, name, args, client_id, session_id FROM events ORDER BY store_id, seq_num")
                       for one, other in zip_longest(before.execute(question), after.execute(question))):
                    continue
                after.execute("INSERT INTO history_file (id, inode) VALUES (1, ?) ON CONFLICT (id) DO UPDATE SET inode = excluded.inode",
                              ((returned / relative).stat().st_ino,))
                after.commit()
                kept.append(workspace)
        except (OSError, sqlite3.Error):
            continue
    return kept


def _lsof(*arguments: str) -> subprocess.CompletedProcess:
    """`lsof` with names as they are: in the plain C locale, which launchd gives, it writes a Cyrillic letter as `\\xd0...`."""
    env = dict(os.environ, LC_ALL="en_US.UTF-8", PATH=os.environ.get("PATH", "") + ":/usr/sbin:/usr/bin:/bin")
    return subprocess.run(["lsof", "-nP", *arguments], capture_output=True, encoding="utf-8", errors="replace", check=False, timeout=120, env=env)


def _store_copy():
    """The copy and restore code of an ordinary install, which sits beside this file (SPEC-329)."""
    import importlib
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    return importlib.import_module("store_copy")


def _one_form(path) -> str:
    """For comparing only, as `store_copy.one_form`: a letter such as «й» is one character or two."""
    return unicodedata.normalize("NFC", str(path))


class Ops:
    def __init__(self, state: Path):
        self.state = state
        self.settings = _read(state / "ops.json") or {}
        self.clone = Path(self.settings["clone"])
        pointer = _read(state / "generation.json")
        if (state / "setup.json").exists() and not (isinstance(pointer, dict) and isinstance(pointer.get("roots"), dict)):
            pointer = {"generation": 0, "kind": "ordinary", "roots": {}}   # unreadable: no store is known, and a restore can still ask who is connected
        pointer = pointer or {"generation": 1, "profile": self.settings["profile"]}
        self.generation = int(pointer["generation"])
        # `ordinary`: an install without the protected profile (SPEC-329): its pointer names `{data, blob, graph}` and no KwizBackup runs.
        self.kind = pointer.get("kind", "protected")
        if self.kind == "ordinary":
            self.profile_path = None
            self.profile = {**pointer["roots"], "backups": []}
        else:
            self.profile_path = Path(pointer["profile"])
            self.profile = json.loads(self.profile_path.read_text())

    # -- the environment of a maintenance run ------------------------------------------------------------------------
    def _plist_environment(self) -> "dict | None":
        """`EnvironmentVariables` of the agent's plist, `{}` when it has none, None when the plist cannot be read."""
        pointer = _read(self.state / "agent.json") or _read(self.state / "launcher-config.json") or {}
        try:
            import plistlib
            values = _plist(pointer["plist"]).get("EnvironmentVariables", {})
            return {str(k): str(v) for k, v in values.items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def agent_environment(self) -> dict:
        """The environment the agent itself runs the server with: the `EnvironmentVariables` of the plist the launcher and the profile
        come from. The protected profile binds more than the three data roots (the Web root, the temporary folder), so a maintenance run
        starts from the whole of it and no variable can be missing; `agent.json` names the plist (written by the updater)."""
        return self._plist_environment() or {}

    def port(self) -> int:
        """The port of the server on an ordinary install: `PORT` of the agent's plist, 8100 when it has none; when the plist cannot be read
        or `PORT` is not a number from 1 to 65535, the one `setup` recorded, then 8100 (the same rule as `store_copy.agent_port`, which this
        file does not call: after an update that was rolled back this file can stand beside the former `store_copy.py`)."""
        def valid(value):
            text = "" if value is None else str(value)
            return int(text) if text.isascii() and text.isdigit() and 1 <= int(text) <= 65535 else None
        env = self._plist_environment()
        if env is not None and "PORT" not in env:
            return 8100
        if env is not None and valid(env["PORT"]):
            return valid(env["PORT"])
        return valid((_read(self.state / "setup.json") or {}).get("port")) or 8100

    def server_url(self) -> str:
        """Where the server answers: the protected profile's own `server_url` as it is; an ordinary install's from the plist, at each call."""
        if self.kind == "ordinary":
            return f"http://127.0.0.1:{self.port()}"
        return self.settings.get("server_url", "http://127.0.0.1:8100")

    def env(self, profile_path: Path | None = None) -> dict:
        profile_path = profile_path or self.profile_path
        profile = self.profile if profile_path is None else json.loads(profile_path.read_text())
        env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG") if k in os.environ}
        env.update(self.agent_environment())
        for name in ("KWIZ_CONVERSION", "KWIZ_READBACK", "PORT", "KWIZ_UPDATER_LOG"):
            env.pop(name, None)   # a maintenance run is the profile's offline mode, not a server
        if profile_path is not None:
            env["KWIZ_PROFILE"] = str(profile_path)
        env.update(DATA_DIR=profile["data"], BLOB_DIR=profile["blob"],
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
    def _context(self):
        return _store_copy().Context(self.state, self.clone)

    def _ordinary_state(self) -> dict:
        """The head of the history and the shape of each store file of the default workspace, read as they are (no program holds them)."""
        sc = _store_copy()
        names, schemas, head = sc.named_schemas(self.clone), {}, None
        data = Path(self.profile["data"])
        for name, path in (("sync.sqlite", data / "sync.sqlite"), ("graph.sqlite", Path(self.profile["graph"]) / "graph.sqlite"),
                           ("door.sqlite3", data / "mdfy-pipeline" / "door.sqlite3")):
            if path.exists() and name in names:
                db = connect_ro(path)
                try:
                    schemas[name] = sc.shape_of(db)
                    if name == "sync.sqlite":
                        head = db.execute("SELECT COALESCE(MAX(seq_num), 0) FROM events").fetchone()[0]
                finally:
                    db.close()
        return {"history_head": head, "schemas": schemas, "generation": self.generation}

    def store_state(self) -> dict:
        if self.kind == "ordinary":
            return self._ordinary_state()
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

    def _ordinary_snapshot(self) -> dict:
        """The update's copy: the same code, proof and record as `store backup` (SPEC-329, B4), taken with the app already closed."""
        sc = _store_copy()
        ctx = self._context()
        hooks = sc.Hooks(self.state, self.clone, self.port(), None)   # the update has closed the agent
        try:
            sc.prove_stopped(ctx.roots, hooks)
            record = sc.capture(ctx, hooks)
        except (sc.CopyError, sc.Refusal, OSError, sqlite3.Error) as error:
            raise SystemExit(": ".join(part for part in sc.reason_of(error) if part))   # for the log; the person reads `snapshot_failed`
        state = self._ordinary_state()
        digest = sc.sha256_file(Path(record["folder"]) / sc.COPY_FILE)
        return {"id": record["id"], "digest": digest, "counts": {"events": sum(record["history_heads"].values())},
                "history_head": state["history_head"], "schemas": state["schemas"], "generation": self.generation,
                "captured": record["finished"], "complete": record["complete"], "store": sc.store_mark(ctx.roots),
                "accepted_losses": not record["complete"] and sc.copy_serves_update(record, data_root=Path(record["folder"]) / "data")}

    def snapshot(self) -> dict:
        if self.kind == "ordinary":
            return self._ordinary_snapshot()
        record = self._backup("snapshot", str(self.settings.get("backup_index", 0)))
        state = self.store_state()
        return {"id": record["snapshot_id"], "digest": record["manifest_sha256"], "counts": record["counts"],
                "history_head": record["counts"].get("events", state["history_head"]), "schemas": state["schemas"],
                "generation": self.generation, "captured": record.get("captured")}

    def _copy_folder(self, snapshot_id: str) -> Path:
        return self._context().backups / snapshot_id

    def _manifest(self, snapshot_id: str, digest: str) -> dict:
        return self._library().receipt(self.backup_parent() / snapshot_id, digest)

    def _verified_update_copy(self, snapshot_id: str, digest: str, *, restoring: bool = False) -> dict:
        """A checksum covers the files we copied. The history may also name originals we never found: only those the person has accepted as lost."""
        sc = _store_copy()
        folder = self._copy_folder(snapshot_id)
        if not digest:
            raise sc.CopyError("copy_damaged", sc.COPY_FILE)
        record = sc.read_copy(folder, expected_digest=digest)
        if record.get("id") != snapshot_id:
            raise sc.CopyError("copy_damaged", sc.COPY_FILE)
        # Earlier updates saved the completeness flag only in the journal. When recovering such an update,
        # require the original digest and the full, clean inventory. New updates also require the flag on disk.
        if not sc.copy_serves_update(record, allow_legacy=restoring, data_root=folder / "data"):
            raise sc.CopyError("snapshot_incomplete")
        sc.verify_copy(folder, record)
        return record

    def verify(self, snapshot_id: str, digest: str) -> bool:
        if self.kind == "ordinary":
            sc = _store_copy()
            try:
                self._verified_update_copy(snapshot_id, digest)
                return True
            except (sc.CopyError, OSError):
                return False
        try:
            self._manifest(snapshot_id, digest)
            return True
        except BaseException:  # noqa: BLE001 - KwizBackup's own refusal is an exception of any kind
            return False

    def age(self, snapshot_id: str) -> float:
        if self.kind == "ordinary":
            finished = _store_copy().read_copy(self._copy_folder(snapshot_id))["finished"]
            return max(0.0, (datetime.now(timezone.utc) - datetime.fromisoformat(finished.replace("Z", "+00:00"))).total_seconds())
        manifest = json.loads((self.backup_parent() / snapshot_id / "manifest.json").read_text())
        captured = datetime.fromisoformat(manifest["captured"].replace("Z", "+00:00"))
        return max(0.0, (datetime.now(timezone.utc) - captured).total_seconds())

    # -- generations ---------------------------------------------------------------------------------------------------
    def _ordinary_restore(self, snapshot_id: str, digest: str) -> int:
        """Returns the copy made before the update into new folders beside the present ones, without comparing, and switches the pointer.
        There is no former store to go back to: the newer code has written in it (SPEC-329, B3). `left` names it for Status."""
        sc = _store_copy()
        ctx = self._context()
        folder = self._copy_folder(snapshot_id)
        record = self._verified_update_copy(snapshot_id, digest, restoring=True)
        generation, new = sc.new_roots_for(ctx.roots, ctx.next_generation(), None)
        if not sc.room_for_restore(record, new):
            raise SystemExit("insufficient_space")
        sc.restore_files(folder, record, new, {role: sc.store_file_content(ctx.install, role) for role in sc.ROLES})
        sc.rewrite_paths(new, record["roots"], record)
        keep_identity(Path(ctx.roots["data"]), Path(new["data"]), record.get("workspaces", [None]))
        sc.write_pointer(self.state, {"generation": generation, "kind": "ordinary", "roots": new, "install": ctx.install,
                                      "release": record.get("release"), "previous": None, "after_failed_update": True,
                                      "left": {"roots": ctx.roots, "why": "failed_update", "at": sc.utc_now()}})
        return generation

    def restore(self, snapshot_id: str, digest: str, allow_stale: bool) -> int:
        """Writes the snapshot into new empty roots of generation N+1 under a profile that differs only in the three roots,
        then switches the pointer. The old generation is left as it is."""
        # A failed attempt leaves its roots as they are (KwizBackup's rule): the next attempt takes the next number.
        if self.kind == "ordinary":
            return self._ordinary_restore(snapshot_id, digest)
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
        with urllib.request.urlopen(self.server_url() + path, timeout=timeout) as answer:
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
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            raise SystemExit("clients_unknown")

    def processes(self) -> int:
        """The programs of this install that are still running: those whose command line names the clone (the server's children), and the
        server itself (SPEC-329, D3). A program that merely has the clone as its working folder is not one of them: a Terminal left open
        there, or the very `lsof` that asks, which `MacPlatform` starts from the clone."""
        mine = {str(os.getpid()), str(os.getppid())}
        found = set()
        for form in ("NFC", "NFD"):      # a program names the clone as it was typed, or as macOS keeps it
            found |= set(subprocess.run(["pgrep", "-f", unicodedata.normalize(form, str(self.clone / "apps"))], capture_output=True, text=True, check=False).stdout.split())
        listed = [line.split(None, 1) for line in
                  subprocess.run(["ps", "-xwwo", "pid=,command="], capture_output=True, text=True, check=False).stdout.splitlines()]
        # The launcher is not the server: it also waits, with no server, for a disk that is away.
        launcher = _one_form("/" + self.state.name + "/launcher.py --state ")
        mine |= {item[0] for item in listed if len(item) == 2 and launcher in _one_form(item[1])}
        return len((found | self._server_processes(listed)) - mine)

    def _server_processes(self, listed: list) -> set:
        """The server: a program with the arguments the LaunchAgent gives it (`node apps/server/src/main.ts`, a relative path, so its command
        line does not name the clone) that runs from the clone. `listed`: `[pid, command line]` of the user's programs."""
        try:
            import plistlib
            pointer = _read(self.state / "agent.json") or _read(self.state / "launcher-config.json") or {}
            command = [str(a) for a in _plist(pointer["plist"])["ProgramArguments"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return set()
        launcher = _one_form(os.path.realpath(self.state / "launcher.py"))      # the plist may name the state folder through a link
        if "--" in command and launcher in [_one_form(os.path.realpath(part)) for part in command[:command.index("--")]]:
            command = command[command.index("--") + 1:]
        if len(command) < 2:
            return set()
        ending = _one_form(" " + " ".join(command[1:]))      # an interpreter may start itself again under another name: its arguments stay
        clone = _one_form(os.path.realpath(self.clone))
        return {item[0] for item in listed if len(item) == 2 and _one_form(item[1]).endswith(ending)
                and any((_one_form(os.path.realpath(path)) + "/").startswith(clone + "/") for path in self._working_folder(item[0]))}

    @staticmethod
    def _working_folder(pid: str) -> list:
        done = _lsof("-a", "-p", pid, "-d", "cwd", "-F", "n")
        return [line[1:] for line in done.stdout.splitlines() if line.startswith("n")]

    def open_files(self, roots: list) -> dict:
        """What the user's programs hold open under the roots, from one list (`lsof -nP -u <uid> -F`), and whether the list shows the
        files this program itself holds (SPEC-329, B1): a list that does not show them proves nothing. `holds` are the store files this
        process opens for the purpose; they are the only ones allowed. Gives `{ok, others: [{pid, command, path}]}`."""
        held = []
        for root in roots:
            path = Path(root) / "knowledge-os-store.json"
            if path.is_file():
                held.append((path, open(path, "rb")))
        try:
            done = _lsof("-u", str(os.getuid()), "-F", "pcn")
            seen_mine, others, pid, command = set(), [], None, None
            real = [_one_form(Path(r).resolve()) for r in roots if Path(r).exists()]
            for line in done.stdout.splitlines():
                if line.startswith("p"):
                    pid = line[1:]
                elif line.startswith("c"):
                    command = line[1:]
                elif line.startswith("n"):
                    name = _one_form(line[1:])      # lsof gives a name as macOS keeps it, the LaunchAgent as it was typed
                    if not any(name == r or name.startswith(r + "/") for r in real):
                        continue
                    if pid == str(os.getpid()) and name.endswith("/knowledge-os-store.json"):
                        seen_mine.add(name)
                    elif pid != str(os.getpid()):
                        others.append({"pid": pid, "command": command, "path": name})
            expected = {_one_form(path.resolve()) for path, _ in held}
            return {"ok": bool(expected) and expected <= seen_mine, "others": others}
        except subprocess.TimeoutExpired:
            return {"ok": False, "others": []}
        finally:
            for _, handle in held:
                handle.close()

    def built(self) -> bool:
        """What the install builds is there: the Web build, and the Python environment of every module that has a lock."""
        web = Path(self.settings.get("web_dir") or self.clone / "apps" / "web" / "dist")
        if not (web / "index.html").is_file():
            return False
        modules = [self.clone / "apps" / "mdfy-pipeline", *sorted(p.parent for p in (self.clone / "apps").glob("*/uv.lock"))]
        return all((module / ".venv" / "bin" / "python").exists() for module in modules)

    NOT_RUNNING = frozenset({"disabled", "pipeline_disabled", "not_configured", "model_not_configured"})
    # The graph gives the first reason only (`GraphRun.ts`): the pipeline, then a key that is waited for, then the settings and the data.
    KEY_WAITED = frozenset({"key_missing", "key_file_unsafe", "harness_key_missing"})
    BEHIND_A_KEY = frozenset({"key_by_variable", "egress_none", "harness_not_configured", "harness_key_by_variable", "harness_egress_none",
                              "harness_profile_refused", "spend_cap_invalid", "graph_not_set_up"})
    SETTINGS = BEHIND_A_KEY - {"graph_not_set_up"}       # of the models file and the LaunchAgent: no version of the app changes them

    @staticmethod
    def graph_well(service: dict, before: str | None, key_absent, set_up) -> bool:
        """The graph has no phase and no start count (SPEC-329, D1): it is well when it is idle or busy, or when it gives the reason it gave
        before the update (`graph_not_set_up`); stopped is not, and neither is a reason that is new. Two new ones are no fault of the version:
        a key that is really not to be had on this Mac (`key_absent(reason)`), and a setting or a graph not set up where the reason before,
        the pipeline or a key, hid what stood behind it. A graph whose file is there (`set_up()`) is not one that is not set up."""
        state, reason = service.get("state"), service.get("reason")
        if state in ("idle", "busy"):
            return True
        if state == "stopped" or reason is None:
            return False
        if reason in Ops.KEY_WAITED:
            return reason == before or key_absent(reason)
        if reason == before:
            return True
        return reason in Ops.BEHIND_A_KEY and (before == "pipeline_not_ready" or before in Ops.KEY_WAITED) and not (reason == "graph_not_set_up" and set_up())

    def _graph_file(self, workspace: str | None) -> Path:
        folder = Path(self.profile["graph"]) if workspace is None else Path(self.profile["data"]) / "workspaces" / workspace / "graph"
        return folder / "graph.sqlite"

    def healthy(self, status: dict, snapshot_events: int, graph_before: str | None = None, workspace: str | None = None) -> bool:
        """"Complete health" (SPEC-324, B5) is that every service reports and the start events are read: each service has either
        a phase or the code that says why it has none (disabled, not configured), and a service that has a phase is past
        starting and has its start count. The migrations are finished and the history holds the snapshot's."""
        services = status.get("services") or {}
        if not services:
            return False
        for name, service in services.items():
            phase, reason = service.get("phase"), service.get("reason")
            if reason in self.NOT_RUNNING or service.get("state") == "disabled":
                continue   # documented: the service is switched off or has nothing configured to run
            if name == "graph":
                if not Ops.graph_well(service, graph_before,
                                      lambda key: _store_copy().graph_key_absent(self.profile["data"], workspace, self.agent_environment(), key),
                                      lambda: self._graph_file(workspace).is_file()):
                    return False
                continue
            # Anything else must be `ready` with its start count read: a child that is down, starting, stopping or unknown fails.
            if phase != "ready" or not isinstance(service.get("starts"), int):
                return False
        state = self.store_state()
        pinned = _store_copy().named_schemas(self.clone) if self.kind == "ordinary" else self._library().SCHEMAS
        if any(pinned.get(name) != shape for name, shape in state["schemas"].items()):
            return False
        return state["history_head"] is not None and state["history_head"] >= snapshot_events

    def _statuses(self) -> dict:
        """The status answer of every workspace by its name (`-` is the default one)."""
        names = [None, *_store_copy().workspace_ids(self.profile["data"])]
        return {name or "-": self._get("/operations/status" if name is None else f"/w/{name}/operations/status", 10.0) for name in names}

    def graph_reasons(self) -> dict:
        """Before an update: why the graph of each workspace cannot run, if it cannot (B4). Waits a minute for a pipeline that is still
        starting, because the graph names that reason first."""
        deadline = time.monotonic() + 60
        while True:
            found = {name: ((answer.get("services") or {}).get("graph") or {}).get("reason") for name, answer in self._statuses().items()}
            if "pipeline_not_ready" not in found.values() or time.monotonic() > deadline:
                return found
            time.sleep(1.0)

    def _ordinary_healthy(self, heads: dict, graph_before: dict) -> bool:
        """The check for every workspace (SPEC-329, B4): each answers, its services are as `healthy` reads them (a model server or Docker
        that is down does not fail it, `stopped` does), the store files have the shapes the installed code names, and each history holds at
        least the copy's head."""
        sc = _store_copy()
        roots = self._context().roots
        if not all(self.healthy(answer, 0, graph_before.get(name), None if name == "-" else name) for name, answer in self._statuses().items()):
            return False
        if sc.schema_differences(roots, sc.named_schemas(self.clone), live=True):
            return False
        got = sc.history_counts(roots, [None if key == "-" else key for key in heads])
        return all(got.get(None if key == "-" else key, -1) >= number for key, number in heads.items())

    def post_check(self, snapshot_id: str, graph_before: dict | None = None) -> bool:
        """No model call. Waits, up to `check_wait_seconds`, for the server to listen, the migrations to finish and a complete
        health read (every service reporting, the start events read); then the history must hold the snapshot's counts. A missing
        Web build or Python environment fails it at once."""
        if self.kind == "ordinary":
            events, heads = 0, _store_copy().read_copy(self._copy_folder(snapshot_id)).get("history_heads", {})
        else:
            manifest = json.loads((self.backup_parent() / snapshot_id / "manifest.json").read_text())
            events = int(manifest["counts"].get("events", 0))
        if not self.built():
            return False
        deadline = time.monotonic() + float(self.settings.get("check_wait_seconds", 600))
        while True:
            try:
                if self.kind == "ordinary":
                    if self._ordinary_healthy(heads, graph_before or {}):
                        return True
                elif self.healthy(self._get("/operations/status", 10.0), events):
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
    parser.add_argument("--allow-stale", action="store_true")   # `restore`: declared, or the parser refuses it and no copy is returned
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
        print(ops.restore(rest[0], rest[1], args.allow_stale))
    elif name == "client_count":
        print(ops.clients())
    elif name == "processes":
        print(ops.processes())
    elif name == "open_files":
        print(json.dumps(ops.open_files(rest)))
    elif name == "post_check":
        return 0 if ops.post_check(rest[0], json.loads(rest[1]) if len(rest) > 1 else None) else 1
    elif name == "graph_reasons":
        print(json.dumps(ops.graph_reasons()))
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
