"""End-to-end run of the updater on a fresh synthetic protected store built per case (see e2e_common.py for the prerequisites): real git clone and bundle, real KwizBackup
(snapshot, verify, restore) through ops.py, real server process started by a launchd-equivalent restarter. Only the dialogs,
launchctl and pnpm are stand-ins. Usage: e2e_update.py ok|install_fails|check_fails"""
import json, os, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path
from e2e_common import HERE, UP, WT, make_store
sys.path.insert(0, str(UP))
import updater, launcher  # noqa: E402
from updater import Config, MacPlatform  # noqa: E402

case = sys.argv[1]
work = HERE / f"e2e-run-{case}"
shutil.rmtree(work, ignore_errors=True)
work.mkdir()
src = work / "store"      # a fresh protected store per case, bound to the installed clone's Web root
state = work / "state"
state.mkdir()
shutil.copytree(src / "state" / "generations", state / "generations") if False else None
server_dir = WT / "apps" / "server"

# the store of generation 1 is the e2e2 profile; the settings are the installer's
ops = {"clone": str(WT), "profile": str(src / "profile.json"), "backup_index": 0,
       "python": str(WT / "apps/mdfy-pipeline/.venv/bin/python"), "server_url": "http://127.0.0.1:8139",
       "tmpdir": str(src / "tmp"), "max_age_seconds": 86400, "web_dir": str(work / "clone" / "apps" / "web" / "dist"), "check_wait_seconds": 40 if case == "child_fails" else 120}
(state / "ops.json").write_text(json.dumps(ops))

# a real git clone, one commit on top for the package
clone = work / "clone"
subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(WT), str(clone)], check=True)
subprocess.run(["git", "-C", str(clone), "checkout", "-q", "-b", "installed", "HEAD"], check=True)
base = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
(clone / "marker.txt").write_text("v2\n")
env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.invalid")
subprocess.run(["git", "-C", str(clone), "checkout", "-q", "-b", "next"], check=True)
subprocess.run(["git", "-C", str(clone), "add", "marker.txt"], check=True)
subprocess.run(["git", "-C", str(clone), "commit", "-q", "-m", "next"], check=True, env=env)
target = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
subprocess.run(["git", "-C", str(clone), "checkout", "-q", "--detach", base], check=True)

# The installed Web root: untracked build output inside the clone, bound by the profile (as in the documented plist).
dist = clone / "apps" / "web" / "dist"
dist.mkdir(parents=True, exist_ok=True); (dist / "index.html").write_text("<html>old build")
make_store(src, dist)
import build_package  # noqa: E402
package = work / "package"
sch = json.loads(subprocess.run([sys.executable, str(UP / "ops.py"), "--state", str(state), "store_state"], capture_output=True, text=True).stdout)["schemas"]
build_package.build(clone, target, base, package, schemas_before=sch, schemas_after=sch)
subprocess.run(["git", "-C", str(clone), "update-ref", "-d", "refs/heads/next"], check=False)

saved = []
if case == "schema_rollback":
    for f in (src / "data").glob("sync.sqlite*"):
        keep = work / ("keep-" + f.name); shutil.copy2(f, keep); saved.append((f, keep))
mutate = "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('CREATE TABLE migrated_by_update (x)'); c.commit(); c.close()"
webdist = work / "webdist"
build = f"import pathlib, shutil; pathlib.Path({str(work / 'broken')!r}).touch() if {case == 'child_fails'} else None; d = pathlib.Path({str(dist)!r}); shutil.rmtree(d, ignore_errors=True); d.mkdir(parents=True); (d / 'index.html').write_text('<html>new build')"
config = Config(clone=clone, state=state, plist=None,
                install_commands=((("false",),) if case == "install_fails" else
                                  (((sys.executable, "-c", mutate, str(src / "data" / "sync.sqlite")),) if case == "schema_rollback" else ()) +
                                  (() if case == "check_fails" else ((sys.executable, "-c", build),))),
                client_poll_seconds=0.2, client_wait_seconds=10)
updater.write_commands(config)
server = {"p": None}

import plistlib
# The agent's file, shaped like the documented plist: a temporary label, the server's folder as WorkingDirectory, a RELATIVE script
# path, the protected conversion profile and nothing else of this process's environment. launchd starts the program exactly so.
_p = json.loads((src / "profile.json").read_text())
_node = shutil.which("node")
plist_path = work / "agent.plist"
_env = {"PORT": "8139", "KWIZ_PROFILE": str(src / "profile.json"), "DATA_DIR": _p["data"], "BLOB_DIR": _p["blob"],
        "GRAPH_DATA_DIR": _p["graph"], "TMPDIR": str(src / "tmp"), "KWIZ_CONVERSION": "text", "PIPELINE_DISABLED": "false",
        "SEARCH_DISABLED": "true", "KWIZ_UPDATER_LOG": str(work / "launcher.log"), "WEB_DIR": str(dist),
        "PATH": os.path.dirname(_node) + ":" + os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
plist_path.write_bytes(plistlib.dumps({
    "Label": f"org.example.kwiz-e2e-{case.replace('_', '-')}", "WorkingDirectory": str(WT),
    "ProgramArguments": [sys.executable, str(UP / "launcher.py"), "--state", str(state), "--port", "8139", "--", _node, "apps/server/src/main.ts"],
    "EnvironmentVariables": _env, "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}}))
(state / "launcher-installed").write_text("e2e")   # the one-time install step has its own check (the trial is run below)
config.plist = plist_path
if os.environ.get('E2E_OLD'): updater.keep_bound_directories = lambda *a: 0   # today's behaviour, for the negative check
updater.write_commands(config)   # also records the agent's plist for ops.py

def start_server():
    """The restarter that stands in for launchd: it starts the plist's program in the plist's directory with the plist's environment."""
    stop_server()
    plist = plistlib.loads(plist_path.read_bytes())
    env = dict(plist["EnvironmentVariables"])
    if case == "child_fails" and (work / "broken").exists():
        # The search child is enabled but cannot start (no `uv` on the agent's PATH): not a migration failure, a child that is down.
        env.update(PATH=os.path.dirname(_node) + ":/usr/bin:/bin")
        env.pop("SEARCH_DISABLED")
    server["p"] = subprocess.Popen(plist["ProgramArguments"], cwd=plist["WorkingDirectory"], env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(360):
        try:
            body = json.loads(urllib.request.urlopen("http://127.0.0.1:8139/operations/status", timeout=1).read())
            if body["services"]["pipeline"]["phase"] == "ready" or (case == "child_fails" and (work / "broken").exists()): return
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(0.5)

def stop_server():
    p = server["p"]
    if p and p.poll() is None:
        p.send_signal(signal.SIGTERM)
        try: p.wait(30)
        except subprocess.TimeoutExpired: p.kill()
    server["p"] = None

DIE = os.environ.get("E2E_DIE_AT")
def die():
    stop_server(); os._exit(137)    # the updater's process ends with no cleanup, as under SIGKILL

class Platform(MacPlatform):
    def pause_work(self):
        super().pause_work()
        if DIE == "quiescing": die()
    def run_install(self, commands, cwd, env=None):
        if DIE == "installing": die()   # the clone is already checked out at the target commit
        super().run_install(commands, cwd, env)
    def confirm(self, title, text): return True
    def notify(self, title, text): pass
    def bootout(self): stop_server()
    def bootstrap(self): start_server()
    def processes_gone(self): return server["p"] is None and not subprocess.run(["lsof", "-nP", "-iTCP:8139", "-sTCP:LISTEN"], capture_output=True).stdout.strip()
    def post_check(self, snapshot):
        return super().post_check(snapshot)

def read_head():
    return json.loads(subprocess.run([sys.executable, str(UP / "ops.py"), "--state", str(state), "store_state"], capture_output=True, text=True).stdout)

updater.configure_log(str(work / "updater.log"), stream=False)
if DIE:
    # what Update.command does: a kept copy of the updater per update, which the launcher's recovery runs
    kept = state / "updates" / "kept"; kept.mkdir(parents=True)
    for f in ("updater.py", "launcher.py", "ops.py"): shutil.copy(UP / f, kept / f)
    (state / "launcher-config.json").write_text(json.dumps({"clone": str(clone), "plist": ""}))
    (work / "before.json").write_text(json.dumps({"commit": base, "head": read_head()["history_head"] if False else None}))
_dist_before = (dist.stat().st_ino, getattr(dist.stat(), 'st_birthtime', 0))
before = read_head()
assert MacPlatform(config).launcher_trial(UP / 'launcher.py', list(plistlib.loads(plist_path.read_bytes())['ProgramArguments'][-2:])), 'launcher trial failed (plist cwd/env)'
start_server()
platform = Platform(config)
lock = updater.UpdaterLock(state)
assert lock.acquire("update")
outcome = updater.run_update(package, config, platform)
lock.release()
head_after = subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
after = read_head()
stop_server()
for f, keep in saved:
    shutil.copy2(keep, f)
dist_id = lambda: (dist.stat().st_ino, getattr(dist.stat(), "st_birthtime", 0))
print("web_root_identity_kept", dist_id() == _dist_before)
print(json.dumps({"case": case, "outcome": outcome, "clone_commit_is_target": head_after == target, "clone_commit_is_base": head_after == base,
                  "history_head_before": before["history_head"], "history_head_after": after["history_head"], "generation_after": after["generation"],
                  "restored_generation_dirs": sorted(p.name for p in (state / "generations").glob("g*")) if (state / "generations").exists() else [], "marker_exists": (clone / "marker.txt").exists()}))
print("\n".join(l.split(" ", 2)[-1][:160] for l in (work / "updater.log").read_text().splitlines()))
