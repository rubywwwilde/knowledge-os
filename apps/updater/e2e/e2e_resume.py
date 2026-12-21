"""AC-3 on the protected conversion store, started from a plist-shaped environment (working directory, relative script path):
a start that fails before listening, repeated to the bound, stops the restarter; it must leave the workspace folders as they were,
and the resume (one new start with the fault removed) must come up."""
import json, os, plistlib, shutil, subprocess, sys, time, urllib.request
from pathlib import Path
from e2e_common import HERE, UP, WT, make_store
work = HERE / "e2e-run-resume"; shutil.rmtree(work, ignore_errors=True); (work / "state").mkdir(parents=True)
src = work / "store"; (work / "web").mkdir(); (work / "web" / "index.html").write_text("<html>"); make_store(src, work / "web")
p = json.loads((src / "profile.json").read_text()); node = shutil.which("node")
env = {"PORT": "8139", "KWIZ_PROFILE": str(src / "profile.json"), "DATA_DIR": p["data"], "BLOB_DIR": p["blob"], "GRAPH_DATA_DIR": p["graph"],
       "TMPDIR": str(src / "tmp"), "KWIZ_CONVERSION": "text", "WEB_DIR": str(work / "web"), "PIPELINE_DISABLED": "false", "SEARCH_DISABLED": "true",
       "PATH": os.path.dirname(node) + ":" + os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"}
def listing():
    return sorted(str(x.relative_to(src)) for root in ("data", "blobs", "graph") for x in (src / root).rglob("*") if "-wal" not in x.name and "-shm" not in x.name and "door.sqlite3" not in x.name)
before = listing()
def run(args, e, timeout=120):
    return subprocess.run([sys.executable, str(UP / "launcher.py"), "--state", str(work / "state"), "--bound", "3", "--port", "8139", "--", node, *args],
                          cwd=WT, env=e, capture_output=True, timeout=timeout).returncode
bad = dict(env, KWIZ_PROFILE=str(work / "missing.json"))          # refused before listening, every time
codes = [run(["apps/server/src/main.ts"], bad) for _ in range(3)]
status = json.loads((work / "state" / "status.json").read_text())
print("codes", codes, "status", status.get("reason"), "stopped", status.get("stopped"))
print("diagnostics_in_state", (work / "state" / "launcher-diagnostics.jsonl").exists(), "workspace_unchanged", listing() == before)
# the resume: the fault is removed, one new start
proc = subprocess.Popen([sys.executable, str(UP / "launcher.py"), "--state", str(work / "state"), "--bound", "3", "--port", "8139", "--", node, "apps/server/src/main.ts"],
                        cwd=WT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
up = False
for _ in range(240):
    try:
        urllib.request.urlopen("http://127.0.0.1:8139/operations/status", timeout=1).read(); up = True; break
    except OSError: time.sleep(0.5)
print("resume_listening", up)
proc.terminate(); proc.wait(40)
