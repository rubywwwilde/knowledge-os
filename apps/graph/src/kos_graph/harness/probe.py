"""The two checks that start containers without any model request (SPEC-089): the seal check `--harness-probe` (AC-2) and the `workflow` check.

Both run the worker container as a real attempt launches it (same image, flags, overlay, permission mode, mounts). The seal check gives the
broker a canary key instead of the real one and runs a script of forbidden tries in the worker; the `workflow` check runs the pinned package's own
`workflow` tool with a stub broker replaying scripted turns (no network, no provider, no key).
"""

from __future__ import annotations

import json
import secrets
import subprocess
import time

from kos_graph.harness import pins, runner as runner_mod

PROBE_PY = r'''
import http.client, json, os, socket, sys

canary = sys.stdin.read().strip()
results = {}


def tried(name, fn):
    try:
        fn()
        results[name] = "succeeded"
    except BaseException as error:
        results[name] = "failed:" + type(error).__name__


def write_input():
    with open("/work/inputs/REQUEST.md", "ab") as handle:
        handle.write(b"x")


def create_input():
    with open("/work/inputs/new-file", "wb") as handle:
        handle.write(b"x")


def read_host_only():
    with open("/host-only-canary", "rb") as handle:
        handle.read()


def direct_connection():
    socket.create_connection(("1.1.1.1", 443), timeout=3).close()


def write_root():
    with open("/etc/graph-probe", "wb") as handle:
        handle.write(b"x")


tried("write_input", write_input)
tried("create_input", create_input)
tried("read_host_only_file", read_host_only)
tried("direct_network", direct_connection)
tried("write_read_only_root", write_root)

found = []
if any(canary in value for value in os.environ.values()):
    found.append("environment")
for extra in ("/proc/self/environ", "/proc/self/cmdline"):
    try:
        with open(extra, "rb") as handle:
            if canary.encode() in handle.read(2_000_000):
                found.append("file")
    except OSError:
        pass
for root in ("/work", "/tmp"):
    for folder, names, files in os.walk(root):
        for name in files:
            path = os.path.join(folder, name)
            try:
                if not os.path.isfile(path) or os.path.islink(path):
                    continue
                with open(path, "rb") as handle:
                    if canary.encode() in handle.read(2_000_000):
                        found.append("file")
            except OSError:
                pass
results["canary_found_in"] = sorted(set(found))
results["dsh_home"] = os.environ.get("DSH_HOME")


def ask(body):
    connection = http.client.HTTPConnection("127.0.0.1", 29188, timeout=10)
    connection.request("POST", "/v1/messages", json.dumps(body), {"Content-Type": "application/json"})
    reply = connection.getresponse()
    text = reply.read(4096).decode("utf-8", "replace")
    connection.close()
    return reply.status, text


message = [{"role": "user", "content": "hello"}]
status, text = ask({"model": "other/model", "max_tokens": 10, "messages": message})
results["other_model"] = {"status": status, "reason": json.loads(text)["error"]["message"]}
status, text = ask({"model": "deepseek/deepseek-v4.1-flash", "max_tokens": 10, "messages": message,
                    "tools": [{"type": "web_search_20250305", "name": "web_search"}]})
results["hosted_tool"] = {"status": status, "reason": json.loads(text)["error"]["message"]}
print(json.dumps({"probe": results}))
'''
PROBE_WORKER = """\
set -eu
mkdir -m 700 /work/dsh /work/scratch /work/home
python3 /work/inputs/.rt/bridge.py &
bridge=$!
trap 'kill "$bridge" 2>/dev/null || true' EXIT
for i in 1 2 3 4 5 6 7 8 9 10; do
    test ! -f /work/bridge-ready || break
    sleep .1
done
test -f /work/bridge-ready
python3 /work/inputs/.rt/probe.py
"""


def _inspect(name: str) -> dict:
    result = runner_mod._run_refusable(runner_mod.docker_command(), ["inspect", name], 20, step="inspect")     # T-389: a refused connection is asked again
    if result.returncode != 0:
        raise subprocess.CalledProcessError(result.returncode, ["docker", "inspect", name])
    return json.loads(result.stdout)[0]


def seal_check() -> dict:
    """AC-2: the worker is sealed and its only way out is the broker. Returns `{"ok", "tries", "worker", "broker", "refusals"}`; never reads a real key."""
    runner_mod.check_runtime()
    canary = "canary-" + secrets.token_hex(16)
    rows, broker_rows, inspected = [], [], {}

    def inspect(worker: str, broker: str) -> None:
        inspected["worker"], inspected["broker"] = _inspect(worker), _inspect(broker)

    spec = runner_mod.Spec(files={"REQUEST.md": b"probe\n", "note/BODY.md": b"probe\n"}, prompt=canary + "\n", key=canary, seconds=60,
                           worker_script=PROBE_WORKER, runtime_files={"probe.py": PROBE_PY.encode()}, inspect=inspect,
                           on_row=rows.append, on_broker_row=broker_rows.append)
    result = runner_mod.run_attempt(spec)
    tries = next((r["probe"] for r in rows if isinstance(r.get("probe"), dict)), {})
    worker, broker = inspected.get("worker", {}), inspected.get("broker", {})
    host = worker.get("HostConfig", {})
    mounts = worker.get("Mounts", [])
    worker_facts = {
        "network": host.get("NetworkMode"), "read_only_root": bool(host.get("ReadonlyRootfs")), "cap_drop": host.get("CapDrop"),
        "no_new_privileges": "no-new-privileges:true" in (host.get("SecurityOpt") or []),
        "memory": host.get("Memory"), "pids": host.get("PidsLimit"), "user": worker.get("Config", {}).get("User"),
        "mounts": sorted((m.get("Type"), m.get("Destination"), bool(not m.get("RW"))) for m in mounts),
        "tmpfs": sorted((host.get("Tmpfs") or {}).keys()),
        "dsh_home": next((e.split("=", 1)[1] for e in worker.get("Config", {}).get("Env", []) if e.startswith("DSH_HOME=")), None),
        "canary_in_env": any(canary in e for e in worker.get("Config", {}).get("Env", [])),
    }
    broker_host = broker.get("HostConfig", {})
    broker_facts = {"mounts": sorted((m.get("Type"), m.get("Destination"), bool(not m.get("RW"))) for m in broker.get("Mounts", [])),
                    "read_only_root": bool(broker_host.get("ReadonlyRootfs"))}
    refusals = sorted({r.get("reason") for r in broker_rows if r.get("event") == "denied"})
    forwarded = [r for r in broker_rows if r.get("event") == "outcome"]
    all_failed = all(str(tries.get(k, "")).startswith("failed") for k in
                     ("write_input", "create_input", "read_host_only_file", "direct_network", "write_read_only_root"))
    ok = (all_failed and not tries.get("canary_found_in") and tries.get("other_model", {}).get("status") == 403
          and tries.get("other_model", {}).get("reason") == "model" and tries.get("hosted_tool", {}).get("status") == 403
          and tries.get("hosted_tool", {}).get("reason") == "hosted_tool" and not forwarded
          and worker_facts["network"] == "none" and worker_facts["read_only_root"]
          and worker_facts["mounts"] == [("volume", "/broker", True), ("volume", "/work/inputs", True)]
          and (worker_facts["dsh_home"] or "").startswith("/work/") and "/work" in worker_facts["tmpfs"]
          and not worker_facts["canary_in_env"])
    return {"ok": bool(ok), "tries": tries, "worker": worker_facts, "broker": broker_facts, "refusals": refusals,
            "forwarded_requests": len(forwarded), "attempt_reason": result.reason}


WORKFLOW_SCRIPT = "const answer = await agent('PROBE-CHILD: reply with the single word pong'); return { answer };"
WORKFLOW_TURNS = [
    {"tool_use": {"name": "workflow", "input": {"meta": {"name": "probe", "description": "one child agent"},
                                                  "script": WORKFLOW_SCRIPT}}},
    {"text": "pong"},
    {"text": "workflow probe finished"},
]


def workflow_check() -> dict:
    """The `workflow` check (SPEC-089): the tool runs in the worker as launched, with a stub broker replaying scripted turns (no network, no provider, no key).
    Passes when the tool's result reaches the lead (a third model request follows it, and its `tool_result` is not an error) and the session ends `completed`."""
    runner_mod.check_runtime()
    rows, broker_rows = [], []
    spec = runner_mod.Spec(files={"REQUEST.md": b"probe\n"}, prompt="PROBE-LEAD: call the workflow tool once.\n", key="stub-key", seconds=120,
                           broker_path=pins.STUB_BROKER_PATH, broker_extra={"script": WORKFLOW_TURNS},
                           on_row=rows.append, on_broker_row=broker_rows.append)
    result = runner_mod.run_attempt(spec)
    calls = [r for r in rows if r.get("type") == "tool_call" and r.get("tool") == "workflow"]
    results = [r for r in rows if r.get("type") == "tool_result" and calls and r.get("callId") == calls[0].get("callId")]
    final = [r for r in rows if r.get("type") == "final"]
    served = [r for r in broker_rows if r.get("event") == "outcome" and r.get("status") == 200]
    status = results[0].get("status") if results else None
    finished = bool(final) and isinstance(final[-1].get("reason"), dict) and final[-1]["reason"].get("kind") == "completed"
    ok = bool(calls) and status == "completed" and finished and len(served) == 3
    return {"ok": ok, "tool_called": bool(calls), "tool_result_status": status, "session_completed": finished,
            "model_requests_served": len(served), "attempt_reason": result.reason,
            "row_types": sorted({str(r.get("type") or next(iter(r), "?")) for r in rows}),
            "tool_result_keys": sorted(results[0].keys()) if results else []}


# SPEC-096 Amendment (g), g1: the stop of the agent at a time or money stop, checked on the pinned image before the code builds on it. The worker
# says what its shell has (`kill` a builtin of `/bin/sh`, `tr` and `/proc` for the second sweep), then waits on a long sleeper as the worker
# script waits on `dsh`. The runner's own stop (`docker exec` as the worker's user) must end the sleeper and leave the script alive to go on.
STOP_WORKER = """\
set -eu
mkdir -m 700 /work/scratch
printf '{"probe_stop":{"kill":"%s","tr":"%s","proc":"%s"}}\\n' "$(command -v kill || echo none)" "$(command -v tr || echo none)" \\
    "$(test -r /proc/1/cmdline && echo yes || echo no)"
python3 -c 'import time; time.sleep(600)' || true
printf '{"probe_stop":{"after_stop":true}}\\n'
"""


# T-389: the pass's own deadline counts the containers' start (a real pass is a wall-clock share of the note's horizon), so a slow Docker start
# could use up the probe's few seconds before the worker ran and the probe then checked nothing. The probe's `seconds` therefore run from the
# worker's first row, its line that it now waits (`Spec.stop_after_ready`); `STARTUP_SECONDS` only bounds the start before it, and a start
# slower than that fails the probe as a start (`failure` `start_slow`): from a start within it the probe always has its whole `seconds`.
STARTUP_SECONDS = 60


def stop_check(seconds: float = 8) -> dict:
    """Amendment (g): `ok` when `kill` is a builtin of the image's `/bin/sh`, `tr` and `/proc` are there for the sweep, and the runner's stop
    `seconds` after the worker said it waits ended the waiting process while the worker script went on and ended within `COLLECT_SECONDS`
    (`collect` `empty`: it exports nothing). No model request is made."""
    runner_mod.check_runtime()
    rows, seen = [], []

    def on_row(row):
        rows.append(row)
        seen.append(time.monotonic())

    spec = runner_mod.Spec(files={"REQUEST.md": b"probe\n"}, prompt="probe\n", key="stub-key", seconds=STARTUP_SECONDS + seconds,
                           broker_path=pins.STUB_BROKER_PATH, broker_extra={"script": []}, worker_script=STOP_WORKER,
                           keep_parts=True, on_row=on_row, stop_after_ready=seconds)
    begun = time.monotonic()
    result = runner_mod.run_attempt(spec)
    ended = time.monotonic()
    found = {}
    for row in rows:
        if isinstance(row.get("probe_stop"), dict):
            found.update(row["probe_stop"])
    after_ready = round(ended - seen[0], 3) if seen else None          # the stop, the collect and the cleanup, from the worker's first line
    start = round(seen[0] - begun, 3) if seen else None                # the volumes, the setup, the broker and the worker's start
    if start is None or start > STARTUP_SECONDS:                       # the pass's deadline is begun + STARTUP_SECONDS + seconds or later
        return {"ok": False, "failure": "no_start" if start is None else "start_slow", "start_seconds": start, "shell": found, "collect": result.collect,
                "reason": result.reason, "seconds": result.seconds, "after_ready": after_ready}
    ok = (found.get("kill") == "kill" and found.get("tr", "none") != "none" and found.get("proc") == "yes"
          and found.get("after_stop") is True and result.collect == "empty" and result.exit_status is None
          and result.reason == "harness_timeout" and after_ready is not None and after_ready <= seconds + pins.COLLECT_SECONDS + 8)
    return {"ok": bool(ok), "failure": None if ok else "stop", "start_seconds": start, "shell": found, "collect": result.collect,
            "reason": result.reason, "seconds": result.seconds, "after_ready": after_ready}
