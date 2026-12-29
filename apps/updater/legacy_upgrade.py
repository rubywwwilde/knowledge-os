"""One-time upgrade of a running ordinary LaunchAgent. Same arguments on every retry.

An inert plist prevents a login from starting the old writer during preparation.
Before commitment only that writer can be restored. After commitment only the
prepared generation can be started, even if the command died opening the service.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import plistlib
import re
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

import legacy_launch
import legacy_store
import store_copy
import updater

NOVEMBER = "d01c2d51d37210e4c0b3414ba64b53afb79f40d9"
PILOT = "edc0298b3464730a7b77f38575ff0650a8c22d0a"
# Files after the two-broker input correction on the pilot release.
BROKERS = {
    "apps/graph/src/kos_graph/harness/broker.py": "7855e4eee0ec09ea41f52da38ce62f3c53684ed308df0ec8029a5327f99a805a",
    "apps/mdfy-pipeline/src/memory_os/harness_broker.py": "68231f3c1c960e33eb6bd4e89bf4f94e1ecd039007307b19f5384ef8b6e3c000",
}
APP = Path(__file__).resolve().parents[2]
DOMAIN = f"gui/{os.getuid()}"


def require(ok, reason):
    if not ok:
        raise RuntimeError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def atomic(path, data, *, staging=None):
    # A process may die on either side of os.replace. Never truncate a live plist or journal.
    fd, temporary = tempfile.mkstemp(prefix=".kwiz-", dir=staging or path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            store_copy.flush_to_device(handle.fileno())
        os.replace(temporary, path)
        store_copy.flush_folder(path.parent)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_plist(data):
    try:
        document = plistlib.loads(data)
    except Exception as exc:
        raise RuntimeError("invalid_plist") from exc
    require(isinstance(document, dict), "invalid_plist")
    return document


def git(root, *args):
    program = store_copy.git_program()
    require(program is not None, "git_missing")
    result = subprocess.run([program, "--no-optional-locks", "-C", str(root), *args],
                            capture_output=True, timeout=60)
    require(result.returncode == 0, "git_checkout_required")
    return result.stdout


def revision(root):
    require(Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve() == root,
            "wrong_checkout")
    return git(root, "rev-parse", "HEAD").decode().strip()


def identify(root):
    commit = revision(root)
    require(commit in (NOVEMBER, PILOT), "unsupported_source")
    expected = BROKERS if commit == PILOT else {}
    changed = git(root, "diff", "--no-ext-diff", "--name-only", "-z", "HEAD", "--").split(b"\0")
    require({os.fsdecode(path) for path in changed if path} == set(expected), "source_changes")
    for name, sha in expected.items():
        file = root / name
        require(file.is_file() and not file.is_symlink() and digest(file.read_bytes()) == sha,
                "unsupported_pilot_patch")
    require(not git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", "apps", "packages"),
            "source_changes")
    return commit[:7]


def absolute(value):
    require(isinstance(value, str) and os.path.isabs(value) and not any(c in value for c in "\r\n\0"),
            "absolute_paths_required")
    return Path(value).resolve()


def selection(plist, old, home):
    label = old.get("Label")
    require(isinstance(label, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,254}", label),
            "invalid_label")
    args = old.get("ProgramArguments")
    env = old.get("EnvironmentVariables")
    require(isinstance(env, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())
            and isinstance(args, list) and len(args) == 2 and all(isinstance(a, str) for a in args),
            "unsupported_launch_config")
    require(not any(key in old for key in ("Program", "RootDirectory", "Sockets", "MachServices", "UserName"))
            and old.get("RunAtLoad") is True and not old.get("Disabled"), "unsupported_launch_config")
    require(not any(key in env for key in ("KWIZ_PROFILE", "KWIZ_UPDATER_STATE")), "already_managed_or_protected")
    source = absolute(old.get("WorkingDirectory"))
    entry = source / "apps/server/src/main.ts"
    require(absolute(args[0]).name == "node" and (source / args[1]).resolve() == entry
            and source != APP and entry.is_file(), "unsupported_entry")
    if "WEB_DIR" in env:
        require(absolute(env["WEB_DIR"]) == (source / "apps/web/dist").resolve(), "unsupported_web_directory")
    data = absolute(env.get("DATA_DIR"))
    roots = {"data": str(data), "blob": str(absolute(env.get("BLOB_DIR", str(data / "blobs")))),
             "graph": str(absolute(env.get("GRAPH_DATA_DIR", str(data / "graph"))))}
    port = env.get("PORT", "8100")
    require(port.isascii() and port.isdigit() and 1 <= int(port) <= 65535, "invalid_port")
    for other in (APP, source, plist, *map(Path, roots.values())):
        require(not (home == other or home in other.parents or other in home.parents), "overlapping_destination")
    return dict(source=source, clone=APP, plist=plist, old=old, env=env, roots=roots, port=int(port), label=label,
                home=home)


def idle(label):
    return {"Label": label, "RunAtLoad": False, "KeepAlive": False, "ProgramArguments": ["/usr/bin/false"]}


def service(ctx, *args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True, timeout=95,
                          pass_fds=(ctx["lock_fd"],))


def loaded(ctx):
    result = service(ctx, "print", f"{DOMAIN}/{ctx['label']}")
    if result.returncode:
        require(result.returncode == 113 or "Could not find service" in result.stderr, "service_query_failed")
        return None
    out = result.stdout
    match = re.search(r"^\tpath = (.+)$", out, re.M)
    require(match and absolute(match[1]) == ctx["plist"], "wrong_service")
    return out


def field(out, name):
    match = re.search(r"^\t" + re.escape(name) + r" = (.+)$", out, re.M)
    return match[1] if match else ""


def matches(out, config):
    args = re.search(r"^\targuments = \{\n(.*?)^\t\}", out, re.M | re.S)
    require(args and [line.removeprefix("\t\t") for line in args[1].splitlines()] == config["ProgramArguments"],
            "service_mismatch")
    if "WorkingDirectory" in config:
        require(absolute(field(out, "working directory")) == absolute(config["WorkingDirectory"]), "service_mismatch")
        # launchd prints inherited and default values before the job's own environment.
        # Ignore unrelated login variables, never a changed or newly added application setting.
        actual = dict(re.findall(r"^\t\t(\S+) => (.*)$", out, re.M))
        env = config["EnvironmentVariables"]
        reserved = ("KOS_", "KWIZ_", "MEMORY_OS_", "SEARCH_", "PIPELINE_", "MDFY_", "GRAPH_")
        keys = set(env) | {"DATA_DIR", "PORT", "BLOB_DIR", "WEB_DIR", "ALLOWED_HOST"}
        for key in keys | {k for k in actual if k.startswith(reserved)}:
            require(actual.get(key) == env.get(key), "service_mismatch")


def listening(port):
    with socket.socket() as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def verify_running(ctx, out):
    require(out, "old_service_not_running")
    matches(out, ctx["old"])
    pid = field(out, "pid")
    require(pid.isdigit() and subprocess.run(
        ["lsof", "-nP", "-a", "-p", pid, f"-iTCP:{ctx['port']}", "-sTCP:LISTEN"],
        capture_output=True, timeout=20).returncode == 0, "listener_mismatch")


def verify_launcher(ctx, document):
    out = loaded(ctx)
    require(out, "launcher_not_running")
    matches(out, document)
    pid = field(out, "pid")
    # A successful HTTP response alone might be from a process that took over the port.
    listen = subprocess.run(["lsof", "-nP", "-t", f"-iTCP:{ctx['port']}", "-sTCP:LISTEN"],
                            capture_output=True, text=True, timeout=20)
    child = listen.stdout.strip()
    require(pid.isdigit() and child.isdigit(), "listener_mismatch")
    parent = subprocess.run(["ps", "-p", child, "-o", "ppid="], capture_output=True, text=True, timeout=10)
    require(parent.stdout.strip() == pid, "listener_mismatch")


def stop(ctx, out):
    if out:
        service(ctx, "bootout", f"{DOMAIN}/{ctx['label']}")
    end = time.monotonic() + 45
    while loaded(ctx) or listening(ctx["port"]):
        require(time.monotonic() < end, "stop_failed")
        time.sleep(0.25)


def ensure_running(ctx, document):
    out = loaded(ctx)
    if out is None:
        require(not listening(ctx["port"]), "port_busy")
        service(ctx, "bootstrap", DOMAIN, str(ctx["plist"]))
        out = loaded(ctx)
        require(out, "bootstrap_failed")
    matches(out, document)
    if not field(out, "pid"):
        service(ctx, "kickstart", f"{DOMAIN}/{ctx['label']}")


def emit(ctx, event, **fields):
    if "operation_id" in ctx:
        fields["operation_id"] = ctx["operation_id"]
    print(json.dumps({"event": event, "id": ctx["id"], **fields}, ensure_ascii=False), flush=True)
    if "progress" in ctx:
        ctx["progress"](event)


def save(ctx, phase, **fields):
    record = {**ctx["record"], "phase": phase, **fields}
    # A kill before the first rename must leave only attempt folders in the operation home.
    # Keep the partial file inside its own attempt, on the same volume as the journal.
    atomic(ctx["home"] / "bridge.json", json.dumps(record, sort_keys=True).encode(), staging=ctx["run"])
    ctx["record"] = record


def previous(ctx):
    return (ctx["run"] / "original.plist").read_bytes()


def proposed(ctx):
    raw = (ctx["run"] / "prepared.plist").read_bytes()
    require(digest(raw) == ctx["record"]["proposal"], "prepared_plist_changed")
    return raw


def put(ctx, acceptable, new):
    actual = ctx["plist"].read_bytes()
    if actual != new:
        require(actual in acceptable, "plist_changed")
        atomic(ctx["plist"], new)


def restore(ctx):
    # Do not recreate a vanished database by restarting the old server.
    require(not store_copy.missing_histories(ctx["roots"]["data"]), "history_missing")
    old = previous(ctx)
    require(digest(old) == ctx["record"]["original"], "saved_plist_changed")
    out = loaded(ctx)
    if out and field(out, "program") == "/usr/bin/false":
        matches(out, idle(ctx["label"]))
        stop(ctx, out)
        out = None
    elif out:
        matches(out, ctx["old"])
    running = out and field(out, "pid")
    if running:
        verify_running(ctx, out)
    else:
        # Another writer may have appeared during preparation or while we were down.
        # Keep the inert plist in place until the original store is provably idle.
        legacy_store._idle(ctx["roots"])
    put(ctx, [ctx["idle"]], old)
    if not running:
        ensure_running(ctx, ctx["old"])
    end = time.monotonic() + 40
    while not listening(ctx["port"]):
        require(time.monotonic() < end, "old_bootstrap_failed")
        time.sleep(.25)
    verify_running(ctx, loaded(ctx))
    save(ctx, "returned")
    emit(ctx, "SOURCE_RESTORED", release=ctx["release"])


def activate(ctx):
    record, path = ctx["record"], ctx["plist"]
    raw = proposed(ctx)
    config = read_plist(raw)
    require(path.read_bytes() in (ctx["idle"], raw), "plist_changed")
    out = loaded(ctx)
    if out and field(out, "program") == "/usr/bin/false":
        matches(out, idle(ctx["label"]))
        stop(ctx, out)
    elif out:
        matches(out, config)
    if record["phase"] != "done":
        put(ctx, [ctx["idle"]], raw)
        emit(ctx, "SERVICE_SWITCHED")
    require(path.read_bytes() == raw, "plist_changed")
    ensure_running(ctx, config)
    emit(ctx, "SERVICE_STARTED")
    legacy_launch.check(ctx, record["info"], lambda: bool(field(loaded(ctx) or "", "pid")))
    verify_launcher(ctx, config)
    if record["phase"] != "done":
        save(ctx, "done")
    updater.daily_copies(updater.Config(ctx["clone"], ctx["state"], path), agent=False)
    emit(ctx, "UPGRADE_COMPLETED", release=ctx["target"], backup=record["info"]["backup"],
         whole_store_copy=record["info"].get("whole_store_copy"),
         commands=str(ctx["state"] / "commands"), counts=record["info"].get("counts", {}),
         already_active=record["phase"] == "done")


def check_model_policy(ctx):
    # The November build had no pipeline. An unused configuration must not begin sending data.
    if ctx["release"] == "d01c2d5":
        require(not os.path.lexists(Path(ctx["roots"]["data"]) / "models.toml"), "unrecognized_model_policy")


def prepare(ctx, original):
    home = ctx["home"]
    verify_running(ctx, loaded(ctx))
    check_model_policy(ctx)
    legacy_store.preflight(ctx)
    legacy_launch.preflight(ctx)
    # Scanning a large store may take a while. Recheck ownership before the first write.
    if "recheck" in ctx:
        ctx["recheck"]()
    # No new directory is created under an unverified root.
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    ctx["run"].mkdir(mode=0o700)
    atomic(ctx["run"] / "original.plist", original)
    save(ctx, "preparing", original=digest(original))
    emit(ctx, "UPGRADE_PLANNED", source=ctx["release"], target=ctx["target"])
    put(ctx, [original], ctx["idle"])
    emit(ctx, "RESTART_DISARMED")
    current = loaded(ctx)
    if current:
        verify_running(ctx, current)
    stop(ctx, current)
    emit(ctx, "SOURCE_STOPPED")
    check_model_policy(ctx)
    info = legacy_store.stage(ctx)
    emit(ctx, "STORE_STAGED", backup=info["backup"])
    document = legacy_launch.prepare(ctx, info)
    require(document["Label"] == ctx["label"], "wrong_service")
    raw = plistlib.dumps(document)
    atomic(ctx["run"] / "prepared.plist", raw)
    emit(ctx, "READY_TO_COMMIT")
    require(ctx["plist"].read_bytes() == ctx["idle"] and loaded(ctx) is None and not listening(ctx["port"]),
            "service_changed")
    require(revision(APP) == ctx["target"] and identify(ctx["source"]) == ctx["release"], "source_changed")
    legacy_store.unchanged(ctx, info)
    save(ctx, "committed", info=info, proposal=digest(raw))
    emit(ctx, "ACTIVATION_COMMITTED")


def attempt(ctx, record):
    ctx.update(record=record, id=record["id"], run=ctx["home"] / record["id"])
    ctx.update(state=ctx["run"] / "state", backups=ctx["run"] / "backups",
               generation=ctx["run"] / "generation", emit=lambda event, **fields: emit(ctx, event, **fields))


def upgrade_root():
    return Path.home().resolve() / "Library" / "Application Support" / "KWIZ Upgrades"


def operation_home(path):
    return upgrade_root() / digest(os.fsencode(path))


def journal_record(raw, home):
    record = json.loads(raw)
    require(isinstance(record, dict) and isinstance(record.get("plist"), str)
            and Path(record["plist"]).is_absolute() and operation_home(Path(record["plist"])) == home
            and isinstance(record.get("id"), str) and re.fullmatch("[0-9a-f]{32}", record["id"])
            and record.get("phase") in ("preparing", "committed", "done", "returned")
            and isinstance(record.get("clone"), str) and Path(record["clone"]).is_absolute()
            and record.get("source") in (NOVEMBER[:7], PILOT[:7])
            and re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", record.get("target", ""))
            and re.fullmatch("[0-9a-f]{64}", record.get("original", "")), "unknown_journal")
    fields = {"id", "phase", "target", "source", "original", "clone", "plist"}
    if record["phase"] in ("committed", "done"):
        fields.update({"proposal", "info"})
    require(set(record) == fields, "unknown_journal")
    return record


def released(record, target):
    """A return to the old service committed nothing, so another build or revision starts a first upgrade
    from the service's present definition. In its own build it stays a retry. An unfinished or committed
    attempt never leaves its build."""
    return record["phase"] == "returned" and (record["clone"] != str(APP) or record["target"] != target)


def upgrade(ctx, path):
    home = operation_home(path)
    require(home.resolve() == home and path.is_file() and path.stat().st_uid == os.getuid(), "unsafe_location")
    ctx["home"] = home
    journal = home / "bridge.json"
    original = path.read_bytes()
    if home.exists():
        require(home.is_dir() and home.stat().st_uid == os.getuid() and not home.stat().st_mode & 0o077,
                "unsafe_location")
        require(journal.is_file() or all(re.fullmatch("[0-9a-f]{32}", item.name) and item.is_dir()
                                         and not item.is_symlink() for item in home.iterdir()),
                "unknown_destination")
    record = None
    if journal.exists():
        record = journal_record(journal.read_bytes(), home)
        require(record["plist"] == str(path), "unknown_journal")
        if released(record, revision(APP)):
            record = None
        else:
            attempt(ctx, record)
            original = previous(ctx)
            require(digest(original) == record["original"], "saved_plist_changed")
    ctx.update(selection(path, read_plist(original), home))
    ctx.update(idle=plistlib.dumps(idle(ctx["label"])), target=revision(APP))
    if "admitted" in ctx:
        chosen = ctx["admitted"]
        require(chosen.label == ctx["label"] and chosen.port == ctx["port"] and chosen.target == ctx["target"]
                and (record or {}).get("id", "") == chosen.attempt
                and (record or {}).get("phase", "") == chosen.phase, "selection_changed")
    if record is not None:
        require(record["clone"] == str(APP) and record["target"] == ctx["target"], "target_changed")
        ctx.update(release=record["source"])
        if record["phase"] in ("committed", "done"):
            activate(ctx)
            return
        require(identify(ctx["source"]) == ctx["release"], "source_changed")
        if record["phase"] == "preparing":
            restore(ctx)
            if "admitted" in ctx:
                ctx["recheck"](restored=True)
    require(path.read_bytes() == original, "plist_changed")
    release = identify(ctx["source"])
    ctx.update(release=release)
    attempt(ctx, dict(id=uuid.uuid4().hex, source=release, target=ctx["target"], clone=str(APP), plist=str(path)))
    try:
        prepare(ctx, original)
    except Exception:
        # The rename may have succeeded before a filesystem error. Inspect the persisted choice first.
        if journal.is_file():
            actual = json.loads(journal.read_bytes())
            if actual.get("id") == ctx["id"] and actual["phase"] == "preparing":
                restore(ctx)
        raise
    activate(ctx)


def failure_reason(problem):
    reason = str(problem) if isinstance(problem, RuntimeError) else type(problem).__name__
    return reason if re.fullmatch("[a-zA-Z0-9_]+", reason) else "upgrade_failed"


@contextmanager
def upgrade_locks(path):
    # A plist replacement must not release either lock. Mutating child
    # commands inherit the descriptors, even if this process is interrupted.
    with ExitStack() as locks:
        fds = []
        for directory in dict.fromkeys((path.parent, APP)):
            fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            locks.callback(os.close, fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise RuntimeError("busy") from None
            fds.append(fd)
        yield tuple(fds)


def execute(ctx, selected, choice=None):
    import discovery
    import upgrade_picker

    os.umask(0o077)
    try:
        require(selected.is_absolute() and not selected.is_symlink() and selected.suffix == ".plist", "invalid_plist")
        path = selected.resolve()
        require(choice is None or path == choice.path, "selection_changed")
        with upgrade_locks(path) as fds:
            ctx["lock_fd"] = fds[0]
            upgrade_picker.admit(ctx, path, choice)
            upgrade(ctx, path)
    except Exception as problem:
        reason = failure_reason(problem)
        if "record" not in ctx:
            discovery.log(ctx["operation_id"], "UPGRADE_REFUSED", reason=reason)
        emit(ctx, "UPGRADE_FAILED", reason=reason, phase=ctx.get("record", {}).get("phase", "preflight"),
             action=("The new version is still preparing the library. Repeat this same command later." if reason == "service_preparing"
                     else "Resolve the reported condition, then repeat this same command.") + " Keep both stores and the upgrade folder.")
        return reason
    return None


def main():
    if len(sys.argv) == 1:
        import upgrade_picker
        return upgrade_picker.run()
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--list", action="count", default=0,
                      help="list this user's Knowledge OS LaunchAgents as JSON without making changes")
    mode.add_argument("--mcp", action="count", default=0,
                      help="serve only list_installations over local MCP stdio")
    mode.add_argument("--plist", type=Path, action="append",
                      help="upgrade one LaunchAgent using the absolute path to its existing plist")
    args = parser.parse_args()
    if args.list or args.mcp:
        if args.list + args.mcp != 1:
            parser.error("use --list or --mcp only once")
        if args.mcp:
            import discovery_mcp
            return discovery_mcp.serve()

        import discovery
        try:
            result = discovery.inventory()
        except discovery.DiscoveryError as error:
            print(f"Cannot list ~/Library/LaunchAgents ({error})", file=sys.stderr)
            return 1
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if len(args.plist) != 1:
        parser.error("select exactly one LaunchAgent with --plist")
    ctx = {"id": uuid.uuid4().hex, "operation_id": uuid.uuid4().hex}
    reason = execute(ctx, args.plist[0])
    if reason is not None and ctx.get("losses"):
        import upgrade_picker
        print(upgrade_picker.failure_text(reason, "Upgrade.command", ctx), file=sys.stderr)
    return int(reason is not None)


if __name__ == "__main__":
    # Discovery and the picker must share this bridge's module and constants.
    sys.modules["legacy_upgrade"] = sys.modules[__name__]
    sys.exit(main())
