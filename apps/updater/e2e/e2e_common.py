"""Shared set-up of the updater's end-to-end checks (SPEC-324). They run the real updater, launcher, backup and server on a fresh
protected synthetic store; only the dialogs, `launchctl` and `pnpm` are stand-ins. They need a built checkout, so the default test
run (`python3 -m unittest test_updater`) does not collect them: run each by hand, from `apps/updater/e2e`:

    python3 e2e_update.py ok|child_fails|install_fails|check_fails|schema_rollback     # one update, ends done / rolled_back
    E2E_DIE_AT=installing|quiescing python3 e2e_update.py kill_<phase>; python3 e2e_recover.py kill_<phase>   # a kill, then recovery
    python3 e2e_resume.py                                                              # repeated start failures, then the resume

Prerequisites: the checkout (derived from this file's place, or `E2E_WORKTREE`) has `pnpm install` done and `apps/mdfy-pipeline/.venv`
synced, and its HEAD is the installed release; `node`, `git` and `python3` are on PATH; local port 8139 is free; no network and no
model key is used. Work folders go to `E2E_WORK` (default: `kwiz-e2e` in the system's temporary folder; a kill run and its recovery must use the same one), whose real path must
contain no symlink, because the protected profile accepts only real paths. Every script builds its own store from scratch."""
import json, os, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path

import tempfile
WT = Path(os.environ.get("E2E_WORKTREE") or Path(__file__).resolve().parents[3]).resolve()
UP = WT / "apps" / "updater"
HERE = Path(os.environ.get("E2E_WORK") or Path(tempfile.gettempdir()) / "kwiz-e2e").resolve()   # where the runs' folders go
HERE.mkdir(parents=True, exist_ok=True)
assert os.path.realpath(HERE) == str(HERE), "the work folder must have a real path (no symlink)"
NODE = shutil.which("node")
PATH = os.path.dirname(NODE) + ":" + os.path.expanduser("~/.local/bin") + ":/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"


def make_store(root: Path, web: Path) -> Path:
    """A fresh protected synthetic store under `root`, set up once by the real server with `web` as its bound Web root."""
    for name in ("data", "blobs", "graph", "tmp", "copy"):
        (root / name).mkdir(parents=True, mode=0o700)
    for name in ("input", "old", "output", "index", "storage"):
        (root / name).mkdir(parents=True)
    profile = {"version": 1, "data": str(root / "data"), "blob": str(root / "blobs"), "graph": str(root / "graph"),
               "owner": {"name": "Synthetic Owner", "aliases": []}, "inputs": [str(root / "input")], "backups": [str(root / "copy")],
               "outputs": [str(root / "output")], "pilot": {"data": str(root / "old"), "graph": str(root / "index"), "blob": str(root / "storage")}}
    path = root / "profile.json"
    path.write_text(json.dumps(profile))
    os.chmod(path, 0o600)
    server = subprocess.Popen([NODE, "apps/server/src/main.ts"], cwd=WT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={
        "PATH": PATH, "HOME": os.environ["HOME"], "KWIZ_PROFILE": str(path), "DATA_DIR": profile["data"], "BLOB_DIR": profile["blob"],
        "GRAPH_DATA_DIR": profile["graph"], "WEB_DIR": str(web), "TMPDIR": str(root / "tmp"), "PIPELINE_DISABLED": "true",
        "SEARCH_DISABLED": "true", "PORT": "8139"})
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen("http://127.0.0.1:8139/operations/status", timeout=1).read()
                return path
            except OSError:
                time.sleep(0.5)
        raise SystemExit("store set-up failed: the server did not listen")
    finally:
        server.send_signal(signal.SIGTERM)
        server.wait(30)
