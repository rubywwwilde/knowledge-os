"""The update of an ordinary full install (SPEC-329, step 2): an install without the protected profile, set up by `setup`, updated from an
installed commit to this checkout's files by this checkout's updater. Real server, launcher, updater, copy and restore; only the dialogs,
`launchctl` and `pnpm` are stand-ins, and no model is called.

    E2E_PORT=8915 python3 e2e_ordinary_update.py <installed commit> ok          # ends done; a second workspace answers; the new launcher is in place
    E2E_PORT=8915 python3 e2e_ordinary_update.py <installed commit> check_fails # ends rolled_back: the installed code and the copy returned
    E2E_PORT=8915 python3 e2e_ordinary_update.py <installed commit> disk_away   # the check fails, the store's and the copy's disk are away: the recovery waits, then ends

Prerequisites as in e2e_common.py. The work folder (E2E_WORK) holds every log of the run."""
import json, os, plistlib, shutil, signal, socket, sqlite3, subprocess, sys, time, unicodedata, urllib.request
from pathlib import Path
from e2e_common import HERE, NODE, PATH, PORT, WT, own_object

installed, case = sys.argv[1], sys.argv[2]
assert case in ("ok", "check_fails", "disk_away")
work = HERE / f"e2e-ordinary-{case}"
shutil.rmtree(work, ignore_errors=True)
work.mkdir()
# The store's folder is made with «й» in two characters, as Finder does, and named everywhere with one, as a person types it.
state, src, clone, backups = work / "state", work / "Мой store", work / "clone", work / "backups"
for folder in (state, unicodedata.normalize("NFD", str(src)), backups, work / "home"):
    Path(folder).mkdir()
stubs = work / "bin"
stubs.mkdir()
(stubs / "osascript").write_text("#!/bin/sh\nexit 0\n")      # no notice on the screen
(stubs / "osascript").chmod(0o755)
PATH = f"{stubs}:{PATH}"
URL = f"http://127.0.0.1:{PORT}"
# The launcher and the updater leave files for the person in the home folder: here a folder of the run. uv keeps the places it has in the real one.
HOME = {"HOME": str(work / "home"), "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR") or os.path.expanduser("~/.cache/uv"),
        "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR") or os.path.expanduser("~/.local/share/uv/python")}
WHO = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.invalid")


def git(*args, at=clone, env=None):
    return subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True, text=True, env=env).stdout


# ---- the two builds, as in e2e_between_builds.py: the installed commit, and a commit on top of it that holds this checkout's files ----------
subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(WT), str(clone)], check=True)
base = git("rev-parse", installed + "^{commit}").strip()
git("checkout", "-q", "-b", "next", base)
for name in git("ls-files", "-z").split("\0")[:-1]:
    (clone / name).unlink()
for name in git("ls-files", "-coz", "--exclude-standard", at=WT).split("\0")[:-1]:
    if (WT / name).is_file():
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WT / name, clone / name)
git("add", "-A")
git("commit", "-q", "--allow-empty", "-m", "next", env=WHO)
target = git("rev-parse", "HEAD").strip()
git("checkout", "-q", "--detach", base)

dist = clone / "apps" / "web" / "dist"
environment = work / "environment.py"
environment.write_text(f"""import os, shutil, subprocess, sys
from pathlib import Path
clone, checkout, dist = Path({str(clone)!r}), Path({str(WT)!r}), Path({str(dist)!r})
for found in [checkout / 'node_modules', *checkout.glob('apps/*/node_modules'), *checkout.glob('packages/*/node_modules')]:
    place = clone / found.relative_to(checkout)
    if not place.exists():
        subprocess.run(['cp', '-Rc', str(found), str(place)], check=True)
subprocess.run(['uv', 'sync', '--locked', '-q', '--project', str(clone / 'apps/mdfy-pipeline')], check=True)
search = clone / 'apps/search/.venv'
if not search.exists():
    (search / 'bin').mkdir(parents=True)
    (search / 'bin/python').symlink_to(sys.executable)
if sys.argv[1] != 'no-web':
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'index.html').write_text('<html>' + sys.argv[1])
""")
subprocess.run([sys.executable, str(environment), "installed"], check=True)
python = clone / "apps/mdfy-pipeline/.venv/bin/python"

# This checkout's updater runs the update (the installed commit has none for an ordinary install); kept copies as Update.command makes them.
sys.path.insert(0, str(WT / "apps" / "updater"))
import build_package, store_copy, updater  # noqa: E402
from updater import Config, MacPlatform  # noqa: E402
kept = state / "updates" / "kept"
kept.mkdir(parents=True)
for name in ("updater.py", "launcher.py", "ops.py", "store_copy.py", "care.py", "Update.command", "Status.command", "store"):
    shutil.copy(WT / "apps" / "updater" / name, kept / name)
updater.__file__ = str(kept / "updater.py")
launcher_before = (kept / "launcher.py").read_bytes() + b"# the launcher of an earlier setup\n"
(state / "launcher.py").write_bytes(launcher_before)
(state / "launcher-installed").write_text("e2e")

roots = {"data": src / "data", "blob": src / "blobs", "graph": src / "graph"}
for folder in (*roots.values(), src / "input", src / "tmp"):
    folder.mkdir(parents=True, mode=0o700)
env = {"PORT": PORT, "DATA_DIR": str(roots["data"]), "BLOB_DIR": str(roots["blob"]), "GRAPH_DATA_DIR": str(roots["graph"]), "TMPDIR": str(src / "tmp"),
       "PIPELINE_DISABLED": "false", "SEARCH_DISABLED": "true", "KWIZ_UPDATER_LOG": str(work / "launcher.log"),
       "WEB_DIR": str(dist), "PATH": PATH, "KWIZ_STORE_LOOK_S": "0.5", **HOME}
plist = work / "agent.plist"
plist.write_bytes(plistlib.dumps({
    "Label": f"com.example.kwiz-ordinary-{case.replace('_', '-')}", "WorkingDirectory": str(clone),
    "ProgramArguments": [sys.executable, str(state / "launcher.py"), "--state", str(state), "--port", PORT, "--", NODE, "apps/server/src/main.ts"],
    "EnvironmentVariables": env, "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}}))
(state / "launcher-config.json").write_text(json.dumps({"clone": str(clone), "plist": str(plist)}))
(state / "ops.json").write_text(json.dumps({"clone": str(clone), "profile": "", "python": str(python), "server_url": URL, "tmpdir": str(src / "tmp"),
                                            "max_age_seconds": 86400, "check_wait_seconds": 120}))
updater.configure_log(str(work / "updater.log"), stream=False)
config = Config(clone=clone, state=state, plist=plist, client_poll_seconds=0.2, client_wait_seconds=10,
                install_commands=((sys.executable, str(environment), "no-web" if case != "ok" else "next"),))

server = None


def launch():
    """What launchd does: the program is started, and nobody waits for it."""
    global server
    agent = plistlib.loads(plist.read_bytes())
    log = open(work / "server.log", "ab")
    server = subprocess.Popen(agent["ProgramArguments"], cwd=agent["WorkingDirectory"], env=agent["EnvironmentVariables"], stdout=log, stderr=log)


def stop():
    global server
    if server is not None and server.poll() is None:
        server.send_signal(signal.SIGTERM)
        server.wait(60)
    server = None


def get(path):
    return json.loads(urllib.request.urlopen(URL + path, timeout=5).read())


def post(path, body):
    ask = urllib.request.Request(URL + path, json.dumps(body).encode(), {"content-type": "application/json", "origin": URL})
    return json.loads(urllib.request.urlopen(ask, timeout=20).read() or b"{}")


def wait(check, seconds, what):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            if check():
                return
        except (OSError, ValueError, KeyError, TypeError, sqlite3.Error):
            pass
        time.sleep(0.3)
    raise SystemExit(f"not reached: {what}")


def ready():
    wait(lambda: get("/operations/status")["services"]["pipeline"]["phase"] == "ready", 180, "the pipeline is ready")


def listening():
    with socket.socket() as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", int(PORT))) == 0


def current_roots():
    return json.loads((state / "generation.json").read_text())["roots"]


def data_root():
    return Path(current_roots()["data"]) if (state / "generation.json").exists() else roots["data"]


def notes():
    db = sqlite3.connect((data_root() / "mdfy-pipeline/door.sqlite3").as_uri() + "?mode=ro", uri=True)
    try:
        return dict(db.execute("SELECT sha256, note FROM items").fetchall())
    finally:
        db.close()


class Platform(MacPlatform):
    check_hook = None

    def confirm(self, title, text): return True
    def notify(self, title, text): pass
    def bootout(self): stop()
    def bootstrap(self): launch(); return True
    def processes_gone(self): return server is None

    def post_check(self, snapshot):
        if self.check_hook:
            self.check_hook()
        return super().post_check(snapshot)


result = {"case": case, "installed": base[:12]}
marker = state / "update-incomplete"
try:
    # The installed build starts once, makes its stores and a second workspace; `setup` (this checkout's) then marks them.
    launch()
    ready()
    own_object(URL)
    post("/folders", {"path": str(src / "input")})
    (src / "input" / "first.txt").write_text("The invented lighthouse opens on Monday.\n")
    wait(lambda: len(notes()) == 1 and get("/operations/status")["services"]["pipeline"]["phase"] == "ready", 90, "first.txt has come in")
    second = post("/workspaces", {"name": "second"})
    result["second_workspace"] = second.get("id")
    stop()
    store_copy.setup_store(clone, state, plist, backups, lambda *a, **k: None)
    store_copy.write_ops_settings(clone, state)
    updater.write_commands(config)
    earlier, earlier_roots = notes(), current_roots()
    before = json.loads(subprocess.run([sys.executable, str(state / "ops.py"), "--state", str(state), "store_state"], capture_output=True, text=True, check=True).stdout)
    # The person's folder of commands, as an earlier version's setup left it.
    store_copy.write_command_folder(kept, state / "commands", config)
    for name in store_copy.command_files(state / "commands"):
        with open(state / "commands" / name, "ab") as file:
            file.write(b"\n# of an earlier version\n")
    commands = lambda: {name: (state / "commands" / name).read_bytes() for name in store_copy.command_files(state / "commands")}   # noqa: E731
    commands_before = commands()
    package = state / "commands" / "package"
    build_package.build(clone, target, base, package, schemas_before=before["schemas"], schemas_after=before["schemas"])
    git("branch", "-q", "-D", "next")
    (state / "updates" / "ordinary1").mkdir(parents=True, exist_ok=True)
    for name in ("updater.py", "launcher.py", "ops.py", "store_copy.py", "care.py"):       # the kept copy a recovery runs from
        shutil.copy(kept / name, state / "updates" / "ordinary1" / name)
    launch()
    ready()
    platform = Platform(config)
    if case == "disk_away":
        def disks_go():            # the store's disk and the copy's go away at the check
            (backups / store_copy.STORE_FILE).rename(work / "away-copy.json")
            (roots["data"] / store_copy.STORE_FILE).rename(work / "away-data.json")
        platform.check_hook = disks_go
    lock = updater.UpdaterLock(state)
    assert lock.acquire("update")
    outcome = updater.run_update(package, config, platform, "ordinary1")
    lock.release()
    result["outcome"] = outcome
    head = lambda: "target" if git("rev-parse", "HEAD").strip() == target else "installed"
    if case == "ok":
        ready()
        result.update(commit=head(), launcher_new=(state / "launcher.py").read_bytes() == (kept / "launcher.py").read_bytes(), notes_kept=notes() == earlier,
                      commands_new=commands() == {name: (WT / "apps" / "updater" / name).read_bytes() for name in commands_before},
                      workspaces_answer=get(f"/w/{second.get('id')}/operations/status")["services"] is not None, marker=marker.exists())
    elif case == "check_fails":
        ready()
        pointer = json.loads((state / "generation.json").read_text())
        result.update(commit=head(), notes_returned=notes() == earlier, generation=pointer["generation"], after_failed_update=pointer.get("after_failed_update"),
                      old_folders_kept=Path(earlier_roots["data"]).is_dir(), marker=marker.exists(), launcher_old=(state / "launcher.py").read_bytes() == launcher_before,
                      commands_old=commands() == commands_before)
        back = subprocess.run([sys.executable, str(kept / "updater.py"), "store", "back", "--clone", str(clone), "--state", str(state), "--plist", str(plist)],
                              capture_output=True, text=True, env=dict(os.environ, **HOME, KWIZ_UPDATER_LOG=str(work / "cli.log")))
        result["back_refused"] = "no_former_store_after_failed_update" in back.stdout
    else:
        stop()
        result.update(commit_untouched=head() == "target", marker=marker.exists(), pointer_unchanged=current_roots() == earlier_roots)
        def everything():          # each file of the store, the copies and the pointer, by size and time
            return {str(p): (p.stat().st_size, p.stat().st_mtime_ns) for top in (src, backups) for p in top.rglob("*") if p.is_file()} | {
                name: (state / name).read_bytes() for name in ("generation.json", "stores.json", "update-incomplete", "updates/ordinary1/journal.json")}
        before_wait = everything()
        # The real launcher with the disk away: no server; the disk comes back: the recovery runs and the server starts on the earlier code.
        agent = plistlib.loads(plist.read_bytes())
        log = open(work / "launcher-run.log", "ab")
        child = subprocess.Popen(agent["ProgramArguments"], cwd=agent["WorkingDirectory"], env=agent["EnvironmentVariables"], stdout=log, stderr=log)
        time.sleep(6)
        result["waited_without_server"] = child.poll() is None and not listening() and head() == "target"
        result["nothing_changed"] = everything() == before_wait
        result["status_names_path"] = json.loads((state / "status.json").read_text()).get("path", "").endswith(store_copy.STORE_FILE)
        (work / "away-copy.json").rename(backups / store_copy.STORE_FILE)
        time.sleep(2)
        result["waits_for_the_other_disk"] = not listening() and head() == "target"
        (work / "away-data.json").rename(roots["data"] / store_copy.STORE_FILE)
        wait(listening, 240, "the server starts by itself once the disk is back")
        ready()
        result.update(commands_old=commands() == commands_before, commit_after=head(), marker_after=marker.exists(), notes_returned=notes() == earlier)
        child.send_signal(signal.SIGTERM)
        child.wait(60)
finally:
    stop()
print(json.dumps(result, indent=1))
print("\n".join(line.split(" ", 2)[-1][:170] for line in (work / "updater.log").read_text().splitlines()))
