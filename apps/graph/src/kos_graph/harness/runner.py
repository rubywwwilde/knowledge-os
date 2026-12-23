"""The graph's thin runner of one Harness pass (SPEC-089 "Runtime", SPEC-096 part 7): the pinned image, a sealed worker, the broker as the only way out.

`run_attempt(spec)` starts a fresh worker container with the pass's input volume (read-only) and a fresh working tmpfs with an explicit
`DSH_HOME` inside it, a trusted broker container beside it (the key, the pass's money `limit` and its `requests` go to it on standard input
only), reads both containers' event lines, and returns a `Result`. Infrastructure that cannot start raises `InfraError`; every other end of
a pass is a `Result` with its `harness_*` reason. `AttemptState` holds the judgement of the event lines and runs without Docker.
"""

from __future__ import annotations

import base64
import json
import math
import os
import re
import select
import shutil
import signal
import subprocess
import tarfile
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO

from kos_graph import log
from kos_graph.harness import pins
from kos_graph.harness.broker import CAUSES
from kos_graph.harness.inputs import bundle_digest
from kos_graph.harness.sampling import Sampling

MAX_LINE = 2 * 1024 * 1024        # the export's line carries the answer (at most 1 MiB, several parts together) in base64
MAX_PASS_LINES = 40_000                 # worker lines a pass may send (Enrich's `PASSES_MAX_STEPS`): a guard, time and money come first
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
CAP_REASONS = {"requests": "harness_attempt_requests", "share": "harness_budget", "budget": "harness_budget", "size": "harness_request_limit",
               "repeat": "harness_repeat", "reply_cut": "harness_reply_cut"}      # SPEC-104 C12.3: a second reply cut at the output cap stops the pass
NO_PROGRESS = "harness_no_progress"       # SPEC-104 C4: the host's own stop, from the answer files; not a broker row, so not in CAP_REASONS
MONEY_STOPS = ("share", "budget")         # Amendment (h): the pass's share (on settled spend) and the caps (on reservations); both are (g)'s (m1)
COLLECT_STOPS = (*MONEY_STOPS, "repeat", "reply_cut")   # the broker's stops after which a draft's agent is stopped and its export collected (Amendment (g); SPEC-104 C12.3)
INFRASTRUCTURE = ("harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable", "harness_image_missing")
# SPEC-096 amendment (m), m2.3 (SPEC-109, C2): the two labels every container and volume of a pass carries, by which the sweep finds what a dead process left.
INSTANCE_LABEL = "knowledge-os.harness.instance"
START_LABEL = "knowledge-os.harness.start"
LEFTOVER_NAME = re.compile(r"graph-harness-[0-9a-f]{16}(?:-(?:broker|setup|input|socket))?")   # the graph's own name forms, never the pipeline's `mdfy-harness-`
SWEEP_SECONDS = 4                 # m2.4: each Docker command of the sweep

OVERLAY = """\
- id: session-log-deepseek
  disabled: true
- id: session-telemetry-otel
  disabled: true
- id: session-title-llm
  disabled: true
- id: plugin-package-inventory-deepseek
  disabled: true
- id: llm-deepseek-account
  disabled: true
- id: web-search-deepseek
  disabled: true
- id: web-deepseek-api
  disabled: true
- id: web-fetch-http
  disabled: true
- id: agent-instructions
  disabled: true
- id: skill-filesystem
  disabled: true
- id: llm-deepseek
  config:
    baseURL: http://127.0.0.1:29188
    apiKeyEnv: DEEPSEEK_API_KEY
    maxTokens: 16384
    streamIdleTimeoutMs: 45000
    models:
      - id: deepseek/deepseek-v4.1-flash
        name: DeepSeek V4.1 Flash
        contextWindow: 1048576
- id: agent-loop
  config:
    agents:
      - id: main
        provider: deepseek-official
        model: deepseek/deepseek-v4.1-flash
        cwd: !!js process.cwd()
- insert:
    - id: graph-harness-progress
      name: "/work/inputs/.rt/observe.mjs"
"""
OBSERVER = """\
export const name = "graph-harness-progress"

const phases = new Set(["turn/start", "turn/end", "step/start", "step/end", "tool/call", "tool/result"])
const outcomes = new Set(["completed", "failed", "cancelled", "error", "interrupted"])
const identity = /^(session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
const callIdentity = /^call(?:_[A-Za-z0-9]{1,64}|-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/
const toolName = /^[a-z][a-z0-9_]{0,31}$/
const count = value => Number.isInteger(value) && value >= 0 && value <= 1000 ? value : null

export function apply(ctx) {
  ctx.on("session/event", (session, event) => {
    const { id, header } = session
    const parent = header?.parentSession
    if (typeof id !== "string" || !identity.test(id) || typeof parent !== "string" ||
        !identity.test(parent) || !phases.has(event.type)) return
    const { turn, step, reason, status, callId, tool, name } = event.data ?? {}
    const named = typeof tool === "string" ? tool : name
    const selected = {
      id, parent, phase: event.type, turn: count(turn), step: count(step),
      callId: typeof callId === "string" && callIdentity.test(callId) ? callId : null,
      tool: typeof named === "string" && toolName.test(named) ? named : null,
      status: outcomes.has(status) ? status : outcomes.has(reason?.kind) ? reason.kind : null,
    }
    process.stdout.write(JSON.stringify({ carrier_child: selected }) + "\\n")
  })
}
"""
BRIDGE = """\
import select
import socket
import socketserver

class Relay(socketserver.BaseRequestHandler):
    def handle(self):
        with socket.socket(socket.AF_UNIX) as upstream:
            upstream.connect("/broker/generation.sock")
            peers = {self.request: upstream, upstream: self.request}
            for peer in peers:
                peer.settimeout(45)
            while True:
                readable, _, _ = select.select(list(peers), [], [], 45)
                if not readable:
                    return
                for peer in readable:
                    data = peer.recv(65536)
                    if not data:
                        return
                    peers[peer].sendall(data)

class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True

with Server(("127.0.0.1", 29188), Relay) as server:
    with open("/work/bridge-ready", "xb"):
        pass
    server.serve_forever()
"""
EXPORT = f"""\
import base64
from hashlib import sha256
import json
import os
import stat

limit = {pins.ANSWER_MAX_BYTES}
folder = os.open("/work/scratch", os.O_DIRECTORY | os.O_NOFOLLOW)


def take(name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        raise SystemExit(1)
    with os.fdopen(fd, "rb") as source:
        return source.read(limit + 1)


single = take("answer.json")
parts = []
if single is None:
    for number in range(1, {pins.ANSWER_PARTS} + 1):
        part = take("answer.part" + str(number) + ".json")
        if part is None:
            break
        parts.append(part)
data = [single] if single is not None else parts
if not data or any(not 0 < len(piece) <= limit for piece in data) or sum(len(piece) for piece in data) > limit:
    raise SystemExit(1)
lines, total = [], 0
for place, names, files in os.walk("/work/inputs"):
    names[:] = sorted(n for n in names if n != ".rt")
    for name in sorted(files):
        path = os.path.join(place, name)
        with open(path, "rb") as handle:
            content = handle.read()
        total += len(content)
        lines.append(os.path.relpath(path, "/work/inputs") + " " + sha256(content).hexdigest())
digest = sha256("\\n".join(sorted(lines)).encode()).hexdigest()
encoded = [base64.b64encode(piece).decode("ascii") for piece in data]
row = {{"carrier_answer": encoded[0]}} if single is not None else {{"carrier_parts": encoded}}
print(json.dumps({{**row, "bundle_sha256": digest, "bundle_bytes": total}}))
"""
# SPEC-096 Amendment (c), D1: why a worker ended, without any of its text. `exit.py` reads the last 4,096 bytes of `dsh`'s standard error,
# sorts the last non-empty line into one of a closed list of causes by these patterns (the first that matches wins), deletes the file and prints
# one row. The patterns are `dsh`'s own message forms; nothing of the line itself is kept or sent.
EXIT_CAUSES = ("none", "empty", "output_limit", "context_limit", "provider_http", "network", "timeout", "interrupted", "config", "other")
EXIT_STAGES = ("setup", "dsh", "export")
EXIT_PATTERNS = [
    ("output_limit", r"max[_ ]?(output[_ ])?tokens|output (token )?limit|length limit|finish[_ ]reason\W+length|response (was )?(cut|truncated)"),
    ("context_limit", r"context (window|length|limit)|maximum context|too many tokens|prompt is too long"),
    ("provider_http", r"\b(http|status)\W{0,3}[45]\d\d\b|provider (error|returned|denied)|upstream (error|returned)|rate limit"),
    ("network", r"econn(refused|reset)|etimedout|enotfound|epipe|fetch failed|network|socket|connection (refused|reset|closed|lost)"),
    ("timeout", r"time(d)?[ _-]?out|deadline exceeded"),
    ("interrupted", r"interrupt|sigint|sigterm|cancell?ed|aborted"),
    ("config", r"invalid (option|argument|flag|patch|profile)|unknown (option|flag|profile)|usage:|configuration|profile .* not found"),
]
# `dsh` writes a failed run's last line as `dsh: <CODE>: <message>`; the code token is mapped first (Review 5, R5-3), the message is never kept.
EXIT_CODES = {"CONTEXT_WINDOW_EXCEEDED": "context_limit", "AUTH": "provider_http", "QUOTA": "provider_http", "RATE_LIMIT": "provider_http",
              "INVALID_REQUEST": "provider_http", "SERVER": "provider_http", "CONTENT_REFUSED": "provider_http",
              "TRANSPORT": "network", "STREAM_CLOSED": "network", "TIMEOUT": "timeout", "ABORTED": "interrupted",
              "UNKNOWN_MODEL": "config", "NO_ADAPTER": "config", "UNSUPPORTED_REASONING_EFFORT": "config"}
EXIT = f"""\
import json, os, re, sys
PATTERNS = {json.dumps(EXIT_PATTERNS)}
CODES = {json.dumps(EXIT_CODES)}
STAGES = {json.dumps(list(EXIT_STAGES))}
PATH = "/work/dsh/worker-stderr"
try:
    status = int(sys.argv[1])
except (IndexError, ValueError):
    status = 1
stage = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] in STAGES else "setup"
cause = "none" if status == 0 else "other"
try:
    with open(PATH, "rb") as handle:
        handle.seek(0, 2)
        handle.seek(max(0, handle.tell() - 4096))
        tail = handle.read().decode("utf-8", "replace")
    os.unlink(PATH)
    lines = [l for l in tail.splitlines() if l.strip()]
    if status != 0:
        if not lines:
            cause = "empty"
        else:
            found = re.match(r"dsh: ([A-Z][A-Z0-9_]*):", lines[-1])
            code = found.group(1) if found else ""
            cause = CODES.get(code) or ("provider_http" if re.fullmatch(r"HTTP_[0-9]{{3}}", code) else None) \\
                or ("config" if code.startswith("INVALID_MODEL_") else None) \\
                or next((c for c, p in PATTERNS if re.search(p, lines[-1], re.I)), "other")
except OSError:
    if status != 0:
        cause = "empty"
sys.stdout.write(json.dumps({{"carrier_exit": {{"status": status, "stage": stage, "cause": cause}}}}) + "\\n")
"""
WORKER = """\
set -eu
stage=setup
bridge=
trap 'code=$?; python3 /work/inputs/.rt/exit.py "$code" "$stage" 2>/dev/null || true; test -z "$bridge" || kill "$bridge" 2>/dev/null || true' EXIT
mkdir -m 700 /work/dsh /work/scratch /work/home
python3 /work/inputs/.rt/bridge.py &
bridge=$!
for i in 1 2 3 4 5 6 7 8 9 10; do
    test ! -f /work/bridge-ready || break
    sleep .1
done
test -f /work/bridge-ready
status=0
stage=dsh
( umask 077; : > /work/dsh/worker-stderr )
timeout -k 5 "$KOS_WORKER_SECONDS" dsh --profile headless --patch /work/inputs/.rt/overlay.yml --json \\
    --permission-mode workspace-write --approval-policy never - 2>>/work/dsh/worker-stderr || status=$?
stage=export
python3 /work/inputs/.rt/export.py 2>/dev/null || true
test "$status" -eq 0 || stage=dsh
exit "$status"
"""


# SPEC-096 Amendment (g), g1: at a time or money stop of a draft the host stops the agent, not the container, and reads the export the worker
# script makes anyway. The first command is the specification's: `kill -1` reaches every process of the worker's user but the caller and the
# container's PID 1, the worker script. The second, about 0.2 s later, catches a process forked during the first; it spares the exporter and the
# exit row's script, which the worker script may have started by then (a second plain `kill -1` could cut the export it waits for).
STOP_AGENT = "kill -s KILL -- -1"
STOP_SWEEP = """\
for d in /proc/[0-9]*; do
    p=${d#/proc/}
    test "$p" = 1 && continue
    test "$p" = $$ && continue
    c=$(tr '\\000' ' ' < "$d/cmdline" 2>/dev/null) || continue
    case "$c" in *"/.rt/export.py"*|*"/.rt/exit.py"*) continue ;; esac
    kill -s KILL "$p" 2>/dev/null || true
done
"""
STOP_GAP = 0.2

# SPEC-104 C2: the answer-state check. It runs in the worker as the worker's user (`docker exec`), opens the answer files as the export does (no
# link followed; what is not a regular file is not there) and prints one line: the file count, the total bytes and a digest of the sorted
# `name size sha256` lines. The folder is its argument. Nothing of a file's content or name leaves it.
ANSWER_STATE = f"""\
import signal
signal.alarm({max(1, pins.ANSWER_CHECK_TIMEOUT - 1)})       # a stuck check dies by itself (no output: a failed check) and leaves no process in the worker
import json
import os
import stat
import sys
from hashlib import sha256

limit = {pins.ANSWER_MAX_BYTES}
folder = os.open(sys.argv[1], os.O_DIRECTORY | os.O_NOFOLLOW)


def take(name):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb") as source:
            fd = None
            data = source.read(limit + 1)
        return len(data), sha256(data).hexdigest()
    finally:
        if fd is not None:
            os.close(fd)


single = take("answer.json")
chosen = []
if single is not None:
    chosen.append(("answer.json",) + single)
else:
    for number in range(1, {pins.ANSWER_PARTS} + 1):
        name = "answer.part" + str(number) + ".json"
        got = take(name)
        if got is None:
            break
        chosen.append((name,) + got)
lines = sorted(name + " " + str(size) + " " + digest for name, size, digest in chosen)
print(json.dumps({{"files": len(chosen), "bytes": sum(size for _, size, _ in chosen),
                  "digest": sha256("\\n".join(lines).encode()).hexdigest()}}, separators=(",", ":")))
"""
ANSWER_STATE_FOLDER = "/work/scratch"
ANSWER_STATE_LINE_MAX = 4096


def parse_answer_state(output):
    """The answer state of the check's output, `(files, bytes, digest)`, or `None` (a failed check): one strict JSON line of at most 4 KiB with the
    three fields, each of its form. A state with no file is `(0, 0, "")`."""
    if not isinstance(output, bytes) or len(output) > ANSWER_STATE_LINE_MAX:
        return None
    lines = output.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    if len(lines) != 1:
        return None
    try:
        row = strict_object(lines[0])
    except (ValueError, TypeError, RecursionError):
        return None
    files, size, digest = row.get("files"), row.get("bytes"), row.get("digest")
    if set(row) != {"files", "bytes", "digest"} or type(files) is not int or not 0 <= files <= pins.ANSWER_PARTS:
        return None
    if type(size) is not int or not 0 <= size <= pins.ANSWER_PARTS * (pins.ANSWER_MAX_BYTES + 1):
        return None
    if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
        return None
    return (0, 0, "") if files == 0 else (files, size, digest)


def answer_state(docker, worker, timeout=None):
    """One answer-state check in the running worker: `(files, bytes, digest)`, or `None` when it failed, timed out or printed anything else.
    `timeout` (seconds, at most `ANSWER_CHECK_TIMEOUT`) is the time the pass has left."""
    wait = pins.ANSWER_CHECK_TIMEOUT if timeout is None else min(pins.ANSWER_CHECK_TIMEOUT, timeout)
    try:                                                    # T-389: a refused connection ran no check; it is asked again within `wait`
        done = _run_refusable(docker, ["exec", "--user", "1000:1000", worker, "python3", "-c", ANSWER_STATE, ANSWER_STATE_FOLDER], wait,
                              deadline=time.monotonic() + wait, step="check")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_answer_state(done.stdout) if done.returncode == 0 else None


def idle_bound_for(source_chars):
    """SPEC-104 C3, C9.2: the requests a pass may forward without a new answer state, from the size of its `SOURCE.md`.

    The step from 60 to 120 between 2,000 and 2,001 characters is deliberate: 60 is measured only for notes up to the 1,621 characters of the
    largest answered pass, so a larger note keeps the older bound until stands with larger notes give evidence. Do not smooth it."""
    if source_chars <= pins.IDLE_SMALL_CHARS:
        return pins.IDLE_SMALL
    return max(pins.IDLE_MIN, math.ceil(source_chars / pins.IDLE_CHARS))
COLLECTS = ("-", "ok", "empty", "failed", "cancelled")


class InfraError(Exception):
    """The runtime cannot start the attempt: `harness_runtime_unavailable`, `harness_sandbox_setup` or `harness_broker_unavailable`."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Spec:
    files: dict                       # the agent-visible files: name -> bytes (the input bundle)
    prompt: str                       # the wrapper, sent on standard input
    key: str
    seconds: float = pins.PASS_SECONDS
    limit: float = pins.NOTE_USD      # the broker's money for the pass, USD (0, 1.00]: the caps' budget, held on reservations
    share: float = pins.PASS_USD      # Amendment (h): the pass's own share, USD (0, 1.00], held on settled spend
    requests: int = pins.PASS_REQUESTS  # the broker's requests for the pass, 1 to 4,000 (a guard against a broken counter)
    repeats: int = pins.REPEAT_LIMIT  # Amendment (k): the first cycle at this minimum switches to B (2 to 4,000)
    repeat_cycles: int = pins.REPEAT_CYCLES        # Amendment (l): the full rounds of a cycle that stop a pass (2 to 1,000)
    repeat_periods: int = pins.REPEAT_PERIOD_MAX   # Amendment (l): the longest cycle caught, 1 to 8; 1 is (k)'s rule
    write_repeats: int = pins.WRITE_REPEAT_LIMIT   # SPEC-104 C9.1: the broker refuses a request carrying one write or edit turn this many times (2 to 1,000)
    broker_path: object = pins.BROKER_PATH
    recipient: dict | None = None     # the route's recipient (`harness_route`'s answer), put on the broker's control line (SPEC-096 amendment (j), j1)
    session: str | None = None        # the pass's session: one random UUID per pass (j1); None makes the runner draw one
    broker_extra: dict = field(default_factory=dict)   # a stub broker's script
    cancelled: object = None
    emit: object = None               # emit(kind, **fields): progress for the log
    worker_script: str = WORKER       # the probe runs its own script in the same container
    keep_name: str | None = None      # when given, the worker container is created, inspected by the caller's hook and then started
    inspect: object = None            # inspect(worker_name, broker_name) called while the containers exist (the probe's `docker inspect`)
    on_row: object = None             # called with every parsed worker line (the probes read them)
    on_broker_row: object = None      # called with every parsed broker line
    runtime_files: dict = field(default_factory=dict)   # more files under `.rt/` (not part of the attested bundle)
    keep_parts: bool = False          # Amendment (g): a draft; at a time or money stop the agent is stopped and the export collected
    collect_seconds: float = pins.COLLECT_SECONDS
    idle_bound: int | None = None     # SPEC-104 C3: the requests forwarded with no new answer state that stop the pass; None (a checking run, a probe) is no bound
    sampling: object = None           # SPEC-104 C7: the broker's `sampling` (a `Sampling`); None is the defaults
    instance: str | None = None       # SPEC-096 amendment (m), m2.3: the labels of the pass's containers and volumes (the route gives both; a probe or a test, none)
    start: str | None = None
    stop_after_ready: float | None = None   # T-389, the stop probe only: the pass's deadline moves to this many seconds after the worker's first
                                            # row (its own line that it waits), never later than `seconds`; None (every real pass) leaves it as it is


@dataclass
class Result:
    outcome: str = "failed"           # answered | failed
    reason: str | None = None
    answer: bytes | None = None
    parts: list | None = None         # the exported `answer.partN.json` files, in order, when the agent wrote parts (SPEC-096 H1)
    rows_lost: bool = False           # the broker's rows could not all be read: the pass counts at its whole budget (SPEC-096 part 7)
    requests: list = field(default_factory=list)       # per broker request: {n, bytes, temperature, thinking, status, provider, tokens_in, tokens_out, cost, charged}
    seconds: float = 0.0
    tool_calls: dict = field(default_factory=dict)      # the lead's, by tool name
    child_tool_calls: dict = field(default_factory=dict)
    child_tools_named: bool = False
    delegations: int = 0
    child_starts: int = 0
    child_ends: int = 0
    steps: int = 0
    stop: str | None = None
    last_status: int | None = None
    quota: bool = False
    allowance_cause: str = "-"        # the bounded error code of that latch (SPEC-099's `cause`)
    allowance: bool = False           # the quota was the provider's exhausted subscription allowance, latched by the broker (amendment (j), j3)
    budget_waits: int = 0             # the broker's refusals for now: a budget refusal caused only by requests in flight (SPEC-096 F5)
    broker_rows: list = field(default_factory=list)
    limit: float = 0.0                # the broker's money the pass was given: a pass whose rows were lost counts at all of it
    cut: bool = False                 # the worker failed after a reply reached the reply cap, and some answer file was exported (Amendment (b))
    replies_cut: int = 0              # SPEC-104 C12.5: the pass's outcome rows with `finish=max_tokens`
    retried: int = 0                  # of them withheld and asked again (`withheld=retry`)
    undelivered: int = 0              # outcome rows whose worker socket was gone (`delivered=closed`)
    parts_read: int = 0               # the answer files the host read (`answer.json` counts as one); set by the check
    parts_dropped: int = 0            # part files the check dropped (`part_invalid`); set by the check
    carry: list = field(default_factory=list)   # answer remarks of an incomplete review that the next review is told of (set by the check)
    exit_status: int | None = None    # Amendments (c), (e): the docker client's code, unsigned (128 + N for signal N), only when it exited by itself; else nothing (`-`)
    exit_stage: str = "-"             # setup | dsh | export, or `-` when the worker's exit row did not come
    final_kind: str = "none"          # the `final` row's `reason.kind`, or `none`
    stderr_cause: str = "unread"      # the closed cause of the worker's exit (`EXIT_CAUSES`), or `unread`
    stop_kind: str | None = None      # Amendment (g): `time` (t), `money` (m1) or `budget_waits` (m2) when time or money ended the pass; (k): `repeat`; C12.3: `reply_cut`
    repeat_max: int | None = 0        # Amendment (l), l2: the stop row's `repeats`, else the `repeats` of the request closest to its threshold; None is `-`
    repeat_period: int | None = 0     # its `period`
    write_repeat_max: int | None = None  # SPEC-104 C9.5: the most times one write or edit turn's record was seen in a conversation (the largest `write_repeats_seen`, and a `kind=write` stop row's `repeats`); None is `-`
    collect: str = "-"                # Amendment (g): `-` (no stop and collection), `ok`, `empty` or `failed`
    bound_reason: str | None = None   # Amendment (g): the stop's reason of a draft whose export goes on to the check (`harness_timeout`, `harness_budget`)
    bound: str = "-"                  # Amendment (g), g3: set by the route (`time`, `pass_usd`, `note_cap`, `command_cap`, `budget_waits`)
    kept_parts: int = 0               # Amendment (g), g3: set by the route after the check
    idle_max: int | None = None       # SPEC-104 C4: the most requests forwarded with no new answer state; None (`-`) for a pass that ran no worker
    idle_bound: int | None = None     # the pass's bound, None when it had none
    answer_states: int | None = None  # distinct non-empty answer states seen
    checks: int | None = None         # answer-state checks made
    checks_failed: int | None = None  # of them, failed or timed out

    @property
    def ceiling_usd(self) -> float:
        """Amendment (g), g3: the USD of the pass's requests that settled with no reported cost, so at their reservation."""
        return round(sum(r["charged"] for r in self.requests if r.get("cost") is None), 8)

    @property
    def largest_request(self) -> int:
        return max((r["bytes"] for r in self.requests), default=0)

    @property
    def charged(self) -> float:
        if self.rows_lost and self.limit:
            return round(self.limit, 8)
        return round(sum(r["charged"] for r in self.requests), 8)

    @property
    def tokens_in(self) -> int:
        return sum(r.get("tokens_in") or 0 for r in self.requests)

    @property
    def tokens_out(self) -> int:
        return sum(r.get("tokens_out") or 0 for r in self.requests)

    @property
    def tokens_out_max(self) -> int:
        """The largest reply of the pass, the lead's or a helper's: the broker's rows carry no session, so no order or owner is asked."""
        return max((r.get("tokens_out") or 0 for r in self.requests), default=0)

    @property
    def providers(self) -> list:
        return sorted({r["provider"] for r in self.requests if r.get("provider")})

    @property
    def tool_total(self) -> int:
        return sum(self.tool_calls.values())


def control_of(spec: Spec, deadline: float) -> dict:
    """The broker's control line for a pass: its caps, its recipient and its session."""
    return {"key": spec.key, "seconds": max(1.0, deadline - time.monotonic()), "limit": spec.limit, "share": spec.share,
            "requests": spec.requests, "repeats": spec.repeats,
            "repeat_cycles": spec.repeat_cycles, "repeat_periods": spec.repeat_periods, "write_repeats": spec.write_repeats,
            "recipient": spec.recipient if spec.recipient is not None else pins.OPENROUTER_RECIPIENT,
            "session": spec.session or str(uuid.uuid4()), "sampling": (spec.sampling or Sampling()).control(), **spec.broker_extra}


def _int(value, ceiling):
    return value if type(value) is int and 0 <= value <= ceiling else None


def _number(value, ceiling):
    return float(value) if type(value) in (int, float) and 0 <= value <= ceiling else None


def _safe(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


SESSION = r"session-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
CHILD = r"(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"


def strict_object(raw):
    """A JSON object with no duplicate key and no `NaN`/`Infinity`, or `ValueError`."""
    def unique(rows):
        fields = {}
        for key, value in rows:
            if key in fields:
                raise ValueError("duplicate")
            fields[key] = value
        return fields

    def invalid_constant(value):
        raise ValueError("constant")

    decoded = json.loads(raw, object_pairs_hook=unique, parse_constant=invalid_constant)
    if not isinstance(decoded, dict):
        raise ValueError("object")
    return decoded


_UUID = r"[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}"
_REASONS = ("preflight", "budget", "requests", "share", "size", "repeat", "key_refused", "provider_refused",
            "provider_allowance", "timeout", "http_status", "stream_invalid", "stream_cut", "worker_closed", "transport", "unknown")


def _provider_fields(row):
    """Validate the broker's separate observation channel before logging any of it."""
    event = row.get("event")
    if not _safe(row.get("request_id"), _UUID):
        return None
    keys = {"event", "request_id"}
    if event in ("provider_dispatched", "provider_finished"):
        keys.update(("request", "attempt_id"))
        if not _int(row.get("request"), 100_000) or not _safe(row.get("attempt_id"), _UUID):
            return None
    if event == "provider_dispatched":
        keys.add("attempt_kind")
        if row.get("attempt_kind") == "retry":
            keys.add("parent_attempt_id")
            if not _safe(row.get("parent_attempt_id"), _UUID):
                return None
        elif row.get("attempt_kind") != "initial":
            return None
    elif event in ("provider_finished", "provider_closed"):
        keys.add("provider_outcome")
        outcome = row.get("provider_outcome")
        if outcome not in ("ok", "refused", "failed", "timeout", "cancelled", "cut", "unknown"):
            return None
        if outcome != "ok":
            keys.add("provider_reason")
            if row.get("provider_reason") not in _REASONS:
                return None
        if event == "provider_closed":
            keys.add("dispatch_count")
            if _int(row.get("dispatch_count"), 4) is None:
                return None
            if outcome == "ok":
                keys.add("winner_id")
                if not _safe(row.get("winner_id"), _UUID):
                    return None
        elif "http_status" in row:
            keys.add("http_status")
            if (_int(row["http_status"], 599) or 0) < 100:
                return None
    elif event != "provider_requested":
        return None
    if set(row) != keys:
        return None
    return {k: v for k, v in row.items() if k != "event"}


class AttemptState:
    """What the event lines of one attempt came to. `receive_worker` and `receive_broker` take parsed lines; `result` is the end."""

    def __init__(self, expected_digest: str, emit=None, pinned: bool = True, idle_bound: int | None = None, check=None, clock=None):
        self.expected = expected_digest
        # SPEC-104 C2, C3: the no-progress bound. `check()` reads the answer state (`(files, bytes, digest)`, or None when it failed); `run_attempt`
        # sets it once the worker runs and clears it when the loop ends. With no `idle_bound` or no `check` nothing is ever stopped.
        self.idle_bound = idle_bound
        self.check = check
        self.clock = clock or time.monotonic
        self.provider_rows = 0
        self.forwarded = 0                # `request` rows seen: the requests the broker forwarded
        self.idle = 0                     # forwarded since the check that last saw progress, or since the start
        self.idle_max = 0
        self.seen = set()                 # the non-empty answer states seen
        self.checks = 0
        self.checks_failed = 0
        self.last_check = self.clock()    # when the last check started (the pass's start before the first)
        self.no_progress = False
        self.idle_started = None
        self.settled = set()
        self.closed = False
        self.closure_requested = False
        self.pinned = pinned              # the recipient is OpenRouter's pinned route: a reported 0 falls back to the reservation, as before
        self.emit = emit or (lambda kind, **fields: None)
        self.session = None
        self.finals = 0
        self.final = None
        self.final_kind = "none"
        self.exit_row = None              # the first `carrier_exit` row's (status, stage, cause) when valid; `()` when it was invalid
        self.steps = 0
        self.tools = Counter()
        self.child_tools = Counter()
        self.child_named = False
        self.delegations = 0
        self.children = set()
        self.child_events = 0
        self.child_starts = 0
        self.child_ends = 0
        self.answers = []                 # every exported answer line, as (bytes or None, attestation)
        self.requests = {}
        self.repeat_closest = None        # Amendment (l), l2: (gap, repeats, period) of the forwarded request closest to its threshold, the earliest on a tie
        self.repeat_stopped = None        # the stop row's checked `(repeats, period)`, None when either failed its check
        self.stop_write = False           # SPEC-104 C9.1: the repeat stop was the write rule's (`kind=write`)
        self.write_repeat_max = 0         # C9.5: the largest `write_repeats_seen` of the request rows, and a write stop's `repeats`
        self.stop = None
        self.last_failed = False
        self.last_status = None
        self.quota = False
        self.provider_denied = False
        self.latched_cause = "-"
        self.latched = None               # `provider_refused` or `provider_allowance`: the broker's permanent refusal, which decides whatever the worker's exit status (j3)
        self.budget_waits = 0             # refusals for now (`denied` rows with `permanent` false)
        self.forwarded_since_wait = False # a `request` row came after the last refusal for now: the Harness's retry got past it
        self.broken = False
        self.refused_logged = set()       # the refusals already logged since the last `request` row: a repeat is counted, not logged again
        self.ready = False
        self.rows = 0
        self.overflow = False
        self.rows_lost = False

    # ---- the worker's lines (dsh `--json`, the observer's, the exporter's)
    def _charged(self, entry: dict, reported, status=None):
        """What an outcome row books: for the pinned recipient today's rule (a missing or zero figure keeps the reservation); for a declared
        recipient the reported figure as it is, so that a non-200 answered before any body settles at 0 (SPEC-096 amendment (j), j3). A 401 books the
        row's own figure (0) on every recipient (amendment (m), m1.2); `status` is the outcome row's own, not `entry["status"]`."""
        if status == 401:
            return 0.0 if reported is None else reported
        if self.pinned:
            return reported or entry["charged"]
        return entry["charged"] if reported is None else reported

    def receive_worker(self, row: dict) -> None:
        self.rows += 1
        if self.rows > MAX_PASS_LINES:
            self.overflow = True
            return
        kind = row.get("type")
        if kind == "session":
            session = _safe(row.get("sessionId"), SESSION)
            if self.session is None and session is not None:
                self.session = session
        elif kind == "status" and row.get("phase") == "step_start":
            self.steps += 1
            self.emit("progress", phase="step_start", steps=self.steps)
        elif kind == "tool_call":
            name = row.get("tool")
            name = name if isinstance(name, str) and TOOL_NAME.match(name) else "other"
            self.tools[name] += 1
            if name in ("subagent", "subagent_fork"):
                self.delegations += 1
            self.emit("progress", phase="tool_call", tool=name, steps=self.steps)
        elif kind == "tool_result":
            self.emit("progress", phase="tool_result", steps=self.steps)
        elif kind == "final":
            self.finals += 1
            reason = row.get("reason")
            self.final, self.final_kind = None, "none"
            if _safe(row.get("sessionId"), SESSION) == self.session and isinstance(reason, dict):
                self.final = "completed" if reason.get("kind") == "completed" else "failed"
                kind = reason.get("kind")
                self.final_kind = kind if isinstance(kind, str) and re.fullmatch(r"[a-z][a-z_-]{0,31}", kind) else "other"
        elif "carrier_exit" in row:
            if self.exit_row is None:                         # the first row only; each value must be in its closed list
                got = row["carrier_exit"]
                valid = (isinstance(got, dict) and set(got) == {"status", "stage", "cause"} and type(got["status"]) is int
                         and 0 <= got["status"] <= 255 and got["stage"] in EXIT_STAGES and got["cause"] in EXIT_CAUSES)
                self.exit_row = (got["status"], got["stage"], got["cause"]) if valid else ()
        elif isinstance(row.get("carrier_child"), dict):
            self._child(row["carrier_child"])
        elif "carrier_answer" in row or "carrier_parts" in row:
            try:
                if "carrier_answer" in row:
                    pieces = [base64.b64decode(row["carrier_answer"], validate=True)]
                else:
                    encoded = row["carrier_parts"]
                    if not isinstance(encoded, list) or not 0 < len(encoded) <= pins.ANSWER_PARTS:
                        raise ValueError("parts")
                    pieces = [base64.b64decode(e, validate=True) for e in encoded]
                if not all(pieces) or sum(len(p) for p in pieces) > pins.ANSWER_MAX_BYTES:
                    raise ValueError("size")
                payload = pieces[0] if "carrier_answer" in row else pieces
                self.answers.append((payload, (row.get("bundle_sha256"), row.get("bundle_bytes"))))
            except (ValueError, TypeError):
                self.answers.append((None, None))

    def _child(self, row: dict) -> None:
        child, parent = _safe(row.get("id"), CHILD), _safe(row.get("parent"), CHILD)
        if child is None or parent is None or child == parent or child == self.session:
            return
        if parent != self.session and parent not in self.children:
            return
        phase = row.get("phase")
        if phase == "turn/start":
            self.children.add(child)
            self.child_starts += 1
        elif child not in self.children:
            return
        elif phase == "turn/end":
            self.child_ends += 1
        self.child_events += 1
        if phase == "tool/call":
            name = row.get("tool")
            if isinstance(name, str) and TOOL_NAME.match(name):
                self.child_tools[name] += 1
                self.child_named = True
            else:
                self.child_tools["unnamed"] += 1
        if phase in ("turn/start", "turn/end"):
            self.emit("progress", phase="child_started" if phase == "turn/start" else "child_ended", steps=self.steps)

    # ---- the broker's lines
    def receive_broker(self, row: dict) -> None:
        kind = row.get("event")
        n = _int(row.get("request"), 100_000)
        if isinstance(kind, str) and kind.startswith("provider_"):
            self.provider_rows += 1
            if self.provider_rows <= MAX_PASS_LINES:
                fields = _provider_fields(row)
                if fields is None:
                    self.emit("provider_gap", reason="malformed")
                else:
                    self.emit(kind, **fields)
            elif self.provider_rows == MAX_PASS_LINES + 1:
                self.emit("provider_gap", reason="overflow")
            return
        request_id = _safe(row.get("request_id"), _UUID)
        identity = {"request_id": request_id} if request_id else {}
        if kind == "ready":
            self.ready = True
        elif kind == "closed":
            self.closed = True
        elif kind == "request" and n and n not in self.requests:
            self.forwarded_since_wait = True
            self.refused_logged.clear()
            repeats, period = _int(row.get("repeats"), 4000), _int(row.get("period"), 8)
            if repeats is not None and period:               # a row whose `repeats` or `period` failed its check, or with no turn (period 0), is left out
                gap = repeats - max(pins.REPEAT_LIMIT, pins.REPEAT_CYCLES * period)
                if self.repeat_closest is None or gap > self.repeat_closest[0]:
                    self.repeat_closest = (gap, repeats, period)
            name, calls, sig = row.get("tool"), _int(row.get("calls"), 64), _int(row.get("sig"), 4_294_967_295)      # SPEC-104 C1: each checked, `-` when it fails
            self.forwarded += 1
            self.idle += 1
            self.idle_max = max(self.idle_max, self.idle)
            seen = _int(row.get("write_repeats_seen"), 1000)                # SPEC-104 C9.5: checked, `-` when it fails
            if seen is not None:
                self.write_repeat_max = max(self.write_repeat_max, seen)
            entry = {"n": n, "repeats": repeats, "period": period, "write_repeats_seen": seen, "bytes": _int(row.get("request_bytes"), pins.REQUEST_MAX_BYTES) or 0,
                     "tool": None if name is None else (name if isinstance(name, str) and TOOL_NAME.match(name) else "other"),
                     "calls": calls if calls and calls >= 1 else None, "sig": sig, "idle": self.idle,
                     "temperature": row.get("temperature"), "thinking": row.get("thinking"),
                     "top_p": _int(row.get("top_p"), 100), "thinking_budget": _int(row.get("thinking_budget"), 32768),     # SPEC-104 C7.7: each checked, `-` when it fails
                     "max_output": _int(row.get("max_output"), 32768), "asked": _int(row.get("asked"), 2_000_000_000),
                     "retry_of": _int(row.get("retry_of"), 100_000),      # SPEC-104 C12.5: the request this one asks again; `-` (None) otherwise or when it fails its check
                     "status": None, "provider": None,
                     "tokens_in": None, "tokens_out": None, "cost": None, "allowance": None,
                     "charged": _number(row.get("charged_upper_usd"), 10) or 0.0}
            self.requests[n] = entry
            # A legacy or malformed row cannot witness a linked reservation.
            # Never attribute the ledger's numeric fallback to the provider.
            reserved = _number(row.get("charged_upper_usd"), 10)
            if request_id and reserved is not None:
                identity["reserved"] = reserved
            self.emit("model_request", **identity, **{k: entry[k] for k in ("n", "repeats", "period", "write_repeats_seen", "bytes", "tool", "calls", "sig", "idle", "temperature", "thinking",
                                                                  "top_p", "thinking_budget", "max_output", "asked", "retry_of")})
            self._watch()
        elif kind == "outcome" and n in self.requests and n not in self.settled:
            entry = self.requests[n]
            # (o) Only a correlated, well-formed charge retires the reservation.
            # The real broker echoes the reservation and the price (possibly null).
            charge = _number(row.get("charged_upper_usd"), 10)
            status = _int(row.get("status"), 599)
            cost = _number(row.get("cost_usd"), 10)
            skipped = row.get("skipped") is True and charge == cost == 0 and status is None
            # Call.finish reports the known cost exactly, or the entire
            # reservation for an unknown cost. Neither may contradict the debit.
            if charge is not None:
                if "cost_usd" not in row or "reserved_usd" not in row or "status" not in row:
                    return
                if row.get("cost_usd") is not None and cost is None:
                    return
                if charge != (entry["charged"] if cost is None else cost):
                    return
            if ((row.get("status") is not None and (status is None or status < 100))
                    or (charge is not None and status is None and charge < entry["charged"] and not skipped)
                    or ("reserved_usd" in row and _number(row["reserved_usd"], 10) != entry["charged"])):
                return
            # Legacy error rows may carry a status without a price. Retain
            # the reservation and still report the upstream failure.
            if charge is not None:
                self.settled.add(n)
            elif "charged_upper_usd" in row or status is None:
                return
            provider = row.get("provider")
            entry.update(status=_int(row.get("status"), 599), provider=provider if provider in pins.PROVIDERS else None,
                         tokens_in=_int(row.get("input_tokens"), 2_000_000), tokens_out=_int(row.get("output_tokens"), 2_000_000),
                         cost=_number(row.get("cost_usd"), 10), allowance=_number(row.get("allowance_usd"), 10),
                         charged=entry["charged"] if charge is None else (0.0 if skipped else self._charged(entry, charge, status)))
            self.last_status = entry["status"]
            self.last_failed = entry["status"] != 200 or self.broken
            self.broken = False
            self.quota = bool(row.get("quota")) and entry["status"] != 200
            finish, tool = row.get("finish"), row.get("tool")                    # SPEC-104 C6: each checked, `-` when it fails
            withheld, delivered = row.get("withheld"), row.get("delivered")      # SPEC-104 C12.5: a row of an older broker or the stub has neither (None)
            entry.update(withheld_bad=withheld is not None and withheld not in ("-", "retry", "stop", "denied_provider"))     # a malformed value never reads as delivered
            entry.update(withheld=withheld if withheld in ("-", "retry", "stop", "denied_provider") else None, delivered=delivered if delivered in ("-", "ok", "closed") else None,
                         held_seconds=_number(row.get("held_seconds"), 100_000),
                         finish=finish if isinstance(finish, str) and re.fullmatch(r"[a-z][a-z_]{0,31}", finish) else None,
                         text_blocks=_int(row.get("text_blocks"), 100_000), thinking_blocks=_int(row.get("thinking_blocks"), 100_000),
                         tool_blocks=_int(row.get("tool_blocks"), 100_000), reasoning_tokens=_int(row.get("reasoning_tokens"), 2_000_000),
                         reply_tool=None if not isinstance(tool, str) or tool == "-" else (tool if TOOL_NAME.match(tool) else "other"))
            self.emit("model_outcome", **identity, **{k: entry[k] for k in ("n", "status", "provider", "tokens_in", "tokens_out", "cost", "allowance", "charged",
                                                                 "finish", "text_blocks", "thinking_blocks", "tool_blocks", "reasoning_tokens", "withheld", "delivered", "held_seconds")},
                      tool=entry["reply_tool"])
        elif kind == "stop" and not self.no_progress:
            reason = row.get("reason")
            if reason in CAP_REASONS and self.stop is None:
                self.stop = reason
                fields = {}
                if reason == "repeat":                         # Amendment (k), k3: each field is checked here, `-` when it fails
                    repeats, period = _int(row.get("repeats"), 4000), _int(row.get("period"), 8)
                    repeats, period = repeats or None, period or None       # 1 to 4,000 and 1 to 8: a zero fails
                    calls, tool = _int(row.get("calls"), 64), row.get("tool")
                    kind = row.get("kind", "cycle")                         # SPEC-104 C9.5: a row without `kind` is the older rule's; a form that is neither fails
                    kind = kind if kind in ("write", "cycle") else None
                    self.stop_write = kind == "write"
                    if self.stop_write:                                     # a write stop has no period; its count is `write_repeat_max`'s too (N-66: the refused request writes no request row)
                        period = None
                        written = _int(row.get("repeats"), 1000)
                        if written:
                            self.write_repeat_max = max(self.write_repeat_max, written)
                    self.repeat_stopped = (repeats, period) if repeats and period else None
                    fields = {"rule": kind, "repeats": repeats, "period": period, "calls": calls if calls and calls >= 1 else None,
                              "tool": tool if isinstance(tool, str) and re.fullmatch(r"[a-z][a-z0-9_.:-]{0,63}", tool) else None}
                self.emit("cap", reason=reason, **fields)
        elif kind == "denied":
            reason = row.get("reason")
            permanent = row.get("permanent")
            if reason == "provider":
                self.provider_denied = True
            elif reason in ("provider_refused", "provider_allowance", "key_refused", "upstream_silent") and permanent is True:
                # The latch decides. The first exhaustion signal (`provider_allowance_signal`) decides nothing: a resend that succeeds leaves the pass as it was.
                # A refused key (amendment (m), m1.2) is a latch too: the first latch of the pass wins, and the loop ends the pass at its row.
                if self.latched is None:
                    self.latched = reason
                    cause = row.get("cause")
                    self.latched_cause = cause if isinstance(cause, str) and cause in CAUSES else "-"
                if reason == "provider_refused":
                    self.provider_denied = True
                elif reason == "provider_allowance":
                    self.quota = True
            elif reason in ("upstream_stream", "response_size"):
                self.broken = True
            if reason == "budget" and permanent is False:
                self.budget_waits += 1                        # every refusal for now is counted, so the count is exact whatever is logged
                self.forwarded_since_wait = False
            shown = reason if isinstance(reason, str) and re.fullmatch(r"[a-z_]{1,32}", reason) else "other"
            kind = (shown, _int(row.get("status"), 599), permanent if isinstance(permanent, bool) else None)
            if kind not in self.refused_logged:               # the first of a kind until the next request: the server's log stays bounded
                self.refused_logged.add(kind)
                cause = row.get("cause")
                self.emit("refused", reason=kind[0], status=kind[1], permanent=kind[2],
                          cause=cause if isinstance(cause, str) and cause in CAUSES else "-")

    def _watch(self) -> None:
        """SPEC-104 C3: after a `request` row, the answer-state check when 10 s have passed since the last began, or at once when `idle` has reached the
        bound. A check that sees a new non-empty state starts `idle` again; one that sees none, with `idle` at the bound, stops the pass; a failed
        one never stops it (the time and money bounds hold) and is made again at the next row once `idle` is at the bound."""
        if self.idle_bound is None or self.check is None or self.no_progress or self.stop:
            return
        now = self.clock()
        due = self.idle >= self.idle_bound or now - self.last_check >= pins.ANSWER_CHECK_SECONDS
        if not due:
            return
        self.last_check = now
        self.checks += 1
        got = self.check()
        if got is None or type(got) is not tuple:
            self.checks_failed += 1
            return
        if got[0] and got not in self.seen:
            self.seen.add(got)
            self.idle = 0
        elif self.idle >= self.idle_bound:
            self.no_progress = True
            self.idle_started = self.clock()
            self.emit("no_progress", requests=self.forwarded, idle=self.idle, idle_bound=self.idle_bound, answer_states=len(self.seen),
                      checks=self.checks, checks_failed=self.checks_failed)

    def result(self, *, returncode, timed_out=False, cancelled=False, seconds=0.0, broker_unavailable=False, exited=True,
               keep_parts=False, collect="-") -> Result:
        out = Result(seconds=round(seconds, 3), requests=[self.requests[k] for k in sorted(self.requests)],
                     tool_calls=dict(self.tools), child_tool_calls=dict(self.child_tools), child_tools_named=self.child_named,
                     delegations=self.delegations, child_starts=self.child_starts, child_ends=self.child_ends, steps=self.steps,
                     stop=self.stop, last_status=self.last_status, quota=self.quota, allowance=self.latched == "provider_allowance",
                     allowance_cause=self.latched_cause, budget_waits=self.budget_waits)
        # A missing fence after the final drain can hide a racing reservation.
        out.rows_lost = self.rows_lost or broker_unavailable or (self.closure_requested and not self.closed)
        if exited and isinstance(returncode, int):           # (e): the host's own stop or a worker that never ran has no client code to log
            out.exit_status = returncode if returncode >= 0 else 128 - returncode
        out.final_kind = self.final_kind
        if self.exit_row:
            out.exit_stage, out.stderr_cause = self.exit_row[1], self.exit_row[2]
        out.collect = collect
        if timed_out:
            out.stop_kind = "time"
        elif self.stop in MONEY_STOPS:
            out.stop_kind = "money"
        elif self.stop == "repeat":
            out.stop_kind = "repeat"
        elif self.stop == "reply_cut":
            out.stop_kind = "reply_cut"
        elif self.no_progress:
            out.stop_kind = "no_progress"
        out.replies_cut = sum(1 for r in out.requests if r.get("finish") == "max_tokens")           # SPEC-104 C12.5
        out.retried = sum(1 for r in out.requests if r.get("retry_of") is not None)
        out.undelivered = sum(1 for r in out.requests if r.get("delivered") == "closed")
        out.idle_max, out.idle_bound, out.answer_states = self.idle_max, self.idle_bound, len(self.seen)
        out.checks, out.checks_failed = self.checks, self.checks_failed
        # Amendment (l), l2: a pass the rule stopped takes both from its `stop` row (`-` for both when either failed its check); any other
        # pass from the forwarded request closest to its threshold, 0 and 0 when it forwarded none.
        out.write_repeat_max = self.write_repeat_max
        if self.stop == "repeat" and not self.stop_write:
            out.repeat_max, out.repeat_period = self.repeat_stopped or (None, None)
        elif self.repeat_closest is not None:
            out.repeat_max, out.repeat_period = self.repeat_closest[1:]
        out.reason = self._reason(returncode, timed_out, cancelled, broker_unavailable, out)
        if out.reason == "harness_budget" and out.stop_kind is None and self.budget_waits:
            out.stop_kind = "budget_waits"
        if out.reason == "answer_cut":                       # a cut pass with an export goes on to the host's check like any other answer
            out.cut, out.reason = True, None
        elif out.reason in ("harness_timeout", "harness_budget", "harness_repeat", "harness_reply_cut", NO_PROGRESS) and keep_parts and out.stop_kind is not None \
                and len(self.answers) == 1 and self.answers[0][0] is not None:    # Amendment (g): a stopped draft's export goes on to the check
            if self.answers[0][1] != (self.expected, self.answers[0][1][1]):
                out.reason = "harness_attestation"
            else:
                out.bound_reason, out.reason = out.reason, None
        if out.reason is None:
            out.outcome = "answered"
            payload = self.answers[0][0]
            out.answer, out.parts = (payload, None) if isinstance(payload, bytes) else (None, payload)
        return out

    def _reason(self, returncode, timed_out, cancelled, broker_unavailable, out) -> str | None:
        if cancelled:                                        # SPEC-104 C8: a cancel wins as the reason; the stop it cut short stays in `stop_kind` (the pass's `bound`)
            return "harness_cancelled"
        if self.latched == "key_refused":                    # amendment (m), m1.2: whatever the worker's exit status; only a cancel wins over it
            return "harness_key_refused"
        if self.latched == "upstream_silent":                # SPEC-327 B0: a local model that sent no byte for its whole wait; whatever the worker did
            return "harness_upstream_silent"
        if self.stop:                                        # a cap's reason wins over everything else, an earlier upstream failure included
            return CAP_REASONS[self.stop]
        if self.no_progress:                                 # SPEC-104 C4: the host's own stop; a cap row that came first wins above
            return NO_PROGRESS
        if timed_out:
            return "harness_timeout"
        if self.overflow:
            return "harness_progress_limit"
        if cancelled:
            return "harness_cancelled"
        exported = len(self.answers) == 1 and self.answers[0][0] is not None
        failed = returncode != 0
        if self.latched == "provider_allowance":             # a latched refusal decides whatever the worker's exit status (j3)
            return "quota_exhausted"
        if self.latched == "provider_refused":
            return "harness_provider"
        if failed or not exported:                           # a failed worker's faults are judged whatever was exported (Amendment (b))
            if self.quota:
                return "quota_exhausted"
            if self.provider_denied or self.last_status == 403:
                return "harness_provider"
            if self.budget_waits and not self.forwarded_since_wait:   # money committed in flight: the Harness's retries ran out (SPEC-095's C1)
                return "harness_budget"
            if self.last_failed:
                return "harness_upstream"
        if broker_unavailable:
            return "harness_broker_unavailable"
        if failed:
            # SPEC-104 C12.6: a cut answer is judged by how a reply ended, not by a token count: a reply the worker received that ended
            # `max_tokens` (a withheld one never reached it, and its retry is judged by the worker's own failure)
            if exported and any(r.get("finish") == "max_tokens" and r.get("withheld") in (None, "-") and not r.get("withheld_bad") for r in out.requests):
                if self.answers[0][1] != (self.expected, self.answers[0][1][1]):
                    return "harness_attestation"
                return "answer_cut"
            return "harness_worker_exit"
        if self.finals != 1 or self.session is None or self.final is None:
            return "harness_terminal_missing"
        if self.final != "completed":
            return "harness_worker_failed"
        if not exported:
            return "harness_proposal_invalid"
        if self.answers[0][1] != (self.expected, self.answers[0][1][1]):
            return "harness_attestation"
        return None


# ---- Docker ----------------------------------------------------------------------------------------------------------


# T-389: the Docker client's own message when the daemon's socket refused one of its connections (`dial unix <socket>: connect: connection
# refused`, or `dial tcp` for a TCP host). On macOS a Unix socket whose accept queue is momentarily full refuses at once, and Docker Desktop's
# socket does so under load. Every dial of `run`, `create` and `start -a` (create, attach, wait, start) comes before the container's start, so a
# client ended by this message never started its container: the step can be run again once the daemon answers. Nothing else is matched.
# The client's two wordings of a connection that never reached the daemon: the dial error itself, and the older form it prints for a failed
# dial without the detail (`volume create` showed it once under load; the volume was not created). Either way no request was sent. The phrase
# is matched wherever it stands: `docker run` puts `docker: ` before it, and a line may end in CR LF.
DAEMON_REFUSED = re.compile(rb"(?P<dial>dial (?:unix|tcp) \S+: connect: connection refused)"
                            rb"|(?P<short>Cannot connect to the Docker daemon at (?:unix|tcp)://\S+?\. Is the docker daemon running\?)")
ERRORS_KEPT = 4096                # T-389: the bytes of a client's standard error kept to match a refusal; the rest is read and dropped
START_TRIES = 3                   # T-389: the tries of one start step (a volume, the setup, the broker, the worker) when the daemon refused it
READY_SECONDS = 5.0               # T-389: how long the daemon is waited for after a refusal, at most what is left of the pass


def _refusal_kind(errors) -> str | None:
    """T-389: `dial` or `short`, the wording of a refused daemon connection in the first `ERRORS_KEPT` bytes of a client's standard error;
    None for any other text. Only this class leaves the function: the text is neither logged nor kept."""
    found = DAEMON_REFUSED.search(bytes(errors[:ERRORS_KEPT]))
    return None if found is None else found.lastgroup


def _note_refusal(step, tries, kind, why=None) -> None:
    """T-389: `HARNESS_DOCKER_REFUSED` for every refused Docker command of the runner: the `step`, the `try` (1 to `START_TRIES`), the
    wording's `kind`, `next` (`retry`, or `stop` with `why`: `tries_spent`, `daemon_down`, `deadline`, `cancelled`). A step that ends in
    `stop` fails as before (`harness_runtime_unavailable`, `harness_sandbox_setup`, `harness_broker_unavailable`, a failed check); this line
    tells such an end from a real failure. The note run (`run`) is on the line when there is one. No path, no message text."""
    log.event(7 if why is None else 9, "harness", "HARNESS_DOCKER_REFUSED", step=step, **{"try": tries}, kind=kind,
              next="retry" if why is None else "stop", why=why or "-")


def _why_not_again(docker, tries, deadline, cancelled=None) -> str | None:
    """T-389: None when a refused step may run again (tries left and the daemon answers again, `_daemon_ready`), else why not."""
    if tries >= START_TRIES:
        return "tries_spent"
    if _daemon_ready(docker, deadline, cancelled):
        return None
    if cancelled is not None and cancelled():
        return "cancelled"
    return "deadline" if time.monotonic() >= deadline else "daemon_down"


class _Pipe:
    def __init__(self, docker, args, payload, hold_stdin=False):
        # `hold_stdin` (SPEC-096 amendment (m), m2.1; SPEC-109, C1): the payload is written and the pipe stays open until `close`, so that the child's end
        # of file is this process's end: the broker stops serving when it sees it, even when this process dies without a cleanup.
        self.hold_stdin = hold_stdin
        # T-389: the client's standard error is drained by a thread that keeps its first `ERRORS_KEPT` bytes in memory, read only by
        # `refusal()`, and drops the rest (a container's own standard error reaches it too, for as long as the pass runs); never logged.
        self.errors = bytearray()
        try:
            self.process = subprocess.Popen([docker, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.PIPE, start_new_session=True)
        except OSError:
            raise InfraError("harness_runtime_unavailable") from None
        self.drain = threading.Thread(target=self._drain_errors, daemon=True)
        self.drain.start()
        self.received = 0                 # T-389: bytes read from the client's standard output; a refused client has sent none
        self.payload = memoryview(payload)
        self.pending = bytearray()
        self.eof = False
        self.dropped = 0                  # lines that were not strict JSON objects (a broker row lost: the pass counts at its whole budget)
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)
        if not self.payload and not hold_stdin:
            self.process.stdin.close()

    @property
    def done(self):
        return self.eof and self.process.poll() is not None

    def close_admission(self):
        # The initial control has been consumed before ready. One atomic,
        # nonblocking byte requests closure without closing the lifetime pipe.
        return os.write(self.process.stdin.fileno(), b"!") == 1

    def rows(self, wait=.15):
        readers = [] if self.eof else [self.process.stdout]
        writers = [] if self.process.stdin.closed or not self.payload else [self.process.stdin]    # a held pipe whose payload is sent is not selected on
        readable, writable, _ = select.select(readers, writers, [], wait)
        if writable:
            try:
                sent = os.write(self.process.stdin.fileno(), self.payload[:65536])
                self.payload = self.payload[sent:]
            except BlockingIOError:
                pass
            except BrokenPipeError:
                self.payload = memoryview(b"")
                self.process.stdin.close()
            if not self.payload and not self.process.stdin.closed and not self.hold_stdin:
                self.process.stdin.close()
        if not readable:
            return []
        try:
            block = os.read(self.process.stdout.fileno(), 65536)
        except BlockingIOError:
            return []
        if not block:
            self.eof = True
        self.received += len(block)
        self.pending.extend(block)
        rows = self.pending.split(b"\n")
        self.pending = rows.pop()
        if self.eof and self.pending:
            rows.append(self.pending)
            self.pending = bytearray()
        if len(self.pending) > MAX_LINE or any(len(row) > MAX_LINE for row in rows):
            raise InfraError("harness_runtime_unavailable")
        parsed = []
        for line in rows:
            try:
                parsed.append(strict_object(line))
            except (ValueError, TypeError, RecursionError):
                if line.strip():
                    self.dropped += 1
                continue
        return parsed

    def _drain_errors(self):
        # The thread owns the standard error pipe and closes it at its end of file: `close` never touches it, because closing the buffered
        # stream waits for the lock `read1` holds, and a writer that outlives the client (one that left the process group) would hold it open.
        stream = self.process.stderr
        try:
            while chunk := stream.read1(65536):
                if len(self.errors) < ERRORS_KEPT:
                    self.errors += chunk[:ERRORS_KEPT - len(self.errors)]
        except (OSError, ValueError):
            pass
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def refusal(self) -> str | None:
        """T-389: the wording's kind (`_refusal_kind`) when the client has ended, sent nothing on standard output, and its standard error holds
        the Docker client's message for a refused daemon connection: its container never started. Else None."""
        if self.process.poll() is None or self.received:
            return None
        self.drain.join(1.0)                                  # the client has ended: its standard error is at its end
        return _refusal_kind(self.errors)

    def refused(self) -> bool:
        return self.refusal() is not None

    def close(self, keep_output=False, wait=3):
        """Ends the `docker run` client (its process group) and closes its pipes, waiting at most `wait` seconds for it to end. `keep_output` leaves
        standard output open, so that the rows the client had already received can still be read to the pipe's end (the cleanup of a pass cut at
        its start-up ends the broker's client first and drains what it had relayed); the next `close()` closes it."""
        try:
            if self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            self.process.wait(timeout=wait)
        finally:
            for stream in (self.process.stdin, *([] if keep_output else [self.process.stdout])):    # standard error: `_drain_errors`
                try:
                    stream.close()
                except OSError:
                    pass


def docker_command() -> str:
    command = shutil.which("docker")
    if not command:
        raise InfraError("harness_runtime_unavailable")
    return command


def _container_runtime():
    from kos_graph.extraction import model as model_mod

    module = model_mod.load_container_runtime()
    if module is None:
        raise InfraError("harness_runtime_unavailable")
    return module


LOCAL_ONLY = "KOS_LOCAL_MODELS_ONLY"


def local_only() -> bool:
    """Whether the setting that forbids every cloud recipient is in the environment (SPEC-327 B1). Any value counts: the loader refuses a
    value other than `1`, and this second check never lets one through."""
    return LOCAL_ONLY in os.environ


def require_local_recipient(recipient) -> None:
    """With the setting on, no container starts for a recipient that is not local: a caller that forgot the recipient gets OpenRouter's
    pinned one, and that is refused too (SPEC-327 B1, the second check)."""
    if local_only() and (os.environ.get(LOCAL_ONLY) != "1" or not (recipient or {}).get("free")):
        raise InfraError("cloud_forbidden")


def _docker_context_host(docker: str) -> str | None:
    """The address of the current Docker context's daemon, or None."""
    try:
        done = subprocess.run([docker, "context", "inspect"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
        host = json.loads(done.stdout)[0]["Endpoints"]["docker"]["Host"]
    except (OSError, subprocess.TimeoutExpired, ValueError, TypeError, KeyError, IndexError):
        return None
    return host if done.returncode == 0 and isinstance(host, str) else None


def require_local_docker(docker: str) -> None:
    """With the setting on, only a `unix://` daemon of the current context is used, as for descriptions (`_verify_sandbox`); a `DOCKER_HOST`
    that differs from it, or a context at another machine, is `context_not_local`. Without the setting nothing is checked."""
    if not local_only():
        return
    host = _docker_context_host(docker)
    declared = os.environ.get("DOCKER_HOST")
    if not isinstance(host, str) or not host.startswith("unix://") or (declared is not None and declared != host):
        raise InfraError("context_not_local")


def check_runtime() -> None:
    """Docker answers and the pinned image is here (`--pull never`). `image inspect` prints `[]` and fails both for a daemon out of reach and
    for an absent image, so the daemon is asked itself (SPEC-324, Amendment 1, C1): no answer is `InfraError("harness_runtime_unavailable")`, an
    answering daemon without the image is `InfraError("harness_image_missing")`. The environment is the caller's (`DOCKER_HOST` naming a
    missing socket makes Docker unavailable for one command)."""
    runtime = _container_runtime()
    docker = docker_command()
    require_local_docker(docker)

    def run(args):
        result = _run_refusable(docker, args, 20, step="runtime")       # T-389: a refused connection is asked again once the daemon answers
        return result.returncode, result.stdout

    state, _ = runtime.image_state(run, pins.IMAGE, ("--format", "{{.Id}}"))
    if state == runtime.MISSING:
        raise InfraError("harness_image_missing")
    if state != runtime.PRESENT:
        raise InfraError("harness_runtime_unavailable")


REMOVE_SECONDS = 6          # SPEC-104 C8: step 1 of the cleanup, the containers' `rm --force` (both at once), each bounded
VOLUME_SECONDS = 4          # step 2, after step 1: `volume rm`


def _cleanup(docker, args, timeout=8, own_session=True) -> bool:
    """One `docker` call bounded by `timeout`. The cleanup's calls start in their own session (SPEC-104 C8), so that a second Ctrl-C, which the
    terminal sends to the foreground group, cannot kill one in flight and leave its container or volume behind."""
    try:
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=timeout,
                                start_new_session=own_session)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _end_client(pipe, **options) -> None:
    """Ends a `docker run` client inside the cleanup, in at most a second, whatever goes wrong: a client that does not end (or a refused signal)
    must not keep the `rm --force` and `volume rm` calls after it from running; those find the containers by name."""
    try:
        pipe.close(wait=1, **options)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _remove_container(docker, name):
    """A single `rm --force` (it stops a running container itself), at most `REMOVE_SECONDS`: the setup container of `_run_plain`."""
    _cleanup(docker, ["rm", "--force", name], REMOVE_SECONDS)


def _start_removal(docker, name):
    """`docker rm --force name` started in the background, in its own session; None when it could not be started."""
    try:
        return subprocess.Popen([docker, "rm", "--force", name], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                start_new_session=True)
    except OSError:
        return None


def _remove_containers(docker, names, broker, state, spec) -> None:
    """Step 1 of the cleanup (SPEC-104 C8): `rm --force` of the named containers, all at once, each ended after `REMOVE_SECONDS`. The broker's
    rows are read from the step's start until its pipe ends or `REMOVE_SECONDS` have passed, whichever comes first (not only until the `rm`
    calls return), so a row it wrote just before its removal is read. A line that cannot be read ends the drain and marks the rows lost; the
    caller still goes on to step 2."""
    started = time.monotonic()
    processes = [p for p in (_start_removal(docker, name) for name in names) if p is not None]
    reading = broker is not None
    try:
        while time.monotonic() - started < REMOVE_SECONDS:
            running = [p for p in processes if p.poll() is None]
            if reading and broker.eof:
                reading = False
            if not running and not reading:
                break
            if reading:
                try:
                    for row in broker.rows(wait=.05):
                        state.receive_broker(row)
                        if spec.on_broker_row:
                            spec.on_broker_row(row)
                except InfraError:                     # a line over `MAX_LINE`: the drain stops, the rows are marked lost, step 2 still runs
                    state.rows_lost = True
                    reading = False
            else:
                time.sleep(.02)
    finally:
        for process in processes:
            if process.poll() is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass


def label_args(spec) -> list:
    """The `--label` arguments of SPEC-096 amendment (m), m2.3; none for a spec that carries no labels (a probe, a test)."""
    if not spec.instance or not spec.start:
        return []
    return ["--label", f"{INSTANCE_LABEL}={spec.instance}", "--label", f"{START_LABEL}={spec.start}"]


def _listing(docker, args):
    """The `name<TAB>start label` rows of a `docker ... --format` listing, or None when the command failed or took over `SWEEP_SECONDS`."""
    try:
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SWEEP_SECONDS, start_new_session=True)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    rows = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        name, _, made_by = line.partition("\t")
        if name.strip():
            rows.append((name.strip(), made_by.strip()))
    return rows


def sweep_leftovers(instance: str, start: str) -> dict:
    """SPEC-096 amendment (m), m2.4 (SPEC-109, C3): removes the containers, then the volumes, that carry this store's instance label and another
    start's label, left by a process that died without its cleanup. An item of another store, of this start, without the label, or with another
    name form is never touched. Each Docker command is bounded by `SWEEP_SECONDS`; a failed listing or removal is counted and the sweep goes on.
    Never raises. Returns `{"containers", "volumes" (removed), "failed", "reason"}`: `listing_failed` when both listings failed, else `-`."""
    counts = {"containers": 0, "volumes": 0, "failed": 0, "reason": "-"}
    try:
        docker = docker_command()
    except InfraError:
        return {**counts, "failed": 2, "reason": "listing_failed"}
    label = f"label={INSTANCE_LABEL}={instance}"
    form = '{{%s}}\t{{.Label "%s"}}'
    listed = 0
    for kind, listing, remove in (
            ("containers", ["ps", "--all", "--filter", label, "--format", form % (".Names", START_LABEL)], lambda name: ["rm", "--force", name]),
            ("volumes", ["volume", "ls", "--filter", label, "--format", form % (".Name", START_LABEL)], lambda name: ["volume", "rm", "--force", name])):
        rows = _listing(docker, listing)
        if rows is None:
            counts["failed"] += 1
            continue
        listed += 1
        for name, made_by in rows:
            if made_by == start or not LEFTOVER_NAME.fullmatch(name):
                continue
            counts[kind if _cleanup(docker, remove(name), SWEEP_SECONDS) else "failed"] += 1
    if not listed:
        counts["reason"] = "listing_failed"
    return counts


def container_flags(name: str, *, remove=True, labels=()) -> list:
    """The flags every container of an attempt shares (the pipeline's `_container`)."""
    return ["run", *(["--rm"] if remove else []), "-i", "--name", name, *labels, "--pull", "never", "--platform", "linux/arm64",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--log-driver", "none", "--memory", "1g", "--pids-limit", "100"]


def trusted_flags(name: str, broker_path, labels=()) -> list:
    return [*container_flags(name, labels=labels), "--user", "0:0", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=8m",
            "--mount", f"type=bind,src={broker_path},dst=/carrier.py,readonly", "--entrypoint", "python3"]


def worker_flags(name: str, input_volume: str, socket_volume: str, seconds=None) -> list:
    """`seconds` (amendment (m), m2.2): the worker script's own clock, `KOS_WORKER_SECONDS`."""
    return ["--network", "none", "--user", "1000:1000", "--workdir", "/work",
            *([] if seconds is None else ["-e", f"KOS_WORKER_SECONDS={seconds}"]),
            "--tmpfs", "/work:rw,exec,nosuid,nodev,size=64m,uid=1000,gid=1000",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m,uid=1000,gid=1000",
            "-e", "TMPDIR=/work", "-e", "DSH_HOME=/work/dsh", "-e", "HOME=/work/home",
            "-e", "DSH_TELEMETRY_MODE=DISABLED", "-e", "DEEPSEEK_API_KEY=local-transport-only",
            "--mount", f"type=volume,src={socket_volume},dst=/broker,readonly",
            "--mount", f"type=volume,src={input_volume},dst=/work/inputs,readonly"]


def _waits(text: str, local: bool) -> str:
    """The bridge's or the overlay's text with a local recipient's wait in place of the cloud's 45 seconds (SPEC-327 B0)."""
    if not local:
        return text
    return text.replace(str(pins.CLOUD_BRIDGE_SECONDS * 1000), str(pins.LOCAL_BRIDGE_SECONDS * 1000)).replace(
        str(pins.CLOUD_BRIDGE_SECONDS), str(pins.LOCAL_BRIDGE_SECONDS))


def archive(files: dict, runtime_files: dict | None = None, local: bool = False) -> bytes:
    data = dict(files)
    data.update({".rt/bridge.py": _waits(BRIDGE, local).encode(), ".rt/overlay.yml": _waits(OVERLAY, local).encode(), ".rt/export.py": EXPORT.encode(), ".rt/exit.py": EXIT.encode(),
                 ".rt/observe.mjs": OBSERVER.encode()})
    data.update({f".rt/{name}": content for name, content in (runtime_files or {}).items()})
    buffer = BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        directories = sorted({d for name in data for d in _parents(name)})
        for directory in directories:
            info = tarfile.TarInfo(directory)
            info.type, info.mode = tarfile.DIRTYPE, 0o755
            tar.addfile(info)
        for name, content in data.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(content), 0o444
            tar.addfile(info, BytesIO(content))
    return buffer.getvalue()


def _parents(name: str):
    parts = name.split("/")[:-1]
    return ["/".join(parts[:i + 1]) for i in range(len(parts))]


def _guard(deadline, cancelled):
    if cancelled is not None and cancelled():
        return "cancelled"
    if deadline - time.monotonic() <= 0:
        return "timeout"
    return None


def _check_in_time(docker, identity, deadline):
    """The answer-state check, never past the pass's time bound: it waits at most what is left, and is not made (a failed check) with under a second left."""
    left = deadline - time.monotonic()
    return answer_state(docker, identity, left) if left >= 1.0 else None


class _Cancelled(Exception):
    """The caller's cancel hook fired while the volumes, the setup container or the broker were starting (SPEC-089 Amendment 1)."""


def _daemon_ready(docker, deadline, cancelled=None) -> bool:
    """T-389: the explicit readiness check after a refused connection: `docker version` is asked every 0.2 s until the daemon answers, for at
    most `READY_SECONDS` and never past the pass's deadline. False when it did not answer (a daemon that is down: the step's failure stands)
    or the cancel hook fired."""
    end = min(deadline, time.monotonic() + READY_SECONDS)
    try:
        runtime = _container_runtime()
    except InfraError:
        return False

    def run(args):
        left = max(.5, min(2.0, end - time.monotonic()))
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=left)
        return result.returncode, result.stdout

    while time.monotonic() < end:
        if cancelled is not None and cancelled():
            return False
        if runtime.daemon_answers(run) == runtime.PRESENT:
            return True
        time.sleep(.2)
    return False


def _run_plain(docker, args, payload, deadline, container=None, cancelled=None, step="volume") -> int:
    """One Docker command run to its end within the pass's deadline; its exit status (1 at the deadline). A command the daemon refused
    (`_Pipe.refused`) ran nothing: once the daemon answers again it is run again, at most `START_TRIES` times in all. The named `container`
    is removed when the command did not end by itself, and after a refusal, which can come after the container was created and before it
    was started (T-389: such a container was left behind)."""
    for tries in range(1, START_TRIES + 1):
        pipe = _Pipe(docker, args, payload)
        kind = None
        try:
            while not pipe.done:
                if _guard(deadline, cancelled) == "cancelled":
                    raise _Cancelled()
                if _guard(deadline, None):
                    return 1
                pipe.rows()
            returncode = pipe.process.returncode
            kind = pipe.refusal() if returncode != 0 else None
        finally:
            if container and (not pipe.done or kind):
                _remove_container(docker, container)
            pipe.close()
        if not kind:
            return returncode
        why = _why_not_again(docker, tries, deadline, cancelled)
        _note_refusal(step, tries, kind, why)
        if why == "cancelled":
            raise _Cancelled()
        if why:
            return returncode
    return returncode


def _settle_idle(broker, state, spec, deadline, stop_worker):
    """(o) Wait only for work already sent. The ordered acknowledgement fences
    request rows, including reservations that raced the close command."""
    start = state.idle_started
    end = min(deadline, start + 5)
    before = len(state.settled)
    state.closure_requested = True
    reason = "unavailable"
    try:
        if not broker.close_admission():
            return False
        stop_worker()
        while True:
            if spec.cancelled and spec.cancelled():
                reason = "cancelled"
                return True
            if state.latched == "key_refused":
                reason = "key_refused"
                break
            if state.closed and len(state.settled) == len(state.requests):
                reason = "complete"
                break
            if broker.eof or broker.dropped:
                break
            left = end - state.clock()
            if left <= 0:
                reason = "timeout"
                break
            for row in broker.rows(wait=min(.05, left)):
                state.receive_broker(row)
                if spec.on_broker_row:
                    spec.on_broker_row(row)
    except InfraError:
        state.rows_lost = True
    except (OSError, ValueError):
        pass
    finally:
        state.emit("idle_settlement", pending=len(state.requests) - before, settled=len(state.settled) - before,
                   unresolved=len(state.requests) - len(state.settled), elapsed_ms=round(1000 * (state.clock() - start)), exit=reason)
    return False


def run_attempt(spec: Spec) -> Result:
    started = time.monotonic()
    require_local_recipient(spec.recipient)
    local_recipient = bool((spec.recipient or {}).get("free"))
    deadline = started + (spec.seconds if local_recipient else min(spec.seconds, pins.PASS_SECONDS))
    emit = spec.emit or (lambda kind, **fields: None)
    digest = bundle_digest(spec.files)
    state = AttemptState(digest, emit, pinned=bool((spec.recipient or pins.OPENROUTER_RECIPIENT)["upstream_pin"]), idle_bound=spec.idle_bound)
    docker = docker_command()
    identity = "graph-harness-" + uuid.uuid4().hex[:16]
    broker_name, input_name, setup_name, socket_name = identity + "-broker", identity + "-input", identity + "-setup", identity + "-socket"
    volumes = []
    labels = label_args(spec)
    broker = None
    worker_pipe = None
    broker_unavailable = False
    timed_out = cancelled = False
    returncode = None
    exited = False                                           # the worker's client ended by itself before the host ended the attempt (Amendment (e))
    collect, host_stopped = "-", False                       # Amendment (g)
    try:
        for name in (input_name, socket_name):
            if _guard(deadline, spec.cancelled) == "cancelled":
                raise _Cancelled()
            volumes.append(name)
            if _run_plain(docker, ["volume", "create", *labels, name], b"", deadline, cancelled=spec.cancelled, step="volume"):
                raise InfraError("harness_runtime_unavailable")
        setup_args = [*container_flags(setup_name, labels=labels), "--network", "none", "--user", "0:0",
                      "--mount", f"type=volume,src={input_name},dst=/input", "--entrypoint", "/bin/sh", pins.IMAGE, "-ec",
                      "tar -xf - -C /input && chmod -R a-w /input"]
        if _run_plain(docker, setup_args, archive(spec.files, spec.runtime_files, local_recipient), deadline, container=setup_name,
                      cancelled=spec.cancelled, step="setup"):
            raise InfraError("harness_sandbox_setup")
        control = control_of(spec, deadline)
        local = ["--add-host", "host.docker.internal:host-gateway"] if (control.get("recipient") or {}).get("free") else []
        broker_args = [*trusted_flags(broker_name, spec.broker_path, labels), *local, "--mount", f"type=volume,src={socket_name},dst=/broker",
                       pins.IMAGE, "/carrier.py", "generation"]
        control_line = json.dumps(control, separators=(",", ":")).encode() + b"\n"
        broker = _Pipe(docker, broker_args, control_line, hold_stdin=True)    # m2.1: ends with this process
        broker_tries = 1
        while not state.ready:
            why = _guard(deadline, spec.cancelled)
            if why == "cancelled":
                raise _Cancelled()
            if why:
                raise InfraError("harness_broker_unavailable")
            for row in broker.rows():                         # T-389: every row goes on, those read with `ready` in one block too
                state.receive_broker(row)
                if spec.on_broker_row:
                    spec.on_broker_row(row)
            if broker.done and not state.ready:
                # T-389: a broker client the daemon refused never started its container (it may have created it): it is removed and the
                # broker started again once the daemon answers. Any other end before `ready` is the broker's failure, as before.
                kind = broker.refusal()
                why = kind and _why_not_again(docker, broker_tries, deadline, spec.cancelled)
                if kind:
                    _note_refusal("broker", broker_tries, kind, why)
                if kind and not why:
                    _end_client(broker)
                    _remove_container(docker, broker_name)
                    broker = _Pipe(docker, broker_args, control_line, hold_stdin=True)
                    broker_tries += 1
                    continue
                raise InfraError("harness_broker_unavailable")
        emit("broker_ready")
        prompt = spec.prompt.encode()
        worker_seconds = max(1, int(deadline - time.monotonic()) + 1 if local_recipient
                             else min(pins.PASS_SECONDS, int(deadline - time.monotonic())) + 1)    # m2.2: the pass's remaining whole seconds plus one
        worker_args = [*container_flags(identity, remove=spec.inspect is None, labels=labels), *worker_flags(identity, input_name, socket_name, worker_seconds),
                       "--entrypoint", "/bin/sh", pins.IMAGE, "-ec", spec.worker_script]
        def start_worker():
            if spec.inspect is not None:                      # the probe: create, let the caller inspect both containers, then start
                return _inspect_then_start(docker, identity, broker_name, worker_args, prompt, spec.inspect, deadline)
            return _Pipe(docker, worker_args, prompt)

        worker_pipe = start_worker()
        worker_tries = 1
        ready_at = None
        state.check = lambda: _check_in_time(docker, identity, deadline)   # SPEC-104 C2: looked up at each call; the worker's answer files, as the export reads them
        state.last_check = state.clock()
        while not worker_pipe.done:
            why = _guard(deadline, spec.cancelled)
            if why:
                timed_out, cancelled = why == "timeout", why == "cancelled"
                break
            for row in broker.rows(wait=0):
                state.receive_broker(row)
                if spec.on_broker_row:
                    spec.on_broker_row(row)
            if state.stop or state.overflow or state.no_progress or state.latched in ("key_refused", "upstream_silent"):    # the first cap refusal, a refused key (amendment (m), m1.2) or the no-progress bound (SPEC-104 C3) ends the attempt at once
                break
            if broker.done:
                broker_unavailable = True
                break
            for row in worker_pipe.rows():
                state.receive_worker(row)
                if spec.on_row:
                    spec.on_row(row)
                if spec.stop_after_ready is not None and not ready_at:
                    ready_at = time.monotonic()
                    deadline = min(deadline, ready_at + spec.stop_after_ready)
            # T-389: a worker client the daemon refused never started its container and sent no row: it is removed (it may have been
            # created) and the worker started again once the daemon answers. Any other end of the worker is read as before.
            kind = worker_pipe.refusal() if worker_pipe.done else None
            why = kind and _why_not_again(docker, worker_tries, deadline, spec.cancelled)
            if kind:
                _note_refusal("worker", worker_tries, kind, why)
            if kind and not why:
                _end_client(worker_pipe)
                _remove_container(docker, identity)
                worker_pipe = start_worker()
                worker_tries += 1
        state.check = None                                    # no answer-state check after the loop: the rows still to come only count
        if state.no_progress:
            # Start the sweep concurrently with the drain. Unlike kill -1 this
            # also spares a draft exporter that the worker already started.
            sweep = None

            def stop_worker():
                nonlocal sweep
                sweep = subprocess.Popen([docker, "exec", "--user", "1000:1000", identity, "/bin/sh", "-c", STOP_SWEEP],
                                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

            try:
                cancelled = _settle_idle(broker, state, spec, deadline, stop_worker)
            finally:
                if sweep is not None and sweep.poll() is None:
                    try:
                        sweep.kill()
                        sweep.wait(timeout=1)
                    except (OSError, subprocess.TimeoutExpired):
                        pass
            host_stopped = True
            if not state.closed:
                _end_client(broker, keep_output=True)
        else:
            for row in broker.rows(wait=0):
                state.receive_broker(row)
                if spec.on_broker_row:
                    spec.on_broker_row(row)
        if spec.keep_parts and not cancelled and state.latched != "key_refused" and (timed_out or state.stop in COLLECT_STOPS or state.no_progress):    # Amendment (g), g1: (t), (m1) or, (k), (r), SPEC-104 (no progress, C12.3's reply cut) in a draft
            collect = _stop_and_collect(docker, identity, worker_pipe, broker, state, spec)
            host_stopped = True
            if collect == "cancelled":                        # SPEC-104 C8: a signal during the collect goes straight to the cleanup; nothing collected is kept
                cancelled = True
        exited = worker_pipe.done and not host_stopped                    # a worker the host stopped logs no exit status
        returncode = worker_pipe.process.returncode if worker_pipe.done else 1      # the placeholder 1 still decides `_reason`; it is not logged
    except _Cancelled:                                        # stopped before the worker ran: the finally block removes what exists
        cancelled = True
    finally:
        # The cleanup, in two steps (SPEC-104 C8). Step 1, at most 6 s: the worker's and the broker's `rm --force`, at once, each by name whenever
        # its client started (a container created just before the client ended is still removed). The worker's client is ended first, so that
        # no container is still being created when its removal runs; so is the broker's when a cancel cut the start-up (no worker started).
        # Otherwise the broker's client stays until the drain has read the rows it relays (the last `outcome` of a request, which books it at
        # what was charged and not at its reservation), and is ended after step 1. Step 2, at most 4 s, after step 1: `volume rm`, even when
        # a step-1 call failed. No call in the cleanup can keep a later one from running.
        state.check = None
        names = []
        if worker_pipe is not None:
            _end_client(worker_pipe)
            names.append(identity)
        if broker is not None:
            if worker_pipe is None:
                _end_client(broker, keep_output=True)
            names.append(broker_name)
        try:
            if names:
                _remove_containers(docker, names, broker, state, spec)
        finally:
            if broker is not None:
                state.rows_lost = state.rows_lost or broker.dropped > 0
                _end_client(broker)
            if volumes:
                _cleanup(docker, ["volume", "rm", *volumes], VOLUME_SECONDS)
    result = state.result(returncode=returncode, timed_out=timed_out, cancelled=cancelled, seconds=time.monotonic() - started,
                          broker_unavailable=broker_unavailable, exited=exited, keep_parts=spec.keep_parts, collect=collect)
    result.limit = spec.limit
    if worker_pipe is None:                                   # SPEC-104 C4: a pass that ran no worker has no idle figures (`-`)
        result.idle_max = result.idle_bound = result.answer_states = result.checks = result.checks_failed = result.write_repeat_max = None
    return result


def _exec(docker, worker, script) -> bool:
    """One command in the running worker as its own user, bounded by `_cleanup`'s 8 s. It stays in the foreground group (SPEC-104 C8): cut by a
    signal it fails as any failed exec does, and the collect then sees the cancel at once."""
    return _cleanup(docker, ["exec", "--user", "1000:1000", worker, "/bin/sh", "-c", script], own_session=False)


def _stop_and_collect(docker, worker, worker_pipe, broker, state, spec) -> str:
    """Amendment (g), g1: stops the agent (not the container), then reads the worker's rows until it ends or `collect_seconds` pass. The worker
    script, no longer waiting on the agent, runs the exporter as it always does. The broker's rows are read, but its end is no fault here: at
    (t) its own seconds end with the pass's, and at (m1) it has stopped (R8-S2). Returns `ok`, `empty` or `failed`; `cancelled` (SPEC-104 C8) as
    soon as the cancel hook fires, which is looked at before each `exec`, after each, and on every turn of the reading loops."""
    def cancelled():
        return spec.cancelled is not None and bool(spec.cancelled())

    def read(wait):
        for row in broker.rows(wait=0):
            state.receive_broker(row)
            if spec.on_broker_row:
                spec.on_broker_row(row)
        for row in worker_pipe.rows(wait=wait):
            state.receive_worker(row)
            if spec.on_row:
                spec.on_row(row)

    if cancelled():
        return "cancelled"
    if not worker_pipe.done:
        stopped = _exec(docker, worker, STOP_SWEEP if state.no_progress else STOP_AGENT)
        if cancelled():
            return "cancelled"
        if not stopped and not worker_pipe.done:
            return "failed"
        gap = time.monotonic() + STOP_GAP
        while time.monotonic() < gap and not worker_pipe.done:
            if cancelled():
                return "cancelled"
            read(.05)
        if not worker_pipe.done:
            if cancelled():
                return "cancelled"
            _exec(docker, worker, STOP_SWEEP)
            if cancelled():
                return "cancelled"
    end = time.monotonic() + spec.collect_seconds
    while not worker_pipe.done and time.monotonic() < end:
        if cancelled():
            return "cancelled"
        read(.1)
    if not worker_pipe.done:
        return "failed"
    while not worker_pipe.eof:                               # the rows still in the pipe
        if cancelled():
            return "cancelled"
        read(0)
    return "ok" if state.answers else "empty"


def _run_refusable(docker, args, timeout, deadline=None, name=None, step="inspect"):
    """T-389: one short Docker command (`create`, `inspect`, the answer-state `exec`) with its output captured; run again, at most `START_TRIES` times in all, while the
    daemon refused it (`DAEMON_REFUSED` in its standard error, which is matched and dropped) and answers again. `name`, when given, is removed
    before a new try (a refused `create` may have made it). Raises what `subprocess.run` raises."""
    deadline = deadline if deadline is not None else time.monotonic() + timeout
    for tries in range(1, START_TRIES + 1):
        wait = timeout if tries == 1 else min(timeout, deadline - time.monotonic())     # a try after a refusal never passes the deadline
        if wait <= 0:
            return result
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=wait)
        kind = _refusal_kind(result.stderr) if result.returncode != 0 else None
        result.stderr = b""
        if not kind:
            return result
        why = _why_not_again(docker, tries, deadline)
        _note_refusal(step, tries, kind, why)
        if why:
            return result
        if name:
            _remove_container(docker, name)
    return result


def _inspect_then_start(docker, worker_name, broker_name, run_args, prompt, inspect, deadline=None):
    """Creates the worker container with the same flags (`docker create`), lets `inspect(worker, broker)` read both with `docker inspect`, then starts it."""
    create_args = ["create", *run_args[1:]]
    result = _run_refusable(docker, create_args, 30, deadline, name=worker_name, step="create")
    if result.returncode != 0:
        raise InfraError("harness_sandbox_setup")
    inspect(worker_name, broker_name)
    return _Pipe(docker, ["start", "-a", "-i", worker_name], prompt)
