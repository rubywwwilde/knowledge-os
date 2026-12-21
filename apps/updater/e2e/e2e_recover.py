"""Phase B of the kill cases: the launcher (restarter's job) finds the update-incomplete marker, refuses to start the server, runs
recovery with the kept updater copy, then starts the server. Usage: e2e_recover.py <case dir name suffix>"""
import json, os, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path
from e2e_common import HERE, UP, WT
case = sys.argv[1]
work = HERE / f"e2e-run-{case}"; state = work / "state"; clone = work / "clone"
marker = state / "update-incomplete"
print("marker before:", marker.exists(), "clone commit:", subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()[:12])
uid = marker.read_text().strip()
shutil.copytree(state / "updates" / "kept", state / "updates" / uid, dirs_exist_ok=True)
profile = json.loads((work / "store" / "profile.json").read_text())
env = dict(os.environ, KWIZ_PROFILE=str(work / "store" / "profile.json"), DATA_DIR=profile["data"], BLOB_DIR=profile["blob"], GRAPH_DATA_DIR=profile["graph"],
           PIPELINE_DISABLED="true", SEARCH_DISABLED="true", PORT="8139", WEB_DIR=str(clone / "apps/web/dist"), KWIZ_UPDATER_LOG=str(work / "launcher.log"))
p = subprocess.Popen([sys.executable, str(UP / "launcher.py"), "--state", str(state), "--port", "8139", "--", "node", "src/main.ts"], cwd=WT / "apps/server", env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
up = False
for _ in range(120):
    try:
        urllib.request.urlopen("http://127.0.0.1:8139/operations/status", timeout=2).read(); up = True; break
    except Exception: time.sleep(1)
print("server up after recovery:", up, "| marker after:", marker.exists(), "| paused marker:", (state / "intake-paused").exists())
print("clone commit after:", subprocess.run(["git", "-C", str(clone), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()[:12])
p.send_signal(signal.SIGTERM)
try: p.wait(20)
except subprocess.TimeoutExpired: p.kill()
print("journal states:", [json.loads(f.read_text())["state"] for f in (state / "updates").glob("*/journal.json")])
print(subprocess.run(["grep", "-hE", "START_REFUSED|UPDATE_RECOVERY_STARTED|ROLLBACK_FINISHED|abandoned|UPDATER_STOPPED", str(work / "launcher.log"), str(work / "updater.log")], capture_output=True, text=True).stdout[-900:])
