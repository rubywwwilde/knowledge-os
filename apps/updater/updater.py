"""The Knowledge OS updater (SPEC-324, B5). Standard library only.

A package is a folder with `manifest.json`, the code bundle named by the manifest and nothing else. The command
files copy this script into the state directory under the update ID and run that copy, so a half-checked-out clone
never runs the updater. Every state change is journalled atomically first; an "update incomplete" marker beside the
journal stops the launcher from starting half-installed code, and `recover` brings the install back.

All effects on the machine go through a `Platform`, so the state machine is tested with a stand-in and the macOS
implementation (`MacPlatform`) stays a thin layer over `git`, `launchctl`, `plutil` and `osascript`.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import urllib.parse
from xml.parsers.expat import ExpatError
import uuid
from dataclasses import dataclass, field
from pathlib import Path

STATES = ("received", "verified", "planned", "confirmed", "quiescing", "snapshot", "installing", "starting",
          "checking", "done", "rolling_back", "rolled_back", "rollback_failed", "abandoned")
TERMINAL = ("done", "rolled_back", "rollback_failed", "abandoned")
EARLY = ("received", "verified", "planned", "confirmed", "quiescing", "snapshot")
MARKER = "update-incomplete"
JOURNAL = "journal.json"
MANIFEST = "manifest.json"
DEFAULT_LOG = "~/Library/Logs/Knowledge OS/updater.log"
TOOLS = ("node", "pnpm", "uv")   # the programs that build a version
PLAN = "Update plan"             # the title of the window with it
USUAL_TOOL_FOLDERS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.local/bin")
NO_NETWORK = re.compile(r"\b(ENOTFOUND|EAI_AGAIN|ECONNREFUSED|ECONNRESET|ENETUNREACH|EHOSTUNREACH|ETIMEDOUT|performing the request)\b")   # as Node and Corepack say it
logger = logging.getLogger("kwiz.updater")


class Refused(Exception):
    """A package the updater will not apply; nothing was changed."""

    def __init__(self, reason: str, detail: str | None = None):
        super().__init__(reason)
        self.reason, self.detail = reason, detail


class StepFailed(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def configure_log(path: str | None = None, stream: bool = False) -> None:
    """One line per event: `time [IMP:n][function][BLOCK] key=value ...`; the path is a setting."""
    target = Path(os.path.expanduser(path or os.environ.get("KWIZ_UPDATER_LOG") or DEFAULT_LOG))
    target.parent.mkdir(parents=True, exist_ok=True)
    handler: logging.Handler = logging.FileHandler(target, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    handlers: list[logging.Handler] = [handler]
    if stream:
        handlers.append(logging.StreamHandler(sys.stderr))
    for item in handlers:
        item.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    logger.handlers = handlers
    logger.setLevel(logging.INFO)
    logger.propagate = False


def event(importance: int, function: str, block: str, update_id: str, **facts) -> None:
    details = " ".join(f"{key}={_value(value)}" for key, value in facts.items())
    logger.info("[IMP:%d][%s][%s] update=%s %s", importance, function, block, update_id, details)


def _value(value) -> str:
    text = str(value)
    return text if re.fullmatch(r"[A-Za-z0-9_.:/\-+]*", text) else json.dumps(text)


def unnamed(config: "Config", text: str) -> str:
    """`text` for the log, without the place of the copies (`store_copy.unnamed`)."""
    backups = (_read_json(config.state / "setup.json") or {}).get("backups")
    if not backups:
        return text
    import store_copy
    return store_copy.unnamed(text, backups)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def flush_to_device(path: Path) -> None:
    """A file, or what was renamed in a folder, is on the disk itself: what is done next relies on it, also after a power loss. On macOS
    `os.fsync` does not make a rename sure. As `store_copy.flush_folder`, which the kept copy of a protected install may not have."""
    fd = os.open(path, os.O_RDONLY)
    try:
        try:
            fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        except (AttributeError, OSError):
            os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_bytes(data)
    flush_to_device(temporary)
    os.replace(temporary, path)
    flush_to_device(path.parent)


@dataclass
class Config:
    """Where things are. `clone` is the installed repository; `state` holds the journal, the kept environment and the
    launcher; `plist` is the LaunchAgent's file (a test file in tests)."""

    clone: Path
    state: Path
    plist: Path | None = None
    label: str | None = None   # read from the plist's `Label` (the one the launcher and launchd use); this value is the override
    kept_paths: tuple[str, ...] = ("node_modules", "apps/web/dist", "apps/mdfy-pipeline/.venv", "apps/search/.venv",
                                   "apps/graph/.venv")
    # Directories the protected profile binds by identity (the Web root): their contents are replaced in place, so the directory
    # the profile recorded stays the same directory (see `keep_bound_directories`).
    bound_in_place: tuple[str, ...] = ("apps/web/dist",)
    # None: the documented steps (`default_install_commands`), worked out after the new commit is checked out.
    install_commands: tuple[tuple[str, ...], ...] | None = None
    snapshot_max_age_seconds: int = 86400
    client_poll_seconds: float = 1.0
    client_wait_seconds: float = 3600.0
    # False when the launcher runs the recovery: it never boots its own agent out or in, it starts the server itself.
    reload_agent: bool = True
    install_timeout_seconds: float = 3600.0
    command_timeout_seconds: float = 43200.0   # 12 h for a copy, the check and a restore (SPEC-329, B4)


class Platform:
    """Everything the updater does to the machine. Tests give a stand-in; `MacPlatform` is the real one."""

    def confirm(self, title: str, text: str) -> bool: raise NotImplementedError
    def accept_losses(self, title: str, text: str) -> bool: return False    # only a person can say to go on without lost files
    def notify(self, title: str, text: str) -> None: raise NotImplementedError
    def free_bytes(self, path: Path) -> int: raise NotImplementedError
    def reachable(self, url: str) -> bool: raise NotImplementedError
    def download(self, url: str, destination: Path) -> None: raise NotImplementedError
    def lint_plist(self, path: Path) -> bool: raise NotImplementedError
    def bootout(self) -> None: raise NotImplementedError
    def _label(self) -> str:
        if self.config.label:
            return self.config.label
        import plistlib
        try:
            label = read_plist(self.config.plist).get("Label")
        except (OSError, ValueError, AttributeError):
            label = None
        if not isinstance(label, str) or not label:
            raise StepFailed("launch_label_unknown")
        return label

    def bootstrap(self) -> "bool | None": raise NotImplementedError   # False: the agent could not be loaded
    def graph_reasons(self) -> dict: return {}   # an ordinary install: why the graph of each workspace cannot run, before an update
    def agent_arguments(self) -> list[str]: raise NotImplementedError
    def launcher_trial(self, launcher: Path, command: list[str]) -> bool: raise NotImplementedError
    def client_count(self) -> int: raise NotImplementedError
    def pause_work(self) -> None: raise NotImplementedError
    def resume_work(self) -> None: raise NotImplementedError
    def processes_gone(self) -> bool: raise NotImplementedError
    def snapshot(self) -> dict: raise NotImplementedError  # {"id", "digest", "counts", "history_head", "schemas", "generation"}
    def verify_snapshot(self, snapshot: dict) -> bool: raise NotImplementedError
    def store_state(self) -> dict: raise NotImplementedError  # {"history_head", "schemas"} read from the stores
    def restore_snapshot(self, snapshot: dict, allow_stale: bool) -> int: raise NotImplementedError  # returns the new generation
    def snapshot_age_seconds(self, snapshot: dict) -> float: raise NotImplementedError
    def missing_tools(self) -> dict: return {}   # of `TOOLS`, with the words for the person; a stand-in machine has nothing to look for
    def check_tools(self, package: Path, manifest: dict, update_id: str) -> None: pass   # refuses a version that they cannot build
    def run_install(self, commands: tuple[tuple[str, ...], ...], cwd: Path, env: dict | None = None) -> None: raise NotImplementedError
    def post_check(self, snapshot: dict) -> tuple[bool, str]: raise NotImplementedError
    def remove_superseded(self) -> int: raise NotImplementedError


class Git:
    """git on the installed clone. A Mac without git is `git_missing` for every step (`store_copy.git_program`)."""

    def __init__(self, clone: Path, env: dict | None = None):
        self.clone, self.env = clone, env

    def clear_stale_lock(self, update_id: str = "-", older_than: float = 30.0) -> bool:
        """An `index.lock` that a killed git left: removed when no git of this clone holds it any more (it is old enough)."""
        lock = self.clone / ".git" / "index.lock"
        try:
            age = time.time() - lock.stat().st_mtime
        except OSError:
            return False
        if age < older_than:
            return False
        try:
            lock.unlink()
        except OSError:
            return False
        event(9, "git", "GIT_LOCK_CLEARED", update_id, age_s=int(age))
        return True

    def run(self, *args: str) -> str:
        import store_copy
        program = store_copy.git_program()
        if program is None:
            raise StepFailed("git_missing")
        # Its index and HEAD are on the disk itself when it ends: by its own setting Apple's git hands them to the disk only.
        done = subprocess.run([program, "-c", "core.fsync=all", "-c", "core.fsyncMethod=fsync", "-C", str(self.clone), *args],
                              capture_output=True, text=True, check=False, env=self.env)
        if done.returncode != 0:
            raise StepFailed("git_" + (args[0] if args else "failed"))
        return done.stdout.strip()

    def head(self) -> str:
        return self.run("rev-parse", "HEAD")

    def has_commit(self, commit: str) -> bool:
        import store_copy
        try:
            return store_copy.ask_git(self.clone, "cat-file", "-e", commit, answers=(0, 1)).returncode == 0
        except store_copy.Refusal as error:
            raise StepFailed(error.reason) from None

    def contains(self, ancestor: str) -> bool:
        import store_copy
        try:
            return store_copy.contains_commit(self.clone, ancestor)
        except store_copy.Refusal as error:
            raise Refused(error.reason, error.detail) from None


class Journal:
    """The journal of one update, flushed atomically before each state change."""

    def __init__(self, config: Config, update_id: str):
        self.config = config
        self.update_id = update_id
        self.path = config.state / "updates" / update_id / JOURNAL
        self.marker = config.state / MARKER
        self.data: dict = {"update_id": update_id, "state": "received", "previous_commit": None, "snapshot": None,
                           "generation": None, "history": []}

    @classmethod
    def latest(cls, config: Config) -> "Journal | None":
        folder = config.state / "updates"
        if not folder.is_dir():
            return None
        found = sorted(folder.glob("*/" + JOURNAL), key=lambda p: p.stat().st_mtime_ns)
        if not found:
            return None
        journal = cls(config, found[-1].parent.name)
        journal.data = json.loads(found[-1].read_text())
        return journal

    @classmethod
    def open(cls, config: Config) -> "Journal | None":
        """The journal of the update the marker names: a recovery acts on it and on no other. Without one, the latest."""
        name = marked(config)
        if name and (config.state / "updates" / name / JOURNAL).is_file():
            journal = cls(config, name)
            journal.data = json.loads(journal.path.read_text())
            return journal
        return cls.latest(config)

    @property
    def state(self) -> str:
        return self.data["state"]

    def move(self, new: str, reason: str = "ok", **more) -> None:
        old = self.data["state"]
        self.data.update(more)
        self.data["history"].append([old, new, reason])
        self.data["state"] = new
        atomic_write(self.path, json.dumps(self.data, sort_keys=True).encode())
        if new == "quiescing":
            atomic_write(self.marker, self.update_id.encode())
        elif new in TERMINAL and new != "rollback_failed" and not self.data.get("resume_pending") and self.marker.exists():
            unfinished = [] if new == "done" else unfinished_keep(self.config, self.update_id)
            if unfinished:
                # A bound directory that is not back as it was must block the next start: the marker stays, the launcher refuses
                # to start the server, and the next recovery or "Status" finishes the restore.
                event(10, "journal", "KEEP_UNFINISHED", self.update_id, paths=",".join(unfinished))
            else:
                self.marker.unlink()
        importance = 10 if new in ("rollback_failed",) else 7
        event(importance, "journal", "UPDATE_STATE_CHANGED", self.update_id, old=old, new=new, reason=reason)

    def save(self, **more) -> None:
        self.data.update(more)
        atomic_write(self.path, json.dumps(self.data, sort_keys=True).encode())


def _ordinary(config: Config) -> bool:
    """An install that was set up without the protected profile (SPEC-329), also when its pointer cannot be read."""
    pointer = _read_json(config.state / "generation.json")
    return (config.state / "setup.json").exists() or isinstance(pointer, dict) and pointer.get("kind") == "ordinary"


def _store_there(config: Config) -> bool:
    """The launcher would start the server: the pointer can be read and its folders are there."""
    import store_copy
    ctx = store_copy.Context(config.state, config.clone)
    return ctx.pointer is not None and not store_copy.missing_store_files(ctx.install, ctx.roots)


def _disks_missing(config: Config, journal: Journal | None = None) -> list:
    """The store files that are away. `journal`: of the update that is recovered, which asks for the disk of the copies only when it needs it."""
    if not _ordinary(config):
        return []
    import store_copy
    return store_copy.disks_missing(config.state, journal.data if journal else None)


def _missing_histories(config: Config) -> list[str]:
    """An existing store must not start a server that could create a fresh catalogue in place of a lost one."""
    if not (config.state / "setup.json").is_file():
        return []
    import store_copy
    return store_copy.missing_active_histories(config.state, _read_json(config.state / "generation.json"))


def _ordinary_plan(config: Config) -> None:
    """What an update of an ordinary install needs before anything changes: a readable pointer, both disks, room for a copy and a second store."""
    import store_copy
    ctx = store_copy.Context(config.state, config.clone)
    if ctx.setup is None:
        raise Refused("not_set_up")
    if ctx.pointer is None:
        raise Refused("pointer_unreadable")
    away = _disks_missing(config)
    if away:
        copies = away[0] == str(ctx.backups / store_copy.STORE_FILE)
        raise Refused("backup_folder_missing", str(ctx.backups)) if copies else Refused("store_missing", away[0])
    missing = _missing_histories(config)
    if missing:
        raise Refused("history_missing", missing[0])
    try:
        room = store_copy.update_room(config.state)
    except (OSError, store_copy.CopyError) as error:
        raise Refused(store_copy.reason_of(error)[0])
    if room:
        raise Refused(room)


def _ask_about_losses(config: Config, platform: Platform, update_id: str) -> list:
    """The files of an ordinary install whose originals are lost now. Every one is named, in the Terminal and then in a file, before the question
    about those the person has not been told of yet, and without their word the update does not begin; a loss is never passed over in silence, and
    an accepted one does not shut the install out of updates."""
    import store_copy
    ctx = store_copy.Context(config.state, config.clone)
    listing = store_copy.losses_file(ctx)
    try:
        losses, accepted = store_copy.losses_now(config.state), store_copy.accepted_losses(config.state)
        still = {loss["original"] for loss in losses} & accepted.keys()
        if still != accepted.keys():
            store_copy.accept_losses(config.state, sorted(still))      # a file that came back and is lost again is a new loss
    except OSError as error:
        raise Refused(*store_copy.reason_of(error))
    if not losses:
        try:
            listing.unlink(missing_ok=True)
        except OSError as error:
            event(9, "run_update", "LOST_LIST_KEPT", update_id, reason=store_copy.reason_of(error)[0])
        return losses
    new = [loss for loss in losses if loss["original"] not in still]
    known = [loss for loss in losses if loss["original"] in still]
    say(store_copy.losses_list(new, known))
    try:
        store_copy.write_losses(ctx, new, known)
    except OSError as error:
        raise Refused(*store_copy.reason_of(error))
    say(f"This list is also in {listing}")
    if new:
        event(9, "run_update", "ORIGINALS_LOST", update_id, new=len(new), accepted=len(known))
        number = f"{len(new)} files" if len(new) > 1 else "1 file"
        text = (f"The app's own copies of {number} are lost:\n\n" + store_copy.losses_text(new)
                + f"\n\nThe whole list is in the file \"{listing.name}\" in the folder {config.state if listing.parent == config.state else 'of Update'}, and in the Terminal window."
                + "\n\nPress Stop first. " + store_copy.WAY_BACK + " Then start the update again."
                + "\n\nOnly if they cannot be brought back, go on without them: everything on the list stays lost.")
        if not platform.accept_losses("Lost files", text):
            raise Refused("originals_lost", store_copy.losses_text(new, "; ") + f" ({number}; every one is named in {listing})")
    return losses


# The launcher uses the store code beside it: they change together, that code first, and go back in the other order. So a cut leaves the
# newer store code beside the former launcher, which it still serves, and never the reverse.
LAUNCHER_FILES = ("store_copy.py", "launcher.py")


def swap_launcher(config: Config, source: Path, kept: str | None = None) -> bool:
    """Puts the launcher of `source` in place of the installed one: each file is written beside, flushed, then swapped in. `kept`: the old
    files stay under this ending, for a rollback. A launcher that runs meanwhile goes on with the code it has read."""
    changed = False
    for name in LAUNCHER_FILES:
        new, target = source / name, config.state / name
        if not new.is_file() or not (config.state / "launcher.py").is_file() or target.is_file() and new.read_bytes() == target.read_bytes():
            continue
        if kept and target.is_file():
            atomic_write(config.state / (name + kept), target.read_bytes())
        atomic_write(target, new.read_bytes())
        changed = True
    return changed


def _swap(target: Path, data: bytes, mode: int) -> None:
    atomic_write(target.with_name(target.name + ".new"), data)
    os.chmod(target.with_name(target.name + ".new"), mode)
    os.replace(target.with_name(target.name + ".new"), target)


def swap_commands(config: Config, source: Path, update_id: str) -> bool:
    """The files of the person's small folder (`Update`, `Status`, `store` and their programs) from the new version, with the launcher. The
    former ones stay with the update; `update.conf` and the folder for a new version are not touched."""
    setup = _read_json(config.state / "setup.json") or {}
    folder = Path(setup.get("commands") or config.state / "commands")
    if not _ordinary(config) or not folder.is_dir() or not (source / "store").is_file():
        return False
    import store_copy
    changed = False
    for name in store_copy.command_files(source):
        target, data = folder / name, (source / name).read_bytes()
        if target.is_file():
            if target.read_bytes() == data:
                continue
            atomic_write(config.state / "updates" / update_id / "former-commands" / name, target.read_bytes())
        _swap(target, data, 0o644 if name.endswith(".py") else 0o755)
        changed = True
    return changed


def refresh_launcher(config: Config, update_id: str) -> bool:
    """An accepted package refreshes the launcher and the commands together (SPEC-329, B4); the agent is closed at this point."""
    source = config.clone / "apps" / "updater"
    changed = swap_launcher(config, source, f".before-{update_id}")
    changed = swap_commands(config, source, update_id) or changed
    if changed:
        event(9, "run_update", "LAUNCHER_REFRESHED", update_id)
    return changed


def restore_launcher(config: Config, update_id: str) -> None:
    for name in reversed(LAUNCHER_FILES):
        kept = config.state / f"{name}.before-{update_id}"
        if kept.is_file():
            atomic_write(config.state / name, kept.read_bytes())
    former = config.state / "updates" / update_id / "former-commands"
    folder = Path((_read_json(config.state / "setup.json") or {}).get("commands") or config.state / "commands")
    if former.is_dir() and folder.is_dir():
        import store_copy
        for name in reversed(store_copy.command_files(former)):      # a copy that was cut (`.tmp`) is not among them, and was not swapped either
            _swap(folder / name, (former / name).read_bytes(), 0o644 if name.endswith(".py") else 0o755)


def unfinished_keep(config: Config, update_id: str) -> list[str]:
    """Bound directories whose keep or restore has not reached `restored` (see `restore_bound_directory`)."""
    found = []
    for relative in config.bound_in_place:
        state = _read_json(_keep_state(previous_env_dir(config, update_id), relative))
        if state is not None and state.get("phase") != "restored":
            found.append(relative)
    return found


def incomplete(config: Config) -> bool:
    return (config.state / MARKER).exists()


def marked(config: Config) -> str | None:
    """The one operation that is open: an update's ID, or `restore-<name>`."""
    try:
        return (config.state / MARKER).read_text().strip()
    except OSError:
        return None


LOCK = "updater.lock"


class UpdaterLock:
    """One updater or recovery at a time (SPEC-324, B5): an exclusive lock on a file of the state directory, held for the
    whole run. The operating system drops it when the process ends, so a killed updater never leaves it held. The file says
    which kind of run holds it, for the launcher: it starts the server beside a live update, and waits for a live recovery."""

    def __init__(self, state: Path):
        self.path = state / LOCK
        self.handle = None

    def acquire(self, kind: str) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+")
        for attempt in range(5):
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if attempt == 4:
                    handle.close()
                    return False
                time.sleep(0.1)   # the launcher looks at the lock by taking it for an instant
        handle.seek(0)
        handle.truncate()
        handle.write(json.dumps({"pid": os.getpid(), "kind": kind}))
        handle.flush()
        self.handle = handle
        return True

    def release(self) -> None:
        if self.handle is not None:
            self.handle.close()
            self.handle = None


def lock_info(state: Path) -> dict | None:
    """Who holds the lock: `{"pid", "kind"}`, or None when nobody does."""
    try:
        probe = open(state / LOCK, "a+")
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


# ---- the package ---------------------------------------------------------------------------------------------

REQUIRED = ("commit", "prerequisite", "bundle", "bundle_sha256", "schemas_before", "schemas_after", "migrations",
            "image_changes", "lock_changes", "rebuild_minutes", "risks", "space_bytes", "downloads")


def read_manifest(package: Path) -> dict:
    try:
        manifest = json.loads((package / MANIFEST).read_text())
    except (OSError, ValueError):
        raise Refused("manifest_unreadable")
    if not isinstance(manifest, dict) or any(key not in manifest for key in REQUIRED):
        raise Refused("manifest_incomplete")
    if not re.fullmatch(r"[0-9a-f]{40}", str(manifest["commit"])) or not re.fullmatch(r"[0-9a-f]{40}", str(manifest["prerequisite"])):
        raise Refused("manifest_commit_invalid")
    if "/" in str(manifest["bundle"]) or str(manifest["bundle"]).startswith("."):
        raise Refused("manifest_bundle_invalid")
    for item in manifest["downloads"]:
        if not isinstance(item, dict) or not str(item.get("url", "")).startswith(("https://", "http://127.0.0.1", "http://localhost")) \
                or not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
            raise Refused("manifest_download_invalid")
    return manifest


def verify_package(package: Path, config: Config, platform: Platform, update_id: str) -> dict:
    """Refuses before any change: a bad checksum, a missing prerequisite, an unreachable download, too little space."""
    manifest = read_manifest(package)
    bundle = package / manifest["bundle"]
    if not bundle.is_file() or sha256_file(bundle) != manifest["bundle_sha256"]:
        raise Refused("checksum_mismatch")
    if Git(config.clone).contains(manifest["commit"]):
        raise Refused("already_installed")     # the folder keeps its files: a second click must not put older code on newer data
    import store_copy
    if store_copy.git_program() is None:
        raise Refused("git_missing")           # the new code is put in place with it
    if not Git(config.clone).contains(manifest["prerequisite"]):
        raise Refused("prerequisite_missing")
    for download in manifest["downloads"]:
        if not platform.reachable(download["url"]):
            raise Refused("download_unreachable")
    needed = int(manifest["space_bytes"]) + sum(int(item.get("bytes", 0)) for item in manifest["downloads"])
    free = platform.free_bytes(config.state)
    if needed > free:
        raise Refused("insufficient_space")
    event(9, "verify_package", "PACKAGE_VERIFIED", update_id, commit=manifest["commit"][:12], needed=needed, free=free)
    return manifest


def fetch_downloads(manifest: dict, config: Config, platform: Platform, update_id: str) -> Path | None:
    """Fetches every download of the manifest into the state directory and checks its size and checksum; a failure refuses the
    update before any change. The folder is named to the install commands in `KWIZ_DOWNLOADS`."""
    if not manifest["downloads"]:
        return None
    folder = config.state / "downloads" / update_id
    folder.mkdir(parents=True, exist_ok=True)
    for number, item in enumerate(manifest["downloads"]):
        name = re.sub(r"[^A-Za-z0-9._-]", "_", Path(urllib.parse.urlparse(item["url"]).path).name) or f"download{number}"
        target = folder / f"{number}-{name}"
        partial = target.with_name(target.name + ".part")
        try:
            platform.download(item["url"], partial)
        except (OSError, subprocess.SubprocessError):
            partial.unlink(missing_ok=True)
            event(10, "fetch_downloads", "DOWNLOAD_FAILED", update_id, reason="fetch_failed")
            raise Refused("download_failed")
        if int(item.get("bytes", 0)) and partial.stat().st_size != int(item["bytes"]):
            partial.unlink(missing_ok=True)
            raise Refused("download_size_mismatch")
        if sha256_file(partial) != item["sha256"]:
            partial.unlink(missing_ok=True)
            event(10, "fetch_downloads", "DOWNLOAD_FAILED", update_id, reason="checksum_mismatch")
            raise Refused("download_checksum_mismatch")
        os.replace(partial, target)
    event(9, "fetch_downloads", "DOWNLOADS_VERIFIED", update_id, files=len(manifest["downloads"]))
    return folder


def default_install_commands(clone: Path) -> tuple[tuple[str, ...], ...]:
    """The documented steps of an update (docs/deployment.md): Node packages from the lock, the Web build, and the locked
    Python environment of every module that has a `uv.lock`."""
    commands: list[tuple[str, ...]] = [("pnpm", "install", "--frozen-lockfile"), ("pnpm", "build")]
    for lock in sorted((clone / "apps").glob("*/uv.lock")):
        commands.append(("uv", "sync", "--locked", "--project", str(lock.parent)))
    return tuple(commands)


def service_node(agent: dict) -> str | None:
    """The Node the app runs with: the first word after the launcher's `--`, or the first one where there is no launcher yet."""
    words = [str(word) for word in agent.get("ProgramArguments") or []]
    program = next(iter(words[words.index("--") + 1:] if "--" in words else words), "")
    return program if os.path.isabs(program) and os.path.basename(program) == "node" else None


def agent_settings(config: Config) -> dict:
    try:
        return read_plist(config.plist) if config.plist is not None else {}
    except (OSError, ValueError):
        return {}


def search_path(agent: dict) -> str:
    """This command's own PATH, the LaunchAgent's (the app finds `uv` by it, and no update changes it) and the usual places."""
    places = [os.environ.get("PATH", ""), (agent.get("EnvironmentVariables") or {}).get("PATH") or "", *map(os.path.expanduser, USUAL_TOOL_FOLDERS)]
    return ":".join(dict.fromkeys(folder for folder in ":".join(places).split(":") if os.path.isabs(folder)))


def is_program(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def tool_places(config: Config, first: dict | None = None, agent: dict | None = None) -> dict:
    """Where the programs of a build are, by name and best first: what the installation recorded (`first`, by default from `setup.json`), so
    that another set on the Mac is not taken instead; for Node then the one the app runs with; then what the search finds."""
    if first is None:
        first = (_read_json(config.state / "setup.json") or {}).get("tools") or {}
    if agent is None:
        agent = agent_settings(config)
    folders = search_path(agent).split(":")
    places = {name: (first.get(name), service_node(agent) if name == "node" else None, *(os.path.join(folder, name) for folder in folders)) for name in TOOLS}
    return {name: list(dict.fromkeys(place for place in known if place and is_program(place))) for name, known in places.items()}


def find_tools(config: Config, first: dict | None = None, agent: dict | None = None) -> dict:
    """The best place of each program, without those that are not there."""
    return {name: places[0] for name, places in tool_places(config, first, agent).items() if places}


def record_tools(config: Config, private: Path | None = None, agent: dict | None = None) -> dict:
    """What `setup.json` keeps, because a later update may run where no PATH names these programs: the `private` set of a one-file
    install, else the pnpm and uv found now. Node is then not kept: it is the app's own, which may change."""
    first = {name: str(private / name) for name in TOOLS} if private is not None else {}
    return {name: place for name, place in find_tools(config, first, agent).items() if private is not None or name != "node"}


def tools_after_setup(config: Config, platform: MacPlatform, recorded: dict) -> dict:
    """`setup` run again: the pnpm and uv of this terminal, or an earlier one where it has none. A recorded Node stays while it starts and suits
    the installed version; without one the app's own builds."""
    tools = {**recorded, **record_tools(config)}
    node = tools.get("node")
    if node and not (is_program(node) and platform.starts(node) and platform.suits(node, installed_wishes(config.clone))[0]):
        del tools["node"]
    return tools


def tool_wishes(package: str) -> dict:
    """What a version's `package.json` asks of the tools."""
    asked = json.loads(package)
    return {key: asked[key] for key in ("packageManager", "devEngines", "engines") if key in asked}


def installed_wishes(clone: Path) -> dict:
    try:
        return tool_wishes((clone / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refuse_tool(reason: str, name: str, update_id: str, shown: str | None = None, words: str = "") -> Refused:
    """The log gets the tool's name. What the person reads (`shown`) and the tool's own `words`, for the Terminal, can name folders."""
    event(10, "check_tools", "TOOL_REFUSED", update_id, reason=reason, tool=name)
    if words:
        say(words)
    return Refused(reason, shown or name)


def check_tools(package: Path, manifest: dict, config: Config, platform: MacPlatform, update_id: str) -> None:
    """The new version may ask for other versions of the tools. The tools judge that themselves, in a scratch folder and before anything
    stops: pnpm fetches the pnpm of `packageManager`, which then builds, and compares `engines`; uv compares its own version, reads the locks and
    looks for each module's Python among those it finds or can fetch. The bundle is read through an object folder of its own, so the clone stays
    as it is."""
    import store_copy
    say("Checking that this Mac can build the new version. Without a network this can take a few minutes.")
    broken = platform.broken_tools()
    if broken:
        fetched = [place for places in broken.values() for place in places if place in platform.unfetched]
        if all(platform.unfetched.intersection(places) for places in broken.values()):
            raise refuse_tool("tool_download", ", ".join(broken), update_id, ", ".join(fetched))
        raise refuse_tool("tool_broken", ", ".join(broken), update_id, ", ".join(place for places in broken.values() for place in places))
    with tempfile.TemporaryDirectory(prefix="kwiz-tools-") as scratch:
        objects, release = Path(scratch) / "objects", Path(scratch) / "release"
        objects.mkdir()
        release.mkdir()
        try:
            installed = config.clone / Git(config.clone).run("rev-parse", "--git-path", "objects")
            git = Git(config.clone, dict(os.environ, GIT_OBJECT_DIRECTORY=str(objects), GIT_ALTERNATE_OBJECT_DIRECTORIES=str(installed)))
            git.run("bundle", "unbundle", str((package / manifest["bundle"]).absolute()))
            names = git.run("ls-tree", "-r", "-z", "--name-only", manifest["commit"], "--", "package.json", "apps").split("\0")
            modules = sorted(name.rsplit("/", 1)[0] for name in names if re.fullmatch(r"apps/[^/]+/uv\.lock", name))
            for module in modules:
                (release / module).mkdir(parents=True)
                for name in ("pyproject.toml", "uv.lock"):
                    (release / module / name).write_text(git.run("show", f"{manifest['commit']}:{module}/{name}") + "\n", encoding="utf-8")
            wanted = tool_wishes(git.run("show", manifest["commit"] + ":package.json")) if "package.json" in names else {}
            (release / "package.json").write_text(json.dumps({"name": "tools", "private": True, **wanted}), encoding="utf-8")
        except (StepFailed, ValueError):
            raise Refused("manifest") from None
        except OSError:
            raise Refused("io_error") from None
        done, words = platform.run_tool(("pnpm", "--version"), release)
        if not done:
            raise refuse_tool("tool_download", str(wanted.get("packageManager") or "pnpm"), update_id, words=words)
        nodes = platform.nodes()
        for node in nodes:      # the last one runs the app; where another builds and does not suit, that one builds too
            done, words = platform.suits(node, wanted)
            if not done and node == nodes[-1]:
                raise refuse_tool("tool_unsuitable", "Node", update_id, words=words)
        for module in modules:
            done, words = platform.run_tool(("uv", "export", "--frozen", "--quiet", "--project", str(release / module)), release)
            if not done:
                raise refuse_tool("tool_unsuitable", "uv", update_id, words=words)
            try:
                python = store_copy.read_toml(release / module / "pyproject.toml").get("project", {}).get("requires-python")
            except (OSError, ValueError, AttributeError):
                python = None
            if isinstance(python, str) and not platform.knows_python(python):
                raise refuse_tool("tool_unsuitable", "uv", update_id, words=f"{module} of the new version needs Python {python}, which this uv does not know.")
    event(9, "check_tools", "TOOLS_READY", update_id, modules=len(modules))


def release_file(config: Config) -> Path:
    return config.state / "release.json"


def write_release(config: Config, commit: str | None, manifest_digest: str | None) -> None:
    """The release of this update. The launcher passes its digest to the server while the clone is still at this commit."""
    if commit is None:
        release_file(config).unlink(missing_ok=True)
        return
    atomic_write(release_file(config), json.dumps({"commit": commit, "manifest_digest": manifest_digest}).encode())


def plan_text(manifest: dict, free: int, search_minutes: int = 0) -> str:
    changed = [name for name, value in manifest["schemas_after"].items() if manifest["schemas_before"].get(name) != value]
    needed = int(manifest["space_bytes"]) + sum(int(item.get("bytes", 0)) for item in manifest["downloads"])
    lines = [
        "Update to " + manifest["commit"][:12],
        "Changes: " + (", ".join(manifest["lock_changes"] + manifest["image_changes"]) or "code only"),
        "Migrations: " + (", ".join(manifest["migrations"]) or "none") + (" (stores: " + ", ".join(changed) + ")" if changed else ""),
        "Downloads: " + (", ".join(item["url"] for item in manifest["downloads"]) or "none"),
        f"Space needed: {needed} bytes, free: {free} bytes",
        f"Expected downtime: about {int(manifest['rebuild_minutes']) + search_minutes} minutes, including the search rebuild",
        "Risks: " + ("; ".join(manifest["risks"]) or "none stated"),
    ]
    return "\n".join(lines)


def schema_changed(manifest: dict) -> bool:
    return manifest["schemas_before"] != manifest["schemas_after"]


# ---- the LaunchAgent: the one-time install step ------------------------------------------------------------------

def edit_plist(text: str, launcher_arguments: list[str]) -> str:
    """Changes `ProgramArguments` and `KeepAlive` and nothing else; every other byte stays."""
    arguments = "<key>ProgramArguments</key>\n  <array>\n" + "".join(f"    <string>{_xml(a)}</string>\n" for a in launcher_arguments) + "  </array>"
    keep = "<key>KeepAlive</key>\n  <dict>\n    <key>SuccessfulExit</key>\n    <false/>\n  </dict>"
    new, count = re.subn(r"<key>ProgramArguments</key>\s*<array>.*?</array>", lambda _: arguments, text, count=1, flags=re.S)
    if count != 1:
        raise StepFailed("plist_arguments_missing")
    replaced, count = re.subn(r"<key>KeepAlive</key>\s*(<true/>|<false/>|<dict>.*?</dict>)", lambda _: keep, new, count=1, flags=re.S)
    if count == 0:
        replaced = new.replace("</dict>\n</plist>", f"  {keep}\n</dict>\n</plist>", 1)
        if replaced == new:
            raise StepFailed("plist_keepalive_missing")
    return replaced


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


OPS_COMMANDS = ("snapshot", "verify_snapshot", "store_state", "snapshot_age", "restore", "client_count", "processes",
                "post_check", "remove_superseded", "pause", "resume", "open_files", "graph_reasons")


def _name_commands(config: Config, ops: Path) -> None:
    commands = {name: [sys.executable, str(ops), "--state", str(config.state), name] for name in OPS_COMMANDS}
    atomic_write(config.state / "commands.json", json.dumps(commands, indent=2).encode())


def write_commands(config: Config) -> None:
    """Installs `ops.py` beside the launcher and writes `commands.json`, which `MacPlatform` runs. The settings the commands
    need (`ops.json`) are the installer's; they are kept if they are already there. An updater that runs from its kept copy names the
    `ops.py` of that copy, which has its own store code: a rollback changes the store code beside the launcher before it returns the store."""
    if config.plist is not None:
        (config.state / "agent.json").write_text(json.dumps({"plist": str(config.plist)}))   # ops.py reads the agent's environment from it
    ops, beside = config.state / "ops.py", Path(__file__).resolve().parent
    if not (beside / "ops.py").exists() and not ops.exists():
        return   # nothing to refresh from: the commands of the last install stay
    for name in ("store_copy.py", "ops.py"):   # ops.py reads an ordinary install's copies with the first, which therefore comes first
        if (beside / name).exists() and beside != config.state.resolve():
            atomic_write(config.state / name, (beside / name).read_bytes())
    kept = beside.parent == (config.state / "updates").resolve() and (beside / "ops.py").exists()
    _name_commands(config, beside / "ops.py" if kept else ops)


def one_form(path) -> str:
    """For comparing only: a letter such as «й» has two forms, and a path may go through a link."""
    return unicodedata.normalize("NFC", os.path.realpath(path))


def started_command(config: Config, arguments: list[str]) -> list[str]:
    """What an agent with these arguments starts in the end: the command after its launcher, all of them where it calls none."""
    calls = [number for number, part in enumerate(arguments) if one_form(part) == one_form(config.state / "launcher.py")]
    return arguments[arguments.index("--", calls[-1]) + 1:] if calls and "--" in arguments[calls[-1]:] else arguments


def launcher_needed(config: Config) -> bool:
    return config.plist is not None and not (config.state / "launcher-installed").exists()


def set_up_launcher(config: Config, platform: Platform) -> None:
    """`setup`: the one-time step, or, where an earlier updater has done it, the present launcher in place of the old one. A LaunchAgent that
    was written anew by hand and no longer calls the launcher gets the step again."""
    import plistlib
    flag = config.state / "launcher-installed"
    called = [one_form(str(part)) for part in read_plist(config.plist).get("ProgramArguments", [])]
    if flag.exists() and one_form(config.state / "launcher.py") not in called:
        flag.unlink()
    if launcher_needed(config):
        install_launcher(config, platform, "setup", confirmed=True)
        return
    write_commands(config)
    (config.state / "launcher-config.json").write_text(json.dumps({"clone": str(config.clone), "plist": str(config.plist)}))
    swap_launcher(config, Path(__file__).resolve().parent)


def confirm_launcher(config: Config, platform: Platform) -> bool:
    """The one-time step's question, asked with the plan, before anything stops. True when the step is to be done."""
    if not launcher_needed(config):
        return False
    if not platform.confirm("Update", "This update changes how the app is started: a launcher, and a restart only after a crash. Continue?"):
        raise Refused("launch_change_declined")
    return True


def install_launcher(config: Config, platform: Platform, update_id: str, confirmed: bool = False, quiesced: bool = False) -> bool:
    """The one-time step: a fixed launcher in the state directory, `KeepAlive` on a failed exit only, a reload. It is
    completed and verified before `installing`; on failure the old plist is restored and the update is refused.
    `quiesced`: the update has already closed the app (the tab gate has passed), so the step never restarts it: the
    agent stays down and the update's own start loads the new plist."""
    flag = config.state / "launcher-installed"
    if not launcher_needed(config):
        return False
    if not confirmed and not confirm_launcher(config, platform):
        return False
    launcher = config.state / "launcher.py"
    for name in LAUNCHER_FILES:     # both before the trial: the launcher starts with the store code beside it
        source = Path(__file__).with_name(name)
        if name == "launcher.py" or source.exists():     # a protected install's kept copy may have no store code: its launcher asks for none
            atomic_write(config.state / name, source.read_bytes())
    present = old = config.plist.read_bytes()
    kept = config.plist.with_name(config.plist.name + ".before-launcher")
    written = [str(part) for part in read_plist(config.plist).get("ProgramArguments", [])]
    if started_command(config, written) == written:
        kept.write_bytes(old)
    elif kept.is_file():
        # A step that was cut has put the launcher in already. The start of before is what it kept; the rest is the person's present file.
        former, back = kept.read_text(encoding="utf-8"), present.decode()
        for value in (r"<key>ProgramArguments</key>\s*<array>.*?</array>", r"[ \t]*<key>KeepAlive</key>\s*(?:<true/>|<false/>|<dict>.*?</dict>)\n?"):
            found = re.search(value, former, re.S)
            back = re.sub(value, lambda _: found[0] if found else "", back, count=1, flags=re.S)
        old = back.encode()
    original = started_command(config, platform.agent_arguments())
    new_arguments = [sys.executable, str(launcher), "--state", str(config.state), "--"] + original
    # Before the first start: the launcher learns from it where the code is, and so which release runs.
    (config.state / "launcher-config.json").write_text(json.dumps({"clone": str(config.clone), "plist": str(config.plist)}))
    try:
        config.plist.write_text(edit_plist(present.decode(), new_arguments))
        if not platform.lint_plist(config.plist):
            raise StepFailed("plist_lint_failed")
        platform.bootout()
        # The launcher starts the old code once and stops it (the agent is down, so the port is free), then the agent is loaded.
        if not platform.launcher_trial(launcher, original):
            raise StepFailed("launcher_trial_failed")
        if not quiesced:
            platform.bootstrap()
            if unicodedata.normalize("NFC", str(launcher)) not in unicodedata.normalize("NFC", " ".join(platform.agent_arguments())):
                raise StepFailed("launch_arguments_not_loaded")
    except (StepFailed, OSError, subprocess.SubprocessError) as error:
        config.plist.write_bytes(old)
        try:
            platform.bootout()
            platform.bootstrap()
        except Exception:  # noqa: BLE001 - the restore is already the best effort
            pass
        event(10, "install_launcher", "LAUNCH_CONFIG_FAILED", update_id, reason=getattr(error, "reason", "os_error"))
        raise Refused("launch_config_failed")
    write_commands(config)
    flag.write_text(update_id)
    event(9, "install_launcher", "LAUNCH_CONFIG_UPDATED", update_id, keys="KeepAlive,ProgramArguments")
    return True


# ---- the update ---------------------------------------------------------------------------------------------------

def previous_env_dir(config: Config, update_id: str) -> Path:
    return config.state / "previous-env" / update_id


def stash_environment(config: Config, update_id: str) -> int:
    target = previous_env_dir(config, update_id)
    moved = 0
    for relative in config.kept_paths:
        source = config.clone / relative
        if source.exists():
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
            moved += 1
    return moved


def _directory_id(path: Path) -> list:
    """Kept over a restart, and macOS numbers its disks anew at each start: the disk's number is no part of it."""
    stat = path.stat()
    return [stat.st_ino, getattr(stat, "st_birthtime", 0)]


def _keep_state(target: Path, relative: str) -> Path:
    return target / (relative + ".keep.json")


def _write_keep(target: Path, relative: str, **fields) -> None:
    atomic_write(_keep_state(target, relative), json.dumps(fields).encode())


def _manifest(directory: Path) -> dict:
    """Every file of a directory by relative name: size and content digest. What `restored` must find again."""
    found = {}
    for path in sorted(directory.rglob("*")):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            found[relative] = ["link", os.readlink(path)]
        elif path.is_file():
            found[relative] = ["file", path.stat().st_size, sha256_file(path)]
        elif path.is_dir():
            found[relative] = ["dir"]
    return found


def _move_entries(source: Path, destination: Path) -> None:
    """Moves each entry of `source` into `destination`, one rename each: a repeated run moves only what is left."""
    for entry in sorted(source.iterdir()):
        os.replace(entry, destination / entry.name)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    elif path.exists() or path.is_symlink():
        path.unlink()


def check_same_device(config: Config) -> None:
    """The stash and the bound directories must be on one device, or the renames that keep the recorded directory fail half-way.
    Refused before anything moves."""
    for relative in config.bound_in_place:
        live = config.clone / relative
        if live.exists():
            probe = config.state
            probe.mkdir(parents=True, exist_ok=True)
            if os.stat(live).st_dev != os.stat(probe).st_dev:
                raise Refused("stash_on_another_device")


def keep_bound_directories(config: Config, update_id: str) -> int:
    """After the build. The protected profile binds the Web root by directory identity, and the build deletes and recreates it.
    The directory the profile recorded is in the stash (it was moved there by a rename, so its identity is intact). The recorded
    directory is never deleted or replaced: the old entries move out into the stash, the directory goes back in place by one
    rename, and the new build's entries move in. Every move is one rename and the phase is recorded first in
    `<rel>.keep.json` (with the directory's identity), so a recovery after a kill at any point converges (`restore_bound_directory`).
    The logged step is `BOUND_DIRECTORY_KEPT`; the binding check is untouched and nothing is re-recorded."""
    target = previous_env_dir(config, update_id)
    kept = 0
    for relative in config.bound_in_place:
        stashed, live = target / relative, config.clone / relative
        built, old = target / (relative + ".built"), target / (relative + ".old")
        if not stashed.is_dir():
            continue
        manifest = _manifest(stashed)                    # what the old build is: recorded before any move
        _write_keep(target, relative, phase="aside", id=_directory_id(stashed), update=update_id, manifest=manifest)
        if live.is_dir():
            os.replace(live, built)                 # the build's directory, out of the way whole
        old.mkdir(parents=True, exist_ok=True)
        _move_entries(stashed, old)                      # the recorded directory is now empty
        os.replace(stashed, live)                   # and back in place: one rename
        _write_keep(target, relative, phase="filling", id=_directory_id(live), update=update_id, manifest=manifest)
        if built.is_dir():
            _move_entries(built, live)
            built.rmdir()
        _write_keep(target, relative, phase="kept", id=_directory_id(live), update=update_id, manifest=manifest)
        kept += 1
        event(9, "install", "BOUND_DIRECTORY_KEPT", update_id, path=relative)
    return kept


def _quarantine_extras(target: Path, relative: str, live: Path, manifest: dict, update_id: str) -> int:
    """Whatever the restored folder holds that the old build did not (a `.DS_Store` of the Finder, a leftover of the new build) moves
    to `<rel>.quarantine` beside the stash, with its relative path, and is logged. No name is ignored: the manifest decides."""
    known = set(manifest)
    parents = {"/".join(name.split("/")[:i]) for name in manifest for i in range(1, len(name.split("/")))}
    # One folder per run: a repeated restore never meets, overwrites or merges into an earlier quarantine.
    quarantine = target / (relative + ".quarantine") / f"{time.strftime('%Y%m%dT%H%M%S', time.gmtime())}-{uuid.uuid4().hex[:8]}"
    moved = 0
    for directory, names, files in os.walk(live):
        base = Path(directory)
        for name in list(names) + files:
            path = base / name
            rel = path.relative_to(live).as_posix()
            if rel in known or rel in parents:
                continue
            destination = quarantine / rel
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, destination)
            moved += 1
            event(9, "restore", "ENTRY_QUARANTINED", update_id, path=rel)
            if name in names:
                names.remove(name)   # a moved folder is not walked into
    return moved


def restore_bound_directory(config: Config, update_id: str, relative: str) -> bool:
    """Back to the old build in the recorded directory, from any point a kill can leave a keep or an earlier restore at. Returns
    False when no keep was started (the plain rename restore applies). Safe to run again: a phase is written before the
    step that must not be repeated (the emptying of the live directory stops once the refill begins)."""
    target = previous_env_dir(config, update_id)
    path = _keep_state(target, relative)
    if not path.exists():
        return False
    state = json.loads(path.read_text())
    phase, recorded, manifest = state["phase"], state["id"], state.get("manifest")
    stashed, live = target / relative, config.clone / relative
    built, old = target / (relative + ".built"), target / (relative + ".old")
    if phase == "restored":
        return True
    if phase == "aside":
        if stashed.is_dir():                             # the recorded directory has not gone back yet
            _remove(live)                                # whatever the build left there is another directory
            if old.is_dir():
                _move_entries(old, stashed)
                old.rmdir()
            os.replace(stashed, live)
        else:                                            # it went back by rename; the phase note was not written
            if old.is_dir():
                _move_entries(old, live)
                old.rmdir()
        _remove(built)
    else:
        if phase != "refilling":                         # "filling", "kept", "emptying": the live directory holds only new entries
            _write_keep(target, relative, phase="emptying", id=recorded, update=update_id, manifest=manifest)
            for entry in sorted(live.iterdir()):
                _remove(entry)
            _remove(built)
            _write_keep(target, relative, phase="refilling", id=recorded, update=update_id, manifest=manifest)
        if old.is_dir():
            _move_entries(old, live)
            old.rmdir()
    if _directory_id(live) != recorded[-2:]:             # an earlier updater wrote the disk's number before these two
        raise StepFailed("bound_directory_identity_changed")
    if manifest is not None:
        _quarantine_extras(target, relative, live, manifest, update_id)
    if manifest is not None and _manifest(live) != manifest:
        # The folder is not the old build (entries missing, moved by hand, or changed): it stays unfinished and blocks the start.
        raise StepFailed("bound_directory_incomplete")
    _write_keep(target, relative, phase="restored", id=recorded, update=update_id, manifest=manifest)
    return True


def restore_environment(config: Config, update_id: str) -> int:
    target = previous_env_dir(config, update_id)
    moved = 0
    for relative in config.kept_paths:
        if relative in config.bound_in_place and restore_bound_directory(config, update_id, relative):
            moved += 1
            continue
        source = target / relative
        if source.exists():
            destination = config.clone / relative
            if destination.exists():
                shutil.rmtree(destination) if destination.is_dir() else destination.unlink()
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
            moved += 1
    return moved


CLIENTS_UNKNOWN_WAIT_S = 120.0   # an ordinary install: how long a server may take to start before its clients can be counted


def wait_for_clients(config: Config, platform: Platform, update_id: str, waits=None) -> None:
    """Waits until no browser tab is open. `waits` (a `store_copy.Waits`) says what the wait waits for, and again every 30 seconds.
    The notice on the screen comes at once, when the number of tabs changes, and every 30 seconds, not at every look."""
    try:
        from store_copy import WAIT_NOTE_EVERY_S as note_every_s
    except ImportError:          # not every install has that file beside this one (see `plain`)
        note_every_s = 30.0
    waited, unknown_since = 0.0, None
    noted: tuple | None = None   # the last notice: `(tabs, when)`
    current = None   # the wait that is being said now: `(Wait, what)`

    def watch(what: str | None = None, limit: float = 0.0) -> None:
        nonlocal current
        if waits is None:
            return
        if current is not None and current.what != what:
            current.__exit__(None, None, None)
            current = None
        if what and current is None:
            current = waits.wait(what, limit, port=True).__enter__()
        if current is not None:
            current.tick()
    try:
        while True:
            try:
                count = platform.client_count()
            except StepFailed as failure:
                # Straight after a copy the server is still starting: its answer is waited for, never guessed.
                unknown_since = unknown_since or time.monotonic()
                if failure.reason != "clients_unknown" or not _ordinary(config) or time.monotonic() - unknown_since > CLIENTS_UNKNOWN_WAIT_S:
                    if current is not None:
                        current.outcome = "timeout" if failure.reason == "clients_unknown" else "failed"
                    raise
                watch("the app to say how many browser tabs are open", CLIENTS_UNKNOWN_WAIT_S)
                time.sleep(1.0)
                continue
            if count == 0:
                event(9, "wait_for_clients", "CLIENTS_CLOSED", update_id, waited_s=int(waited))
                return
            if noted is None or noted[0] != count or time.monotonic() - noted[1] >= note_every_s:
                noted = (count, time.monotonic())
                platform.notify("Update", f"Close every Knowledge OS tab to go on. Open now: {count}")
            if waited >= config.client_wait_seconds:
                if current is not None:
                    current.outcome = "timeout"
                raise StepFailed("clients_still_open")
            watch("every browser tab of the app to be closed", config.client_wait_seconds)
            time.sleep(config.client_poll_seconds)
            waited += config.client_poll_seconds
    finally:
        if current is not None:
            current.__exit__(*sys.exc_info())


def _require_snapshot_receipt(snapshot: dict, *, restoring: bool = False) -> None:
    """Old journals may lack the flag. Only the restore command can validate those against the persisted inventory. A copy that is short only
    of accepted losses is not complete, and serves (`store_copy.copy_serves_update`)."""
    if not isinstance(snapshot, dict) or snapshot.get("complete", restoring) is not True and snapshot.get("accepted_losses") is not True:
        raise StepFailed("snapshot_incomplete")
    if not all(isinstance(snapshot.get(key), str) and snapshot[key] for key in ("id", "digest")):
        raise StepFailed("snapshot_unverified")


def run_update(package: Path, config: Config, platform: Platform, update_id: str | None = None, last_look=None) -> str:
    """Returns the last state. A refusal raises `Refused` before any change; the other ends are states. `last_look`, of an update that nobody
    waits for: what keeps the app from being closed, or None. It is asked in place of the wait for open pages, right before the app is closed and
    with the intake paused already, so that nothing can begin after it."""
    update_id = update_id or str(uuid.uuid4())
    journal = Journal(config, update_id)
    git = Git(config.clone)
    event(6, "run_update", "UPDATER_STARTED", update_id, package=package.name)
    try:
        try:
            # Only the update that paused intake may reopen it. The updater lock excludes other commands.
            if (config.state / "intake-paused").exists():
                raise Refused("intake_paused")
            manifest = verify_package(package, config, platform, update_id)
            check_same_device(config)
            free = platform.free_bytes(config.state)
            text = plan_text(manifest, free)
            losses = []
            if _ordinary(config):
                _ordinary_plan(config)
                losses = _ask_about_losses(config, platform, update_id)
                if losses:
                    import store_copy
                    text += f"\nGoes on without the lost files in \"{store_copy.LOST_LIST}\", {len(losses)} in all:\n" + store_copy.losses_text(losses)
            missing = platform.missing_tools() if config.install_commands is None else {}
            if missing:
                raise refuse_tool("tool_missing", ", ".join(missing), update_id, ", ".join(missing.values()))
            event(9, "run_update", "PLAN_READY", update_id, migrations=len(manifest["migrations"]),
                  schema_change=schema_changed(manifest), downloads=len(manifest["downloads"]))
            if not platform.confirm(PLAN, text):
                raise Refused("declined")
            event(9, "run_update", "UPDATE_CONFIRMED", update_id)
            if losses:
                store_copy.accept_losses(config.state, sorted({loss["original"] for loss in losses}))
                try:
                    store_copy.write_losses(store_copy.Context(config.state, config.clone), [], losses)      # the list says it from now on
                except OSError as error:
                    event(9, "run_update", "LOST_LIST_KEPT", update_id, reason=store_copy.reason_of(error)[0])
            launcher_wanted = confirm_launcher(config, platform)
            if config.install_commands is None:
                platform.check_tools(package, manifest, update_id)
            downloads = fetch_downloads(manifest, config, platform, update_id)
        except Refused as refusal:
            event(9, "run_update", "PACKAGE_REFUSED", update_id, reason=refusal.reason)
            raise
        for name in ("verified", "planned", "confirmed"):
            journal.move(name, commit=manifest["commit"])       # which version this was, for the page (AppUpdate.ts). `checkout` comes later and is for the way back
        journal.save(previous_commit=git.head(), previous_release=_read_json(release_file(config)))
        graph_before = platform.graph_reasons() if _ordinary(config) else {}
        for program in journal.path.parent.glob("*.py"):
            flush_to_device(program)         # the command file has only copied them, and a recovery after a cut runs from them
        journal.move("quiescing")
        try:
            if last_look is None:
                wait_for_clients(config, platform, update_id)
            platform.pause_work()
            begun = last_look() if last_look else None
            if begun:
                raise StepFailed(begun)
            platform.bootout()
            deadline = time.monotonic() + 60
            while not platform.processes_gone():
                if time.monotonic() > deadline:
                    raise StepFailed("processes_remain")
                time.sleep(0.1)
        except StepFailed as failure:
            return _abandon(journal, platform, failure.reason)
        except subprocess.SubprocessError:
            return _abandon(journal, platform, "quiesce_failed")
        if launcher_wanted:
            try:
                install_launcher(config, platform, update_id, confirmed=True, quiesced=True)
            except Refused as refusal:
                return _abandon(journal, platform, refusal.reason)
        journal.move("snapshot")
        try:
            if _missing_histories(config):
                raise StepFailed("history_missing")
            snapshot = platform.snapshot()
            if _ordinary(config):
                _require_snapshot_receipt(snapshot)
            if not platform.verify_snapshot(snapshot):
                raise StepFailed("snapshot_unverified")
        except StepFailed as failure:
            reason = "history_missing" if _missing_histories(config) else failure.reason
            event(10, "run_update", "SNAPSHOT_FAILED", update_id, reason=reason)
            journal.save(outcome="snapshot_failed", snapshot_reason=reason, resume_pending=True)
            _resume_intake(journal, platform)
            if reason != "history_missing":
                platform.bootstrap()
            return "snapshot"
        event(9, "run_update", "SNAPSHOT_FINISHED", update_id, snapshot=snapshot["id"])
        if graph_before:
            snapshot = {**snapshot, "graph_before": graph_before}
        journal.save(snapshot=snapshot, generation=snapshot.get("generation"))
        journal.move("installing")
        try:
            stash_environment(config, update_id)
            git.clear_stale_lock(update_id)
            git.run("fetch", str(package / manifest["bundle"]), "+refs/heads/*:refs/kwiz-update/*")
            if not git.has_commit(manifest["commit"]):
                raise StepFailed("bundle_lacks_commit")
            if not git.run("status", "--porcelain", "--untracked-files=no"):
                journal.save(checkout=manifest["commit"])           # for `return_code`; without it what a person has changed there stays
            try:
                git.run("checkout", "--detach", manifest["commit"])
            except StepFailed:
                journal.save(checkout=None)             # git has refused and changed nothing
                raise
            write_release(config, manifest["commit"], sha256_file(package / MANIFEST))
            refresh_launcher(config, update_id)
            commands = config.install_commands if config.install_commands is not None else default_install_commands(config.clone)
            platform.run_install(commands, config.clone, {"KWIZ_DOWNLOADS": str(downloads)} if downloads else None)
            keep_bound_directories(config, update_id)
            journal.move("starting")
            platform.bootstrap()
            journal.move("checking")
            ok, reason = platform.post_check(snapshot)
            event(9 if ok else 10, "run_update", "UPDATE_CHECK_FINISHED", update_id, outcome="pass" if ok else "fail", reason=reason)
            if not ok:
                raise StepFailed(reason)
        except (StepFailed, OSError, ValueError, KeyError, subprocess.SubprocessError) as failure:
            return rollback(config, platform, journal, getattr(failure, "reason", "os_error"))
        if _ordinary(config) and (config.clone / "apps" / "updater" / "ops.py").is_file():
            atomic_write(config.state / "ops.py", (config.clone / "apps" / "updater" / "ops.py").read_bytes())   # as the commands now are
            _name_commands(config, config.state / "ops.py")
        removed = platform.remove_superseded()
        # From this durable decision on, a failure may retry reopening intake but never replace the active store.
        journal.move("done", removed=removed, resume_pending=True)
        _resume_intake(journal, platform)
        event(8, "run_update", "INSTALL_FINISHED", update_id, commit=manifest["commit"][:12])
        return "done"
    finally:
        event(6, "run_update", "UPDATER_STOPPED", update_id, state=journal.state)


def _resume_intake(journal: Journal, platform: Platform) -> None:
    """Keep the recovery marker until the idempotent resume succeeds, even across a cut in resume itself."""
    try:
        platform.resume_work()
        journal.save(resume_pending=False)
        journal.marker.unlink(missing_ok=True)
    except (StepFailed, OSError, subprocess.SubprocessError) as failure:
        event(10, "resume", "RESUME_FAILED", journal.update_id, reason=getattr(failure, "reason", "os_error"))
        return
    event(9, "resume", "INTAKE_RESUMED", journal.update_id, state=journal.state)


def _abandon(journal: Journal, platform: Platform, reason: str) -> str:
    journal.move("abandoned", reason, resume_pending=True)
    (journal.config.state / "status.json").unlink(missing_ok=True)       # what a launcher that waited for this recovery has said is over
    _resume_intake(journal, platform)
    if journal.config.reload_agent and not _missing_histories(journal.config):
        try:
            platform.bootstrap()
        except Exception:  # noqa: BLE001
            pass
    return "abandoned"


def return_code(config: Config, journal: Journal) -> None:
    """The earlier code with its kept environment, launcher and release; safe to run again."""
    git = Git(config.clone)
    git.clear_stale_lock(journal.update_id)
    if journal.data.get("checkout"):
        # A checkout that was cut leaves files of the new version beside the former index, and git would keep them as a person's changes. So the
        # new version is put there whole, which makes all of them known to git, and then left.
        for commit in (journal.data["checkout"], journal.data["previous_commit"]):
            git.run("checkout", "--force", "--detach", commit)
    git.run("checkout", "--detach", journal.data["previous_commit"])
    restore_environment(config, journal.update_id)
    restore_launcher(config, journal.update_id)
    previous_release = journal.data.get("previous_release")
    write_release(config, (previous_release or {}).get("commit"), (previous_release or {}).get("manifest_digest"))


def rollback(config: Config, platform: Platform, journal: Journal, reason: str) -> str:
    """Back to the recorded commit with the kept environment, no network. The data goes back only when a store's
    schema identity changed or the history moved past the snapshot's head; then it is a restore into the next
    generation, and the failed generation stays untouched."""
    update_id = journal.update_id
    waiting = _disks_missing(config, journal)
    if waiting:
        # Nothing is touched until the store's disk and the copy's disk are both there; the marker stays, so no server starts.
        event(10, "rollback", "RECOVERY_WAITING", update_id, reason="store_closed" if refused(waiting[0]) else "store_missing", path=unnamed(config, waiting[0]))
        journal.move("rollback_failed", "store_missing")
        if config.reload_agent:
            # The new version must not go on taking in work that the return of the copy would leave behind: the app is closed, and the
            # launcher, which reads this state, waits for the disk without a server.
            platform.bootout()
            platform.bootstrap()
        return "rollback_failed"
    journal.move("rolling_back", reason)
    try:
        if config.reload_agent:
            try:
                platform.bootout()
            except Exception:  # noqa: BLE001 - the agent may already be stopped
                pass
        snapshot = journal.data["snapshot"]
        source = "kept_roots"
        ran, pointer = False, None
        if _ordinary(config):
            import store_copy
            pointer = store_copy.valid_pointer(_read_json(config.state / "generation.json"))
            ran = store_copy.new_version_ran(journal.data, pointer and pointer["roots"])      # asked while the store is as the cut has left it
        return_code(config, journal)
        if _ordinary(config):
            # The new version has run on the store: then the copy is always returned, without comparing, into new folders; else the store is
            # untouched and stays (SPEC-329, B4).
            if pointer is not None and store_copy.copy_returned(journal.data, pointer):
                source = "snapshot"
            elif ran:
                _require_snapshot_receipt(snapshot, restoring=True)
                generation = platform.restore_snapshot(snapshot, True)
                journal.save(generation=generation, returned=generation)   # a repeated recovery does not return it twice
                source = "snapshot"
        elif snapshot is not None:
            try:
                current = platform.store_state()
            except (ValueError, KeyError, StepFailed) as failure:
                raise StepFailed("store_state_unreadable") from failure
            if current["schemas"] != snapshot["schemas"] or current["history_head"] != snapshot["history_head"]:
                allow = platform.snapshot_age_seconds(snapshot) > config.snapshot_max_age_seconds
                if allow and not platform.confirm("Rollback", "The backup is older than the usual limit. Restore it anyway?"):
                    raise StepFailed("stale_snapshot_declined")
                generation = platform.restore_snapshot(snapshot, allow)
                journal.save(generation=generation)
                source = "snapshot"
        if unfinished_keep(config, update_id):
            raise StepFailed("bound_directory_incomplete")
        for name in ("start-failures.json", "status.json"):
            (config.state / name).unlink(missing_ok=True)       # of the version that failed, not of the one that starts now
        if config.reload_agent:
            platform.bootstrap()
    except (StepFailed, OSError, ValueError, KeyError, subprocess.SubprocessError) as failure:
        event(10, "rollback", "ROLLBACK_FAILED", update_id, reason=getattr(failure, "reason", "os_error"))
        journal.move("rollback_failed", getattr(failure, "reason", "os_error"))
        return "rollback_failed"
    # A write accepted on the restored generation must survive recovery too.
    journal.move("rolled_back", reason, data_source=source, resume_pending=True)
    _resume_intake(journal, platform)
    event(9, "rollback", "ROLLBACK_FINISHED", update_id, data_source=source, commit=journal.data["previous_commit"][:12])
    return "rolled_back"


def recover(config: Config, platform: Platform) -> str:
    """Run by the launcher, or by either command file, when the marker is found; it settles the operation the marker names. A cut `store`
    command: see `store_copy.settle`. Abandon an early update, roll back an uncommitted installation, or finish a pending resume."""
    name = marked(config)
    if name is not None and name.startswith("restore-"):
        import store_copy
        settled = store_copy.recover_restore(config.state, name[len("restore-"):], platform if config.reload_agent else store_copy.Quiet(),
                                             lambda importance, block, **facts: event(importance, "store", block, "-", **facts))
        if incomplete(config):
            return recover(config, platform)   # it had been about to close a failed update, which is open again
        if config.reload_agent:
            platform.bootstrap()
        return "restore_" + settled["stage"]
    journal = Journal.open(config)
    if journal is None or journal.update_id != name or not incomplete(config):
        return "none"
    waiting = _disks_missing(config, journal)
    if waiting:
        event(10, "recover", "RECOVERY_WAITING", journal.update_id, reason="store_closed" if refused(waiting[0]) else "store_missing", path=unnamed(config, waiting[0]))
        return "waiting"
    event(9, "recover", "UPDATE_RECOVERY_STARTED", journal.update_id, state=journal.state)
    if journal.state in ("done", "rolled_back", "abandoned") or journal.data.get("outcome") == "snapshot_failed":
        if journal.data.get("resume_pending"):
            _resume_intake(journal, platform)
        elif "resume_pending" not in journal.data and journal.state == "rolled_back" and unfinished_keep(config, journal.update_id):
            return rollback(config, platform, journal, "retry_restore")   # legacy journal with a half-restored directory
        else:
            journal.marker.unlink(missing_ok=True)
        return journal.state
    if journal.state in EARLY and not previous_env_dir(config, journal.update_id).exists():
        return _abandon(journal, platform, "interrupted_before_install")
    if journal.state in (*EARLY, "rolling_back", "installing", "starting", "checking"):
        # An early one whose former build is put aside has a journal that is behind what was done: the installation had begun.
        return rollback(config, platform, journal, "interrupted")
    if journal.state == "rollback_failed":
        return rollback(config, platform, journal, "retry")           # the marker stayed (D6): try again, now that its cause may be gone
    # A terminal state with a stale marker: only the marker is wrong.
    marker = config.state / MARKER
    if marker.exists():
        marker.unlink()
    return journal.state


def _protected(config: Config) -> bool:
    """The protected profile: named by the updater's settings or by the LaunchAgent."""
    import plistlib
    if (_read_json(config.state / "ops.json") or {}).get("profile"):
        return True
    try:
        return bool(read_plist(config.plist).get("EnvironmentVariables", {}).get("KWIZ_PROFILE"))
    except (OSError, ValueError, AttributeError):
        return False


def closing_update(config: Config, platform: Platform) -> dict | None:
    """The failed update that `store restore <ID> --to DIR` settles when the store's disk is gone for good (SPEC-329, B4): the earlier code
    goes back first, then the copy. None when no such update is open."""
    name = marked(config)
    journal = Journal.open(config) if name and not name.startswith("restore-") else None
    if journal is None or journal.update_id != name or journal.state in EARLY or not journal.data.get("previous_commit"):
        return None
    if journal.state in ("done", "rolled_back", "abandoned"):
        return None
    return {"id": journal.update_id, "commit": journal.data["previous_commit"], "code": lambda: return_code(config, journal)}


def read_plist(path) -> dict:
    """A plist as a dict; a file cut in the middle of a tag (`ExpatError`) is a `ValueError`, which every caller already handles."""
    import plistlib
    try:
        return plistlib.loads(Path(path).read_bytes())
    except ExpatError as error:
        raise ValueError("plist_unreadable") from error


def plain(reason: str, detail: str | None = None, port: int | None = None) -> str:
    """The sentence a person reads for a code (`store_copy.MESSAGES`); the code alone where that file is not beside this one."""
    try:
        import store_copy
    except ImportError:
        return reason
    return store_copy.sentence(reason, detail, port)


def say(text: str) -> None:
    """Prints at once; a Terminal that was closed meanwhile does not end the command."""
    try:
        print(text, flush=True)
    except OSError:
        nowhere = os.open(os.devnull, os.O_WRONLY)      # else the last flush of the program would turn a good end into an error code
        os.dup2(nowhere, 1)
        os.dup2(nowhere, 2)


def update_port(config: Config) -> int | None:
    """The port the server of an ordinary install is on, for the sentence of an update that names it (`clients_unknown`)."""
    if not _ordinary(config):
        return None
    import store_copy
    return store_copy.agent_port(config.plist, (_read_json(config.state / "setup.json") or {}).get("port"))[0]


def run_store_command(args, config: Config, lock: "UpdaterLock") -> int:
    """`setup` and `store backup|restore|back|new-store` (SPEC-329). The exit code: 0 done, 3 done with originals missing, 1 failed,
    2 refused before closing the app, also because another updater run is busy or an update is not settled."""
    import store_copy
    emit = lambda importance, block, **facts: event(importance, "store", block, "-", **facts)   # noqa: E731
    platform = MacPlatform(config)
    talk = store_copy.Talk(say)
    sub = args.rest[0] if args.rest else None
    copy_id = args.rest[1] if len(args.rest) > 1 else None
    extra = args.rest[{"restore": 2}.get(sub, 1):] if args.command == "store" else args.rest
    if extra:       # an interactive zsh hands over the words of a comment too
        say(plain("unknown_words", " ".join(extra)))
        return 2
    ctx = store_copy.Context(config.state, config.clone)
    if args.command == "store" and sub == "restore" and copy_id is None and args.from_dir is None:
        return store_copy.run_restore(ctx, platform, None, emit, None, None, None, talk=talk)[0]   # the list changes nothing
    if not lock.acquire("store"):
        say(plain("busy"))
        return 2
    try:
        closing = None
        if incomplete(config):
            # The one open operation is settled before another begins; nothing is started on a store that waits to be put right.
            state = recover(config, platform)
            if not incomplete(config):
                say("an operation that was cut before has been settled: " + state)
            for line in store_copy.notices(config.state):
                say(line)
            if incomplete(config):
                closing = closing_update(config, platform) if sub == "restore" and args.to is not None else None
                if closing is None:
                    say(next_step(config) or plain("update_incomplete"))
                    return 2
        if args.command == "setup":
            if args.backups is None or config.plist is None:
                say(plain("arguments_missing"))
                return 2
            try:
                done = store_copy.setup_store(config.clone, config.state, config.plist, args.backups.absolute(), emit, lambda: set_up_launcher(config, platform),
                                                args.folder.absolute() if args.folder else None)
            except (store_copy.Refusal, Refused) as refusal:
                say(plain(refusal.reason, refusal.detail))
                return 2
            except (OSError, ValueError, StepFailed) as error:
                say(plain(*store_copy.reason_of(error)))
                return 1
            store_copy.write_ops_settings(config.clone, config.state)
            setup = _read_json(config.state / "setup.json")
            setup["tools"] = tools_after_setup(config, platform, setup["tools"])
            atomic_write(config.state / "setup.json", json.dumps(setup, sort_keys=True).encode())
            folder = Path(setup["commands"])
            package = store_copy.write_command_folder(Path(__file__).resolve().parent, folder, config)
            if done["made"]:
                say("made, because it was not there: " + ", ".join(done["made"]))
            say(f"set up: install {done['install']}; folders in use: {', '.join(store_copy.outer(done['roots']))}; commands in {folder}")
            say(f"the files of a new version go into {package}")
            return 0
        ctx = store_copy.Context(config.state, config.clone)
        try:
            label = platform._label()
        except StepFailed:
            # the LaunchAgent file cannot be read, or names no Label: nothing can be closed or started on it, so nothing is begun
            event(10, "store", "STORE_REFUSED", "-", reason="launch_label_unknown")
            say(plain("launch_label_unknown", str(config.plist)))
            return 2
        port, source = store_copy.agent_port(config.plist, (ctx.setup or {}).get("port"))   # what the app starts with, not what `setup` recorded
        emit(9, "PORT_CHOSEN", port=port, **{"from": source})
        hooks = store_copy.Hooks(config.state, config.clone, port, label)
        hooks.waits = waits = store_copy.Waits(talk, emit, port)

        def in_the_way():       # what keeps the app from being closed; asked for by care.py, where nobody waits
            import care
            return care.in_the_way(config, ctx.roots, args.over_pages)

        def wait():
            if args.auto and sub in ("restore", "back"):
                begun = in_the_way()
                if begun:
                    raise store_copy.Refusal(begun)
                return
            try:
                if platform.client_count() != 0:
                    talk("close every Knowledge OS tab in every browser: the command goes on when they are closed")
            except StepFailed:
                pass
            try:
                wait_for_clients(config, platform, "-", waits)
            except StepFailed as failure:
                raise store_copy.Refusal(failure.reason, None, 2, port=port)

        if sub == "backup":
            if args.auto:
                hooks.last_look = in_the_way
            return store_copy.run_backup(ctx, platform, hooks, emit, talk)[0]
        if sub == "restore":
            return store_copy.run_restore(ctx, platform, hooks, emit, copy_id, args.from_dir, args.to.absolute() if args.to else None, wait, talk, closing)[0]
        if sub == "back":
            return store_copy.run_back(ctx, platform, hooks, emit, wait, talk)[0]
        if sub == "new-store":
            return store_copy.run_new_store(ctx, platform, hooks, emit, args.to.absolute() if args.to else None, wait, talk)[0]
        say("usage: store backup | restore [ID | --from DIR] [--to DIR] | back | new-store")
        return 2
    finally:
        lock.release()


def refused(path) -> bool:
    """The file is there, and macOS or its rights do not let this program read it. A disk that is away is another matter."""
    try:
        Path(path).read_bytes()
    except PermissionError:
        return True
    except OSError:
        pass
    return False


def next_step(config: Config) -> str | None:
    """What the person can do about an update or a restore that is not settled."""
    journal = Journal.open(config)
    if not incomplete(config) or journal is None or journal.update_id != marked(config):
        return None
    if journal.data.get("resume_pending"):
        return "Intake has not finished resuming. Double-click Status to retry. (resume_pending)"
    if journal.state == "done":
        return None
    waiting = _disks_missing(config, journal)
    if waiting and refused(waiting[0]):
        return (f"This program may not read {Path(waiting[0]).parent}, and without it the last update cannot be taken back. Allow it: System Settings, "
                "Privacy & Security, Files and Folders, Terminal, Removable Volumes. Then double-click Status. (store_closed)")
    if waiting:
        return (f"{Path(waiting[0]).parent} is not there. Connect its disk: the app then goes on by itself, or double-click Status. If the disk "
                "with the app's data is gone for good, `store restore <ID> --to <folder>` ends it. (store_missing)")
    if _ordinary(config) and journal.data["history"] and journal.data["history"][-1][2] == "restore_failed":
        return ("The copy made before the update could not be put back, so the app does not start. Double-click Status to try once more. If it fails "
                "again, `store restore` lists the copies and `store restore <another ID> --to <folder>` ends it. (restore_failed)")
    if journal.data["history"] and journal.data["history"][-1][2] == "git_missing":
        return "The app's earlier version could not be put back yet. " + plain("git_missing")
    if unfinished_keep(config, journal.update_id):
        if _ordinary(config):
            return ("The web build folder is not restored yet, so the app does not start. Free disk space or fix the folder's permissions, then "
                    "double-click Status; do not move files in the folder yourself.")
        return ("The web build folder is not restored yet. Run Status again to retry the restore; if it keeps failing, "
                "free disk space or fix the folder's permissions, then double-click Restore (it runs the same restore from "
                "whatever step it stopped at; do not move files in the folder yourself). If Restore also fails, follow "
                "\"If a restore keeps failing\" in docs/operations.md. The app does not start until it is restored.")
    return None


def status(config: Config) -> dict:
    journal = Journal.open(config)
    notices = []
    missing = _missing_histories(config)
    stopped = _read_json(config.state / "status.json")
    if missing:
        stopped = {"stopped": True, "reason": "history_missing", "path": missing[0]}
    if _ordinary(config):
        import store_copy
        notices = store_copy.notices(config.state)
    return {
        "incomplete": incomplete(config),
        "update_id": journal.update_id if journal else None,
        "state": journal.state if journal else None,
        "reason": (journal.data.get("snapshot_reason") or journal.data["history"][-1][2]) if journal and journal.data["history"] else None,
        "resume_pending": bool(journal and journal.data.get("resume_pending") and marked(config) == journal.update_id),
        "start_failure": stopped,
        "waiting_for": _disks_missing(config, journal if journal and marked(config) == journal.update_id else None) if incomplete(config) else [],
        **({"notices": notices} if notices else {}),
        "next_step": next_step(config),
    }


def _read_json(path: Path):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


# ---- macOS ------------------------------------------------------------------------------------------------------------

@dataclass
class MacPlatform(Platform):
    """Thin wiring to the machine. The commands that depend on the install (snapshot, restore, checks) come from
    `<state>/commands.json`, written by the install; the state machine never builds them itself."""

    config: Config
    commands: dict = field(default_factory=dict)
    started: dict = field(default_factory=dict)   # what the tools said of themselves, asked once a run
    unfetched: set = field(default_factory=set)   # those that did not start because the network did not answer
    suited: dict = field(default_factory=dict)
    found: dict = field(default_factory=dict)

    def __post_init__(self):
        self.commands = _read_json(self.config.state / "commands.json") or {}

    def _osascript(self, script: str) -> subprocess.CompletedProcess:
        return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=False)

    @staticmethod
    def _quoted(text: str) -> str:
        """A string of AppleScript. It has no `\\uXXXX`, so a file's name goes as it is written."""
        return json.dumps(re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", " ", text), ensure_ascii=False)

    def confirm(self, title: str, text: str) -> bool:
        script = f'display dialog {self._quoted(text)} with title {self._quoted(title)} buttons {{"Cancel", "Continue"}} default button "Continue"'
        return self._osascript(script).returncode == 0

    def accept_losses(self, title: str, text: str) -> bool:
        script = (f'display dialog {self._quoted(text)} with title {self._quoted(title)} buttons {{"Go on without them", "Stop"}} default button "Stop" '
                  'cancel button "Stop" with icon caution')
        return self._osascript(script).returncode == 0

    def notify(self, title: str, text: str) -> None:
        self._osascript(f"display notification {self._quoted(text)} with title {self._quoted(title)}")

    def open_folder(self, folder: Path) -> None:
        subprocess.run(["open", str(folder)], capture_output=True, check=False)     # ~/Library is hidden in Finder

    def free_bytes(self, path: Path) -> int:
        return shutil.disk_usage(path).free

    def reachable(self, url: str) -> bool:
        return subprocess.run(["curl", "-sfI", "--max-time", "15", url], capture_output=True, check=False).returncode == 0

    def download(self, url: str, destination: Path) -> None:
        subprocess.run(["curl", "-sfL", "--max-time", "3600", "-o", str(destination), url], check=True)

    def lint_plist(self, path: Path) -> bool:
        return subprocess.run(["plutil", "-lint", str(path)], capture_output=True, check=False).returncode == 0

    def _domain(self) -> str:
        return f"gui/{os.getuid()}"

    def _agent(self) -> str | None:
        """What launchd says of the agent; None when it is not loaded."""
        done = subprocess.run(["launchctl", "print", f"{self._domain()}/{self._label()}"], capture_output=True, text=True, check=False)
        return done.stdout if done.returncode == 0 else None

    def bootout(self) -> None:
        """Closes the app and returns when launchd has let the agent go. Until then the agent still looks loaded, and a start would find it
        there, do nothing, and leave the app down. So a Ctrl-C meanwhile counts only once the agent is gone."""
        end, asked, cut = time.monotonic() + 90, 0.0, None
        while time.monotonic() < end:
            try:
                if self._agent() is None:
                    break
                if time.monotonic() >= asked:          # asked again every 5 seconds
                    asked = time.monotonic() + 5
                    subprocess.run(["launchctl", "bootout", f"{self._domain()}/{self._label()}"], capture_output=True, check=False)
                else:
                    time.sleep(0.25)
            except KeyboardInterrupt as error:
                cut = error
        if cut is not None:
            raise cut

    def bootstrap(self) -> bool:
        """The agent is loaded and its program started: also one that is loaded and has ended by itself (a refused start ends with 0, and
        launchd leaves it so). False, and a log line, when launchd does not take it."""
        # This may still be the preceding release's launcher, before the update has refreshed it.
        missing = _missing_histories(self.config)
        if missing:
            event(10, "bootstrap", "START_REFUSED", marked(self.config) or "-", reason="history_missing", path=missing[0])
            return False
        end = time.monotonic() + 30
        while True:
            text = self._agent()
            if text is not None:
                if not re.search(r"^\s*pid = \d+", text, re.M):
                    subprocess.run(["launchctl", "kickstart", f"{self._domain()}/{self._label()}"], capture_output=True, check=False)
                return True
            subprocess.run(["launchctl", "bootstrap", self._domain(), str(self.config.plist)], capture_output=True, check=False)
            if self._agent() is not None:
                return True
            if time.monotonic() > end:
                event(10, "bootstrap", "AGENT_NOT_LOADED", "-", label=self._label())
                return False
            time.sleep(0.5)

    def agent_arguments(self) -> list[str]:
        done = subprocess.run(["launchctl", "print", f"{self._domain()}/{self._label()}"], capture_output=True, text=True, check=False)
        match = re.search(r"arguments = \{\n(.*?)\n\t\}", done.stdout, re.S)
        if match:
            return [line.strip() for line in match.group(1).splitlines() if line.strip()]
        import plistlib
        return list(read_plist(self.config.plist)["ProgramArguments"])

    def launcher_trial(self, launcher: Path, command: list[str]) -> bool:
        """Runs the new launcher once around the old command: it starts the old code, sees it listen, stops it with SIGTERM and
        needs a clean exit. The agent's own environment (its plist) is the trial's."""
        import plistlib

        # launchd's own start: the plist's working directory and environment and nothing of this process's (a default PATH only).
        env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
        cwd = None
        port = None
        try:
            plist = read_plist(self.config.plist)
            env.update({str(k): str(v) for k, v in plist.get("EnvironmentVariables", {}).items()})
            cwd = plist.get("WorkingDirectory")
            port = env.get("PORT")
        except (OSError, ValueError, AttributeError):
            return False   # a plist that cannot be read gives no trial to trust
        arguments = [sys.executable, str(launcher), "--state", str(self.config.state), "--trial", "--listen-wait", "90"]
        if port:
            arguments += ["--port", port]
        try:
            done = subprocess.run([*arguments, "--", *command], capture_output=True, check=False, timeout=180, env=env, cwd=cwd)
        except (subprocess.TimeoutExpired, OSError):
            return False
        return done.returncode == 0

    def _command(self, name: str, *extra: str) -> subprocess.CompletedProcess:
        command = self.commands.get(name)
        if not command:
            raise StepFailed(name + "_not_configured")
        try:
            return subprocess.run([*command, *extra], capture_output=True, text=True, check=False, cwd=self.config.clone,
                                  timeout=self.config.command_timeout_seconds)
        except subprocess.TimeoutExpired:
            raise StepFailed(name + "_timeout")

    def client_count(self) -> int:
        """Fails closed: a count that cannot be read is not zero, and the update does not close the app on a guess."""
        done = self._command("client_count")
        try:
            return int(done.stdout.strip())
        except ValueError:
            raise StepFailed("clients_unknown")

    def pause_work(self) -> None:
        if self._command("pause").returncode != 0:
            raise StepFailed("pause_failed")

    def resume_work(self) -> None:
        if self._command("resume").returncode != 0:
            raise StepFailed("resume_failed")

    def processes_gone(self) -> bool:
        done = self._command("processes")
        return done.returncode == 0 and done.stdout.strip() in ("", "0")

    def snapshot(self) -> dict:
        done = self._command("snapshot")
        if done.returncode != 0:
            event(10, "snapshot", "COPY_FAILED", "-", reason=unnamed(self.config, (done.stderr.strip().splitlines() or ["unknown"])[-1]))
            raise StepFailed("snapshot_failed")
        return json.loads(done.stdout)

    def verify_snapshot(self, snapshot: dict) -> bool:
        return self._command("verify_snapshot", snapshot["id"], snapshot["digest"]).returncode == 0

    def store_state(self) -> dict:
        done = self._command("store_state")
        if done.returncode != 0:
            raise StepFailed("store_state_unreadable")
        return json.loads(done.stdout)

    def restore_snapshot(self, snapshot: dict, allow_stale: bool) -> int:
        done = self._command("restore", snapshot["id"], snapshot["digest"], *(["--allow-stale"] if allow_stale else []))
        if done.returncode != 0:
            event(10, "restore_snapshot", "RETURN_FAILED", "-", reason=unnamed(self.config, (done.stderr.strip().splitlines() or ["unknown"])[-1]))
            raise StepFailed("restore_failed")
        return int(done.stdout.strip())

    def snapshot_age_seconds(self, snapshot: dict) -> float:
        return float(self._command("snapshot_age", snapshot["id"]).stdout.strip() or 0)

    def missing_tools(self) -> dict:
        found, own = find_tools(self.config), service_node(agent_settings(self.config))
        missing = {name: name for name in TOOLS if name not in found}
        if own and not is_program(own):      # another Node may build, but the app starts with this one only
            missing["node"] = f"the app's own node, {own}"
        return missing

    def check_tools(self, package: Path, manifest: dict, update_id: str) -> None:
        check_tools(package, manifest, self.config, self, update_id)

    def starts(self, place: str, node: str | None = None) -> bool:
        """Whether the program runs at all: asked for its version in an empty folder, where nothing asks for another one. Corepack's pnpm has to
        be fetched before it can say one, so without a network it is not a damaged program."""
        if place not in self.started:
            with tempfile.TemporaryDirectory(prefix="kwiz-start-") as empty:
                why, words = self._ask((place, "--version"), Path(empty), node, timeout=60)
            self.started[place] = why is None
            if why and NO_NETWORK.search(words):
                self.unfetched.add(place)
            if why:
                event(9, "check_tools", "TOOL_NOT_STARTED", "-", reason=why, tool=os.path.basename(place))
                say(f"{place} did not start.\n{words}".strip())
        return self.started[place]

    def tools(self) -> dict:
        """The first of each that starts, else the first."""
        if not self.found:
            for name, places in tool_places(self.config).items():      # Node comes first, because pnpm runs by it
                if places:
                    self.found[name] = next((place for place in places if self.starts(place, self.found.get("node"))), places[0])
        return self.found

    def broken_tools(self) -> dict:
        """The places of each program of which none starts. The app starts with its own Node only."""
        places, own = tool_places(self.config), service_node(agent_settings(self.config))
        broken = {name: places[name] for name, place in self.tools().items() if not self.starts(place)}
        if own and "node" not in broken and not self.starts(own):
            broken["node"] = [own]
        return broken

    def nodes(self) -> list[str]:
        """The Node that builds and, if it is another, the one that runs the app."""
        own = service_node(agent_settings(self.config))
        return list(dict.fromkeys(filter(None, (self.tools().get("node"), own if own and is_program(own) else None))))

    def suits(self, node: str, wanted: dict) -> tuple[bool, str]:
        """Whether a version that asks for `wanted` takes this Node: pnpm compares `engines` with the Node it runs by."""
        if not {"engines", "devEngines"} & set(wanted):
            return True, ""
        key = (node, json.dumps(wanted, sort_keys=True))
        if key not in self.suited:
            with tempfile.TemporaryDirectory(prefix="kwiz-tools-") as folder:
                (Path(folder) / "package.json").write_text(json.dumps({"name": "tools", "private": True, **wanted}), encoding="utf-8")
                self.suited[key] = self.run_tool(("pnpm", "install", "--lockfile-only", "--ignore-scripts", "--ignore-workspace", "--engine-strict",
                                                  "--config.update-notifier=false"), Path(folder), node)   # its advice to update pnpm would hide the reason
        return self.suited[key]

    def knows_python(self, wanted: str) -> bool:
        """Whether uv finds such a Python here or knows one to fetch; it needs no network to tell. A setting that forbids it to fetch does not
        count, because the module's present environment may serve. An uv that cannot be asked this way is not in the way."""
        done, words = self.run_tool(("uv", "python", "list", wanted), self.config.state, env=dict(UV_PYTHON_DOWNLOADS="automatic", UV_PYTHON_PREFERENCE="managed"))
        return not done or bool(words)

    @contextlib.contextmanager
    def _path(self, node: str | None, pnpm: str | None):
        """A PATH on which `node` and `pnpm`, that the build calls by name, are these. Node gets a link of its own: its folder may hold another
        pnpm."""
        with tempfile.TemporaryDirectory(prefix="kwiz-node-") as folder:
            if node:
                os.symlink(node, os.path.join(folder, "node"))
            yield ":".join([folder, *([os.path.dirname(pnpm)] if pnpm else []), search_path(agent_settings(self.config))])

    def _ask(self, command, cwd: Path, node: str | None, pnpm: str | None = None, env: dict | None = None, timeout: float | None = None):
        """Runs a tool to its end: why it failed (None if it did not) and the end of what it said."""
        try:
            with self._path(node, pnpm) as path:
                done = subprocess.run(list(command), cwd=cwd, check=False, env=dict(os.environ, **(env or {}), PATH=path), stdin=subprocess.DEVNULL,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace",
                                      timeout=timeout or self.config.install_timeout_seconds)
        except (OSError, subprocess.TimeoutExpired) as error:
            return type(error).__name__, ""
        return f"exit_{done.returncode}" if done.returncode else None, "\n".join(done.stdout.strip().splitlines()[-12:])

    def run_tool(self, command, cwd: Path, node: str | None = None, env: dict | None = None) -> tuple[bool, str]:
        """Runs it by `node`, or by the build's: whether it did, and what it said."""
        found = self.tools()
        why, words = self._ask((found.get(command[0], command[0]), *command[1:]), cwd, node or found.get("node"), found.get("pnpm"), env)
        return why is None, words

    def run_install(self, commands, cwd: Path, env: dict | None = None) -> None:
        """The version in `cwd` is built by the first Node that suits it."""
        if {command[0] for command in commands} & set(TOOLS):
            nodes, wanted, found = self.nodes(), installed_wishes(cwd), dict(self.tools())
            if len(nodes) > 1:
                found["node"] = next((node for node in nodes if self.suits(node, wanted)[0]), nodes[0])
        else:
            found = find_tools(self.config)
        with self._path(found.get("node"), found.get("pnpm")) as path:
            self._install([(found.get(command[0], command[0]), *command[1:]) for command in commands], cwd, dict(os.environ, **(env or {}), PATH=path))

    def _install(self, commands, cwd: Path, run_env: dict) -> None:
        for command in commands:
            try:
                done = subprocess.run(list(command), cwd=cwd, check=False, env=run_env, timeout=self.config.install_timeout_seconds)
            except subprocess.TimeoutExpired:
                raise StepFailed("install_timeout")
            except OSError:
                raise StepFailed("install_failed")
            if done.returncode != 0:
                raise StepFailed("install_failed")

    def post_check(self, snapshot: dict) -> tuple[bool, str]:
        done = self._command("post_check", snapshot["id"], *([json.dumps(snapshot["graph_before"])] if snapshot.get("graph_before") else []))
        return done.returncode == 0, "check_failed" if done.returncode else "ok"

    def graph_reasons(self) -> dict:
        done = self._command("graph_reasons")
        try:
            return json.loads(done.stdout) if done.returncode == 0 else {}
        except ValueError:
            return {}

    def remove_superseded(self) -> int:
        done = self._command("remove_superseded")
        return int(done.stdout.strip() or 0) if done.returncode == 0 else 0


class QuietPlatform(MacPlatform):
    """`update --auto`: nobody would see a window or a notice, and none may wait for an answer. The button on the page has confirmed the plan it named;
    whatever else a window would ask is answered with no, and the update refuses with its code."""

    def confirm(self, title: str, text: str) -> bool:
        return title == PLAN

    def accept_losses(self, title: str, text: str) -> bool:
        return False

    def notify(self, title: str, text: str) -> None:
        pass

    def open_folder(self, folder: Path) -> None:
        pass

    def run_install(self, commands, cwd: Path, env: dict | None = None) -> None:
        super().run_install(commands, cwd, {**(env or {}), "CI": "1"})      # else pnpm, without a Terminal to ask in, does not replace its folder


def daily_copies(config: Config, agent: bool) -> None:
    """At the end of a run: the files a person opens, where one is missing, and with `agent` the LaunchAgent of the daily copy when a disk is
    chosen. Not while an operation is open: it is not known yet which version stays. Nothing here changes how the command ended."""
    if incomplete(config) or not (config.state / "setup.json").exists():
        return
    try:
        import care
        care.refresh_visible(config)
        if agent and care.chosen(care.read(config.state, care.OWN)):
            care.write_agent(config)
    except Exception as error:  # noqa: BLE001 - also a copy of the updater that an earlier version's Update made, without this module
        event(9, "daily_copies", "VISIBLE_FAILED", "-", reason=type(error).__name__)


def _empty(package: Path) -> bool:
    """Nothing was put into the folder for a new version yet (what Finder leaves there does not count)."""
    try:
        package.mkdir(exist_ok=True)
        return all(entry.name.startswith(".") for entry in package.iterdir())
    except OSError:
        return True


def main(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="updater")
    parser.add_argument("command", choices=("update", "status", "recover", "restore", "setup", "store", "disk", "release"))
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--backups", type=Path)
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--from", dest="from_dir", type=Path)
    parser.add_argument("--to", type=Path)
    parser.add_argument("--clone", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--plist", type=Path)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--log")
    parser.add_argument("--update-id")
    parser.add_argument("--no-reload", action="store_true")
    parser.add_argument("--words", action="store_true")     # `status`: what «Состояние» says, in place of the record
    parser.add_argument("--unencrypted", action="store_true")       # `disk choose`: also a disk that whoever has it can read
    parser.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)          # `store backup|restore|back` and `update`, as care.py asks for them: nobody waits
    parser.add_argument("--over-pages", action="store_true", help=argparse.SUPPRESS)    # and an open page does not hold it back
    args = parser.parse_args(argv)
    config = Config(clone=args.clone, state=args.state, plist=args.plist, reload_agent=not args.no_reload)
    configure_log(args.log, stream=args.command not in ("disk", "release") and not args.words)      # a person or the page's server reads these
    code = run_command(args, config)
    # The page's server may end `disk list` right after its line, so nothing is written after it.
    if args.command != "release" and (args.command != "disk" or not args.rest):
        daily_copies(config, agent=args.command in ("setup", "update"))
    return code


def run_command(args, config: Config) -> int:
    if args.command in ("disk", "release") and args.rest:
        try:
            return page_command(args, config)
        except OSError as error:        # above all a full disk, on which no request can be written: the page's server waits for a line
            import store_copy
            say(json.dumps({"format": 1, "refused": store_copy.reason_of(error)[0]}))
            return 1
    return person_command(args, config)


def page_command(args, config: Config) -> int:
    """`disk <words>` and `release <words>`, as the page's server asks for them: one line of JSON."""
    if args.command == "disk":
        import care
        if args.rest == ["list"]:
            return care.disk_list(config, say)      # by this call the page's server tells an updater that has these three (CopyDisk.ts)
        if args.rest[:1] == ["choose"] and len(args.rest) == 2:
            return care.disk_choose(config, args.rest[1], args.unencrypted, say)
        if args.rest == ["copy"]:
            return care.disk_copy(config, say)
        if args.rest in (["copies"], ["back"]) or args.rest[:1] == ["restore"] and len(args.rest) == 2:
            return care.restore_press(config, say, *args.rest)      # by this call the page's server tells an updater that has these three (RestoreCopy.ts)
    else:
        import release
        if args.rest == ["look"]:
            return release.look(config, say)
        if args.rest[:1] == ["install"] and len(args.rest) == 2:
            return release.install(config, args.rest[1], say)       # by this call the page's server tells an updater that has these two (AppUpdate.ts)
    say(plain("unknown_words", " ".join(args.rest)))
    return 2


def person_command(args, config: Config) -> int:
    lock = UpdaterLock(config.state)
    if args.command == "disk":
        import care
        return care.disk_window(config, say)        # by this call `care._window_there` tells an updater that has the window
    if args.command == "release":
        say(plain("unknown_words", ""))
        return 2
    if args.command in ("setup", "store"):
        return run_store_command(args, config, lock)

    def recover_locked() -> str:
        """Recovery under the one lock: the same run never starts twice, and never beside a live update."""
        if not lock.acquire("recover"):
            print(plain("busy"))
            return "busy"
        try:
            if not incomplete(config):
                return "none"            # settled by another one just now: its programs are in place
            journal = Journal.open(config)
            if journal is None or journal.state != "done" or journal.update_id != marked(config):
                write_commands(config)   # the commands of this copy. After a finished update they are of the new version already, as the launcher is
            elif _read_json(config.state / "commands.json") is None:
                _name_commands(config, config.state / "ops.py")     # and they stay so when their list is lost
            return recover(config, MacPlatform(config))
        finally:
            lock.release()

    def show_status(settled: str | None = None) -> None:
        """`settled`: how the recovery of this run has ended."""
        now = status(config)
        if args.words:
            import care
            for line in care.words(config):
                say(line)
            if settled in ("rolled_back", "abandoned"):
                say(care.TAKEN_BACK)
            waits = care.waits(config)
            if waits:
                say(waits)
                return
        else:
            print(json.dumps(now, indent=2))
        stopped = now["start_failure"] if isinstance(now["start_failure"], dict) else {}
        if now["next_step"]:
            print(now["next_step"])
        elif stopped.get("stopped") and isinstance(stopped.get("reason"), str):
            print(plain(stopped["reason"], stopped.get("path")))

    if args.command == "status":
        if not args.words:
            show_status()
        settled = None
        if incomplete(config):
            try:
                settled = recover_locked()
            except OSError as error:        # as on a full disk: of a restore `care.waits` says then what to do
                event(10, "recover", "RECOVERY_NOT_SETTLED", marked(config) or "-", reason=type(error).__name__)
                settled = "not_settled"
            if not args.words:
                print(settled)
        if (config.state / "setup.json").exists() and settled != "busy" and lock.acquire("recover"):
            # A command that was killed, or a power loss, can have left the app closed (SPEC-329, B1): Status opens it again.
            try:
                platform = MacPlatform(config)
                previous = _read_json(config.state / "status.json") or {}
                if not _missing_histories(config) and (platform._agent() is None or settled is not None or previous.get("reason") == "history_missing"):
                    loaded = platform.bootstrap()      # with something still open the launcher waits or refuses: no server runs then
                    if not loaded or not args.words:
                        print(plain("app_not_started") if not loaded else "the app does not run until this is settled" if incomplete(config) or not _store_there(config)
                              else "the app is starting")
            except StepFailed as failure:
                print("the app could not be looked at: " + failure.reason)
            finally:
                lock.release()
            if settled is not None and not args.words:
                show_status()
        if args.words:      # after what was put right just now
            show_status(settled)
        return 0
    if args.command == "restore":
        # The last resort of an update that left the web build folder half restored: the same idempotent restore as the recovery,
        # from whatever phase the journal shows, then the status. Nobody moves files inside the folder by hand.
        result = recover_locked()
        print(result)
        print(json.dumps(status(config), indent=2))
        if result == "busy":
            return 3
        return 1 if result == "rollback_failed" or incomplete(config) else 0
    if args.command == "recover":
        result = recover_locked()
        print(result)
        if result == "busy":
            return 3
        return 1 if _missing_histories(config) else 0   # even an older launcher must refuse this start
    if not lock.acquire("update"):
        info = lock_info(config.state) or {}
        print(plain(f"{info.get('kind', 'update')}_running"))
        return 4
    try:
        write_commands(config)
        platform = QuietPlatform(config) if args.auto else MacPlatform(config)
        if incomplete(config):
            recover(config, platform)
        if incomplete(config):
            # The earlier update is not settled (a bound folder is half restored): a new update would take a manifest of that folder.
            state = status(config)
            event(10, "update", "UPDATE_REFUSED", state["update_id"] or "-", reason="update_incomplete")
            platform.notify("Update refused", plain("update_incomplete"))
            print(plain("update_incomplete"))
            print(json.dumps(state, indent=2))
            return 5
        if _ordinary(config):
            signal.signal(signal.SIGHUP, signal.SIG_IGN)   # a closed window does not cut the update: it goes on to its end
        try:
            if config.plist is not None and not _ordinary(config) and not _protected(config):
                raise Refused("not_set_up")
            if _ordinary(config) and _empty(args.package):
                say(plain("package_empty", str(args.package)))
                platform.open_folder(args.package)
                return 2
            before, last_look = _read_json(config.state / "last-copy.json"), None
            if args.auto:
                import care
                import store_copy
                last_look = lambda: care.in_the_way(config, store_copy.Context(config.state, config.clone).roots, args.over_pages)   # noqa: E731
            outcome = run_update(args.package, config, platform, args.update_id, last_look)
            say(outcome)
            if _ordinary(config) and _read_json(config.state / "last-copy.json") != before:      # an earlier copy says nothing of the file as it is now
                import store_copy
                for line in store_copy.last_copy_keys(config.state):
                    say(line)
            missing = _missing_histories(config)
            if missing:
                say(plain("history_missing", missing[0]))
                return 1
            if incomplete(config) and status(config)["resume_pending"]:
                say(next_step(config))
                return 1
            if outcome != "done":
                journal = Journal.open(config)
                reason = journal.data.get("snapshot_reason", "snapshot_failed") if outcome == "snapshot" else journal.data["history"][-1][2]
                say(next_step(config) or plain(reason, None, update_port(config)))
                if reason == "snapshot_incomplete" and _ordinary(config):
                    import store_copy
                    say("\n".join(store_copy.last_copy_losses(config.state)))
            if _ordinary(config):
                if outcome != "done":      # after a good one, a notice of an earlier failed one would read as this one's; Status keeps it
                    for line in status(config).get("notices", []):
                        say(line)
                    say("the update could not be undone yet; double-click Status to see what it waits for" if incomplete(config)
                        else "the update was not made: the installed version is in use again")
                    return 1
        except Refused as refusal:
            platform.notify("Update refused", plain(refusal.reason, refusal.detail))
            print(plain(refusal.reason, refusal.detail))
            return 2
        return 0
    finally:
        lock.release()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
