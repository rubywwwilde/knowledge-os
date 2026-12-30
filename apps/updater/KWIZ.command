#!/bin/sh
""":"
# Run in isolated mode even if the download folder contains Python modules.
if [ ! -x /usr/bin/python3 ] || ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
    echo 'Для обновления нужны инструменты Apple. Выполните xcode-select --install и снова откройте KWIZ.command.'
    exit 1
fi
exec /usr/bin/python3 -IBS "$0" "$@"
":"""
from __future__ import annotations

import fcntl
import hashlib
import inspect
import json
import os
import platform
import plistlib
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

LATEST = "https://api.github.com/repos/rubywwwilde/knowledge-os/releases/latest"
REMOTE = "https://github.com/rubywwwilde/knowledge-os.git"
SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
VERSION = re.compile(r"v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")
MODULES = ("mdfy-pipeline", "search")
COMMANDS = ("Upgrade.command", "Update.command", "Status.command", "store")
REQUIRED = (
    "package.json", "pnpm-lock.yaml", "pnpm-workspace.yaml", "apps/server/src/main.ts",
    *(f"apps/{module}/{name}" for module in MODULES for name in ("pyproject.toml", "uv.lock")),
    *("apps/updater/" + name for name in (
        *COMMANDS, "legacy_upgrade.py", "legacy_launch.py", "legacy_store.py",
        "discovery.py", "discovery_mcp.py", "upgrade_picker.py", "picker_ui.py", "graph_setup.py", "launcher.py",
        "ops.py", "store_copy.py", "care.py", "release.py", "updater.py")),
)

# Upstream SHASUMS256.txt, PyPI wheel digests and npm dist.integrity.
NODE = {
    "arm64": "372331b969779ab5d15b949884fc6eaf88d5afe87bde8ba881d6400b9100ffc4",
    "x64": "ffd5ee293467927f3ee731a553eb88fd1f48cf74eebc2d74a6babe4af228673b",
}
UV = {
    "arm64": ("8a/fa/f379be661316698f877e78f4c51e5044be0b6f390803387237ad92c4057f/"
              "uv-0.11.7-py3-none-macosx_11_0_arm64.whl",
              "162fa961a9a081dcea6e889c79f738a5ae56507047e4672964972e33c301bea9"),
    "x64": ("b2/f5/36ff27b01e60a88712628c8a5a6003b8e418883c24e084e506095844a797/"
            "uv-0.11.7-py3-none-macosx_10_12_x86_64.whl",
            "8b2fe1ec6775dad10183e3fdce430a5b37b7857d49763c884f3a67eaa8ca6f8a"),
}
PNPM = "11.10.0"
INTEGRITY = ("0b7f8b98060031904c017e3a41eb187a16d40eeb829b95c4f8cb03681761fc4a"
             "b53dd219115b9b447f4dce1a05a214764461e7d3703392a9f32f9511ce8c86c8")
BUILD = ("id", "tag", "commit", "directory")
SERVICE = ("plist", "source", "original")
OPERATION = uuid.uuid4().hex
LOCK = ()
UNFINISHED = "Обновление не завершено."
CLOSING = UNFINISHED


def trace(event, **facts):
    print(time.strftime("%Y-%m-%d %H:%M:%S"), f"[IMP:9][bootstrap][{event}]",
          f"operation_id={OPERATION}", *(f"{k}={v}" for k, v in facts.items()),
          file=sys.stderr, flush=True)


def say(message):
    print(message, flush=True)


def settled(message):
    """Say that the earlier upgrade is over. A failure before the next one starts must not call it unfinished."""
    global CLOSING
    CLOSING = "Новое обновление не начато."
    say(f"{message}\nГотовим последний выпуск для другой библиотеки.")


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def environment(tools=None):
    # No inherited Git URL substitutions, proxy credentials, package overrides or Python paths.
    path = SYSTEM_PATH if tools is None else f"{tools / 'bin'}:{SYSTEM_PATH}"
    return dict(HOME=str(Path.home().resolve()), PATH=path, LANG="en_US.UTF-8", LC_ALL="en_US.UTF-8",
                GIT_TERMINAL_PROMPT="0", GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
                GIT_NO_LAZY_FETCH="1", GIT_NO_REPLACE_OBJECTS="1", UV_NO_CONFIG="1",
                # UV_NO_CONFIG hides the modules' own setting for this. Without it the first start compiles, while the upgrade waits for it.
                UV_COMPILE_BYTECODE="1",
                npm_config_userconfig="/dev/null", npm_config_globalconfig="/dev/null", CI="1")


def command(stage, *args, cwd=None, tools=None, timeout=90):
    # Capture tool output privately. Registry responses and diagnostics can contain local details.
    try:
        result = subprocess.run(args, cwd=cwd or "/", env=environment(tools), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=timeout, pass_fds=LOCK)
    except (OSError, subprocess.SubprocessError) as exc:
        trace("COMMAND_FAILED", stage=stage, reason=type(exc).__name__)
        raise RuntimeError(stage) from None
    trace("COMMAND_EXIT", stage=stage, status=result.returncode)
    require(result.returncode == 0, stage)
    return result.stdout


def get_release():
    response = command("github", "/usr/bin/curl", "-q", "--silent", "--proto", "=https",
                       "--connect-timeout", "12", "--max-time", "40", "--max-filesize", "2097152",
                       "--write-out", "%{http_code}", LATEST)
    require(response[-3:] != b"404", "no_release")
    require(response[-3:] == b"200", "github")
    return response[:-3]


def release_tag(payload):
    require(isinstance(payload, dict) and payload.get("draft") is False
            and payload.get("prerelease") is False and isinstance(payload.get("published_at"), str)
            and isinstance(payload.get("tag_name"), str) and VERSION.fullmatch(payload["tag_name"]), "metadata")
    try:
        time.strptime(payload["published_at"], "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        raise RuntimeError("metadata") from None
    return payload["tag_name"]


def latest():
    say("Проверяем последний стабильный выпуск Knowledge OS на GitHub…")
    trace("RELEASE_LOOKUP")
    try:
        return release_tag(json.loads(get_release()))
    except (ValueError, TypeError, RecursionError):
        raise RuntimeError("metadata") from None


def git(app, stage, *args):
    out = command(stage, "/usr/bin/git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null",
                  "-c", "core.fsmonitor=false", "-c", "http.followRedirects=false", *args,
                  cwd=app, timeout=600 if stage in ("clone", "tag") else 90)
    return os.fsdecode(out).rstrip("\n")


def checkout(app, tag):
    require(VERSION.fullmatch(tag) and not os.path.lexists(app), "destination")
    say(f"Загружаем выпуск {tag} с GitHub…")
    git(app.parent, "clone", "clone", "--no-local", "--no-checkout", "--single-branch",
        "--branch", "main", "--no-tags", REMOTE, str(app))
    ref = "refs/tags/" + tag
    git(app, "tag", "fetch", "--no-tags", "origin", f"{ref}:{ref}")
    commit = git(app, "tag", "rev-parse", "--verify", ref + "^{commit}")
    require(re.fullmatch("[a-f0-9]{40}", commit), "tag")
    git(app, "ancestry", "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    git(app, "checkout", "checkout", "--detach", commit)
    trace("RELEASE_PINNED", tag=tag, commit=commit)
    return commit


def verify(app, tag, commit):
    require(VERSION.fullmatch(tag) and re.fullmatch("[a-f0-9]{40}", commit)
            and (app / ".git").is_dir() and not (app / ".git").is_symlink()
            and app.resolve(strict=True) == app
            and git(app, "checkout", "rev-parse", "--show-toplevel") == str(app)
            and git(app, "checkout", "rev-parse", "--verify", "HEAD") == commit
            and git(app, "checkout", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}") == commit,
            "checkout")
    git(app, "ancestry", "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    git(app, "checkout", "diff", "--no-ext-diff", "--quiet", "HEAD", "--")
    require(not git(app, "checkout", "ls-files", "--others", "--exclude-standard", "-z"), "checkout")


def check_source(app):
    for name in REQUIRED:
        path = app / name
        require(path.is_file() and path.resolve() == path, "incomplete")
        if path.name in COMMANDS:
            require(os.access(path, os.X_OK), "incomplete")
    try:
        package = json.loads((app / "package.json").read_bytes())
    except ValueError:
        raise RuntimeError("incomplete") from None
    require(isinstance(package, dict) and package.get("packageManager") == f"pnpm@{PNPM}", "manager")


def download(path, url, expected):
    command("download", "/usr/bin/curl", "-q", "--fail", "--silent", "--proto", "=https",
            "--connect-timeout", "15", "--max-time", "480", "--max-filesize", "134217728",
            "--output", str(path), url, timeout=500)
    digest = hashlib.sha512() if len(expected) == 128 else hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    require(digest.hexdigest() == expected, "integrity")
    trace("TOOL_VERIFIED", artifact=path.name)


def install_tools(tools):
    arch = {"arm64": "arm64", "x86_64": "x64"}.get(platform.machine())
    require(arch, "platform")
    tools.mkdir(mode=0o700, exist_ok=True)
    require(not tools.is_symlink() and not any(tools.iterdir()), "destination")
    binaries = tools / "bin"
    binaries.mkdir(mode=0o700)
    node = f"node-v24.15.0-darwin-{arch}"
    wheel, checksum = UV[arch]
    assets = [
        (tools / "node.tgz", f"https://nodejs.org/dist/v24.15.0/{node}.tar.gz", NODE[arch]),
        (tools / "uv.whl", "https://files.pythonhosted.org/packages/" + wheel, checksum),
        (tools / "pnpm.tgz", f"https://registry.npmjs.org/pnpm/-/pnpm-{PNPM}.tgz", INTEGRITY),
    ]
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [pool.submit(download, *asset) for asset in assets]
        for job in jobs:
            job.result()
    # Extract only after all three archives have passed the pinned digest checks.
    command("tools", "/usr/bin/tar", "-xzf", tools / "node.tgz", "-C", binaries,
            "--strip-components=2", f"{node}/bin/node")
    command("tools", "/usr/bin/tar", "-xzf", tools / "pnpm.tgz", "-C", tools)
    (tools / "package/bin/pnpm.mjs").chmod(0o700)
    (binaries / "pnpm").symlink_to("../package/bin/pnpm.mjs")
    with zipfile.ZipFile(tools / "uv.whl") as archive:
        with archive.open("uv-0.11.7.data/scripts/uv") as source, (binaries / "uv").open("xb") as target:
            shutil.copyfileobj(source, target)
    (binaries / "uv").chmod(0o700)
    for path, _, _ in assets:
        path.unlink()
    for program, expected in (("node", "v24.15.0"), ("pnpm", PNPM), ("uv", "uv 0.11.7")):
        result = command("tools", binaries / program, "--version", tools=tools, cwd=tools)
        require(result.decode().strip().split(" (")[0] == expected, "tools")
        trace("TOOL_READY", tool=program, version=expected.split()[-1])


def build(app, tools):
    say("Загружаем и проверяем Node, pnpm и uv…")
    install_tools(tools)
    say("Устанавливаем зависимости и собираем приложение. Это может занять несколько минут.")

    def web():
        command("install", "pnpm", "install", "--frozen-lockfile", cwd=app, tools=tools, timeout=1800)
        say("Собираем веб-приложение…")
        command("build", "pnpm", "build", cwd=app, tools=tools, timeout=1200)

    def python():
        for name in MODULES:
            say(f"Готовим Python 3.14 и зависимости {name}…")
            command(name, "uv", "sync", "--locked", "--python", "3.14",
                    cwd=app / "apps" / name, tools=tools, timeout=1800)

    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(web), pool.submit(python)]
        for job in jobs:
            job.result()


def check_build(app, tools):
    page = app / "apps/web/dist/index.html"
    require(page.is_file() and page.resolve() == page and page.stat().st_size
            and os.access(tools / "bin/uv", os.X_OK), "build")
    for name in MODULES:
        python = app / "apps" / name / ".venv/bin/python"
        raw = command(name, python, "-IB", "-c", "import sys; print(sys.version.split()[0])", tools=tools)
        require(re.fullmatch(rb"3\.14\.[0-9]+", raw.strip()), name)
        trace("PYTHON_READY", module=name, version=raw.strip().decode())


def identity(path):
    """The ticket keeps it over a restart, and macOS numbers its disks anew at each start, so the disk's number is no part of it."""
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and path.resolve() == path, "destination")
    return [info.st_ino, info.st_birthtime]


@contextmanager
def locked(directory):
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("busy") from None
        yield fd
    finally:
        os.close(fd)


def read_ticket(path):
    """A ticket keeps a finished build and, from the confirmation until a refusal, the service it is for."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077
            and info.st_size <= 65536, "recovery")
    try:
        ticket = json.loads(path.read_bytes())
        require(isinstance(ticket, dict) and set(ticket) in ({*BUILD}, {*BUILD, *SERVICE})
                and re.fullmatch("[0-9a-f]{32}", ticket["id"]) and VERSION.fullmatch(ticket["tag"])
                and re.fullmatch("[0-9a-f]{40}", ticket["commit"]), "recovery")
        require("plist" not in ticket or (
            re.fullmatch("[0-9a-f]{40}", ticket["source"])
            and re.fullmatch("[0-9a-f]{64}", ticket["original"])
            and Path(ticket["plist"]).parent == Path.home().resolve() / "Library/LaunchAgents"), "recovery")
    except (TypeError, ValueError, RecursionError):
        raise RuntimeError("recovery") from None
    return ticket


def read_record(path):
    """The bridge's journal as plain data. No build's code runs here."""
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_size <= (1 << 20), "recovery")
    try:
        record = json.loads(path.read_bytes())
        require(all(isinstance(record[key], str) for key in ("phase", "clone", "plist")), "recovery")
    except (KeyError, ValueError, TypeError, RecursionError):
        raise RuntimeError("recovery") from None
    return record


def confirmed_definition(ticket):
    """Whether the service still has the very plist that the person confirmed."""
    plist = Path(ticket["plist"])
    return (plist.is_file() and not plist.is_symlink()
            and hashlib.sha256(plist.read_bytes()).hexdigest() == ticket["original"])


def switched(root, plist):
    """Whether the bridge could have written this plist: an inert job or a path of ours. Its launcher and
    state lie under KWIZ Upgrades. A plist that cannot be read counts too. The bridge never removes one,
    so an absent plist does not."""
    if not os.path.lexists(plist):
        return False
    try:
        require(plist.is_file() and not plist.is_symlink(), "recovery")
        doc = plistlib.loads(plist.read_bytes())
        arguments = doc.get("ProgramArguments") or [doc["Program"]]
        values = [*arguments, doc.get("WorkingDirectory", ""), *doc.get("EnvironmentVariables", {}).values()]
        return arguments[0] == "/usr/bin/false" or any(
            str(folder) in str(value) for value in values for folder in (root, root.with_name("KWIZ Upgrades")))
    except Exception:
        return True


def attempt_state(root, ticket):
    """What the saved attempt still holds. An empty string means that only its own build may go on.

    unstarted: no journal of its own and no trace of the bridge in the plist, which the owner may have
    edited or removed since. The bridge saves a journal before it touches a service.
    returned: the bridge put the old service back. replaced: another checkout has upgraded it since.
    finished: this build has taken over the service."""
    if "plist" not in ticket:
        return "unstarted"
    plist, app = Path(ticket["plist"]), root / ticket["id"] / "app"
    unchanged = confirmed_definition(ticket)
    journal = root.with_name("KWIZ Upgrades") / hashlib.sha256(os.fsencode(plist)).hexdigest() / "bridge.json"
    unstarted = unchanged or not switched(root, plist)
    if not os.path.lexists(journal):
        return "unstarted" if unstarted else ""
    record = read_record(journal)
    require(record["plist"] == str(plist), "recovery")
    if record["phase"] == "returned":
        # One returned by another build says nothing about this ticket.
        return "unstarted" if unstarted and record["clone"] != str(app) else "returned"
    if record["phase"] != "done":
        return ""
    if record["clone"] != str(app):
        return "replaced"
    return "finished" if not unchanged and app.is_dir() and identity(app) == ticket["directory"] else ""


def check_orphans(root):
    # A missing ticket is not permission to ignore a stopped or switched service.
    # After a return the old service runs as before, so that attempt needs no ticket.
    upgrades = root.with_name("KWIZ Upgrades")
    if not os.path.lexists(upgrades):
        return
    identity(upgrades)
    for folder in upgrades.iterdir():
        if not re.fullmatch("[0-9a-f]{64}", folder.name):
            continue
        identity(folder)
        path = folder / "bridge.json"
        if os.path.lexists(path):
            record = read_record(path)
            require(record["phase"] in ("done", "returned") or root not in Path(record["clone"]).parents, "recovery")


def unclaimed(root, previous):
    """No ticket but the one a fresh start began from. Only a confirmed choice replaces that one."""
    pending = root / "pending.json"
    return read_ticket(pending) == previous if previous else not os.path.lexists(pending)


@contextmanager
def own_modules(app, tools):
    """Import a checkout's own modules. A second build in the same invocation must not inherit them."""
    folder = str(app / "apps/updater")
    old_environment = dict(os.environ)
    safe = environment(tools)
    sys.path.insert(0, folder)
    os.environ.clear()
    os.environ.update(safe)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(old_environment)
        sys.path.remove(folder)
        for name, module in list(sys.modules.items()):
            if os.path.dirname(getattr(module, "__file__", None) or "") == folder:
                del sys.modules[name]


def fresh_release(root):
    check_orphans(root)
    return latest()


def choose_release(root, ticket):
    """Return the release to prepare, an empty string for the saved build, or None if the person cancels."""
    try:
        tag = latest()
    except RuntimeError as exc:
        trace("RELEASE_UNAVAILABLE", reason=exc)
        say("GitHub недоступен или не подтвердил стабильный выпуск. "
            f"Продолжаем с сохранённой версией {ticket['tag']}.")
        return ""
    trace("RELEASE_OFFERED", saved=ticket["tag"], latest=tag)
    folder = root / ticket["id"]
    with own_modules(folder / "app", folder / "tools"):
        import picker_ui

        # The dialog comes from the saved build. An earlier one has no title of its own.
        title = ({"title": "Какой выпуск установить?"}
                 if "title" in inspect.signature(picker_ui.choose).parameters else {})
        try:
            index = picker_ui.choose(
                [f"Повторить обновление на сохранённую версию {ticket['tag']}",
                 f"Собрать {tag} заново и выбрать библиотеку" if tag == ticket["tag"] else
                 f"Начать заново с последней версией {tag} и выбрать библиотеку"],
                f"Прошлое обновление на версию {ticket['tag']} не завершилось. Библиотека осталась в прежней версии. "
                "Сначала выберите выпуск, библиотеку выберете в следующем окне. Новая сборка займёт несколько минут. "
                "Сохранённая попытка останется, пока вы не подтвердите новое обновление.", **title)
            require(index is None or (type(index) is int and index in (0, 1)), "dialog_failed")
        except (RuntimeError, OSError):
            raise RuntimeError("dialog_failed") from None
    trace("RELEASE_CHOSEN", choice="cancelled" if index is None else ("saved", "latest")[index])
    if index:
        check_orphans(root)
    return None if index is None else ("", tag)[index]


def discard(root, folder, before, app, ticket, previous):
    """Only an unused build from this invocation is disposable. Never sweep older folders."""
    import discovery
    import upgrade_picker

    try:
        with locked(app):
            inventory = discovery.inventory()
            if (inventory["skippedErrors"] or not unclaimed(root, previous)
                    or identity(folder) != before or identity(app) != ticket["directory"]
                    or any(upgrade_picker._same_checkout(Path(row["checkout"])) for row in inventory["installations"])
                    or any(upgrade_picker._same_checkout(Path(row["clone"]))
                           for row, _ in upgrade_picker._journals().values())):
                trace("BUILD_RETAINED")
                return
            verify(app, ticket["tag"], ticket["commit"])
            shutil.rmtree(folder)
            trace("UNUSED_BUILD_REMOVED")
    except Exception:
        trace("BUILD_RETAINED")


def handoff(root, ticket, previous=None):
    """Return the exit status, or None if the saved upgrade is over and only its present state is unknown."""
    folder = root / ticket["id"]
    app, tools = folder / "app", folder / "tools"
    pending = root / "pending.json"
    before = identity(folder)
    directory = ticket["directory"]
    recovery = Path(ticket["plist"]) if "plist" in ticket else None
    trace("PICKER_HANDOFF", build=ticket["id"], tag=ticket["tag"], commit=ticket["commit"],
          recovery=bool(recovery))
    say(f"Knowledge OS {ticket['tag']} · {ticket['commit'][:12]}\n{app}")
    # Run the very same picker as Upgrade.command without a wrapper process that
    # could die separately. Its service still starts with system Python, not this file.
    with own_modules(app, tools):
        import legacy_upgrade as bridge
        import upgrade_picker

        require(bridge.APP == app, "checkout")

        def recorded():
            """This build's own journal. One returned by another build may still occupy that place."""
            path = Path(ticket["plist"])
            current = upgrade_picker._journals()
            require(not any(other != path and upgrade_picker._same_checkout(Path(row["clone"]))
                            for other, (row, _) in current.items()), "recovery")
            record = current[path][0] if path in current else None
            own = record and record["target"] == ticket["commit"] and record["clone"] == str(app)
            if not record or (record["phase"] == "returned" and not own):
                return None
            require(own and record["source"] == ticket["source"][:7]
                    and record["original"] == ticket["original"], "recovery")
            return record

        def journal():
            record = recorded()
            if not record:
                # Death between admission and the bridge's first atomic journal write.
                path = Path(ticket["plist"])
                require(path.is_file() and not path.is_symlink()
                        and bridge.digest(path.read_bytes()) == ticket["original"], "recovery")
            return record

        def admitted(choice):
            require(choice.target == ticket["commit"] and identity(app) == directory, "target_changed")
            verify(app, ticket["tag"], ticket["commit"])
            if recovery:
                # The bridge journal stores the source's short release ID. A
                # not-yet-journaled service still reports its full Git commit.
                source = ticket["source"][:7] if choice.attempt else ticket["source"]
                require(choice.path == recovery and choice.revision == source
                        and read_ticket(pending) == ticket, "target_changed")
                record = journal()
                require(choice.attempt == (record["id"] if record else ""), "unknown_journal")
            else:
                # The service lock covers every plist in this folder, the earlier attempt's too.
                # This build's own attempt may have been started by hand. Once returned, it can go on.
                require(choice.phase in ("", "returned") and unclaimed(root, previous)
                        and (not previous or attempt_state(root, previous) in ("unstarted", "returned", "replaced")),
                        "unknown_journal")
                source = next(full for full in (bridge.NOVEMBER, bridge.PILOT) if full.startswith(choice.revision))
                saved = dict(ticket, plist=str(choice.path), source=source, original=choice.binding[1])
                bridge.atomic(pending, json.dumps(saved, sort_keys=True).encode())
                # A failed write leaves the earlier ticket in force and this build unused.
                ticket.update(saved)
                trace("RECOVERY_SAVED", build=ticket["id"], service=choice.label, port=choice.port)

        if recovery:
            record = journal()
            if record:
                trace("RECOVERY_FOUND", build=ticket["id"], attempt=record["id"], phase=record["phase"])
                if record["phase"] == "done":
                    choice, confirmed = None, False
                    with locked(recovery.parent), locked(app):
                        try:
                            choice = upgrade_picker.choices(OPERATION, explicit=recovery, locked=True).get(recovery)
                            require(choice and not choice.issue and choice.phase == "done"
                                    and choice.attempt == record["id"] and choice.status == "running"
                                    and choice.target == ticket["commit"] and journal() == record, "recovery")
                            confirmed = True
                        except Exception as exc:
                            # With the old definition back, the upgrade is not over.
                            if attempt_state(root, ticket) != "finished":
                                raise
                            trace("RESULT_UNCONFIRMED", build=ticket["id"], attempt=record["id"],
                                  reason=exc if isinstance(exc, RuntimeError) else type(exc).__name__)
                    if confirmed:
                        upgrade_picker.completed(OPERATION, choice, record)
                        pending.unlink()
                        return 0
                    # The record may be the very thing that changed. Never let a missing part hold the file.
                    info = record["info"] if isinstance(record["info"], dict) else {}
                    lines = ["Прошлое обновление завершено, но нынешнее состояние службы не удалось подтвердить. "
                             "Она могла остановиться или ещё запускаться, или изменились её настройки или файлы."]
                    if choice:
                        lines.append(f"Адрес http://127.0.0.1:{choice.port}")
                    if isinstance(info.get("backup"), str) and os.path.isdir(info["backup"]):
                        lines.append(f"Резервная копия прежней библиотеки\n{info['backup']}")
                    lines.append("Команды Status, Update и store\n"
                                 f"{bridge.operation_home(recovery) / record['id'] / 'state/commands'}")
                    if choice and info.get("whole_store_copy"):
                        # That command shows the result only for unchanged settings and a recorded first backup.
                        lines.append("Когда служба заработает, результат и настройку графа снова покажет\n"
                                     f"{app / 'apps/updater/Upgrade.command'}")
                    settled("\n".join(lines))
                    pending.unlink()
                    return None
        status = upgrade_picker.run(operation=OPERATION, recovery=recovery, on_confirm=admitted,
                                    tools_bin=tools / "bin")
        if "plist" not in ticket:
            if not previous or previous["id"] != ticket["id"]:
                discard(root, folder, before, app, ticket, previous)
        elif os.path.lexists(pending):
            require(read_ticket(pending) == ticket, "recovery")
            record = recorded()
            if record and record["phase"] == "done":
                trace("RELEASE_ACTIVE", build=ticket["id"], attempt=record["id"], tag=ticket["tag"])
                pending.unlink()
            elif not record and status:
                # Refused before any service change. The build stays for the next opening. The service is
                # chosen again, because the reason may ask the person to change that service's settings.
                with locked(app):
                    require(not recorded(), "recovery")
                    kept = {key: ticket[key] for key in BUILD}
                    bridge.atomic(pending, json.dumps(kept, sort_keys=True).encode())
                trace("BUILD_KEPT", build=ticket["id"])
        return status


def prepare(root, ticket, previous=None):
    folder = root / ticket["id"]
    require(not os.path.lexists(folder), "destination")
    folder.mkdir(mode=0o700)
    app, tools = folder / "app", folder / "tools"
    tools.mkdir(mode=0o700)
    created = {path: identity(path) for path in (root, folder, tools)}
    tag = ticket["tag"]
    commit = checkout(app, tag)
    created[app] = identity(app)
    ticket.update(commit=commit, directory=created[app])

    # An explicit Upgrade.command in this checkout must not bind a service
    # during our preparation or cleanup. A hard kill leaves a unique orphan.
    with locked(app):
        try:
            verify(app, tag, commit)
            check_source(app)
            build(app, tools)
            verify(app, tag, commit)
            check_source(app)
            check_build(app, tools)
            require(all(identity(path) == key for path, key in created.items()), "destination")
        except (Exception, KeyboardInterrupt):
            try:
                check_orphans(root)
                if (unclaimed(root, previous)
                        and all(identity(path) == key for path, key in created.items())
                        and set(folder.iterdir()) == {app, tools}):
                    shutil.rmtree(folder)
                    trace("PARTIAL_BUILD_REMOVED")
                else:
                    trace("BUILD_RETAINED")
            except Exception:
                trace("BUILD_RETAINED")
            raise


def check_saved(root, ticket):
    app, tools = root / ticket["id"] / "app", root / ticket["id"] / "tools"
    require(app.is_dir() and identity(app) == ticket["directory"] and tools.is_dir()
            and tools.resolve() == tools, "recovery")
    verify(app, ticket["tag"], ticket["commit"])
    check_source(app)
    check_build(app, tools)


def resume(root, pending):
    """Settle the saved attempt. Return the release to prepare, an empty string for the saved build,
    or None if the person cancels. The ticket stays until a confirmed choice, unless its upgrade is over."""
    ticket = read_ticket(pending)
    if "plist" not in ticket:
        # A kept build names no service, so it cannot answer for an unfinished attempt.
        check_orphans(root)
    state = attempt_state(root, ticket)
    trace("SAVED_ATTEMPT", build=ticket["id"], state=state or "bound")
    if state == "replaced":
        settled("Эту службу уже обновили из другой папки программы.")
        return fresh_release(root)
    try:
        check_saved(root, ticket)
    except (RuntimeError, OSError) as exc:
        # An unfinished or committed attempt needs exactly this build.
        if not state:
            raise
        trace("SAVED_BUILD_REFUSED", build=ticket["id"],
              reason=exc if isinstance(exc, RuntimeError) else type(exc).__name__)
        if state == "finished":
            settled("Прошлое обновление завершено. Его сборка больше не проходит проверку, например после Update.")
            pending.unlink()
        else:
            # The question would have to come from the refused build. The new build's picker asks instead.
            say(f"Сохранённую сборку {ticket['tag']} нельзя использовать. Готовим последний выпуск. "
                "Библиотеку выберете в следующем окне. До подтверждения ничего не изменится.")
        return fresh_release(root)
    return choose_release(root, ticket) if state in ("unstarted", "returned") else ""


def run(root):
    global LOCK, CLOSING
    CLOSING = UNFINISHED
    require(root.resolve() == root and ":" not in str(root), "destination")
    if not os.path.lexists(root):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
    original = identity(root)
    require(not root.stat().st_mode & 0o077, "destination")
    with locked(root) as fd:
        LOCK = (fd,)
        try:
            pending = root / "pending.json"
            if os.path.lexists(pending):
                say("Проверяем предыдущее обновление без обращения к GitHub…")
                tag = resume(root, pending)
                if tag is None:
                    return 0
            else:
                tag = fresh_release(root)
            previous = read_ticket(pending) if os.path.lexists(pending) else None
            if not tag:
                ticket = dict(previous)
                if ("plist" in ticket and not confirmed_definition(ticket)
                        and attempt_state(root, ticket) == "unstarted"):
                    # The confirmed plist is gone, so the service is chosen again from the present ones.
                    ticket = {key: ticket[key] for key in BUILD}
                require(identity(root) == original, "destination")
                status = handoff(root, ticket, previous)
                if status is not None:
                    return status
                previous, tag = None, fresh_release(root)
            ticket = dict(id=uuid.uuid4().hex, tag=tag)
            trace("RELEASE_FOUND", tag=tag, build=ticket["id"])
            prepare(root, ticket, previous)
            require(identity(root) == original, "destination")
            CLOSING = UNFINISHED
            return handoff(root, ticket, previous)
        finally:
            LOCK = ()


ERRORS = {
    "arguments": "Откройте KWIZ.command двойным щелчком без параметров.",
    "platform": "Запустите файл на Mac из своей учётной записи без sudo.",
    "prerequisites": "Проверьте инструменты macOS и Python 3.9 или новее. Выполните xcode-select --install.",
    "github": "GitHub недоступен или ограничил запросы. Проверьте соединение и повторите позже.",
    "no_release": "На GitHub пока нет стабильного выпуска Knowledge OS. Дождитесь публикации и откройте файл снова.",
    "metadata": "GitHub не подтвердил стабильный выпуск. Попросите разработчика проверить публикацию.",
    "clone": "Не удалось скачать программу с GitHub. Проверьте соединение и свободное место.",
    "tag": "Не удалось получить метку выпуска. Проверьте доступ к GitHub и публикацию.",
    "ancestry": "Версия не подтверждена в основной ветке. Попросите разработчика проверить выпуск.",
    "checkout": "Файлы не совпадают с выпуском. Сохраните папку обновления и обратитесь к разработчику.",
    "incomplete": "Выпуск не содержит всех файлов обновления. Дождитесь исправленного выпуска.",
    "manager": "Версия pnpm изменилась. Запросите новый файл KWIZ.command.",
    "download": "Не удалось загрузить инструменты. Проверьте доступ к nodejs.org, npm и PyPI.",
    "integrity": "Проверка загруженных инструментов не пройдена. Обратитесь к разработчику.",
    "tools": "Не удалось запустить инструменты сборки. Проверьте версию macOS и свободное место.",
    "install": "Не установлены зависимости pnpm. Проверьте доступ к npm и свободное место.",
    "build": "Не удалось проверить сборку приложения. Проверьте свободное место и повторите попытку.",
    "busy": "Уже идёт обновление. Дождитесь его окончания.",
    "destination": "Проверьте права и расположение папки ~/Library/Application Support/KWIZ Releases.",
    "dialog_failed": "Не удалось открыть окно выбора. Запустите KWIZ.command из Finder в своей учётной записи на Mac.",
    "recovery": "Не удалось проверить предыдущее обновление. Сохраните все папки и обратитесь к разработчику.",
    "interrupted": "Обновление прервано. Снова откройте KWIZ.command. Не запускайте прежнюю службу вручную.",
}
for module in MODULES:
    ERRORS[module] = f"Сбой подготовки {module}. Проверьте доступ к PyPI и Python 3.14 и место на диске."


def main():
    try:
        require(len(sys.argv) == 1, "arguments")
        require(sys.platform == "darwin" and os.getuid() != 0, "platform")
        require(sys.version_info >= (3, 9) and all(shutil.which(tool, path=SYSTEM_PATH) for tool in
                ("git", "curl", "tar", "launchctl", "lsof", "ps", "osacompile", "codesign")), "prerequisites")
        os.umask(0o077)
        trace("BOOTSTRAP_START", python=platform.python_version())
        command("prerequisites", "/usr/bin/git", "--version")
        status = run(Path.home().resolve() / "Library/Application Support/KWIZ Releases")
        trace("BOOTSTRAP_EXIT", status=status)
        return status
    except (Exception, KeyboardInterrupt) as exc:
        reason = str(exc) if isinstance(exc, RuntimeError) and str(exc) in ERRORS else type(exc).__name__
        if isinstance(exc, KeyboardInterrupt):
            reason = "interrupted"
        trace("BOOTSTRAP_FAILED", reason=reason)
        say(f"{CLOSING} " + ERRORS.get(reason, "Проверьте доступ к файлам и свободное место."))
        say(f"Код проверки {reason} · {OPERATION}. Сохраните папки приложения. Для повтора откройте KWIZ.command.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
