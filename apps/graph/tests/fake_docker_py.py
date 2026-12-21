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
        if mode == "ready_row":                 # T-389: `ready` and a request row in one write, so the host reads both in one block
            sys.stdout.write(json.dumps({{"event": "ready"}}) + "\n" + json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"}}) + "\n")
            sys.stdout.flush()
            time.sleep(60)
            sys.exit(0)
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
                print(json.dumps({{"event": "outcome", "request": 1, "status": 200, "input_tokens": 5, "output_tokens": 7, "reserved_usd": 0.05, "cost_usd": 0.004, "charged_upper_usd": 0.004}}), flush=True)
                os._exit(0)
            signal.signal(signal.SIGUSR1, outcome)
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.05, "temperature": 0, "thinking": "disabled"}}), flush=True)
            time.sleep(60)
            sys.exit(0)
        if mode == "refused_late":              # SPEC-096 amendment (m), m1.2: the same rows, half a second after `ready` (read only by the loop's last drain)
            time.sleep(0.5)
            mode = "refused"
        if mode == "refused":                   # SPEC-096 amendment (m): a request, the refused key's `denied` row and its `outcome` (401, 0), then it runs on
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.025, "temperature": 0, "thinking": "disabled"}}), flush=True)
            print(json.dumps({{"event": "denied", "reason": "key_refused", "status": 401, "permanent": True, "cause": "authentication_error"}}), flush=True)
            print(json.dumps({{"event": "outcome", "request": 1, "status": 401, "provider": None, "cost_usd": 0.0, "charged_upper_usd": 0.0, "reserved_usd": 0.025}}), flush=True)
        if mode == "refused_stop":              # SPEC-096 amendment (m), m1.2: a cap's `stop` row in the same batch as the refused key's rows
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.025, "temperature": 0, "thinking": "disabled"}}), flush=True)
            print(json.dumps({{"event": "stop", "reason": "budget"}}), flush=True)
            print(json.dumps({{"event": "denied", "reason": "key_refused", "status": 401, "permanent": True, "cause": "authentication_error"}}), flush=True)
            print(json.dumps({{"event": "outcome", "request": 1, "status": 401, "provider": None, "cost_usd": 0.0, "charged_upper_usd": 0.0, "reserved_usd": 0.025}}), flush=True)
        if mode == "row":                       # one row at once, then it runs on
            print(json.dumps({{"event": "request", "request": 1, "request_bytes": 10, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"}}), flush=True)
        time.sleep(60)
        sys.exit(0)
    if os.environ.get("FAKE_WORKER", "sleep") == "exit":
        sys.exit(0)
    chatty = os.environ.get("FAKE_WORKER", "sleep")
    if chatty.startswith("chatty"):             # a worker that writes lines a second after it starts: forever, or until it exits 0 or 1 three seconds after
        time.sleep(1.0)
        began = time.time()
        while True:
            print(json.dumps({{"type": "status", "phase": "step_start"}}), flush=True)
            time.sleep(0.05)
            if chatty in ("chatty0", "chatty1") and time.time() - began > 2.0:
                sys.exit(int(chatty[-1]))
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
