"""A fake `docker` that is a Python script, for SPEC-104 C8's tests of the cleanup: it logs each call with its time, whether it leads its own
session (`start_new_session=True` makes the child the leader of a new one) and, for a removal, whether the client of that container was still
running. Its behaviour is read from the environment: nothing is a real container."""

import json
import os
import sys
import time

SCRIPT = r'''#!{python}
import json, os, sys, time
argv = sys.argv[1:]
log, pids = os.environ["FAKE_DOCKER_LOG"], os.environ["FAKE_DOCKER_PIDS"]
name = argv[argv.index("--name") + 1] if "--name" in argv else (argv[-1] if argv else "")
entry = {{"t": time.time(), "argv": argv, "name": name, "leader": os.getsid(0) == os.getpid(), "pid": os.getpid()}}
if argv[:1] == ["rm"]:
    try:
        client = int(open(os.path.join(pids, name + ".pid")).read())
        os.kill(client, 0)
        entry["client_alive"] = True
        if os.environ.get("FAKE_RM_SIGNAL") == "1" and name.endswith("-broker"):      # the removal makes a live client write its last row, then end
            import signal
            os.kill(client, signal.SIGUSR1)
    except (OSError, ValueError):
        entry["client_alive"] = False
with open(log, "a") as handle:
    handle.write(json.dumps(entry) + "\n")
sleep_all = os.environ.get("FAKE_SLEEP_ALL") == "1"
head = argv[:1]
if head == ["run"]:
    with open(os.path.join(pids, name + ".pid"), "w") as handle:
        handle.write(str(os.getpid()))
    if name.endswith("-setup"):
        sys.exit(0)
    if name.endswith("-broker"):
        mode = os.environ.get("FAKE_BROKER", "sleep")
        print(json.dumps({{"event": "ready"}}), flush=True)
        if mode == "exit":
            sys.exit(0)
        if mode == "late":                      # the client ends at once; a detached child holds the pipe and writes a row one second later
            if os.fork() == 0:
                os.setsid()
                time.sleep(1.0)
                print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"}}), flush=True)
                os._exit(0)
            sys.exit(0)
        if mode == "rmrow":                     # a request row at once; the container's removal makes the client relay the request's `outcome`, then end
            import signal

            def outcome(*_):
                print(json.dumps({{"event": "outcome", "request": 1, "status": 200, "input_tokens": 5, "output_tokens": 7, "charged_upper_usd": 0.004}}), flush=True)
                os._exit(0)
            signal.signal(signal.SIGUSR1, outcome)
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.05, "temperature": 0, "thinking": "disabled"}}), flush=True)
            time.sleep(60)
            sys.exit(0)
        if mode == "row":                       # one row at once, then it runs on
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"}}), flush=True)
        time.sleep(60)
        sys.exit(0)
    if os.environ.get("FAKE_WORKER", "sleep") == "exit":
        sys.exit(0)
    time.sleep(60)
elif head == ["exec"]:
    time.sleep(float(os.environ.get("FAKE_EXEC_SLEEP", "0")))
elif head in (["rm"], ["volume"]) and sleep_all and (head == ["rm"] or argv[1:2] == ["rm"]):
    time.sleep(30)
sys.exit(0)
'''


def install(tmp_path, monkeypatch, **env):
    folder = tmp_path / "bin"
    folder.mkdir(exist_ok=True)
    script = folder / "docker"
    script.write_text(SCRIPT.format(python=sys.executable))
    script.chmod(0o755)
    log, pids = tmp_path / "docker.jsonl", tmp_path / "pids"
    log.write_text("")
    pids.mkdir(exist_ok=True)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_DOCKER_LOG", str(log))
    monkeypatch.setenv("FAKE_DOCKER_PIDS", str(pids))
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return lambda: [json.loads(line) for line in log.read_text().splitlines()]


def worker_started(calls):
    return any(c["argv"][:1] == ["run"] and not c["name"].endswith(("-broker", "-setup")) for c in calls())


def exec_started(calls):
    return any(c["argv"][:1] == ["exec"] for c in calls())
