"""The daily copy to a disk the person has chosen (SPEC-357, Part 1). Standard library only.

    care.py look --state DIR     one look, as the LaunchAgent `<label>.backup` starts it at login and every hour, through `Knowledge OS.app`
    care.py refresh --state DIR  the files a person opens, as the launcher asks for them (`visible_files` there)

- macOS asks a person before a program reads an external disk, names the program that was started, and asks again when that program changes. So
  the agent starts `Knowledge OS.app`, made once on this Mac and left alone by updates, and that starts the installation's Python with this file.
  Only what the agent starts may touch the disk of the copies: no window, no command in the Terminal and not the server.
- While that question is open the first listing of the disk blocks without an end, and `is_dir`, `access` and `ismount` say that all is well. So
  each touch is a process of its own with a limit (`touch`), and the app is closed only after one has written, read and removed a file.
- The disk is known by the UUID of its volume. macOS mounts another disk of the same name at the same place, and the same disk at another one.
- One writer a file: a look writes `care.json` and `care-own.json`, and the server reads both. The window «Копия на диск» and the program that the
  page's server starts (`updater.py disk choose|copy`, SPEC-359) write `care-request.json`, which the next look takes away.
- A look also runs the update that the page's button asks for (`take_update`, SPEC-360): the copy that an update makes first may lie on that disk.
  `release.py` writes `update-request.json`, the look takes it away and writes `update-answer.json`, and the server reads both. For this the agent is
  loaded where no disk was ever chosen too, and then a look has nothing to say of copies.
- And the restore, the way back and the list of the copies that the page asks for (`take_restore`, SPEC-361). `updater.py disk copies|restore|back`
  writes `restore-request.json`; the look takes it away and writes `restore-state.json` and `restore-copies.json`, and the server reads all three.

The copy itself is `store backup`, and a restore is `store restore` (SPEC-329). Nothing here deletes a copy.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import http.client
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from xml.parsers.expat import ExpatError

import store_copy
import updater

# The numbers of SPEC-357. The first two are defaults: `copy_after_hours` and `notice_after_days` in `<state>/ops.json` change them.
COPY_AFTER_HOURS = 20       # "once a day": a copy is due this long after the newest checked one, and the schedule closes the app no more often
NOTICE_AFTER_DAYS = 2       # without a copy for so long the page and macOS say it
TAB_HOURS = 36              # an open page holds a copy back until the newest one is this old
TOUCH_LIMIT_S = 20          # a disk that has not answered by then is silent
SILENT_HOURS = 3            # no look for so long: the schedule does not run
NOTICE_EVERY_HOURS = 24

REQUEST_LIVES_S = 600       # a pressed button closes open pages for so long; the chosen disk itself stays chosen. A pressed update is run for so long
WISH_HOURS = 24             # and a copy it could not have at once is made as soon as nothing is in its way, for so long
ANSWER_WAIT_S = 300         # a person who has pressed a button is there to answer macOS: the look asks again for so long
MOUNT_WAIT_S = 30           # after waking and at login a disk may still be on its way
START_WAIT_S = 120          # at login the app may still be starting
TAKE_WAIT_S = 60            # the program that the page's server starts sees to it for so long that a look takes the wish
KICK_S = 5                  # and starts the agent again after so long
STUCK_S = 600               # a copy whose program has used no processor time for so long hangs on its disk
WATCH_S = 5                 # and how often that is looked at, and a disk that is on its way
COMMAND_LIMIT_S = 60        # diskutil, launchctl, codesign
LIST_LIMIT_S = 600          # the records of all copies are read for the list, and each names every file of a library
LISTED = 200                # the newest copies that the page is given

CARE, OWN, REQUEST, LOCK, REQUEST_LOCK = "care.json", "care-own.json", "care-request.json", "care.lock", "care-request.lock"
ACCESS_KEYS = "access.json"         # the server's file of access keys (SPEC-362); the updater only names it, never reads or writes it
LOOK_LOCK = "care-look.lock"
UPDATE, UPDATE_ANSWER = "update-request.json", "update-answer.json"
RESTORE, RESTORE_STATE, RESTORE_COPIES = "restore-request.json", "restore-state.json", "restore-copies.json"
UPDATE_PROGRAMS = ("updater.py", "launcher.py", "ops.py", "store_copy.py", "care.py", "release.py")        # those that Update.command copies
TOP = "Knowledge OS — копии"
PROBE = ".knowledge-os-probe"
CODE = r"[a-z]+(_[a-z]+)*"          # of the updater's reasons
REQUEST_ID = r"[0-9A-Za-z-]{1,64}"
CAUSES = {errno.ENOENT: "disk_away", errno.ENXIO: "disk_away", errno.EPERM: "disk_refused", errno.EACCES: "disk_rights",
          errno.EROFS: "disk_readonly", errno.ENOSPC: "no_room"}


def log(importance: int, block: str, **facts) -> None:
    updater.event(importance, "care", block, "-", **facts)


def run(command: list, limit: float = COMMAND_LIMIT_S) -> subprocess.CompletedProcess:
    """A program of macOS. One that is not there or does not answer in time ended badly, with nothing said."""
    try:
        return subprocess.run([str(part) for part in command], stdin=subprocess.DEVNULL, capture_output=True, timeout=limit, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return subprocess.CompletedProcess(command, 1, b"", b"")


def read(state: Path, name: str) -> dict:
    value = store_copy.read_json(Path(state) / name)
    return value if isinstance(value, dict) else {}


def write(state: Path, name: str, value: dict) -> None:
    store_copy.write_atomic(Path(state) / name, json.dumps(value, ensure_ascii=False, sort_keys=True).encode())


def stamp(moment: float) -> str:
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def moment(text) -> float | None:
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None


def hours_since(text, now: float) -> float:
    """Endless for no moment, and for one that is still to come: a clock that was wrong must not stop the copies. A clock that was only set right
    by some minutes is no such one."""
    then = moment(text)
    return max(0.0, now - then) / 3600 if then is not None and then - now < 3600 else float("inf")


def setting(state: Path, name: str, default: float) -> float:
    value = read(state, "ops.json").get(name)
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0 else default


# ---- the app, the agent and the visible files --------------------------------------------------------------------------------

APP_NAME = "Knowledge OS"           # of the app, of its program and in macOS's windows
APP_ID = "local.knowledge-os"
# One for every installation of this user: one name, one permission. Never in "Application Support/Knowledge OS": docs/deployment.md gives that
# folder for the library, and a running program inside the library is one that holds it open, so no copy would ever be made.
APP_PLACE = f"Library/Application Support/{APP_NAME} copies/{APP_NAME}.app"

# It starts what the agent names and waits: while it lives, macOS counts what its child does as its own. Words of its own go to the log.
APP = r"""
ObjC.import("Foundation")

function say(block, facts) {
    const clock = $.NSDateFormatter.alloc.init
    clock.dateFormat = "yyyy-MM-dd HH:mm:ss"
    const line = clock.stringFromDate($.NSDate.date).js + " [IMP:10][app][" + block + "] update=- " + facts + "\n"
    $.NSFileHandle.fileHandleWithStandardError.writeData($(line).dataUsingEncoding($.NSUTF8StringEncoding))
}

function run() {
    const given = ObjC.deepUnwrap($.NSProcessInfo.processInfo.arguments).slice(1)
    if (given.length !== 3) return
    try {
        const task = $.NSTask.alloc.init, error = Ref()
        task.executableURL = $.NSURL.fileURLWithPath(given[0])
        task.arguments = $(["-B", given[1], "look", "--state", given[2]])
        task.standardInput = $.NSFileHandle.fileHandleWithNullDevice
        if (!task.launchAndReturnError(error)) return say("LOOK_NOT_STARTED", "code=" + error[0].code)
        while (task.running) delay(0.5)
        if (task.terminationStatus !== 0) say("LOOK_FAILED", "exit=" + task.terminationStatus)
    } catch (error) {
        say("LOOK_NOT_STARTED", "reason=unexpected")
    }
}
"""


def app_whole(app: Path) -> bool:
    try:
        about = plistlib.loads((app / "Contents/Info.plist").read_bytes())
    except (OSError, ValueError, ExpatError):
        return False
    return (about.get("CFBundleIdentifier") == APP_ID and about.get("CFBundleExecutable") == APP_NAME
            and run(["/usr/bin/codesign", "--verify", "--strict", app]).returncode == 0)


def make_app() -> Path | None:
    """`Knowledge OS.app`, made once with macOS's own tools: a second one would be another program to macOS, and it would ask again. A damaged one
    is made anew; from the same text it gets the same signature. None when it cannot be made."""
    app = Path.home() / APP_PLACE
    if app_whole(app):
        return app
    app.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".new-", dir=app.parent) as folder:
        new = Path(folder) / app.name
        try:
            if run(["/usr/bin/osacompile", "-l", "JavaScript", "-o", new, "-e", APP]).returncode == 0:
                about = new / "Contents/Info.plist"
                values = plistlib.loads(about.read_bytes())
                os.rename(new / "Contents/MacOS" / values["CFBundleExecutable"], new / "Contents/MacOS" / APP_NAME)
                values.update(CFBundleExecutable=APP_NAME, CFBundleName=APP_NAME, CFBundleIdentifier=APP_ID, LSUIElement=True)
                about.write_bytes(plistlib.dumps(values))
                run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", new])
            if app_whole(new):
                if os.path.lexists(app):
                    os.rename(app, Path(folder) / "former")
                os.rename(new, app)
                log(9, "APP_MADE")
                return app
        except (OSError, ValueError, KeyError, ExpatError):
            pass
    log(10, "APP_FAILED")
    return None


def _answered() -> Path:
    """A mark beside the app: macOS has had the person's answer for it, for every installation. It asks no second time."""
    return (Path.home() / APP_PLACE).with_name("answered")


def _label(config) -> str:
    return updater.MacPlatform(config)._label() + ".backup"


def _service(label: str) -> str:
    return f"gui/{os.getuid()}/{label}"


def _commands(config) -> Path:
    """The small folder `setup` made, where Update puts the programs of each version."""
    return Path(read(config.state, store_copy.SETUP).get("commands") or config.state / "commands")


def _free_name(path: Path) -> Path:
    names = [path, *(path.with_name(f"{path.name}.{number}") for number in range(2, 100))]
    return next(name for name in names if not os.path.lexists(name))


def write_agent(config, asked: bool = False) -> bool:
    """Loads the agent `<label>.backup`, which starts the app at login and every hour, and brings its file up to date. False when it is not
    loaded: launchd refuses it, a look is at work and must not be cut, or the person has switched it off in Login Items. macOS would load that one
    again for whoever asks, so only `asked`, the person's own button, does.

    An agent of that name written by hand is unloaded, and its file kept as `.former`."""
    label = _label(config)
    place = Path.home() / "Library/LaunchAgents" / f"{label}.plist"
    program = Path.home() / APP_PLACE / "Contents/MacOS" / APP_NAME
    log_file = Path(os.path.expanduser(os.environ.get("KWIZ_UPDATER_LOG") or updater.DEFAULT_LOG))
    # Every hour by the clock: launchd makes up on waking for one of these that was slept through, and never for a missed `StartInterval`. Each
    # installation has a minute of its own, so that two do not write to one disk at once.
    minute = zlib.crc32(label.encode()) % 60
    wanted = plistlib.dumps({
        "Label": label, "ProgramArguments": [str(program), sys.executable, str(_commands(config) / "care.py"), str(config.state)],
        "RunAtLoad": True, "StartCalendarInterval": {"Minute": minute}, "StandardErrorPath": str(log_file)})
    with alone(config.state) as mine:
        if not mine:
            return False
        loaded = run(["/bin/launchctl", "print", _service(label)])
        found = re.search(r"^\s*path = (.+)$", loaded.stdout.decode(errors="replace"), re.M) if loaded.returncode == 0 else None
        if found and Path(found[1]) == place and place.is_file() and place.read_bytes() == wanted:
            return True
        off = loaded.returncode != 0 and _ours(place) and not asked
        if loaded.returncode == 0:
            run(["/bin/launchctl", "bootout", _service(label)])
        for path in {place, *([Path(found[1])] if found else [])}:
            if path.is_file() and not _ours(path):
                os.rename(path, _free_name(path.with_name(path.name + ".former")))
                log(9, "AGENT_KEPT_AS_FORMER")
        log_file.parent.mkdir(parents=True, exist_ok=True)
        store_copy.write_atomic(place, wanted, 0o644)
        if off:
            return False
    for _ in range(20):             # launchd lets the former one go only after a moment. The first look begins at once, so the lock is free by now
        done = run(["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}", place])
        if done.returncode == 0 or run(["/bin/launchctl", "print", _service(label)]).returncode == 0:
            log(9, "AGENT_LOADED")
            return True
        time.sleep(0.5)
    log(10, "AGENT_NOT_LOADED", code=done.returncode)
    return False


def _ours(path: Path) -> bool:
    try:
        arguments = plistlib.loads(path.read_bytes()).get("ProgramArguments") or [""]
    except (OSError, ValueError, ExpatError, AttributeError):
        return False
    return str(arguments[0]).endswith(f"/{APP_NAME}.app/Contents/MacOS/{APP_NAME}")


MARK = ".knowledge-os.json"
VISIBLE = {
    "Копия на диск.command": "exec \"$KWIZ_PYTHON\" {updater} disk --clone \"$KWIZ_CLONE\" --state \"$KWIZ_STATE\" --plist \"$KWIZ_PLIST\"\n",
    "Состояние.command": "exec {commands}/Status.command --words\n",
    "Обновление.command": "exec {commands}/Update.command\n",
}


def refresh_visible(config) -> Path | None:
    """`~/Knowledge OS` with the files a person opens, each written when it is not there. A folder of that name that holds something else is left
    alone, and ours is `~/Knowledge OS (<port>)`. Ours has a hidden mark with the install's ID. None when neither can be used, and when the
    programs in the small folder do not know what the files ask for: an update that was cut can have gone back to an earlier version."""
    setup = read(config.state, store_copy.SETUP)
    if not setup.get("install") or not _window_there(_commands(config)):
        return None
    lock = (Path.home() / APP_PLACE).with_name("visible.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as handle:         # one at a time in this home: two installations that begin together would mix their files
        fcntl.flock(handle, fcntl.LOCK_EX)
        return _refresh_visible(config, setup)


def _window_there(commands: Path) -> bool:
    """By the program itself: `care.py` stays behind when an update goes back, and the updater that asks need not be the one of that folder."""
    try:
        return b"care.disk_window(" in (commands / "updater.py").read_bytes()
    except OSError:
        return False


def _refresh_visible(config, setup: dict) -> Path | None:
    home, mark = Path.home(), {"format": 1, "install": setup["install"]}
    names = [APP_NAME, f"{APP_NAME} ({store_copy.agent_port(config.plist, setup.get('port'))[0]})"]
    places = [path for path in sorted(home.glob(APP_NAME + "*")) if store_copy.read_json(path / MARK) == mark] or [home / name for name in names]
    for folder in places:
        if folder.is_symlink() or os.path.lexists(folder) and not folder.is_dir():
            continue
        folder.mkdir(exist_ok=True)
        if store_copy.read_json(folder / MARK) != mark:
            if any(name not in (".DS_Store", MARK + ".tmp") for name in os.listdir(folder)):       # a mark that was cut is nobody's
                continue
            store_copy.write_atomic(folder / MARK, json.dumps(mark).encode(), 0o644)
        commands = _commands(config)
        head = f"#!/bin/sh\n# {APP_NAME}\n. {shlex.quote(str(commands / 'update.conf'))}\n"
        for name, text in VISIBLE.items():
            if not os.path.lexists(folder / name):
                text = text.format(commands=shlex.quote(str(commands)), updater=shlex.quote(str(commands / "updater.py")))
                store_copy.write_atomic(folder / name, (head + text).encode(), 0o755)
                log(8, "VISIBLE_FILE_WRITTEN")
        return folder
    log(9, "VISIBLE_FOLDER_TAKEN")
    return None


# ---- the disks ---------------------------------------------------------------------------------------------------------------

def _diskutil(*words) -> dict:
    try:
        value = plistlib.loads(run(["/usr/sbin/diskutil", *words], TOUCH_LIMIT_S).stdout)
    except (ValueError, ExpatError):
        return {}
    return value if isinstance(value, dict) else {}


def _room(folder) -> tuple:
    """The partition a folder lies on, and the bytes free there; (None, 0) when it does not answer. macOS lets everybody ask this."""
    found = re.search(r"^/dev/(disk\d+s\d+)\S*\s+\d+\s+\d+\s+(\d+)", run(["/bin/df", "-P", folder], TOUCH_LIMIT_S).stdout.decode(errors="replace"), re.M)
    return (found[1], int(found[2]) * 512) if found else (None, 0)


def _volumes() -> dict | None:
    """By device, the volumes diskutil names: `{uuid, disks, physical, encrypted, roles, mount, format, writable}`. `disks` are the whole disks it
    lies on, `physical` that none of them is a disk image; `mount` is None for one that is locked, or ejected and still plugged in. None when
    diskutil does not say.

    From the lists of diskutil and mount alone. `diskutil info` reads the volume: macOS then asks in the name of the Terminal."""
    listed, boxes = _diskutil("list", "-plist", "physical"), _diskutil("apfs", "list", "-plist")
    if "WholeDisks" not in listed or "Containers" not in boxes:
        return None
    known: dict = {}
    for disk in listed.get("AllDisksAndPartitions") or []:
        for part in disk.get("Partitions") or []:
            known[part["DeviceIdentifier"]] = {"uuid": part.get("VolumeUUID"), "disks": {disk["DeviceIdentifier"]}, "encrypted": False, "roles": []}
    for box in boxes["Containers"]:
        on = {re.match(r"disk\d+", store["DeviceIdentifier"]).group() for store in box["PhysicalStores"]}
        for volume in box["Volumes"]:
            known[volume["DeviceIdentifier"]] = {"uuid": volume.get("APFSVolumeUUID"), "disks": on, "encrypted": bool(volume.get("FileVault")),
                                                 "roles": volume.get("Roles") or []}
    for about in known.values():
        about.update(mount=None, format=None, writable=False, physical=about["disks"] <= set(listed["WholeDisks"]))
    for line in run(["/sbin/mount"], TOUCH_LIMIT_S).stdout.decode(errors="replace").splitlines():
        found = re.fullmatch(r"/dev/(disk\d+s\d+) on (/.*) \((\w+), ([^()]*)\)", line)
        if found and found[1] in known:
            known[found[1]].update(mount=found[2], format=found[3], writable="read-only" not in found[4].split(", "))
    return known


def _name(mount: str) -> str:
    return store_copy.on_one_line(Path(mount).name.replace(":", "/"))


def disks(roots) -> list:
    """The volumes that can hold copies of a library whose folders are `roots`: writable, APFS or Mac OS Extended, on another physical disk. No
    disk image, no network volume, no APFS volume of Time Machine, no other format, and none without a UUID: it could not be told from another
    disk. `{uuid, name, mount, format, encrypted, free}`."""
    volumes, library, usable = _volumes() or {}, set(), []
    for root in roots:
        device = _room(root)[0]
        if device not in volumes:
            return []       # where the library lies is not known, so no disk can be called another one
        library |= volumes[device]["disks"]
    for device, about in volumes.items():
        if not (about["mount"] or "").startswith("/Volumes/") or not about["uuid"] or not about["writable"] or not about["physical"] \
                or about["format"] not in ("apfs", "hfs") or about["disks"] & library or "Backup" in about["roles"]:
            continue
        there, free = _room(about["mount"])
        if there == device:         # else it does not answer
            usable.append({"uuid": about["uuid"], "name": _name(about["mount"]), "mount": about["mount"], "format": about["format"],
                           "encrypted": about["encrypted"], "free": free})
    return usable


def touch(what: str, *words, limit: float = TOUCH_LIMIT_S) -> dict:
    """One touch of the disk in a process of its own: `{cause, reason, …}`, `cause` None when all went well. One that has not answered in time is
    killed and not waited for: in the kernel it ends only when the disk answers. The question of macOS stays, and an answer counts for the next."""
    child = subprocess.Popen([sys.executable, "-B", str(Path(__file__).resolve()), "touch", what, *map(str, words)],
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        return json.loads(child.communicate(timeout=limit)[0])
    except ValueError:
        return {"cause": "copy_failed", "reason": "touch_failed"}
    except subprocess.TimeoutExpired:
        child.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.wait(1)
        child.stdout.close()
        return {"cause": "disk_silent", "reason": None}


def probe(folder, make: bool = False) -> dict:
    """Can this folder take a copy now? Lists it, then writes, flushes, reads and removes a small file. `make`: it and the one above it are made
    first when they are not there. `{cause, reason, free}`; `reason` names what the causes of the spec do not."""
    return touch("make" if make else "probe", folder)


def reach(disk: dict, make: bool = False) -> tuple:
    """The chosen disk by its UUID, wherever macOS has mounted it now: `(the folder of the copies there, what probe says)`. Without it the folder is
    None, and nothing is written, also when another disk lies at the place it had."""
    volumes = _volumes()
    if volumes is None:
        return None, {"cause": "disk_silent"}
    same = [about["mount"] for about in volumes.values() if about["uuid"] == disk["uuid"] and about["physical"]]
    mounts, former = [mount for mount in same if mount], str(Path(disk["folder"]).parents[1])
    if not mounts:
        return None, {"cause": "disk_away", "reason": "disk_not_mounted" if same else None}
    folder = Path(former if former in mounts else mounts[0], *Path(disk["folder"]).parts[-2:])
    return folder, probe(folder, make)


def _volume(path: Path) -> Path:
    """The top of the disk a folder is on. An empty folder left in /Volumes after its disk went is this Mac's own disk, and never takes a copy."""
    if path.parts[:2] != ("/", "Volumes"):
        return path
    top = Path(*path.parts[:3])
    if os.stat(top).st_dev == os.stat(top.parent).st_dev:
        raise FileNotFoundError(errno.ENOENT, "not mounted")
    return top


def _touch(what: str, path: Path) -> dict:
    """The body of a touch. macOS asks at the first listing. A folder that is gone from a disk that is there is not a disk that is away."""
    if what == "losses":
        lost = store_copy.last_copy_originals(path).get("files") or []
        return {"lost": [loss["name"] or loss["original"] for loss in lost][:100]}
    if what == "copies":
        try:
            found = store_copy.copies_of(store_copy.Context(path, Path(".")))
        except store_copy.Refusal as refusal:
            return {"cause": "copy_failed", "reason": refusal.reason}
        # A damaged one in a folder that a person has renamed is left out: the name is his, and only an ID brings a copy back.
        found = [copy for copy in reversed(found) if store_copy.COPY_ID.fullmatch(copy["id"])]
        return {"total": len(found), "copies": [{"id": copy["id"], "date": copy["date"], "bytes": copy["bytes"], "missing": copy["originals_missing"],
                                                 "complete": copy["complete"], "problem": copy["reason"]} for copy in found[:LISTED]]}
    top = _volume(path)
    os.listdir(top)
    for folder, mode in ((path.parent, 0o755), (path, 0o700)):
        if what == "make":
            with contextlib.suppress(FileExistsError):
                folder.mkdir(mode)
        if folder.exists() and os.stat(folder).st_dev != os.stat(top).st_dev:       # a link that leads to another disk
            return {"cause": "copy_failed", "reason": "backup_folder_unsuitable"}
    try:
        os.listdir(path)
    except FileNotFoundError:
        os.listdir(top)
        return {"cause": "copy_failed", "reason": "backup_folder_missing"}
    data, small = os.urandom(4096), path / PROBE
    file = os.open(small, os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        os.write(file, data)
        store_copy.flush_to_device(file)
        os.lseek(file, 0, os.SEEK_SET)
        same = os.read(file, len(data)) == data
    finally:
        os.close(file)
        os.unlink(small)
    return {"free": shutil.disk_usage(path).free} if same else {"cause": "copy_failed", "reason": "copy_mismatch"}


# ---- one look ----------------------------------------------------------------------------------------------------------------

@contextlib.contextmanager
def _held(place: Path):
    """The lock on this file; False when somebody else has it. The system drops it when the process ends."""
    with open(place, "a") as handle:
        for attempt in range(5):
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if attempt == 4:
                    yield False
                    return
                time.sleep(0.1)     # the window and the page's server look at a lock by taking it for an instant
        yield True


@contextlib.contextmanager
def alone(state: Path):
    """One look at a time, a copy of hours included. By these locks the page's server sees that a look is at work (CopyDisk.ts). `care.lock` is held
    only where there is a schedule of copies. Where no disk was ever chosen that file is not there, also while a look runs an update or a restore: by
    the file alone the server would wait for a first copy, and call the schedule silent after some hours (StorageHealth.ts)."""
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    with _held(state / LOOK_LOCK) as mine:
        if mine and _scheduled(state):
            with _held(state / LOCK) as mine:
                yield mine
            return
        if mine:
            (state / LOCK).unlink(missing_ok=True)      # an earlier version left it wherever its window was opened
        yield mine


def _answer(port: int, path: str) -> dict:
    ask = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # a proxy of the Mac is not for its own address
    with ask.open(f"http://127.0.0.1:{port}{path}/operations/status", timeout=15) as answer:
        return json.loads(answer.read())


def _runs(config) -> bool:
    try:
        return bool(re.search(r"^\s*pid = \d+", updater.MacPlatform(config)._agent() or "", re.M))
    except updater.StepFailed:      # its LaunchAgent cannot be read
        return False


def at_work(config, roots: dict, wait: float = START_WAIT_S) -> dict | None:
    """`{clients, graph}`: how many pages are open, and whether a graph runs in any library: also one started by hand while failures have stopped
    the graph's own schedule, which the state then names, and the phase the run. None when the app does not say: then it is not closed. Right
    after login it may still be starting, and is asked again for `wait` seconds."""
    port = store_copy.agent_port(config.plist, read(config.state, store_copy.SETUP).get("port"))[0]
    end = time.monotonic() + wait
    while True:
        try:
            pages, graph = 0, False
            for name in [None, *store_copy.workspace_ids(roots["data"])]:
                try:
                    answer = _answer(port, f"/w/{name}" if name else "")
                except urllib.error.HTTPError as error:
                    error.close()
                    if name and error.code == 404:      # registered, and not served any more
                        continue
                    raise
                about = answer["services"]["graph"]
                pages, graph = max(pages, int(answer["clients"])), graph or about["state"] == "busy" or about.get("phase") is not None
            return {"clients": pages, "graph": graph}
        except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
            if time.monotonic() >= end or not _runs(config):
                return None
            time.sleep(5)


IN_THE_WAY = ("app_not_running", "graph_running", "tab_open")


def in_the_way(config, roots: dict, over_pages: bool) -> str | None:
    """What keeps the app from being closed now, as a cause: a graph run always, an open page unless `over_pages`. The look asks before it begins,
    and the updater once more right before it closes the app (`store backup --auto`, `update --auto`)."""
    work = at_work(config, roots)
    return "app_not_running" if work is None else "graph_running" if work["graph"] else "tab_open" if work["clients"] and not over_pages else None


def app_again(config, stuck: bool = False) -> bool:
    """The app runs again, whatever became of a copy. Under the updater's lock, so that an update that has closed it is not disturbed; a copy
    that hangs on its disk may keep that lock, and then the app is started without it. False when launchd does not take it."""
    lock, platform = updater.UpdaterLock(config.state), updater.MacPlatform(config)
    held = lock.acquire("store")
    try:
        if (held or stuck) and platform._agent() is None:
            loaded = platform.bootstrap() is not False
            log(9, "APP_STARTED_AGAIN", loaded=loaded)
            return loaded
    except updater.StepFailed:      # its LaunchAgent cannot be read: then `store backup` has not closed it either
        pass
    finally:
        lock.release()
    return True


def _not_loaded(config) -> bool:
    try:
        return updater.MacPlatform(config)._agent() is None
    except updater.StepFailed:
        return True


def command(config, *words, program: Path | None = None, builds: bool = False) -> tuple:
    """A command of the updater: `(exit code, the code in the brackets of its last sentence, whether it was stuck)`. One that uses no processor
    time for `STUCK_S` hangs on its disk and is ended; one that `builds` is not, for it only waits while other programs work. It has a session of its
    own: when the agent is unloaded the copy still goes on to its end. `program`: another updater than the installed one."""
    with tempfile.TemporaryFile() as said:
        child = subprocess.Popen([sys.executable, "-B", str(program or _commands(config) / "updater.py"), *map(str, words), "--clone", str(config.clone),
                                  "--state", str(config.state), "--plist", str(config.plist)],
                                 stdin=subprocess.DEVNULL, stdout=said, stderr=subprocess.DEVNULL, start_new_session=True)
        spent, moved, signals = None, time.monotonic(), [signal.SIGTERM, signal.SIGKILL]
        while True:
            try:
                child.wait(None if builds else WATCH_S)
                break
            except subprocess.TimeoutExpired:
                used = run(["/bin/ps", "-o", "time=", "-p", child.pid]).stdout
                if used != spent:
                    spent, moved = used, time.monotonic()
                elif time.monotonic() - moved > STUCK_S:
                    if not signals:
                        break
                    child.send_signal(signals.pop(0))       # the first lets it start the app itself
                    moved = time.monotonic() - STUCK_S + 120
        said.seek(0)
        found = re.findall(r"\(([a-z]+(?:_[a-z]+)*)(?:: [^\n]*)?\)$", said.read().decode(errors="replace"), re.M)
    return child.returncode, found[-1] if found else None, len(signals) < 2


def last_copy(state: Path) -> dict:
    """What the updater says of the last checked copy; `finished` is no moment when the record is there and cannot be read."""
    return read(state, store_copy.LAST_COPY) or ({"finished": "unreadable"} if os.path.lexists(Path(state) / store_copy.LAST_COPY) else {})


def finished_since(last: dict, at, now: float) -> bool:
    """Has a copy come to its end since `at`? A record from a time still to come does not say so."""
    return hours_since(last.get("finished"), now) != float("inf") and moment(last["finished"]) >= (moment(at) or float("inf"))


def chosen(own: dict) -> dict | None:
    """The disk of the copies. One without a UUID could be any disk of that name: it counts as not chosen."""
    disk = own.get("disk")
    return disk if isinstance(disk, dict) and disk.get("uuid") else None


def has_copy(own: dict, last: dict, now: float) -> bool:
    """Does a copy lie on the chosen disk? Also the one of a look that was cut: the copy is a process of its own and may have come to its end. Not
    when the disk was chosen since: that look and its copy were the former disk's. The page's server asks the same (CopyDisk.ts)."""
    disk = chosen(own) or {}
    return bool(disk.get("ready")) or bool(disk) and not disk.get("new") and finished_since(last, own.get("closing"), now)


@contextlib.contextmanager
def _one_by_one(state: Path):
    """For `care-request.json`: the window and the page may ask at the same moment, or while a look takes the wish before theirs. Without it the
    later wish could be mixed with the earlier one, or go with it unread."""
    with open(Path(state) / REQUEST_LOCK, "a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def take_request(state: Path, own: dict, now: float) -> dict:
    """What the window or the page asked for: `{id, pressed, met}`, or `{}`. `pressed`: the person is there. `met`: a copy has come to its end
    since on the chosen disk, the schedule's own. Otherwise the wish is kept, and a chosen disk however old the request is. Both, and in `asked`
    whose wish this look has to answer, are written down before the request goes: a look may be killed while macOS waits for its answer."""
    with _one_by_one(state):
        asked = read(state, REQUEST)
        if asked:
            at, disk = asked.get("at"), chosen(asked)
            met = not disk and has_copy(own, last_copy(state), now) and finished_since(last_copy(state), at, now)
            if disk:
                own["disk"] = {**disk, "at": stamp(now), "ready": False, "new": True}
                own.pop("failed", None)         # that was another disk, or the person has put this one right
            if not met:
                own["wish"] = at
            own["asked"] = {"id": asked.get("id"), "at": at}
            write(state, OWN, own)
            asked = {"id": asked.get("id"), "pressed": not met and hours_since(at, now) * 3600 <= REQUEST_LIVES_S, "met": met}
        with contextlib.suppress(FileNotFoundError):
            os.unlink(Path(state) / REQUEST)
    return asked


def plan(state: Path, own: dict, closed, now: float, pressed: bool = False) -> tuple:
    """`(due, resting, age)`. `age`: hours since the last checked copy, or since the disk was chosen when there is none. Due: that is a day, or the
    person wants a copy, or a chosen disk has none yet. Resting: a copy has failed, and until a day after `closed` the schedule does not close the
    app again; the person's own wish does."""
    disk, after = chosen(own), setting(state, "copy_after_hours", COPY_AFTER_HOURS)
    age = hours_since(last_copy(state).get("finished") or (disk or {}).get("at"), now)
    wanted = pressed or hours_since(own.get("wish"), now) < WISH_HOURS and not finished_since(last_copy(state), own.get("wish"), now)
    due = wanted or not disk or not disk["ready"] or age >= after
    held = bool(disk) and not wanted and (disk["ready"] or "failed" in own) and hours_since(closed, now) < after
    return due and (not held or "failed" in own), due and held and "failed" in own, age


def reach_waiting(disk: dict, make: bool = False, wait: bool = True) -> tuple:
    """`reach`, which waits for a disk that is on its way."""
    folder, found = reach(disk, make)
    for _ in range(MOUNT_WAIT_S // WATCH_S if wait else 0):
        if found.get("cause") == "disk_away":
            time.sleep(WATCH_S)
            folder, found = reach(disk, make)
    return folder, found


def _scheduled(state: Path) -> bool:
    """Has there been a schedule of copies here, also one whose disk is not known any more? Else the agent is there for the updates alone."""
    return any((Path(state) / name).exists() for name in (CARE, OWN, REQUEST))


def _holds_copies(state: Path, disk: dict | None) -> bool:
    """Is the folder that the updater writes its copies to on the chosen disk? Not before the first copy there."""
    backups = Path(read(state, store_copy.SETUP).get("backups") or "/")
    return bool(disk) and disk["ready"] and backups.parts[-2:] == Path(disk["folder"]).parts[-2:]


def _reach_copies(config, disk: dict | None, to_read: bool = False) -> dict:
    """What `probe` says of the folder that the updater writes its copies to. Where macOS has mounted the chosen disk at another place, `setup.json`
    then names that place. `to_read`: a disk that is full or read-only still gives its copies, and a person needs them then most."""
    state = Path(config.state)
    setup = read(state, store_copy.SETUP)
    folder, found = reach_waiting(disk) if _holds_copies(state, disk) else (None, probe(setup.get("backups")))
    if to_read and found.get("cause") in ("no_room", "disk_readonly"):
        found = {**found, "cause": None}
    if folder is not None and found.get("cause") is None and setup["backups"] != str(folder):
        lock = updater.UpdaterLock(state)
        if not lock.acquire("store"):
            return {"cause": "copy_failed", "reason": "busy"}
        write(state, store_copy.SETUP, {**setup, "backups": str(folder)})
        lock.release()
    return found


def take_back(config, disk: dict | None) -> bool:
    """An update that was cut is taken back here when its copy has to come back from the chosen disk: this program may read that disk, and the
    launcher may not (`wait_for_recovery` there, which asks for this look). True when that was tried: the look then ends, for the programs in the
    small folder may be others now.

    The updater of that update does it, under its lock, as for a person who opens «Состояние»: it closes the launcher that waits and starts the app
    again. Only where macOS has had the person's answer, so that it does not ask where nobody sits. And not once more after an attempt that had all
    it needed and failed: each one writes a whole store, and what is in the way is for the person."""
    state = Path(config.state)
    kept = state / "updates" / (updater.marked(config) or "-")
    journal = store_copy.read_json(kept / updater.JOURNAL)
    if not _holds_copies(state, disk) or not _answered().exists() or not (kept / "updater.py").is_file() or store_copy.recovery_failed(journal) \
            or not store_copy.recovery_needs_copy(state, journal):
        return False
    found = _reach_copies(config, disk)
    if found.get("cause") is not None:
        log(10, "RECOVERY_LEFT", cause=found["cause"])
        return False
    _, _, stuck = command(config, "recover", program=kept / "updater.py")
    settled = not updater.incomplete(config)
    app_again(config, stuck)            # one that has failed leaves the app closed: its launcher then says so
    log(9 if settled else 10, "RECOVERY_MADE", settled=settled)
    return True


def _ended(journal) -> bool:
    """Has this update come to an end? The page's server asks the same (`endOf` in AppUpdate.ts)."""
    return isinstance(journal, dict) and (journal.get("state") in updater.TERMINAL or journal.get("outcome") == "snapshot_failed")


def update_pending(state: Path, now: float, limit: float = REQUEST_LIVES_S) -> bool:
    """Was "Update now" pressed no longer than `limit` seconds ago, and has that update no end and no answer yet?"""
    asked = read(state, UPDATE)
    return (bool(asked) and hours_since(asked.get("at"), now) * 3600 <= limit and read(state, UPDATE_ANSWER).get("id") != asked.get("id")
            and not _ended(store_copy.read_json(Path(state) / "updates" / str(asked.get("id")) / updater.JOURNAL)))


def update_waits(state: Path) -> bool:
    """Is there a press that no look has taken yet? The folder of its update is what a look makes first, and the page's server looks for it too."""
    asked = read(state, UPDATE)
    return bool(asked) and not (Path(state) / "updates" / str(asked.get("id"))).exists()


def take_update(config, now: float, disk: dict | None) -> bool:
    """The page's button "Update now": the update is run here, by a copy of the updater, as Update.command does it. True when the look ends with that:
    the programs in the small folder may be others now.

    A press is run once and always answered. What a look that was cut has left is only answered: by the journal of that update, once the launcher or
    `take_back` has settled it, or, where it had not begun one, in `update-answer.json`. So is a press that no look has taken for `REQUEST_LIVES_S`: the
    person may be at work in the page again. The request goes last, when there is an answer and the app runs."""
    state, asked = Path(config.state), read(config.state, UPDATE)
    update_id = asked.get("id")
    if not isinstance(update_id, str) or not re.fullmatch(REQUEST_ID, update_id):       # it becomes the name of a folder
        with contextlib.suppress(FileNotFoundError):
            os.unlink(state / UPDATE)
        return False
    if (updater.lock_info(state) or {}).get("kind") == "update":
        return True             # this one, whose look was cut, or one that a person has started: a later look sees how it has ended
    kept = state / "updates" / update_id
    taken, answered = kept.exists(), read(state, UPDATE_ANSWER).get("id") == update_id
    runs = not taken and not answered and hours_since(asked.get("at"), now) * 3600 <= REQUEST_LIVES_S
    refused = None
    if runs:
        refused = _run_update(config, kept, disk)
    elif not answered and not (kept / updater.JOURNAL).exists():
        refused = "interrupted" if taken else "not_taken"
    if refused is not None:
        write(state, UPDATE_ANSWER, {"id": update_id, "at": stamp(time.time()), "reason": refused if re.fullmatch(CODE, refused) else "unexpected"})
        updater.event(9, "care", "UPDATE_REFUSED", update_id, reason=refused)
    journal = updater.Journal(config, update_id)
    known = store_copy.read_json(journal.path)
    if isinstance(known, dict) and not _ended(known) and not updater.incomplete(config):
        journal.data = known    # cut before its mark was set: nothing has changed, and no recovery knows of it
        journal.move("abandoned", "interrupted")
    running = not (taken or runs) or app_again(config)
    if running and not update_pending(state, now, float("inf")):
        with _one_by_one(state):
            if read(state, UPDATE).get("id") == update_id:
                os.unlink(state / UPDATE)
    return runs


def _run_update(config, kept: Path, disk: dict | None) -> str | None:
    """Runs the update in `kept`, and gives the code of a refusal that came before its journal."""
    state = Path(config.state)
    try:
        with _one_by_one(state):
            if read(state, UPDATE).get("id") != kept.name:      # until its folder is there a later press may have its place (release.py)
                return None                                     # and the next look runs that one
            kept.mkdir(parents=True)
        updater.event(9, "care", "UPDATE_TAKEN", kept.name)
        for name in UPDATE_PROGRAMS:
            shutil.copyfile(_commands(config) / name, kept / name)
    except OSError as error:
        return store_copy.reason_of(error)[0]
    # The updater reads that disk without a limit, and nobody would see that it waits. Where it has a code of its own for the cause, that is given.
    found = _reach_copies(config, disk)
    if found.get("cause") is not None:
        return {"disk_away": "backup_folder_missing", "no_room": "insufficient_space",
                "copy_failed": found.get("reason") or "unexpected"}.get(found["cause"], found["cause"])
    code, reason, _ = command(config, "update", "--package", state / "release" / "package", "--update-id", kept.name, "--auto", "--over-pages",
                              program=kept / "updater.py", builds=True)
    if not (kept / updater.JOURNAL).exists():
        return "busy" if code == 4 else reason or ("interrupted" if code < 0 else "unexpected")
    if updater.marked(config) == kept.name and read(kept, updater.JOURNAL).get("state") != "rollback_failed":
        command(config, "recover", program=kept / "updater.py", builds=True)       # it was killed: nobody else would settle it while the app runs
    return None


# ---- a restore that the page asks for -------------------------------------------------------------------------------------------

ASKS = {"copies": "list", "restore": "restore", "back": "back"}         # the words after `updater.py disk`, and the `kind` of each request
SHUT = ("disk_away", "disk_refused", "disk_rights", "disk_silent")      # a disk in this way gives no copy
OF_THE_COPY = ("copies_away", "copy_unreadable", "copy_not_read", "copy_damaged", "copy_mismatch", "io_error")     # also said when its disk goes meanwhile


def restore_waits(state: Path) -> bool:
    """Is there a request of these three that no look has taken yet?"""
    asked = read(state, RESTORE)
    return bool(asked) and read(state, RESTORE_STATE).get("id") != asked.get("id")


def restore_pending(state: Path, now: float) -> bool:
    """Has the last request of these three no end yet? One that no look has taken in time is run no more, and a later one may have its place."""
    asked = read(state, RESTORE)
    if restore_waits(state):
        return hours_since(asked.get("at"), now) * 3600 <= REQUEST_LIVES_S
    return bool(asked) and read(state, RESTORE_STATE).get("ended") is None


def take_restore(config, now: float, disk: dict | None) -> dict | None:
    """The list of the copies, a restore or the way back. Gives what `look` gives when it ends with that, and None when there was nothing to run.

    A request is run at most once: that it is taken is written down before anything runs. What a look that was cut has left is only answered, by the
    entry that its command wrote in `restores/`, and not while that command, a process of its own, is still at work. So is a request that no look has
    taken for `REQUEST_LIVES_S`. The request goes last, when there is an answer and the app runs."""
    state, asked, known = Path(config.state), read(config.state, RESTORE), read(config.state, RESTORE_STATE)
    if not asked:
        return None
    request, kind, copy = asked.get("id"), asked.get("kind"), asked.get("copy")
    if not isinstance(request, str) or not re.fullmatch(REQUEST_ID, request) or kind not in ASKS.values() \
            or kind == "restore" and not store_copy.COPY_ID.fullmatch(str(copy)):
        _forget_restore(state, request)
        return None
    taken, runs, running = known.get("id") == request, False, True
    if not taken:
        date = next((item["date"] for item in read(state, RESTORE_COPIES).get("copies") or [] if item["id"] == copy), None)
        with _one_by_one(state):
            if read(state, RESTORE).get("id") != request:       # a later one has its place, and the next look runs that
                return {"restore": None}
            known = {"format": 1, "id": request, "kind": kind, "copy": copy, "copyDate": date, "at": stamp(time.time()), "ended": None, "outcome": None,
                     "reason": None, "switched": known.get("switched")}
            runs = hours_since(asked.get("at"), now) * 3600 <= REQUEST_LIVES_S
            if runs:
                write(state, RESTORE_STATE, known)
    elif known.get("ended") is None and updater.lock_info(state) is not None:
        return {}               # a later look sees how it has ended
    if known.get("ended") is not None:          # that look could not start the app, or was cut right before its end
        running = kind == "list" or app_again(config)
    else:
        if runs:
            updater.event(9, "care", "RESTORE_TAKEN", request, kind=kind)
            outcome, reason, running = (_list_copies if kind == "list" else _run_restore)(config, known, disk)
        elif not taken:
            outcome, reason = "refused", "not_taken"
        elif kind == "list":
            outcome, reason = "refused", "interrupted"
        else:
            outcome, running = _restore_ended(config, known, None)
            reason = "interrupted"
        reason = None if outcome == "done" else reason
        # `generation`: the library in use at this end. Once a restore has put another in its place, that end is not true any more (RestoreCopy.ts).
        known.update(ended=stamp(time.time()), outcome=outcome, reason=reason, generation=read(state, "generation.json").get("generation"))
        entry = {} if kind == "list" else _switch_of(state, known)
        pointer = entry.get("pointer") or {}
        if outcome == "done" and kind != "list":
            former = pointer.get("previous") or {}
            known["switched"] = {"kind": kind, "copyDate": known["copyDate"], "at": entry.get("at"), "generation": pointer.get("generation"),
                                 "from": [former["generation"]] if former else []}
        elif kind == "back" and known["switched"] and entry.get("stage") in ("switched", "reverted"):
            # That way back is undone, and `settle` may have left the same former library under the number it had meanwhile.
            known["switched"]["from"] = [*(known["switched"].get("from") or []), pointer.get("generation")]
        write(state, RESTORE_STATE, known)
        updater.event(10 if outcome in ("returned", "stuck") else 9, "care", "RESTORE_ANSWERED", request, kind=kind, outcome=outcome,
                      **({"reason": reason} if reason else {}))
    if running:
        _forget_restore(state, request)
    return {"restore": known["outcome"]} if runs else None


def _forget_restore(state: Path, request) -> None:
    with _one_by_one(state), contextlib.suppress(FileNotFoundError):
        if read(state, RESTORE).get("id") == request:
            os.unlink(state / RESTORE)


def _shut(found: dict) -> str | None:
    """Why the copies cannot be read, as one code, from what `touch` says."""
    return found.get("reason") or "unexpected" if found.get("cause") == "copy_failed" else found.get("cause")


def _why_no_copy(state: Path, reason: str) -> str:
    """After a failure to read a copy: the disk itself says whether it is still there. A copy whose disk was pulled out is not a damaged one."""
    cause = probe(read(state, store_copy.SETUP).get("backups")).get("cause") if reason in OF_THE_COPY else None
    return cause if cause in SHUT else reason


def _list_copies(config, known: dict, disk: dict | None) -> tuple:
    """`(outcome, reason, True)`: the app is not closed for this. The former list stays when the copies cannot be read."""
    state = Path(config.state)
    found = _reach_copies(config, disk, to_read=True)
    if found.get("cause") is None:
        found = touch("copies", state, limit=LIST_LIMIT_S)
    if "copies" not in found:
        return "refused", _why_no_copy(state, _shut(found)), True
    write(state, RESTORE_COPIES, {"format": 1, "id": known["id"], "at": stamp(time.time()), **found})
    return "done", None, True


def _run_restore(config, known: dict, disk: dict | None) -> tuple:
    """`(outcome, reason, does the app run)`. The updater refuses with its code 2 as long as it has not closed the app."""
    state, restore = Path(config.state), known["kind"] == "restore"
    if updater.incomplete(config):          # the updater would first settle that one, and close the app for it
        return "refused", "update_incomplete", True
    shut = _shut(_reach_copies(config, disk, to_read=True)) if restore else None        # the way back needs no copy
    if shut is not None:
        return "refused", shut, True
    code, reason, stuck = command(config, "store", *(("restore", known["copy"]) if restore else ("back",)), "--auto", "--over-pages")
    outcome, running = _restore_ended(config, known, code, stuck)
    if stuck and restore:
        return outcome, "disk_silent", running
    return outcome, _why_no_copy(state, reason) if reason else "interrupted" if code is None or code < 0 else "unexpected", running


def _restore_ended(config, known: dict, code: int | None, stuck: bool = False) -> tuple:
    """`(outcome, does the app run)` of a `store restore` or `store back` that is not at work any more. `code`: None when its look was cut.

    A switch that it has left open is settled first, as «Состояние» does it: else the launcher would, some seconds after this answer."""
    if code == 2:
        return "refused", app_again(config)
    state = Path(config.state)
    for _ in range(MOUNT_WAIT_S // WATCH_S):
        if not (updater.marked(config) or "").startswith("restore-") or command(config, "recover")[0] != 3:
            break
        time.sleep(WATCH_S)         # 3: the launcher is at it
    running, stage = app_again(config, stuck), _switch_of(state, known).get("stage")
    if updater.incomplete(config):
        return "stuck", running
    if code == 0 or stage == "done":
        return "done", running
    return "returned" if code == 1 or stage == "reverted" else "refused", running


def _switch_of(state: Path, known: dict) -> dict:
    """The entry in `restores/` that the command of this request has left, `{}` when it had not come so far. The updater writes it before it closes the
    app, and in `stage` how far the switch is."""
    entries = [store_copy.read_json(path) for path in (state / store_copy.RESTORES).glob("*.json")]
    since = moment(known.get("at")) or float("inf")
    return min((entry for entry in entries if isinstance(entry, dict) and entry.get("command") == known["kind"] and entry.get("copy") == known["copy"]
                and (moment(entry.get("at")) or 0) >= since), key=lambda entry: entry["at"], default={})


def look(config, now: float) -> dict:
    """One look: is an update asked for, or a restore; else, is a copy due, may it be made now, and if so it is made. Gives what `care.json` holds after
    it, `{"restore": its outcome}` after a restore, and `{}` when another look is still at work, after an update, and where no disk was ever chosen. The app
    is closed by the updater alone, and for a copy by the schedule at most once in `copy_after_hours`."""
    state = Path(config.state)
    with alone(state) as mine:
        if not mine:
            return {}
        started, began, own, before = time.monotonic(), time.time(), read(state, OWN), read(state, CARE)
        if take_update(config, now, chosen(own)):
            return {}
        restored = take_restore(config, now, chosen(own))
        if restored is not None or not (state / LOCK).exists():      # no disk was chosen when this look began (`alone`)
            return restored or {}
        clock = lambda: now + time.time() - began   # noqa: E731 - a copy may take hours, and what it leaves is then later than `now`
        asked = take_request(state, own, now)
        pressed, disk = asked.get("pressed", False), chosen(own)
        # A wish whose look was killed: this one answers for it, unless the copy of that look, a process of its own, is still at work.
        copying = "closing" in own and (updater.lock_info(state) or {}).get("kind") == "store"
        left = None if asked or copying else own.get("asked")
        came = bool(left) and has_copy(own, last_copy(state), now) and finished_since(last_copy(state), left.get("at"), now)

        def end(cause, reason=None, copied=False) -> dict:
            """Writes what this look found. `cause` as it was before keeps the moment since when."""
            at = stamp(clock())
            if cause == "copy_failed" and not re.fullmatch(CODE, reason or ""):
                reason = "unexpected"
            care = {"format": 1, "lookedAt": at, "closedAt": before.get("closedAt"), "cause": cause, "kit": before.get("kit"),
                    "causeSince": None if cause is None else before.get("causeSince") if cause == before.get("cause") else at}
            if cause and re.fullmatch(CODE, reason or ""):          # a code for the page, and never a path or a message
                care["reason"] = reason
            if asked:
                own["answer"] = {"id": asked["id"], "cause": cause, "reason": care.get("reason"), "since": care["causeSince"], "copied": copied or asked["met"]}
            elif left:
                made = copied or came
                own["answer"] = {"id": left["id"], "cause": None if made else "copy_failed", "reason": None if made else "interrupted",
                                 "since": None if made else at, "copied": made}
            if asked or left:
                own.pop("asked", None)
            write(state, CARE, care)
            write(state, OWN, own)
            _tell(config, own, clock(), bool(asked.get("met") or copied and wish))
            return care

        if disk and disk["ready"] and finished_since(last_copy(state), own.get("wish"), now):       # by a copy the person made in another way
            del own["wish"]
        ctx, wish = store_copy.Context(state, config.clone), own.get("wish")
        busy, held = updater.lock_info(state) is not None, updater.incomplete(config)
        if held and not busy and take_back(config, disk):
            return end("copy_failed", "busy") if asked and not asked["met"] else end(None)
        if not busy and not held and ("closing" in own or own.get("down")):     # the look that closed the app was cut, or launchd had not taken it back
            cut = own.pop("closing", None)
            if cut and disk:
                before["closedAt"] = cut
                if disk.get("new"):         # chosen meanwhile: that look and its copy were the former disk's
                    pass
                elif finished_since(last_copy(state), cut, now):       # its copy, a process of its own, came to its end
                    disk["ready"] = True
                    own.pop("failed", None)
                else:
                    own["failed"] = "interrupted"
            own["down"] = not app_again(config)
            write(state, OWN, own)
        due, resting, age = plan(state, own, before.get("closedAt"), now, pressed)
        if busy:
            return end("copy_failed", own["failed"] if resting else "busy") if due else end(None)

        folder = cause = reason = None
        over_pages = pressed or age >= TAB_HOURS + max(0, setting(state, "copy_after_hours", COPY_AFTER_HOURS) - COPY_AFTER_HOURS)
        if due and (held or not ctx.ready or not disk):         # nothing is copied by itself before a disk is chosen
            cause = "copy_failed"
            reason = "update_incomplete" if held else "disk_not_chosen" if ctx.ready else "not_set_up" if ctx.setup is None else "pointer_unreadable"
        elif due:
            folder, found = reach_waiting(disk, not disk["ready"], not pressed)
            # A later wish ends this wait, and so does the button of an update or of a restore: the next look, right after this one, takes it.
            while pressed and found.get("cause") == "disk_silent" and time.monotonic() - started < ANSWER_WAIT_S and not (state / REQUEST).exists() \
                    and not update_waits(state) and not restore_waits(state):
                time.sleep(1)
                folder, found = reach(disk, not disk["ready"])
            cause, reason = found.get("cause"), found.get("reason")
            if folder is not None:
                disk.update(folder=str(folder), name=_name(folder.parents[1]))
                if cause not in ("disk_away", "disk_silent"):       # macOS has its answer, and asks no more
                    _answered().parent.mkdir(parents=True, exist_ok=True)
                    _answered().touch()
            if disk.pop("new", False):
                log(9, "DISK_CHOSEN", format=disk.get("format"), encrypted=disk.get("encrypted"), free=disk.get("free"), folder=cause or "ok")
            if cause is None and resting:
                cause, reason = "copy_failed", own["failed"]
            cause = cause or in_the_way(config, ctx.roots, over_pages)
        log(8, "CARE_LOOKED", cause=cause or "none", due=due, asked=pressed, **({"reason": reason} if reason else {}))
        if not due or cause is not None:
            return end(cause, reason)

        if not disk["ready"] or ctx.backups != folder:      # a chosen disk, also the same one again, or one macOS has mounted at another place
            code, reason, _ = command(config, "setup", "--backups", folder, "--folder", _commands(config))
            reason = None if code == 0 else reason or "unexpected"          # it takes its time, and a graph may have begun meanwhile
            cause = in_the_way(config, ctx.roots, over_pages) if code == 0 else _true_cause(folder, reason)
            if cause is not None:
                log(8 if code == 0 else 10, "CARE_LOOKED", cause=cause, due=True, asked=pressed, **({"reason": reason} if reason else {}))
                return end(cause, reason)
        former, before["closedAt"] = before.get("closedAt"), stamp(clock())
        own["closing"] = before["closedAt"]
        own.pop("wish", None)
        write(state, OWN, own)
        write(state, CARE, {"format": 1, "lookedAt": before["closedAt"], "closedAt": before["closedAt"], "cause": None, "causeSince": None, "kit": before.get("kit")})
        closed = time.time()
        code, reason, stuck = command(config, "store", "backup", "--auto", *(["--over-pages"] if over_pages else []))
        reason = "copy_stuck" if stuck else reason if re.fullmatch(CODE, reason or "") else "unexpected"
        own["down"] = not app_again(config, stuck)
        del own["closing"]
        if code in (0, 3):
            last = last_copy(state)
            disk["ready"] = True
            own.pop("failed", None)
            own.update(copy=last.get("id"), took=round(time.time() - closed), free=probe(folder).get("free"),
                       lost=touch("losses", state).get("lost") or [] if code == 3 else [])
            return end(None, copied=True)
        if code == 2:       # refused before the app was closed
            before["closedAt"] = former
            if wish:
                own["wish"] = wish
        else:
            own["failed"] = reason          # until the next attempt, whatever holds that up meanwhile
        if code == 2 and reason in IN_THE_WAY:          # it began after this look had asked: nothing was closed and nothing has failed
            log(8, "CARE_LOOKED", cause=reason, due=True, asked=pressed)
            return end(reason)
        cause = "disk_silent" if stuck else _true_cause(folder, reason)
        log(10, "CARE_LOOKED", cause=cause, due=True, asked=pressed, reason=reason)
        return end(cause, reason)


def look_on(config) -> None:
    """A look, and one more for a wish, an update or a restore that was asked for meanwhile: launchd starts no second one beside it, a copy takes
    hours, and then the wish would lie there until the next hour."""
    state = Path(config.state)
    while True:
        held = updater.incomplete(config)       # after it the programs in the small folder may be others (`take_back`)
        if not look(config, time.time()) or held or not ((state / REQUEST).exists() or update_waits(state) or restore_waits(state)):
            return


def _true_cause(folder: Path, reason: str) -> str:
    """After a failure: what the disk itself says now, else no room, else only that the copy failed."""
    if reason == "busy":            # that has nothing to do with the disk
        return "copy_failed"
    return probe(folder).get("cause") or ("no_room" if reason == "insufficient_space" else "copy_failed")


# ---- the words ---------------------------------------------------------------------------------------------------------------

MONTHS = "января февраля марта апреля мая июня июля августа сентября октября ноября декабря".split()
WHY = {
    "disk_away": "диск для копий не подключён. Подключите его, и следующая копия сделается сама. Если вы его стёрли или заменили, выберите диск заново "
                 "в «Копия на диск».",
    "disk_refused": "macOS не разрешает Knowledge OS пользоваться диском для копий. Разрешите это в «Системные настройки» → «Конфиденциальность и безопасность» → "
                    "«Файлы и папки» → Knowledge OS → «Съемные тома». macOS спросит там пароль этого Mac.",
    "disk_silent": "диск для копий не отвечает. Возможно, macOS ждёт вашего ответа на экране этого Mac. Если вопроса нет, отключите диск и подключите снова.",
    "no_room": "на диске для копий не хватает места. Освободите его или выберите другой диск в «Копия на диск».",
    "disk_rights": "этот пользователь Mac не может записывать на диск для копий. Выберите другой диск в «Копия на диск».",
    "disk_readonly": "диск для копий доступен только для чтения. Выберите другой диск в «Копия на диск».",
    "graph_running": "{since}работает граф. Когда он закончит и страница Knowledge OS будет закрыта, копия сделается сама.",
    "tab_open": "открыта страница Knowledge OS. Закройте её, и копия сделается сама.",
    "app_not_running": "Knowledge OS не ответила, когда пришло время копии. Проверьте, открывается ли её страница.",
    "copy_failed": "последняя попытка не удалась, код {reason}. Проверьте, подключён ли диск, и сделайте копию сейчас в «Копия на диск». Если не получится снова, "
                   "сообщите этот код тому, кто вам помогает.",
    "schedule_silent": "расписание копий не срабатывало{after}. Если этот Mac спал или был выключен, оно сработает в течение часа. Иначе проверьте, есть ли "
                       "место на диске самого Mac и включена ли Knowledge OS в «Системные настройки» → «Основные» → «Объекты входа и расширения».",
    "cause_unknown": "причина неизвестна: запись о последней проверке не читается или помечена будущим временем. В течение часа она напишется заново.",
}
NOT_MOUNTED = "диск для копий подключён, но не открыт. Введите его пароль, если macOS спрашивает, или отключите его и подключите снова. Копия сделается сама."
NOT_STARTED = ("macOS не запускает программу Knowledge OS для копий. Проверьте, включена ли она в «Системные настройки» → «Основные» → «Объекты входа и "
               "расширения».")
REASONS = {      # in place of the sentence of `copy_failed`; "by itself" only where another try can go well without the person. The page has them all too
    "update_incomplete": "обновление или восстановление Knowledge OS не закончено. Пока оно не закончится, копии не делаются.",
    "busy": "когда пришло время копии, шло обновление, восстановление или другая копия. Попытка повторится сама.",
    "disk_not_chosen": "диск для копий не выбран. Подключите внешний диск и откройте «Копия на диск».",
    "not_set_up": "эта установка Knowledge OS не настроена для копий и обновлений. Выполните setup, как сказано в инструкции по установке.",
    "pointer_unreadable": "не читается запись о том, где лежит библиотека, и Knowledge OS не запускается. Её возвращает команда store restore с номером последней копии.",
    "backup_folder_missing": "на диске нет папки с копиями. Верните её на место или выберите диск ещё раз в «Копия на диск».",
    "backup_folder_unsuitable": "папка на диске не подходит для копий этой библиотеки. Выберите другой диск в «Копия на диск».",
    "io_error": "при последней попытке файл или диск не прочитался. Проверьте, подключён ли диск. Попытка повторится сама.",
    "store_in_use": "при последней попытке данные библиотеки были ещё открыты в какой-то программе. Попытка повторится сама.",
    "port_in_use": "при последней попытке адрес Knowledge OS был занят другой программой. Попытка повторится сама.",
    "interrupted": "последняя попытка прервалась. Она повторится сама.",
    "launch_label_unknown": "не читается файл, которым macOS запускает Knowledge OS. Сообщите код launch_label_unknown тому, кто вам помогает.",
}

CHOOSE = "Выберите диск для копий. Копия будет делаться сама раз в день, пока диск подключён. На это время Knowledge OS закрывается."
NO_DISK = "Подходящего диска нет. Подключите внешний диск кабелем. Подходят диски в формате APFS или Mac OS Extended."
NOT_ENCRYPTED = "Диск «{}» не зашифрован: библиотеку прочтёт любой, у кого он окажется."
BEFORE_FIRST = ("Сейчас macOS спросит, разрешить ли программе Knowledge OS доступ к файлам на съёмном диске. Нажмите «Разрешить». Ещё macOS сообщит, "
                "что Knowledge OS может работать в фоне: так и должно быть.")
NOT_CHOSEN = "Диск для копий не выбран, поэтому копии сами не делаются. Подключите внешний диск и откройте «Копия на диск»."


def plural(number: int, one: str, few: str, many: str) -> str:
    form = many if 11 <= number % 100 <= 14 else one if number % 10 == 1 else few if 2 <= number % 10 <= 4 else many
    return f"{number} {form}"


def day(text) -> str:
    then = moment(text)
    if then is None:
        return "неизвестного времени"
    local = datetime.fromtimestamp(then)
    return f"{local.day} {MONTHS[local.month - 1]}, {local:%H:%M}"


def size(count: float) -> str:
    """As Finder shows it, in thousands."""
    unit, value = next(((unit, count / step) for unit, step in (("ТБ", 1e12), ("ГБ", 1e9), ("МБ", 1e6)) if count >= step), ("КБ", count / 1e3))
    return (f"{value:.1f}" if value < 10 and unit == "ТБ" else f"{value:.0f}").replace(".", ",") + " " + unit


def why(cause: str, reason: str | None = None, since=None) -> str:
    if cause == "copy_failed":
        return REASONS.get(reason) or WHY[cause].format(reason=reason or "unexpected")
    if reason == "disk_not_mounted":
        return NOT_MOUNTED
    known = moment(since) is not None
    return WHY[cause].format(since=f"с {day(since)} " if known else "", after=f" с {day(since)}" if known else "")


def looked_after(state: Path, now: float) -> tuple:
    """`(cause, reason, since)` as a person is to hear them. The page's server reads `care.json` in the same way (`lookedAfter` in
    StorageHealth.ts): one that says nothing still has the time it was written, and without one the schedule began with the choice of the disk."""
    care = read(state, CARE)
    at, silent = moment(care.get("lookedAt")), SILENT_HOURS * 3600

    def written(name) -> float | None:
        with contextlib.suppress(OSError):
            return os.stat(Path(state) / name).st_mtime
        return None
    if care.get("format") != 1 or at is None or at - now > silent or not (care.get("cause") is None or care["cause"] in WHY):
        if written(CARE) is not None:
            return ("schedule_silent", None, stamp(written(CARE))) if now - written(CARE) > silent else ("cause_unknown", None, None)
        care, at = {}, moment(read(state, REQUEST).get("at")) or written(OWN) or now
    return ("schedule_silent", None, stamp(at)) if now - at > silent else (care.get("cause"), care.get("reason"), care.get("causeSince"))


def _at_work(state: Path, own: dict) -> bool:
    """Is the copy being made for which the app was closed? The look holds its lock, and the copy, which may outlive it, the updater's."""
    if "closing" not in own:
        return False
    with alone(state) as idle:
        return not idle or (updater.lock_info(state) or {}).get("kind") == "store"


def words(config, now: float | None = None) -> list:
    """What «Состояние» says of the copies, one sentence or two a line, from the state folder alone. When the last copy is older than
    `notice_after_days`, first how old it is and why. A lost original is named apart from the age."""
    now, state = time.time() if now is None else now, Path(config.state)
    own, last, asked = read(state, OWN), last_copy(state), read(state, REQUEST)
    same = chosen(asked) and asked["disk"]["uuid"] == (chosen(own) or {}).get("uuid")
    if chosen(asked):               # and no look has taken it yet
        own["disk"] = {**asked["disk"], "at": asked.get("at"), "ready": False, "new": True}
    disk, copied = chosen(own), moment(last.get("finished")) is not None
    if disk:
        disk["ready"] = has_copy(own, last, now)        # the next look will see it too
    lines = []
    if own.get("down") and _not_loaded(config):         # Status starts it before it speaks, and only the next look takes the note back
        lines.append("Knowledge OS после копии не запустилась. В течение часа попытка повторится сама. Если и тогда не запустится, выйдите из системы и войдите снова.")
    making = _at_work(state, own)
    alarm = _alarm(state, own, last, now) if disk and not making else None
    if alarm:
        lines.append(alarm)
    if copied:
        took, line = own.get("took") if own.get("copy") == last.get("id") else None, f"Последняя копия: {day(last['finished'])}"
        if took is not None:
            line += ", заняла " + (f"{took // 3600} ч {took % 3600 // 60} мин" if took >= 3600 else f"{max(1, round(took / 60))} мин")
        line += "."
        if disk and disk["ready"]:
            line += f" Диск «{disk['name']}»"
            if own.get("free") and last.get("bytes"):
                line += f", хватит ещё примерно на {plural(int(own['free'] / (last['bytes'] * 1.05)), 'копию', 'копии', 'копий')}"
            line += "."
        lines.append(line)
    if disk and not (disk["ready"] and last):
        lines.append(f"Для копий выбран диск «{disk['name']}».")
    if making:
        lines.append(f"Копия делается с {day(own['closing'])}. Knowledge OS на это время закрыта и потом откроется сама."
                     + (" Эта копия ещё идёт на прежний диск, следующая сделается на выбранный." if disk and disk.get("new") and not same else ""))
    elif not disk:
        lines.append(NOT_CHOSEN)
    elif not alarm:
        cause, reason, since = _held_up(state, own, last, now)
        if cause:
            lines.append(f"Новая копия ждёт: {why(cause, reason, since)}")
        elif not (disk["ready"] and last):
            lines.append(f"Копия на него сделается сама{_soon(state, own, now)}.")
    lost = (last.get("originals_missing") or 0) + (last.get("originals_damaged") or 0)
    if lost:
        named = [f"«{store_copy.on_one_line(name)}»" for name in (own.get("lost") or [])[:5]] if own.get("copy") == last.get("id") else []
        listed = ": " + ", ".join(named) + (" и другие" if lost > len(named) else "") if named else ""
        lines.append(f"В последней копии нет целых оригиналов {plural(lost, 'файла', 'файлов', 'файлов')}{listed}. Их текст и история есть.")
    elif copied and last.get("complete") is False:
        lines.append("Последняя копия неполная: одна из баз не прочиталась.")
    if (state / ACCESS_KEYS).exists():         # SPEC-362. Not "keys are on": after a way back to 1.0.4 that would be false
        port = store_copy.agent_port(config.plist, read(state, store_copy.SETUP).get("port"))[0]
        lines.append(f"Для адреса http://127.0.0.1:{port} есть файл ключей доступа. Если страница просит ключ, а он потерян, удалите файл {state / ACCESS_KEYS} "
                     "(в Finder: «Переход» → «Переход к папке…», вставьте этот путь). Ключи выключатся сразу; включите их снова на странице «Models» и дайте "
                     "агентам новые ключи. Библиотека не затрагивается.")
    return lines


TAKEN_BACK = ("Последнее обновление не дошло до конца. Knowledge OS вернулась к прежней версии, библиотека такая, какой была перед ним. Обновить "
              "Knowledge OS можно ещё раз на её странице или через файл «Обновление».")


RESTORING = "Сейчас идёт восстановление библиотеки. Дождитесь его конца: Knowledge OS откроется сама."
NOT_RESTORED = ("Восстановление библиотеки не дошло до конца, и закончить его сейчас не получилось. Прежняя библиотека цела. Проверьте, есть ли место на "
                "диске этого Mac, и откройте «Состояние» ещё раз.")


def waits(config) -> str | None:
    """What «Состояние» says of an update that was cut and cannot be taken back yet: which disk it needs, and what to do. Also of a restore that is not
    settled. None when nothing is needed."""
    if (updater.marked(config) or "").startswith("restore-"):
        return RESTORING if updater.lock_info(config.state) else NOT_RESTORED
    journal = updater.Journal.open(config)
    missing = updater._disks_missing(config, journal) if journal and updater.incomplete(config) and journal.update_id == updater.marked(config) else []
    if not missing:
        return None
    folder = Path(missing[0]).parent
    disk = folder.parts[2] if folder.parts[1:2] == ("Volumes",) and len(folder.parts) > 2 else None
    what = "копия библиотеки, сделанная перед ним" if str(folder) == read(config.state, store_copy.SETUP).get("backups") else "сама библиотека"
    text = f"Последнее обновление не дошло до конца. Чтобы Knowledge OS вернулась к прежней версии, нужна {what}: " + (f"диск «{disk}». " if disk else f"папка {folder}. ")
    if updater.refused(missing[0]):
        return text + ("macOS не разрешает Терминалу её прочесть. Разрешите это в «Системные настройки» → «Конфиденциальность и безопасность» → «Файлы и папки» → "
                       "Терминал → «Съемные тома» и откройте «Состояние» ещё раз.")
    return text + ("Сейчас этот диск не подключён. Подключите его" if disk else "Сейчас этой папки нет. Верните её") + (
        ", и Knowledge OS откроется сама. Если через несколько минут её страница не открывается, откройте «Состояние» ещё раз.")


def _held_up(state: Path, own: dict, last: dict, now: float) -> tuple:
    """`looked_after`, and what it cannot know: the look that closed the app was cut and wrote no more."""
    cause, reason, since = looked_after(state, now)
    if cause is None and "closing" in own and not finished_since(last, own["closing"], now):
        return "copy_failed", "interrupted", None
    return cause, reason, since


def _soon(state: Path, own: dict, now: float) -> str:
    """The look comes every hour, and makes a copy only when one is due and the app may be closed for it."""
    due, resting, _ = plan(state, own, read(state, CARE).get("closedAt"), now)
    return " в течение часа" if due and not resting else ""


def _alarm(state: Path, own: dict, last: dict, now: float) -> str | None:
    """From `notice_after_days` on without a copy: how old the last one is and why there is none. Also the notification, so it names no disk."""
    age = plan(state, own, None, now)[2]
    if age < setting(state, "notice_after_days", NOTICE_AFTER_DAYS) * 24:
        return None
    head = ("Копии этой библиотеки ещё нет" if not last else "Запись о последней копии не читается, поэтому её возраст неизвестен" if moment(last["finished"]) is None
            else "Возраст последней копии неизвестен" if age == float("inf") else f"Последней копии этой библиотеки {plural(int(age // 24), 'день', 'дня', 'дней')}")
    cause, reason, since = _held_up(state, own, last, now)
    return f"{head}: {why(cause, reason, since)}" if cause else f"{head}. Следующая сделается сама{_soon(state, own, now)}."


def notify(text: str) -> None:
    """In the name of the app: macOS counts osascript as its child. The words go as an argument and never into the script."""
    run(["/usr/bin/osascript", "-e", "on run argv", "-e", f'display notification (item 1 of argv) with title "{APP_NAME}"', "-e", "end run", text])


def _tell(config, own: dict, now: float, copied: bool) -> None:
    """One notification a day from `notice_after_days` on. And one after a copy the person asked for: he may have closed the window."""
    last = last_copy(config.state)
    if copied:
        notify(f"Копия сделана: {day(last.get('finished'))}. Дальше копии делаются сами, пока диск подключён.")
        return
    alarm = _alarm(config.state, own, last, now) if hours_since(own.get("noticedAt"), now) >= NOTICE_EVERY_HOURS else None
    if alarm:
        own["noticedAt"] = stamp(now)
        write(config.state, OWN, own)
        notify(alarm)


# ---- what the person asks for ------------------------------------------------------------------------------------------------

def _refusal(config, ctx) -> str | None:
    """Why no copy can be asked for in this installation at all, as a code; None when it can."""
    if not ctx.ready:
        return "not_set_up" if ctx.setup is None else "pointer_unreadable"
    try:
        _label(config)
    except updater.StepFailed:
        return "launch_label_unknown"
    return None


def _disk_named(state: Path) -> bool:
    return bool(chosen(read(state, OWN)) or chosen(read(state, REQUEST)))


def _wish(config, ctx, disk: dict | None) -> dict:
    """Writes down that a copy is wanted now, and on which disk when one was taken from the list (`disks`). The later wish takes the place of one
    that no look has taken yet, and keeps its disk when it names none: the person has seen that one named."""
    if disk:
        disk = {**disk, "folder": str(Path(disk["mount"]) / TOP / f"копии-{ctx.install[:8]}")}
        del disk["mount"]
    with _one_by_one(config.state):
        disk = disk or chosen(read(config.state, REQUEST))
        ops = read(config.state, "ops.json")
        if disk and "notice_after_days" not in ops:
            write(config.state, "ops.json", {**ops, "notice_after_days": NOTICE_AFTER_DAYS})
        asked = {"id": uuid.uuid4().hex, "at": stamp(time.time()), **({"disk": disk} if disk else {})}
        write(config.state, REQUEST, asked)
    return asked


def _kick(service: str) -> None:
    """The agent looks now, unless a look is at work."""
    run(["/bin/launchctl", "kickstart", service])


# ---- the page ----------------------------------------------------------------------------------------------------------------
# `updater.py disk list|choose|copy|copies|restore|back`, as the page's server starts them. One JSON line on stdout is the answer. A program that
# ends without one has failed, and the log has the kind of the failure.

@contextlib.contextmanager
def _failure_logged():
    try:
        yield
    except Exception as error:
        log(10, "CARE_FAILED", reason=type(error).__name__)
        raise


def _line(say, **values) -> None:
    say(json.dumps({"format": 1, **values}))        # ASCII alone: whatever letters a disk's name has, it can be printed


@_failure_logged()
def disk_list(config, say=print) -> int:
    ctx = store_copy.Context(config.state, config.clone)
    if not ctx.ready:       # where the library lies is not known, so neither is which disk is another one: that is not an empty list
        _line(say, refused=_refusal(config, ctx))
        return 1
    _line(say, disks=[{key: disk[key] for key in ("uuid", "name", "free", "encrypted")} for disk in disks(ctx.roots.values())])
    return 0


def disk_choose(config, wanted: str, unencrypted: bool, say=print) -> int:
    return _press(config, say, wanted, unencrypted)


def disk_copy(config, say=print) -> int:
    return _press(config, say)


@_failure_logged()
def _press(config, say, wanted: str | None = None, unencrypted: bool = False) -> int:
    """A button of the page: writes the wish down as the window does, says so in one line, and sees to it that a look takes it. `wanted`: the
    UUID of a disk that must stand in the list at this moment; None for a copy to the chosen one."""
    outlive_server()
    ctx = store_copy.Context(config.state, config.clone)
    refused, disk = _refusal(config, ctx), None
    if refused is None and wanted is None:
        refused = None if _disk_named(config.state) else "disk_not_chosen"
    elif refused is None:
        disk = next((disk for disk in disks(ctx.roots.values()) if disk["uuid"] == wanted), None)
        refused = "disk_not_found" if disk is None else None if disk["encrypted"] or unencrypted else "disk_not_encrypted"
    if refused is None and make_app() is None:
        refused = "app_failed"
    if refused is not None:
        _line(say, refused=refused)
        return 1
    service, asked = _service(_label(config)), _wish(config, ctx, disk)
    _line(say, id=asked["id"])
    _let_go()
    _see_it_taken(config, service, lambda: read(config.state, REQUEST).get("id") != asked["id"])        # or a later wish has its place
    return 0


@_failure_logged()
def restore_press(config, say, word: str, copy: str | None = None) -> int:
    """`disk copies`, `disk restore <ID>` and `disk back`: writes the request down, says so in one line, and sees to it that a look takes it."""
    outlive_server()
    state, kind = Path(config.state), ASKS[word]
    ctx = store_copy.Context(state, config.clone)
    asked = {"id": uuid.uuid4().hex, "at": stamp(time.time()), "kind": kind, **({"copy": copy} if copy else {})}
    refused = _refusal(config, ctx) or _no_restore(config, ctx, kind, copy)
    if refused is None:
        with _one_by_one(state):
            refused = _in_hand(state)       # once more: two presses may come together
            if refused is None:
                write(state, RESTORE, asked)
    if refused is not None:
        _line(say, refused=refused)
        if refused == "busy":       # of a look that was cut: only the next one answers it, and that may be an hour away
            _kick(_service(_label(config)))
        return 1
    _line(say, id=asked["id"])
    _let_go()
    _see_it_taken(config, _service(_label(config)), lambda: read(state, RESTORE).get("id") != asked["id"] or not restore_waits(state))
    return 0


def _in_hand(state: Path) -> str | None:
    """`busy` while a request of these three, or an update that was asked for, has no end yet."""
    now = time.time()
    updating = update_pending(state, now, REQUEST_LIVES_S if update_waits(state) else float("inf"))
    return "busy" if updating or restore_pending(state, now) else None


def _way_back(ctx) -> bool:
    """Is the generation in use the one that the last switch made, and `previous` the one it came from? Else `store back` would open another
    library than the page names. The page's server asks the same (`formerOf` in RestoreCopy.ts)."""
    last, former = read(ctx.state, RESTORE_STATE).get("switched") or {}, ctx.pointer.get("previous") or {}
    return ctx.pointer["generation"] == last.get("generation") and former.get("generation") in (last.get("from") or [])


def _no_restore(config, ctx, kind: str, copy: str | None) -> str | None:
    """What stands against the press, as a code."""
    refused = _in_hand(ctx.state)
    if refused is None and kind != "list" and updater.incomplete(config):
        refused = "update_incomplete"
    if refused is None and kind == "restore" and copy not in [item["id"] for item in read(ctx.state, RESTORE_COPIES).get("copies") or []]:
        refused = "copy_not_found"
    if refused is None and kind == "back" and not _way_back(ctx):
        refused = "no_former_store"
    if refused is None and make_app() is None:
        refused = "app_failed"
    if refused is None and kind != "list":          # an app that does not say is asked again right before it is closed
        work = at_work(config, ctx.roots, 0)
        refused = "graph_running" if work and work["graph"] else None
    return refused


def outlive_server() -> None:
    """A copy, a restore and an update close the server, and launchd then ends every program of the server's group."""
    with contextlib.suppress(OSError):      # it leads a session already
        os.setsid()


def _let_go() -> None:
    """The server has its line and may be gone soon: nothing is read from it or written to it any more, and it sees the end of the output."""
    nowhere = os.open(os.devnull, os.O_RDWR)
    for number in range(3):
        os.dup2(nowhere, number)


def _see_it_taken(config, service: str, taken) -> None:
    """Loads the agent, also one that is switched off in Login Items, and starts it again until a look has `taken` what was asked for. Not for longer
    than `TAKE_WAIT_S`: a look that is at work until then takes it at its end (`look_on`)."""
    end, pause = time.monotonic() + TAKE_WAIT_S, 1          # an agent that was loaded just now looks by itself
    write_agent(config, asked=True)
    while time.monotonic() < end:
        time.sleep(pause)
        if taken():
            return
        _kick(service)
        pause = KICK_S


# ---- «Копия на диск» ----------------------------------------------------------------------------------------------------------

class NoWindow(Exception):
    """osascript could not show a window: that is not a person who cancels."""


def _ask(script: list, *given) -> str | None:
    """What a window answered; None when the person has cancelled. The words are arguments of the script (`argv`), and never a part of it."""
    done = run(["/usr/bin/osascript", *(word for line in ["on run argv", *script, "end run"] for word in ("-e", line)), *given], None)
    if done.returncode != 0 and b"(-128)" not in done.stderr:
        raise NoWindow
    return done.stdout.decode().rstrip("\n") if done.returncode == 0 else None


def window(text: str, buttons: list, cancel: str | None = None) -> str | None:
    """The pressed button; the last one answers to Return, `cancel` to Escape."""
    return _ask(["set shown to rest of rest of argv",
                 f'display dialog (item 1 of argv) with title "{APP_NAME}" buttons shown default button (count of shown)'
                 + (" cancel button (item 2 of argv)" if cancel else ""), "return button returned of result"], text, cancel or "-", *buttons)


def pick(text: str, rows: list) -> int | None:
    chosen = _ask([f'set chosen to choose from list (rest of argv) with title "{APP_NAME}" with prompt (item 1 of argv) '
                   'OK button name "Выбрать" cancel button name "Отмена"', "if chosen is false then error number -128", "return item 1 of chosen"], text, *rows)
    return rows.index(chosen) if chosen in rows else None


def choose_disk(roots) -> dict | None:
    """The disk the person takes, or None: he has cancelled."""
    while True:
        found = disks(roots)
        if not found:
            if window(NO_DISK, ["Отмена", "Повторить"], "Отмена") is None:
                return None
            continue
        rows = [f"{disk['name']} — свободно {size(disk['free'])}" for disk in found]
        number = pick(CHOOSE, [row if rows.count(row) == 1 else f"{row} ({index + 1})" for index, row in enumerate(rows)])
        if number is None:
            return None
        if found[number]["encrypted"]:
            return found[number]
        answer = window(NOT_ENCRYPTED.format(found[number]["name"]), ["Другой диск", "Продолжить"])
        if answer == "Продолжить":
            return found[number]
        if answer is None:
            return None


def disk_window(config, say=print) -> int:
    """«Копия на диск», in the Terminal: which disk, or a copy now. It touches no disk: it writes down what is wanted and starts the agent, so
    macOS asks once and names Knowledge OS. Exit 0 also when the person cancels, and then nothing is changed; 1 when it could not be done."""
    try:
        return _disk_window(config, say)
    except NoWindow:
        say("macOS не показала окно. Откройте «Копия на диск» ещё раз. (window_failed)")
        return 1


def _disk_window(config, say) -> int:
    ctx = store_copy.Context(config.state, config.clone)
    refused = _refusal(config, ctx)
    if refused is not None:
        say("Копия не сделана: " + why("copy_failed", refused))
        return 1
    service, answer = _service(_label(config)), "Другой диск…"
    if _disk_named(config.state):
        answer = window("\n\n".join(words(config)), ["Другой диск…", "Закрыть", "Сделать копию сейчас"], "Закрыть")
        if answer is None:
            return 0
    disk = None
    if answer == "Другой диск…":
        disk = choose_disk(ctx.roots.values())
        if disk is None:
            return 0
        if not _answered().exists() and window(BEFORE_FIRST, ["Отмена", "Продолжить"], "Отмена") is None:
            return 0
    if make_app() is None:
        say("Не получилось создать программу Knowledge OS для копий. Ничего не изменено. (app_failed)")
        return 1
    asked = _wish(config, ctx, disk)
    write_agent(config, asked=True)
    return _wait_for(config, asked, service, say)


def _wait_for(config, asked: dict, service: str, say) -> int:
    """Until the look has answered. It is started again while the request lies there: the schedule's own look, or its copy, may just have been at
    work. A look that has taken the request and is gone without an answer was killed; the copy may still have come to its end. A wish of the page
    can take the place of this one, and then its answer ends the wait."""
    say("Сейчас проверяется диск, потом делается копия. На это время Knowledge OS закрывается и потом откроется сама. Это окно можно закрыть.")
    state = Path(config.state)

    def met(own) -> bool:
        """Is there a new copy, though no look has said so: of the look that was killed, or the schedule's own. The look that was killed before it
        took a chosen disk made its copy on the former one."""
        last, now, its = last_copy(state), time.time(), "disk" not in asked or (chosen(own) or {}).get("uuid") == asked["disk"]["uuid"]
        return its and has_copy(own, last, now) and finished_since(last, asked["at"], now)
    kicked, idle_since, text = time.monotonic() - 8, None, None         # an agent that was loaded just now looks by itself
    while True:
        answer = read(state, OWN).get("answer") or {}
        if answer.get("id") == asked["id"]:
            break
        if time.monotonic() - kicked > 10:
            waiting = (state / REQUEST).exists()
            with alone(state) as idle:      # else a look is at work, and this one waits for its end
                own = read(state, OWN)
            answer, kicked = own.get("answer") or {}, time.monotonic()
            if answer.get("id") == asked["id"]:
                break
            if not idle or updater.lock_info(state) is not None:
                idle_since = None
            elif not waiting:
                if "asked" in own or not answer:        # else the page has asked after this window
                    answer, text = {"copied": met(own)}, why("copy_failed", "interrupted")
                break
            elif idle_since is not None and kicked - idle_since > 60:
                answer, text = {"copied": met(own)}, NOT_STARTED
                break
            elif idle_since is None:
                idle_since = kicked
            if waiting:
                _kick(service)
        time.sleep(1)
    if answer.get("copied"):
        for line in words(config):
            say(line)
        return 0
    window(f"Копия пока не сделана: {text or why(answer['cause'] or 'cause_unknown', answer.get('reason'), answer.get('since'))}", ["Закрыть"])
    return 1


def main(argv: list) -> int:
    if argv[:1] == ["touch"]:
        try:
            print(json.dumps(_touch(argv[1], Path(argv[2]))))
        except OSError as error:
            print(json.dumps({"cause": CAUSES.get(error.errno, "copy_failed"), "reason": None if error.errno in CAUSES else errno.errorcode.get(error.errno, "io_error").lower()}))
        return 0
    parser = argparse.ArgumentParser(prog="care")
    parser.add_argument("command", choices=("look", "refresh"))
    parser.add_argument("--state", required=True, type=Path)
    args = parser.parse_args(argv)
    updater.configure_log()
    try:
        place = read(args.state, "launcher-config.json")
        config = updater.Config(clone=Path(place["clone"]), state=args.state, plist=Path(place["plist"]))
        refresh_visible(config) if args.command == "refresh" else look_on(config)
    except Exception as error:   # noqa: BLE001 - the next hour looks again; the log has the kind and never a path, which would name the disk
        log(10, "CARE_FAILED", reason=type(error).__name__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
