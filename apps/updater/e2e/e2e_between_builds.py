"""An update from an installed build to this checkout's files, uncommitted ones included, by the updater of the installed build. Both builds
run from the clone, each with its own code: the stores the old one made are opened, checked, copied and restored by the new one.

    python3 e2e_between_builds.py <installed commit> ok            # ends done; then a copy, its restore, and a restore of the copy made before
    python3 e2e_between_builds.py <installed commit> check_fails   # ends rolled_back; the installed build runs on the same stores

Prerequisites as in e2e_common.py; the checkout holds the installed commit, and `uv` can build the pipeline's environment from its cache.
`e2e_update.py` updates a build to itself, so it cannot see what a build changes in a store."""
import json, os, plistlib, shutil, signal, sqlite3, subprocess, sys, time, urllib.request
from pathlib import Path
from e2e_common import HERE, NODE, PATH, PORT, WT, make_store

installed, case = sys.argv[1], sys.argv[2]
assert case in ("ok", "check_fails")
work = HERE / f"e2e-between-{case}"
shutil.rmtree(work, ignore_errors=True)
work.mkdir()
state, src, clone = work / "state", work / "store", work / "clone"
state.mkdir()
URL = f"http://127.0.0.1:{PORT}"
WHO = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.invalid")


def git(*args, at=clone, env=None):
    return subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True, text=True, env=env).stdout


# ---- the two builds: one clone with the installed commit, and on top of it a commit that holds this checkout's files ---------------------
subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(WT), str(clone)], check=True)
base = git("rev-parse", installed + "^{commit}").strip()
git("checkout", "-q", "-b", "next", base)
for name in git("ls-files", "-z").split("\0")[:-1]:
    (clone / name).unlink()
for name in git("ls-files", "-coz", "--exclude-standard", at=WT).split("\0")[:-1]:
    if (WT / name).is_file():       # a file deleted in the checkout is still listed
        (clone / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(WT / name, clone / name)
git("add", "-A")
git("commit", "-q", "--allow-empty", "-m", "next", env=WHO)
target = git("rev-parse", "HEAD").strip()
git("checkout", "-q", "--detach", base)

# The environment of either build, in place of `pnpm install`, `pnpm build` and the slow locks: the checkout's packages (their links
# between packages are relative, so they lead into the clone), a pipeline environment made for this clone, and a Web page.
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
search = clone / 'apps/search/.venv'       # search is switched off here; the check after the update asks that its interpreter is there
if not search.exists():
    (search / 'bin').mkdir(parents=True)
    (search / 'bin/python').symlink_to(sys.executable)
if sys.argv[1] != 'no-web':
    dist.mkdir(parents=True, exist_ok=True)
    (dist / 'index.html').write_text('<html>' + sys.argv[1])
""")
subprocess.run([sys.executable, str(environment), "installed"], check=True)
python = clone / "apps/mdfy-pipeline/.venv/bin/python"
make_store(src, dist, app=clone)

sys.path.insert(0, str(clone / "apps" / "updater"))       # the installed build's own updater, read before the clone moves on
import build_package, updater  # noqa: E402
from updater import Config, MacPlatform  # noqa: E402
assert Path(updater.__file__).is_relative_to(clone)
kept = state / "updates" / "kept"                         # as Update.command: it runs from a copy, never from the clone it changes
kept.mkdir(parents=True)
for name in ("updater.py", "launcher.py", "ops.py"):
    shutil.copy(clone / "apps" / "updater" / name, kept / name)
updater.__file__ = str(kept / "updater.py")

(state / "ops.json").write_text(json.dumps({"clone": str(clone), "profile": str(src / "profile.json"), "backup_index": 0, "python": str(python),
                                            "server_url": URL, "tmpdir": str(src / "tmp"), "max_age_seconds": 86400, "check_wait_seconds": 90}))
profile = json.loads((src / "profile.json").read_text())
plist = work / "agent.plist"                              # read as launchd would read it, never loaded
plist.write_bytes(plistlib.dumps({
    "Label": f"com.example.kwiz-between-{case.replace('_', '-')}", "WorkingDirectory": str(clone),
    "ProgramArguments": [sys.executable, str(kept / "launcher.py"), "--state", str(state), "--port", PORT, "--", NODE, "apps/server/src/main.ts"],
    "EnvironmentVariables": {"PORT": PORT, "KWIZ_PROFILE": str(src / "profile.json"), "DATA_DIR": profile["data"], "BLOB_DIR": profile["blob"],
                             "GRAPH_DATA_DIR": profile["graph"], "TMPDIR": str(src / "tmp"), "KWIZ_CONVERSION": "text", "PIPELINE_DISABLED": "false",
                             "SEARCH_DISABLED": "true", "KWIZ_UPDATER_LOG": str(work / "launcher.log"), "WEB_DIR": str(dist), "PATH": PATH},
    "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}}))
(state / "launcher-installed").write_text("e2e")
config = Config(clone=clone, state=state, plist=plist, client_poll_seconds=0.2, client_wait_seconds=10,
                install_commands=((sys.executable, str(environment), "no-web" if case == "check_fails" else "next"),))
updater.write_commands(config)
updater.configure_log(str(work / "updater.log"), stream=False)

server = None


def launch():
    """What launchd does: the program is started, and nobody waits for it."""
    global server
    agent = plistlib.loads(plist.read_bytes())
    log = open(work / "server.log", "ab")
    server = subprocess.Popen(agent["ProgramArguments"], cwd=agent["WorkingDirectory"], env=agent["EnvironmentVariables"], stdout=log, stderr=log)


def ready():
    wait(lambda: get("/operations/status")["services"]["pipeline"]["phase"] == "ready", 180, "the pipeline is ready")


def stop():
    global server
    if server is not None and server.poll() is None:
        server.send_signal(signal.SIGTERM)
        server.wait(60)
    server = None


def get(path):
    return json.loads(urllib.request.urlopen(URL + path, timeout=5).read())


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


def ops(*arguments):
    done = subprocess.run([sys.executable, str(state / "ops.py"), "--state", str(state), *arguments], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SystemExit(f"ops {arguments[0]}: {done.stderr.strip()}")
    return done.stdout


def roots():
    found = state / "generation.json"
    return json.loads(Path(json.loads(found.read_text())["profile"]).read_text()) if found.exists() else profile


def notes():
    """Every note as the pipeline's store has it: the original's digest and the note's text."""
    db = sqlite3.connect((Path(roots()["data"]) / "mdfy-pipeline/door.sqlite3").as_uri() + "?mode=ro", uri=True)
    try:
        return dict(db.execute("SELECT sha256, note FROM items WHERE convert = 'done'").fetchall())
    finally:
        db.close()


def named(shapes):
    """Whether each store has the shape the clone's own backup names, and which stores there are."""
    code = "import importlib.util as u, json, sys; s = u.spec_from_file_location('b', sys.argv[1]); m = u.module_from_spec(s); s.loader.exec_module(m); print(json.dumps(m.SCHEMAS))"
    names = json.loads(subprocess.run([str(python), "-IB", "-c", code, str(clone / "apps/server/src/KwizBackup.py")], check=True, capture_output=True, text=True).stdout)
    return {name: names[name] == shape for name, shape in shapes.items()}


def take(name, text, count):
    (src / "input" / name).write_text(text)
    wait(lambda: len(notes()) == count, 60, f"{name} has its note")


class Platform(MacPlatform):
    def confirm(self, title, text): return True
    def notify(self, title, text): pass
    def bootout(self): stop()
    def bootstrap(self): launch()
    def processes_gone(self): return server is None


result = {"case": case, "installed": base[:12]}
try:
    launch()
    ready()
    ask = urllib.request.Request(URL + "/folders", json.dumps({"path": str(src / "input")}).encode(), {"content-type": "application/json", "origin": URL})
    urllib.request.urlopen(ask, timeout=20).read()
    take("first.txt", "The invented lighthouse opens on Monday.\n", 1)
    before = json.loads(ops("store_state"))
    earlier = notes()
    package = work / "package"
    build_package.build(clone, target, base, package, schemas_before=before["schemas"], schemas_after=before["schemas"])
    git("branch", "-q", "-D", "next")
    lock = updater.UpdaterLock(state)
    assert lock.acquire("update")
    outcome = updater.run_update(package, config, Platform(config))
    lock.release()
    after = json.loads(ops("store_state"))
    result.update(outcome=outcome, commit="target" if git("rev-parse", "HEAD").strip() == target else "installed", shapes_named=named(after["schemas"]),
                  shapes_unchanged=after["schemas"] == before["schemas"], generation=after["generation"], notes_kept=notes() == earlier)
    if outcome in ("done", "rolled_back"):
        ready()
        take("second.txt", "The invented harbour has two cranes.\n", 2)       # the build that runs now works on
    if outcome == "done":
        both = notes()
        old = json.loads(next((state / "updates").glob("*/journal.json")).read_text())["snapshot"]
        stop()
        new = json.loads(ops("snapshot"))
        for label, copy, expected in (("copy_of_the_new_build", new, both), ("copy_made_before_the_update", old, earlier)):
            ops("verify_snapshot", copy["id"], copy["digest"])
            generation = int(ops("restore", copy["id"], copy["digest"]))
            launch()
            ready()
            state_now = json.loads(ops("store_state"))
            result[label] = {"generation": generation, "notes": notes() == expected, "shapes_named": all(named(state_now["schemas"]).values())}
            stop()
finally:
    stop()
print(json.dumps(result, indent=1))
print("\n".join(line.split(" ", 2)[-1][:160] for line in (work / "updater.log").read_text().splitlines()))
