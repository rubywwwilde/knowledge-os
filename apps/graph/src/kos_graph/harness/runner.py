"""The graph's thin runner of one Harness pass (SPEC-089 "Runtime", SPEC-096 part 7): the pinned image, a sealed worker, the broker as the only way out.

`run_attempt(spec)` starts a fresh worker container with the pass's input volume (read-only) and a fresh working tmpfs with an explicit
`DSH_HOME` inside it, a trusted broker container beside it (the key, the pass's money `limit` and its `requests` go to it on standard input
only), reads both containers' event lines, and returns a `Result`. Infrastructure that cannot start raises `InfraError`; every other end of
a pass is a `Result` with its `harness_*` reason. `AttemptState` holds the judgement of the event lines and runs without Docker.
"""

from __future__ import annotations

import base64
import json
import os
import re
import select
import shutil
import signal
import subprocess
import tarfile
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO

from kos_graph.harness import pins
from kos_graph.harness.inputs import bundle_digest

MAX_LINE = 2 * 1024 * 1024        # the export's line carries the answer (at most 1 MiB, several parts together) in base64
MAX_PASS_LINES = 40_000                 # worker lines a pass may send (Enrich's `PASSES_MAX_STEPS`): a guard, time and money come first
TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
CAP_REASONS = {"requests": "harness_attempt_requests", "share": "harness_budget", "budget": "harness_budget", "size": "harness_request_limit",
               "repeat": "harness_repeat"}
MONEY_STOPS = ("share", "budget")         # Amendment (h): the pass's share (on settled spend) and the caps (on reservations); both are (g)'s (m1)
INFRASTRUCTURE = ("harness_runtime_unavailable", "harness_sandbox_setup", "harness_broker_unavailable")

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
dsh --profile headless --patch /work/inputs/.rt/overlay.yml --json \\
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
COLLECTS = ("-", "ok", "empty", "failed")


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
    repeats: int = pins.REPEAT_LIMIT  # Amendment (k): the broker refuses a request after this many equal tool turns in a row (2 to 4,000)
    repeat_cycles: int = pins.REPEAT_CYCLES        # Amendment (l): the full rounds of a cycle that stop a pass (2 to 1,000)
    repeat_periods: int = pins.REPEAT_PERIOD_MAX   # Amendment (l): the longest cycle caught, 1 to 8; 1 is (k)'s rule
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
    parts_read: int = 0               # the answer files the host read (`answer.json` counts as one); set by the check
    parts_dropped: int = 0            # part files the check dropped (`part_invalid`); set by the check
    carry: list = field(default_factory=list)   # answer remarks of an incomplete review that the next review is told of (set by the check)
    exit_status: int | None = None    # Amendments (c), (e): the docker client's code, unsigned (128 + N for signal N), only when it exited by itself; else nothing (`-`)
    exit_stage: str = "-"             # setup | dsh | export, or `-` when the worker's exit row did not come
    final_kind: str = "none"          # the `final` row's `reason.kind`, or `none`
    stderr_cause: str = "unread"      # the closed cause of the worker's exit (`EXIT_CAUSES`), or `unread`
    stop_kind: str | None = None      # Amendment (g): `time` (t), `money` (m1) or `budget_waits` (m2) when time or money ended the pass; (k): `repeat`
    repeat_max: int | None = 0        # Amendment (l), l2: the stop row's `repeats`, else the `repeats` of the request closest to its threshold; None is `-`
    repeat_period: int | None = 0     # its `period`
    collect: str = "-"                # Amendment (g): `-` (no stop and collection), `ok`, `empty` or `failed`
    bound_reason: str | None = None   # Amendment (g): the stop's reason of a draft whose export goes on to the check (`harness_timeout`, `harness_budget`)
    bound: str = "-"                  # Amendment (g), g3: set by the route (`time`, `pass_usd`, `note_cap`, `command_cap`, `budget_waits`)
    kept_parts: int = 0               # Amendment (g), g3: set by the route after the check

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
            "repeat_cycles": spec.repeat_cycles, "repeat_periods": spec.repeat_periods,
            "recipient": spec.recipient if spec.recipient is not None else pins.OPENROUTER_RECIPIENT,
            "session": spec.session or str(uuid.uuid4()), **spec.broker_extra}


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


class AttemptState:
    """What the event lines of one attempt came to. `receive_worker` and `receive_broker` take parsed lines; `result` is the end."""

    def __init__(self, expected_digest: str, emit=None, pinned: bool = True):
        self.expected = expected_digest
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
    def _charged(self, entry: dict, reported):
        """What an outcome row books: for the pinned recipient today's rule (a missing or zero figure keeps the reservation); for a declared
        recipient the reported figure as it is, so that a non-200 answered before any body settles at 0 (SPEC-096 amendment (j), j3)."""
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
        if kind == "ready":
            self.ready = True
        elif kind == "request" and n is not None:
            self.forwarded_since_wait = True
            self.refused_logged.clear()
            repeats, period = _int(row.get("repeats"), 4000), _int(row.get("period"), 8)
            if repeats is not None and period:               # a row whose `repeats` or `period` failed its check, or with no turn (period 0), is left out
                gap = repeats - max(pins.REPEAT_LIMIT, pins.REPEAT_CYCLES * period)
                if self.repeat_closest is None or gap > self.repeat_closest[0]:
                    self.repeat_closest = (gap, repeats, period)
            entry = {"n": n, "repeats": repeats, "period": period, "bytes": _int(row.get("request_bytes"), pins.REQUEST_MAX_BYTES) or 0,
                     "temperature": row.get("temperature"), "thinking": row.get("thinking"), "status": None, "provider": None,
                     "tokens_in": None, "tokens_out": None, "cost": None, "allowance": None,
                     "charged": _number(row.get("charged_upper_usd"), 10) or 0.0}
            self.requests[n] = entry
            self.emit("model_request", **{k: entry[k] for k in ("n", "repeats", "period", "bytes", "temperature", "thinking")})
        elif kind == "outcome" and n in self.requests:
            entry = self.requests[n]
            provider = row.get("provider")
            entry.update(status=_int(row.get("status"), 599), provider=provider if provider in pins.PROVIDERS else None,
                         tokens_in=_int(row.get("input_tokens"), 2_000_000), tokens_out=_int(row.get("output_tokens"), 2_000_000),
                         cost=_number(row.get("cost_usd"), 10), allowance=_number(row.get("allowance_usd"), 10),
                         charged=self._charged(entry, _number(row.get("charged_upper_usd"), 10)))
            self.last_status = entry["status"]
            self.last_failed = entry["status"] != 200 or self.broken
            self.broken = False
            self.quota = bool(row.get("quota")) and entry["status"] != 200
            self.emit("model_outcome", **{k: entry[k] for k in ("n", "status", "provider", "tokens_in", "tokens_out", "cost", "allowance", "charged")})
        elif kind == "stop":
            reason = row.get("reason")
            if reason in CAP_REASONS and self.stop is None:
                self.stop = reason
                fields = {}
                if reason == "repeat":                         # Amendment (k), k3: each field is checked here, `-` when it fails
                    repeats, period = _int(row.get("repeats"), 4000), _int(row.get("period"), 8)
                    repeats, period = repeats or None, period or None       # 1 to 4,000 and 1 to 8: a zero fails
                    calls, tool = _int(row.get("calls"), 64), row.get("tool")
                    self.repeat_stopped = (repeats, period) if repeats and period else None
                    fields = {"repeats": repeats, "period": period, "calls": calls if calls and calls >= 1 else None,
                              "tool": tool if isinstance(tool, str) and re.fullmatch(r"[a-z][a-z0-9_.:-]{0,63}", tool) else None}
                self.emit("cap", reason=reason, **fields)
        elif kind == "denied":
            reason = row.get("reason")
            permanent = row.get("permanent")
            if reason == "provider":
                self.provider_denied = True
            elif reason in ("provider_refused", "provider_allowance") and permanent is True:
                # The latch decides. The first exhaustion signal (`provider_allowance_signal`) decides nothing: a resend that succeeds leaves the pass as it was.
                if self.latched is None:
                    self.latched = reason
                    cause = row.get("cause")
                    self.latched_cause = cause if isinstance(cause, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,29}", cause) else "-"
                if reason == "provider_refused":
                    self.provider_denied = True
                else:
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
                          cause=cause if isinstance(cause, str) and re.fullmatch(r"[a-z][a-z0-9_.:-]{0,63}", cause) else "-")

    def result(self, *, returncode, timed_out=False, cancelled=False, seconds=0.0, broker_unavailable=False, exited=True,
               keep_parts=False, collect="-") -> Result:
        out = Result(seconds=round(seconds, 3), requests=[self.requests[k] for k in sorted(self.requests)],
                     tool_calls=dict(self.tools), child_tool_calls=dict(self.child_tools), child_tools_named=self.child_named,
                     delegations=self.delegations, child_starts=self.child_starts, child_ends=self.child_ends, steps=self.steps,
                     stop=self.stop, last_status=self.last_status, quota=self.quota, allowance=self.latched == "provider_allowance",
                     allowance_cause=self.latched_cause, budget_waits=self.budget_waits)
        out.rows_lost = self.rows_lost or broker_unavailable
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
        # Amendment (l), l2: a pass the rule stopped takes both from its `stop` row (`-` for both when either failed its check); any other
        # pass from the forwarded request closest to its threshold, 0 and 0 when it forwarded none.
        if self.stop == "repeat":
            out.repeat_max, out.repeat_period = self.repeat_stopped or (None, None)
        elif self.repeat_closest is not None:
            out.repeat_max, out.repeat_period = self.repeat_closest[1:]
        out.reason = self._reason(returncode, timed_out, cancelled, broker_unavailable, out)
        if out.reason == "harness_budget" and out.stop_kind is None and self.budget_waits:
            out.stop_kind = "budget_waits"
        if out.reason == "answer_cut":                       # a cut pass with an export goes on to the host's check like any other answer
            out.cut, out.reason = True, None
        elif out.reason in ("harness_timeout", "harness_budget", "harness_repeat") and keep_parts and out.stop_kind is not None \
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
        if self.stop:                                        # a cap's reason wins over everything else, an earlier upstream failure included
            return CAP_REASONS[self.stop]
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
            if exported and out.tokens_out_max >= pins.MAX_OUTPUT_TOKENS:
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


class _Pipe:
    def __init__(self, docker, args, payload):
        try:
            self.process = subprocess.Popen([docker, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            raise InfraError("harness_runtime_unavailable") from None
        self.payload = memoryview(payload)
        self.pending = bytearray()
        self.eof = False
        self.dropped = 0                  # lines that were not strict JSON objects (a broker row lost: the pass counts at its whole budget)
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)
        if not self.payload:
            self.process.stdin.close()

    @property
    def done(self):
        return self.eof and self.process.poll() is not None

    def rows(self, wait=.15):
        readers = [] if self.eof else [self.process.stdout]
        writers = [] if self.process.stdin.closed else [self.process.stdin]
        readable, writable, _ = select.select(readers, writers, [], wait)
        if writable:
            try:
                sent = os.write(self.process.stdin.fileno(), self.payload[:65536])
                self.payload = self.payload[sent:]
            except BlockingIOError:
                pass
            except BrokenPipeError:
                self.payload = memoryview(b"")
            if not self.payload:
                self.process.stdin.close()
        if not readable:
            return []
        try:
            block = os.read(self.process.stdout.fileno(), 65536)
        except BlockingIOError:
            return []
        if not block:
            self.eof = True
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

    def close(self):
        try:
            if self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        try:
            self.process.wait(timeout=3)
        finally:
            for stream in (self.process.stdin, self.process.stdout):
                try:
                    stream.close()
                except OSError:
                    pass


def docker_command() -> str:
    command = shutil.which("docker")
    if not command:
        raise InfraError("harness_runtime_unavailable")
    return command


def check_runtime() -> None:
    """Docker answers and the pinned image is here (`--pull never`); else `InfraError("harness_runtime_unavailable")`. The environment is the caller's
    (`DOCKER_HOST` naming a missing socket makes Docker unavailable for one command)."""
    docker = docker_command()
    try:
        result = subprocess.run([docker, "image", "inspect", "--format", "{{.Id}}", pins.IMAGE], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        raise InfraError("harness_runtime_unavailable") from None
    if result.returncode != 0:
        raise InfraError("harness_runtime_unavailable")


def _cleanup(docker, args) -> bool:
    try:
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=8)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _remove_container(docker, name):
    _cleanup(docker, ["kill", "--signal=TERM", name])
    _cleanup(docker, ["rm", "--force", name])


def container_flags(name: str, *, remove=True) -> list:
    """The flags every container of an attempt shares (the pipeline's `_container`)."""
    return ["run", *(["--rm"] if remove else []), "-i", "--name", name, "--pull", "never", "--platform", "linux/arm64",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--log-driver", "none", "--memory", "1g", "--pids-limit", "100"]


def trusted_flags(name: str, broker_path) -> list:
    return [*container_flags(name), "--user", "0:0", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=8m",
            "--mount", f"type=bind,src={broker_path},dst=/carrier.py,readonly", "--entrypoint", "python3"]


def worker_flags(name: str, input_volume: str, socket_volume: str) -> list:
    return ["--network", "none", "--user", "1000:1000", "--workdir", "/work",
            "--tmpfs", "/work:rw,exec,nosuid,nodev,size=64m,uid=1000,gid=1000",
            "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m,uid=1000,gid=1000",
            "-e", "TMPDIR=/work", "-e", "DSH_HOME=/work/dsh", "-e", "HOME=/work/home",
            "-e", "DSH_TELEMETRY_MODE=DISABLED", "-e", "DEEPSEEK_API_KEY=local-transport-only",
            "--mount", f"type=volume,src={socket_volume},dst=/broker,readonly",
            "--mount", f"type=volume,src={input_volume},dst=/work/inputs,readonly"]


def archive(files: dict, runtime_files: dict | None = None) -> bytes:
    data = dict(files)
    data.update({".rt/bridge.py": BRIDGE.encode(), ".rt/overlay.yml": OVERLAY.encode(), ".rt/export.py": EXPORT.encode(), ".rt/exit.py": EXIT.encode(),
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


class _Cancelled(Exception):
    """The caller's cancel hook fired while the volumes, the setup container or the broker were starting (SPEC-089 Amendment 1)."""


def _run_plain(docker, args, payload, deadline, container=None, cancelled=None) -> int:
    pipe = _Pipe(docker, args, payload)
    try:
        while not pipe.done:
            if _guard(deadline, cancelled) == "cancelled":
                raise _Cancelled()
            if _guard(deadline, None):
                return 1
            pipe.rows()
        return pipe.process.returncode
    finally:
        if container and not pipe.done:
            _remove_container(docker, container)
        pipe.close()


def run_attempt(spec: Spec) -> Result:
    started = time.monotonic()
    deadline = started + min(spec.seconds, pins.PASS_SECONDS)
    emit = spec.emit or (lambda kind, **fields: None)
    digest = bundle_digest(spec.files)
    state = AttemptState(digest, emit, pinned=bool((spec.recipient or pins.OPENROUTER_RECIPIENT)["upstream_pin"]))
    docker = docker_command()
    identity = "graph-harness-" + uuid.uuid4().hex[:16]
    broker_name, input_name, setup_name, socket_name = identity + "-broker", identity + "-input", identity + "-setup", identity + "-socket"
    volumes = []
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
            if _run_plain(docker, ["volume", "create", name], b"", deadline, cancelled=spec.cancelled):
                raise InfraError("harness_runtime_unavailable")
        setup_args = [*container_flags(setup_name), "--network", "none", "--user", "0:0",
                      "--mount", f"type=volume,src={input_name},dst=/input", "--entrypoint", "/bin/sh", pins.IMAGE, "-ec",
                      "tar -xf - -C /input && chmod -R a-w /input"]
        if _run_plain(docker, setup_args, archive(spec.files, spec.runtime_files), deadline, container=setup_name,
                      cancelled=spec.cancelled):
            raise InfraError("harness_sandbox_setup")
        control = control_of(spec, deadline)
        local = ["--add-host", "host.docker.internal:host-gateway"] if (control.get("recipient") or {}).get("free") else []
        broker_args = [*trusted_flags(broker_name, spec.broker_path), *local, "--mount", f"type=volume,src={socket_name},dst=/broker",
                       pins.IMAGE, "/carrier.py", "generation"]
        broker = _Pipe(docker, broker_args, json.dumps(control, separators=(",", ":")).encode() + b"\n")
        while not state.ready:
            why = _guard(deadline, spec.cancelled)
            if why == "cancelled":
                raise _Cancelled()
            if why:
                raise InfraError("harness_broker_unavailable")
            for row in broker.rows():
                state.receive_broker(row)
            if broker.done and not state.ready:
                raise InfraError("harness_broker_unavailable")
        emit("broker_ready")
        prompt = spec.prompt.encode()
        worker_args = [*container_flags(identity, remove=spec.inspect is None), *worker_flags(identity, input_name, socket_name),
                       "--entrypoint", "/bin/sh", pins.IMAGE, "-ec", spec.worker_script]
        if spec.inspect is not None:                          # the probe: create, let the caller inspect both containers, then start
            worker_pipe = _inspect_then_start(docker, identity, broker_name, worker_args, prompt, spec.inspect)
        else:
            worker_pipe = _Pipe(docker, worker_args, prompt)
        while not worker_pipe.done:
            why = _guard(deadline, spec.cancelled)
            if why:
                timed_out, cancelled = why == "timeout", why == "cancelled"
                break
            for row in broker.rows(wait=0):
                state.receive_broker(row)
                if spec.on_broker_row:
                    spec.on_broker_row(row)
            if state.stop or state.overflow:                   # the first cap refusal ends the attempt at once
                break
            if broker.done:
                broker_unavailable = True
                break
            for row in worker_pipe.rows():
                state.receive_worker(row)
                if spec.on_row:
                    spec.on_row(row)
        for row in broker.rows(wait=0):
            state.receive_broker(row)
            if spec.on_broker_row:
                spec.on_broker_row(row)
        if spec.keep_parts and (timed_out or state.stop in MONEY_STOPS or state.stop == "repeat"):    # Amendment (g), g1: (t), (m1) or, (k), (r) in a draft
            collect = _stop_and_collect(docker, identity, worker_pipe, broker, state, spec)
            host_stopped = True
        exited = worker_pipe.done and not host_stopped                    # a worker the host stopped logs no exit status
        returncode = worker_pipe.process.returncode if worker_pipe.done else 1      # the placeholder 1 still decides `_reason`; it is not logged
        if not worker_pipe.done:
            _remove_container(docker, identity)
    except _Cancelled:                                        # stopped before the worker ran: the finally block removes what exists
        cancelled = True
    finally:
        if worker_pipe is not None:
            if not worker_pipe.done:
                _remove_container(docker, identity)
            worker_pipe.close()
        if broker is not None:
            try:
                deadline_drain = time.monotonic() + 1
                if not broker.done:
                    _remove_container(docker, broker_name)
                while not broker.eof and time.monotonic() < deadline_drain:
                    for row in broker.rows(wait=.05):
                        state.receive_broker(row)
            finally:
                state.rows_lost = state.rows_lost or broker.dropped > 0
                broker.close()
        if volumes:
            _cleanup(docker, ["rm", "--force", identity])
            _cleanup(docker, ["volume", "rm", *volumes])
    result = state.result(returncode=returncode, timed_out=timed_out, cancelled=cancelled, seconds=time.monotonic() - started,
                          broker_unavailable=broker_unavailable, exited=exited, keep_parts=spec.keep_parts, collect=collect)
    result.limit = spec.limit
    return result


def _exec(docker, worker, script) -> bool:
    """One command in the running worker as its own user, bounded by `_cleanup`'s 8 s."""
    return _cleanup(docker, ["exec", "--user", "1000:1000", worker, "/bin/sh", "-c", script])


def _stop_and_collect(docker, worker, worker_pipe, broker, state, spec) -> str:
    """Amendment (g), g1: stops the agent (not the container), then reads the worker's rows until it ends or `collect_seconds` pass. The worker
    script, no longer waiting on the agent, runs the exporter as it always does. The broker's rows are read, but its end is no fault here: at
    (t) its own seconds end with the pass's, and at (m1) it has stopped (R8-S2). Returns `ok`, `empty` or `failed`."""
    def read(wait):
        for row in broker.rows(wait=0):
            state.receive_broker(row)
            if spec.on_broker_row:
                spec.on_broker_row(row)
        for row in worker_pipe.rows(wait=wait):
            state.receive_worker(row)
            if spec.on_row:
                spec.on_row(row)

    if not worker_pipe.done:
        if not _exec(docker, worker, STOP_AGENT) and not worker_pipe.done:
            return "failed"
        gap = time.monotonic() + STOP_GAP
        while time.monotonic() < gap and not worker_pipe.done:
            read(.05)
        if not worker_pipe.done:
            _exec(docker, worker, STOP_SWEEP)
    end = time.monotonic() + spec.collect_seconds
    while not worker_pipe.done and time.monotonic() < end:
        read(.1)
    if not worker_pipe.done:
        return "failed"
    while not worker_pipe.eof:                               # the rows still in the pipe
        read(0)
    return "ok" if state.answers else "empty"


def _inspect_then_start(docker, worker_name, broker_name, run_args, prompt, inspect):
    """Creates the worker container with the same flags (`docker create`), lets `inspect(worker, broker)` read both with `docker inspect`, then starts it."""
    create_args = ["create", *run_args[1:]]
    result = subprocess.run([docker, *create_args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
    if result.returncode != 0:
        raise InfraError("harness_sandbox_setup")
    inspect(worker_name, broker_name)
    return _Pipe(docker, ["start", "-a", "-i", worker_name], prompt)
