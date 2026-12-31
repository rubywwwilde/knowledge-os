"""Run the pinned, isolated Harness worker and the separate trusted reviewer."""

import base64
import datetime
from contextlib import contextmanager
from hashlib import sha256
from decimal import Decimal
from io import BytesIO
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import tarfile
import threading
import time
import uuid

from . import container_runtime
from .tool_inventory import Correlation, tool_name
from .harness_broker import (
    CAUSES, GENERATION_LIMIT, MAX_BYTES, MAX_GENERATION_REQUESTS,
)

# Built by harness-image/build.sh, which gives this ID on every build.
IMAGE = "sha256:5df36f2ac2f6dbcd1e5b5c3a2c9de0b865e4785bf4185a4f4067cfc6b9399228"
BROKER = Path(__file__).with_name("harness_broker.py")
MAX_ATTEMPT_SECONDS = 420
UNCERTAIN_MARGIN = .10       # SPEC-095, part 8: what an uncertain drain adds to the reservations seen (the passes route only)
MAX_PROPOSAL_BYTES = 384 * 1024
# The causes the broker reports that end an attempt as `harness_<reason>` (`harness_attempt_budget` and `harness_attempt_requests` for
# the first two), kept as one constant so that a test can read them (SPEC-081 amendment 7, part 3).
BROKER_CAUSES = ("budget", "requests", "model", "hosted_tool", "provider", "upstream", "upstream_stream",
                 "provider_refused", "provider_allowance", "rate_limited", "key_refused", "upstream_silent")
# What ends an attempt whatever the worker's exit status: the broker's latched refusal (SPEC-099, E4 (b); SPEC-109, K2).
LATCHED_CAUSES = ("provider_refused", "provider_allowance", "key_refused", "upstream_silent")
# The broker's causes a later answer of the model outlives: the upstream was briefly unreachable (SPEC-109, K4).
PASSING_CAUSES = ("upstream", "upstream_stream", "rate_limited")
# SPEC-327 B0: the bridge in the worker's container and the agent's idle limit wait 15 seconds longer than a local recipient's broker
# (`harness_broker.LOCAL_WAIT_SECONDS`, 285), so the broker decides first and names the reason. A cloud recipient keeps 45.
LOCAL_ONLY = "KOS_LOCAL_MODELS_ONLY"
LOCAL_BRIDGE_SECONDS = 300
# T-419: the worker's first sign of life (any row from it, or the first request the broker sees) must come within this many seconds of its
# start, or the pass ends `harness_worker_silent`. The worker sends its `session` row when the agent starts, before it asks the model: a
# slow model never counts against this limit, and after the first sign it no longer exists.
WORKER_SILENT_SECONDS = 180
COLLECT_SECONDS = 10     # a draft stopped by its time: the stop command and the reading of the export, together
STOP_AGENT = "kill -s KILL -- -1"     # the agent and what it started, not the worker script (process 1)
CLOUD_BRIDGE_SECONDS = 45
MAX_LINE = 768 * 1024
PILOT_CAP_ENV = "MEMORY_OS_DSH_PILOT_CAP_USD"
PROFILE_ENV = "MEMORY_OS_DSH_PROFILE"
MAX_PILOT_STEPS = 1000
# SPEC-095 amendment of 2026-12-09 (parts A and D): the passes route's bounds, each far from what money and time allow.
PASSES_MAX_STEPS = 40_000                       # R7: lead steps, tool calls, tool results and child events of one pass
PASSES_VIEW_MAX_BYTES = 16 * 1024 * 1024        # the converted note's own bound (`notes.MAX_MARKDOWN_BYTES`)
PASSES_ARCHIVE_MAX_BYTES = 18 * 1024 * 1024     # that, the scripts (about 15 KB) and PREVIOUS.json and REMARKS.json (each under 384 KiB)
PILOT_LOCK = threading.Lock()
PILOT_CHARGED = 0.
PILOT_DAY = None             # under the `owner` profile: the UTC date PILOT_CHARGED belongs to (amendment 11, part 5)
PILOT_DEAREST = 0.           # what the dearest picture of that day cost, or of the process (`page_spend`): the next one is booked at no less
PILOT_HELD = {}              # item -> USD kept free for its description, which is due (`page_spend.hold`); spent by nobody, and of no day
# Under `owner` the day's count outlives the process: it is on the disk beside the store before a request is sent. `PILOT_COUNT` is (file,
# trace function), set by the service's `configure_count`; None (a test, a standalone call) keeps the count in memory.
COUNT_FILE = "spending.json"
PILOT_COUNT = None
SANDBOX_LOCK = threading.Lock()
SANDBOX_ENDPOINT = None      # the verified Docker endpoint `E` of this process (amendment 11, part 4)
SANDBOX_TIMEOUT = 4
# SPEC-109, C2: the labels every container and volume of a Harness call carries, so that a later start of the same instance can
# find what a process that died without its cleanup left. `LABELS` is (instance, start), set once per process by
# `configure_labels`; None (a test, a standalone call) adds no label.
INSTANCE_LABEL = "knowledge-os.harness.instance"
START_LABEL = "knowledge-os.harness.start"
LABELS = None
LEFTOVER_NAME = re.compile(r"mdfy-harness-[0-9a-f]{16}(?:-[a-z]+)?")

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
    - id: mdfy-harness-progress
      name: "/work/inputs/observe.mjs"
"""
# The long-source overlay (SPEC-081 part A, probe values of 2026-12-07). An overlay row with `config` replaces the base
# row's configuration, so every row is written whole: a partial `tool-subagent` row fails to activate.
LONG_ROWS = """\
- id: tool-fs
  config:
    applyPatch: false
    readLimit: 200
    readMaxBytes: 12288
- id: spill-policy
  config:
    maxInlineTokens: 3000
- id: tool-subagent
  config:
    provider: spawn
    toolName: subagent
    agentOptions:
      maxTokens: 1500
- id: subagent
  config:
    maxActiveSubagents: 3
- id: workflow-ptc
  config:
    provider: spawn
    maxConcurrentAgents: 2
- id: tool-workflow
  config:
    maxResultChars: 12000
- id: tool-result-pruner
  disabled: true
"""
INSERT = """\
- insert:
    - id: mdfy-harness-progress
      name: "/work/inputs/observe.mjs"
"""
LONG_OVERLAY = OVERLAY.replace(INSERT, LONG_ROWS + INSERT)
# The passes route's overlay (SPEC-095 amendment of 2026-12-09, part D, R3-R5): the base overlay with no long rows, so that the
# Harness's own limits (reads, spill policy, subagents, workflows, the result pruner) stand. The tools stay `LONG_TOOLS`.
PASSES_OVERLAY = OVERLAY
SHORT_TOOLS = ("read", "bash", "grep", "glob", "write")
LONG_TOOLS = (*SHORT_TOOLS, "subagent", "subagent_fork", "wait_agent", "workflow")


def overlay(long):
    return LONG_OVERLAY if long else OVERLAY
OBSERVER = """\
import { existsSync } from "node:fs"

export const name = "mdfy-harness-progress"

const phases = new Set(["turn/start", "turn/end", "step/start", "step/end"])
const outcomes = new Set(["completed", "failed", "cancelled", "error", "interrupted"])
const identity = /^(?:main-)?(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/
// A bounded private key, used only to join the lead and observer streams.
const callIdentity = v => typeof v === "string" && v.length <= 128 && bytes(v) <= 128 ? v : null
const runIdentity = /^[A-Za-z0-9_-]{1,64}$/
const word = /^[A-Za-z0-9_.-]{1,40}$/
const toolNames = new Set(["read", "bash", "grep", "glob", "write", "workflow", "subagent", "subagent_fork"])
const count = value => Number.isInteger(value) && value >= 0 && value <= 1000 ? value : null
const big = value => Number.isInteger(value) && value >= 0 && value <= 100000000 ? value : null
const text = value => typeof value === "string" ? value : ""
const small = value => typeof value === "string" && word.test(value) ? value : null
const bytes = value => new TextEncoder().encode(value).length

function target(args) {
  let path = null
  try {
    const parsed = JSON.parse(args)
    path = [parsed.file_path, parsed.path, parsed.filePath].find(v => typeof v === "string") ?? null
    var ranged = parsed.offset !== undefined || parsed.limit !== undefined
  } catch { return { target: null, ranged: false } }
  if (path === null) return { target: null, ranged }
  const name = path.split("/").pop()
  const found = /^(w[0-9]{2,3})_[0-9]+-[0-9]+\\.md$/.exec(name)
  const kind = path === "/work/inputs/SOURCE" ? "SOURCE" : name === "INDEX.md" ? "INDEX.md" : found ? found[1] : "other"
  return { target: kind, ranged }
}

function shape(type, data, session) {
  const d = data ?? {}
  if (phases.has(type)) {
    return { turn: count(d.turn), step: count(d.step), call: null,
             status: outcomes.has(d.status) ? d.status : outcomes.has(d.reason?.kind) ? d.reason.kind : null }
  }
  const call = callIdentity(d.callId)
  if (type === "tool/call") {
    const tool = toolNames.has(d.name) ? d.name : "other"
    return { call, turn: count(d.turn), step: count(d.step), tool, ...(tool === "read" ? target(d.arguments) : {}) }
  }
  if (type === "tool/result") {
    const parts = Array.isArray(d.message?.content) ? d.message.content : []
    const body = parts.map(p => text(p?.text)).join("")
    const tail = body.slice(-400)
    // SPEC-081 amendment 3, part 4: a spill is the runtime's own footer at the end of the text, or the event's own spill
    // field; a word of the source ("spill") never counts.
    const meta = d.message?.meta ?? d.meta ?? {}
    const viaField = meta.spilled === true || meta.spill === true || typeof meta.spillPath === "string"
    const viaFooter = /\\(Omitted [0-9]+ bytes\\. Full formatted result stored at: \\/work\\/dsh-spill-[A-Za-z0-9_.-]+\\/[^\\s)]+\\.txt\\.[^)]*\\)\\s*$/.test(body.slice(-800))
    const hasMessageId = d.message?.toolCallId !== undefined
    const identity_conflict = hasMessageId && d.callId !== undefined && d.message.toolCallId !== d.callId
    const status = d.message?.isError === true ? "failed" : outcomes.has(d.status) ? d.status : null
    return { call: hasMessageId ? callIdentity(d.message.toolCallId) : call, identity_conflict, status,
             size: big(bytes(body)), error: d.message?.isError === true,
             capped: /\\(Output capped/.test(tail), spilled: viaField || viaFooter,
             spill_via: viaField ? "field" : viaFooter ? "footer" : null }
  }
  if (type === "subagent/catalog") return { child: identity.test(text(d.childId)) ? d.childId : null }
  if (type === "subagent/descriptor") return { mode: d.mode === "fork" ? "fork" : d.mode === "spawn" ? "spawn" : null, provider: small(d.provider) }
  if (type === "tool-workflow/run-start") return { run: runIdentity.test(text(d.runId)) ? d.runId : null }
  if (type === "tool-workflow/agent-start") return { run: runIdentity.test(text(d.runId)) ? d.runId : null, child: identity.test(text(d.childId)) ? d.childId : null }
  if (type === "tool-workflow/agent-end") return { run: runIdentity.test(text(d.runId)) ? d.runId : null, outcome: small(d.outcome) }
  if (type === "tool-workflow/run-end") return { run: runIdentity.test(text(d.runId)) ? d.runId : null, stop: small(d.stopReason) }
  if (type === "compaction/start" || type === "compaction/prune") return {}
  if (type === "compaction/summary") {
    const u = d.usage ?? {}
    return { shadowed: big(d.shadowedTokenCount), out: big(u.outputTokens ?? u.output_tokens ?? u.output) }
  }
  if (type === "compaction/end") {
    const found = /\\((\\d+) estimated framed tokens >= (\\d+)\\)/.exec(text(d.error))
    return { failed: typeof d.error === "string" && d.error.length > 0, est_summary: found ? big(Number(found[1])) : null, est_shadowed: found ? big(Number(found[2])) : null }
  }
  if (type === "llm/retry") {
    const f = d.failure ?? {}
    return { retry: count(d.retry), code: small(f.code), status: count(f.status) }
  }
  if (type === "assistant/attempt") {
    const finish = (Array.isArray(d.stream) ? d.stream : []).map(x => x?.reason ?? x?.finishReason ?? x).find(x => x?.kind === "error")
    if (!finish) return null
    return { code: small(finish.failure?.code), status: count(finish.failure?.status) }
  }
  return null
}

const events = new Set([...phases, "tool/call", "tool/result", "subagent/catalog", "subagent/descriptor", "tool-workflow/run-start",
  "tool-workflow/agent-start", "tool-workflow/agent-end", "tool-workflow/run-end", "compaction/start", "compaction/summary",
  "compaction/end", "compaction/prune", "llm/retry", "assistant/attempt"])

// SPEC-081 amendment 12, part 3: the full rows of the transcript, printed only when the bundle holds `transcript.on`.
const armedTypes = new Set(["turn/start", "turn/end", "step/start", "step/end", "assistant/message", "tool/call", "tool/result",
  "subagent/catalog", "subagent/descriptor", "tool-workflow/run-start", "tool-workflow/agent-start", "tool-workflow/agent-end",
  "tool-workflow/run-end", "compaction/start", "compaction/summary", "compaction/end", "compaction/prune", "llm/retry"])
const LINE_LIMIT = 524288
const DEPTH_LIMIT = 32

function cut(value, limit) {
  let used = 0
  let index = 0
  while (index < value.length) {
    const code = value.codePointAt(index)
    const size = code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4
    if (used + size > limit) return [value.slice(0, index), true]
    used += size
    index += code >= 0x10000 ? 2 : 1
  }
  return [value, false]
}

function bound(value, limit, depth, flag) {
  if (typeof value === "string") {
    const [out, was] = cut(value, limit)
    if (was) flag.on = true
    return out
  }
  if (value === null || typeof value === "number" || typeof value === "boolean" || typeof value === "bigint") return value
  if (typeof value !== "object") return undefined
  if (depth >= DEPTH_LIMIT) {
    flag.on = true
    return "[truncated: depth]"
  }
  if (Array.isArray(value)) return value.map(item => bound(item, limit, depth + 1, flag) ?? null)
  const out = {}
  for (const [key, item] of Object.entries(value)) {
    const found = bound(item, limit, depth + 1, flag)
    if (found !== undefined) out[cut(key, limit)[0]] = found
  }
  return out
}

function transcriptLine(session, parent, type, data) {
  let source = data
  if (type === "assistant/message" && source !== null && typeof source === "object" && !Array.isArray(source)) {
    const { stream, ...rest } = source
    source = rest
  }
  for (const limit of [65536, 8192, 1024]) {
    const flag = { on: false }
    const row = { session, parent, event: type, data: bound(source, limit, 0, flag) }
    if (flag.on) row.truncated = true
    const line = JSON.stringify({ carrier_transcript: row })
    if (typeof line === "string" && bytes(line) <= LINE_LIMIT) return line
  }
  return JSON.stringify({ carrier_transcript: { session, parent, event: type, data: {}, truncated: true } })
}

export function apply(ctx) {
  ctx.on("session/event", (session, event) => {
    const { id, header } = session
    const parent = header?.parentSession ?? null
    if (!events.has(event.type)) return
    if (typeof id !== "string" || !identity.test(id) ||
        (parent !== null && (typeof parent !== "string" || !identity.test(parent)))) {
      if (event.type === "tool/call" || event.type === "tool/result") {
        process.stdout.write(JSON.stringify({ carrier_observe: { session: "-", parent: parent === null ? null : "-",
          event: event.type, ...shape(event.type, event.data, session) } }) + "\\n")
      }
      return
    }
    const selected = shape(event.type, event.data, session)
    if (selected === null) return
    process.stdout.write(JSON.stringify({ carrier_observe: { session: id, parent, event: event.type, ...selected } }) + "\\n")
  })
  let armed = false
  try { armed = existsSync("/work/inputs/transcript.on") } catch { armed = false }
  if (!armed) return
  ctx.on("session/event", (session, event) => {
    try {
      const { id, header } = session
      const parent = header?.parentSession ?? null
      if (typeof id !== "string" || !identity.test(id) || !armedTypes.has(event.type)) return
      if (parent !== null && (typeof parent !== "string" || !identity.test(parent))) return
      process.stdout.write(transcriptLine(id, parent, event.type, event.data) + "\\n")
    } catch {}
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
_EXPORT = """\
import base64
from hashlib import sha256
import json
import os
import re
import stat

limit = __LIMIT__
view_limit = __VIEW_LIMIT__
parts_max = 8


def refuse(check):
    print(json.dumps({"carrier_export_refused": check}))
    raise SystemExit(0)


def unique(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError("duplicate")
        out[key] = value
    return out


def read_regular(name, scratch, limit, missing, not_regular):
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=scratch)
    except FileNotFoundError:
        refuse(missing)
    except OSError:
        refuse(not_regular)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            refuse(not_regular)
        with os.fdopen(fd, "rb", closefd=False) as source:
            return source.read(limit + 1)
    finally:
        os.close(fd)


def merge(parts):
    merged = {}
    for number, data in enumerate(parts, 1):
        try:
            part = json.loads(data, object_pairs_hook=unique, parse_constant=lambda value: 1 / 0)
        except (ValueError, ArithmeticError, RecursionError):
            refuse("parts_invalid")
        if not isinstance(part, dict):
            refuse("parts_invalid")
        for key, value in part.items():
            if key in ("fields", "support"):
                if not isinstance(value, dict):
                    refuse("parts_invalid")
                into = merged.setdefault(key, {})
                for name, item in value.items():
                    if name not in into:
                        into[name] = item
                    elif key == "fields" and isinstance(item, list) and isinstance(into[name], list):
                        into[name] = into[name] + item
                    else:
                        refuse("parts_conflict")
            elif key in merged:
                refuse("parts_conflict")
            else:
                merged[key] = value
    return json.dumps(merged, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


try:
    scratch = os.open("/work/scratch", os.O_DIRECTORY | os.O_NOFOLLOW)
    names = os.listdir(scratch)
    numbers = []
    for name in names:
        found = re.fullmatch(r"assembly\\.part([0-9]+)\\.json", name)
        if found:
            numbers.append(int(found[1]))
    if numbers and "assembly.json" in names:
        refuse("assembly_and_parts")
    if len(numbers) > parts_max:
        refuse("parts_too_many")
    if numbers and sorted(numbers) != list(range(1, len(numbers) + 1)):
        refuse("parts_gap")
    if numbers:
        pieces = []
        for number in range(1, len(numbers) + 1):
            data = read_regular("assembly.part%d.json" % number, scratch, limit, "parts_gap", "parts_invalid")
            if len(data) > limit:
                refuse("assembly_too_large")
            pieces.append(data)
        data = merge(pieces)
    else:
        data = read_regular("assembly.json", scratch, limit, "assembly_missing", "assembly_not_regular")
    if len(data) > limit:
        refuse("assembly_too_large")
    if not data:
        refuse("assembly_empty")
    try:
        with open("/work/inputs/SOURCE", "rb") as view:
            source = view.read(view_limit + 1)
        if len(source) > view_limit:
            raise OSError("size")
    except OSError:
        refuse("input_attestation")
    print(json.dumps({"carrier_proposal": base64.b64encode(data).decode("ascii"),
                      "view_sha256": sha256(source).hexdigest(), "view_bytes": len(source),
                      "parts": len(numbers)}))
except SystemExit:
    raise
except Exception:
    print(json.dumps({"carrier_export_refused": "input_attestation"}))
""".replace("__LIMIT__", str(MAX_PROPOSAL_BYTES))
PASSES_EXPORT = _EXPORT.replace("__VIEW_LIMIT__", str(PASSES_VIEW_MAX_BYTES))
WORKER = """\
set -eu
mkdir -m 700 /work/dsh /work/scratch /work/home
python3 /work/inputs/bridge.py &
bridge=$!
trap 'kill "$bridge" 2>/dev/null || true' EXIT
for i in 1 2 3 4 5 6 7 8 9 10; do
    test ! -f /work/bridge-ready || break
    sleep .1
done
test -f /work/bridge-ready
status=0
timeout -k 5 "$KOS_WORKER_SECONDS" dsh --profile headless --patch /work/inputs/overlay.yml --json \
    --permission-mode workspace-write --approval-policy never - || status=$?
# A stopped agent can leave half a row: the export's row must not be glued to it.
test "$status" = 0 || echo
python3 /work/inputs/export.py 2>/dev/null || true
exit "$status"
"""


def _seconds(deadline):
    return max(0., deadline - time.monotonic())


def _guard(deadline, cancelled, event):
    if cancelled is not None and cancelled():
        event("harness_stop", reason="cancelled")
        raise RuntimeError("harness_cancelled")
    if _seconds(deadline) <= 0:
        event("harness_stop", reason="timeout")
        raise RuntimeError("harness_timeout")


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def _number(value, ceiling):
    return value if type(value) in (int, float) and 0 <= value <= ceiling else None


def _int(value, ceiling):
    return value if type(value) is int and 0 <= value <= ceiling else None


def _safe_id(value, pattern):
    return value if isinstance(value, str) and re.fullmatch(pattern, value) else None


def _session_id(value):
    return _safe_id(value, r"session-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def _child_id(value):
    return _safe_id(value, r"(?:main-)?(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}")


def _strict_object(raw):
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


EXPORT_CHECKS = {"assembly_missing", "assembly_not_regular", "assembly_empty", "assembly_too_large",
                 "assembly_and_parts", "parts_gap", "parts_too_many", "parts_conflict", "parts_invalid",
                 "input_attestation"}


class _ProposalFault(Exception):
    """A proposal line the host cannot take: the stable check that failed, and its size when it was read."""

    def __init__(self, check, size=None):
        super().__init__(check)
        self.check = check
        self.size = size


def _proposal_object(encoded):
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, TypeError):
        raise _ProposalFault("base64") from None
    if not 0 < len(raw) <= MAX_PROPOSAL_BYTES:
        raise _ProposalFault("size", len(raw))

    def unique(rows):
        fields = {}
        for key, value in rows:
            if key in fields:
                raise _ProposalFault("json_duplicate_key", len(raw))
            fields[key] = value
        return fields

    def constant(value):
        raise _ProposalFault("json_constant", len(raw))

    try:
        decoded = json.loads(raw, object_pairs_hook=unique, parse_constant=constant)
    except (ValueError, TypeError, RecursionError):
        raise _ProposalFault("json_invalid", len(raw)) from None
    if not isinstance(decoded, dict):
        raise _ProposalFault("json_not_object", len(raw))
    return decoded, len(raw)


def _usd(value):
    return "-" if value is None else f"{value:.6f}"


_PROVIDER_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
_PROVIDER_REASONS = ("preflight", "budget", "requests", "timeout", "transport", "http_status", "stream_invalid",
                     "stream_cut", "provider_refused", "rate_limited", "provider_allowance", "key_refused",
                     "context_length_exceeded", "unknown")
_PROVIDER_FIELDS = {
    "provider_requested": (),
    "provider_dispatched": ("attempt_id", "attempt_kind", "parent_attempt_id"),
    "provider_finished": ("attempt_id", "provider_outcome", "provider_reason", "http_status"),
    "provider_closed": ("dispatch_count", "provider_outcome", "provider_reason", "winner_id"),
}


def _relay_provider(row, event, role):
    """Only the broker pipe is trusted for these events. Never forward an arbitrary row."""
    name = row["event"]
    allowed = _PROVIDER_FIELDS[name]
    if row.keys() - {"event", "request_id", *allowed}:
        return
    if name == "provider_dispatched":
        if not {"attempt_id", "attempt_kind"} <= row.keys():
            return
        if (row["attempt_kind"] == "retry") != ("parent_attempt_id" in row):
            return
    if name in ("provider_finished", "provider_closed"):
        if "provider_outcome" not in row or ("provider_reason" in row) == (row["provider_outcome"] == "ok"):
            return
        if name == "provider_finished" and "attempt_id" not in row:
            return
        if name == "provider_closed" and (
                "dispatch_count" not in row or ("winner_id" in row) != (row["provider_outcome"] == "ok")):
            return
    facts = {key: value for key, value in row.items() if key != "event"}
    for key, value in facts.items():
        if key.endswith("_id") and not _safe_id(value, _PROVIDER_ID):
            return
        if key == "provider_outcome" and value not in ("ok", "refused", "failed", "timeout", "cut", "unknown"):
            return
        if key == "provider_reason" and value not in _PROVIDER_REASONS:
            return
        if key == "dispatch_count" and _int(value, 2) is None:
            return
        if key == "http_status" and (_int(value, 599) or 0) < 100:
            return
        if key == "attempt_kind" and value not in ("initial", "retry"):
            return
    try:
        event(name, role=role, provider_stage="enrich", **facts)
    except Exception:
        pass  # Evidence loss does not change the budget or trigger a replay.


class _PilotBudget:
    def __init__(self, limit, margin=None, max_requests=MAX_GENERATION_REQUESTS, max_bytes=MAX_BYTES):
        self.limit = limit
        self.margin = margin          # None: today's route; else the passes route's uncertain-drain margin (SPEC-095, part 8)
        # The pass's request count and request size bounds (SPEC-095 amendment of 2026-12-09, B1): a row beyond them is read as
        # absent. The defaults are the checked route's, so that route's meter is unchanged.
        self.max_requests = max_requests
        self.max_bytes = max_bytes
        self.latched = None             # the first permanent `provider_refused`, `provider_allowance` or `key_refused` row's reason
        self.last_refusal = None        # (reason, permanent) of the latest refusal row: the one that ended the pass, if it was refused
        self.requests = {}
        self.outcomes = {}
        self.uncertain = False
        self.largest = 0
        self.reservation = 0.        # the reservations of every request, as made
        self.refused = {"permanent": 0, "transient": 0}
        self.input = self.cached = 0

    @property
    def budget_permanent(self):
        """C1: whether the refusal that ended the pass was the broker's permanent `budget`; a temporary one never counts, and a
        permanent one that a later refusal of another kind or a temporary `budget` followed does not either."""
        return self.last_refusal == ("budget", True)

    def charge(self):
        charge = sum(self.outcomes.get(req, upper) for req, upper in self.requests.items())
        if not self.uncertain:
            return charge
        if self.margin is None:
            return max(self.limit, charge)
        # The passes route's limit may be the rest of the ceiling: an uncertain drain books what the host saw reserved, plus a margin.
        return max(charge, min(self.limit, self.reservation + self.margin))

    def settled(self):
        return sum(self.outcomes.values())

    def inflight(self):
        return sum(upper for req, upper in self.requests.items() if req not in self.outcomes)

    def measures(self):
        total = self.input + self.cached
        return {"largest_request_bytes": self.largest, "requests_refused_permanent": self.refused["permanent"],
                "requests_refused_transient": self.refused["transient"], "settled_usd": _usd(self.settled()),
                "reserved_usd": _usd(self.reservation),
                "cached_share": _usd(self.cached / total) if total else "-"}

    def receive(self, row, event, role):
        kind = row.get("event")
        request_id = _safe_id(row.get("request_id"), _PROVIDER_ID)
        if isinstance(kind, str) and kind in _PROVIDER_FIELDS:
            if request_id:
                _relay_provider(row, event, role)
            return None
        link = {"request_id": request_id} if request_id else {}
        request = _int(row.get("request"), self.max_requests)
        charge = _number(row.get("charged_upper_usd"), 10)
        reserved = _number(row.get("reserved_usd"), 10)
        if kind == "request" and request is not None and charge is not None:
            self.requests[request] = charge
            size = _int(row.get("request_bytes"), self.max_bytes)
            self.largest = max(self.largest, size or 0)
            self.reservation += charge
            event("harness_model_request", role=role, **link, request=request, charged_upper_usd=_usd(charge),
                  request_bytes=size, max_tokens=_int(row.get("max_tokens"), 100000),
                  basis=row.get("basis") if row.get("basis") in ("listed", "ceiling") else None)
        if kind == "outcome" and request in self.requests and charge is not None:
            self.outcomes[request] = charge
            provider = row.get("provider")
            uncached, cached = _int(row.get("input_tokens"), 2_000_000), _int(row.get("cached_tokens"), 2_000_000)
            self.input += uncached or 0
            self.cached += cached or 0
            event("harness_model_outcome", role=role, **link, request=request, charged_upper_usd=_usd(charge),
                  reserved_usd=_usd(reserved),
                  status=_int(row.get("status"), 599), cost_usd=_usd(_number(row.get("cost_usd"), 10)),
                  allowance_usd=_usd(_number(row.get("allowance_usd"), 10)),
                  provider=provider if provider in ("wafer", "deepinfra") else None,
                  input_tokens=uncached, cached_tokens=cached,
                  total_input_tokens=_int(row.get("total_input_tokens"), 4_000_000),
                  output_tokens=_int(row.get("output_tokens"), 2_000_000),
                  max_tokens=_int(row.get("max_tokens"), 100000), output_capped=row.get("output_capped") is True)
        if kind == "reservation_short" and role == "generation":
            event("harness_reservation_short", role=role, **link, request=request,
                  cost_usd=_usd(_number(row.get("cost_usd"), 10)), reserved_usd=_usd(reserved))
        if kind == "listed_prices_refused":
            event("harness_listed_prices_refused", role=role)
        if kind in ("denied", "error"):
            reason = row.get("reason")
            if reason == "provider_allowance_signal":
                # The first exhaustion signal is logged and decides nothing: a resend that succeeds leaves the attempt as it was (E4 (a')).
                event("harness_model_refused", role=role, **link, reason=reason, permanent=False, status=_int(row.get("status"), 599),
                      cause=self._cause(row), settled_usd=_usd(self.settled()), inflight_usd=_usd(self.inflight()))
                return None
            if reason in ("budget", "content", "hosted_tool", "input", "key", "messages", "model",
                          "path", "provider", "requests", "review_incomplete", "review_shape", "shape",
                          "size", "timeout", "tools", "transport", "upstream", "upstream_stream", "context_length_exceeded",
                          "provider_refused", "provider_allowance", "rate_limited", "key_refused", "upstream_silent"):
                permanent = row.get("permanent") is True
                if reason in LATCHED_CAUSES and permanent and self.latched is None:
                    self.latched = reason
                self.last_refusal = (reason, permanent)
                if reason in ("budget", "requests", "tools"):
                    self.refused["permanent" if permanent else "transient"] += 1
                more = {"cause": self._cause(row)} if reason in ("provider_refused", "provider_allowance", "rate_limited",
                                                                 "key_refused") else {}
                event("harness_model_refused", role=role, **link, reason=reason, permanent=permanent,
                      status=_int(row.get("status"), 599), settled_usd=_usd(self.settled()),
                      inflight_usd=_usd(self.inflight()), **more)
                return reason
        return None

    @staticmethod
    def _cause(row):
        """The broker's bounded error code of a refusal, `-` when it gave none or one outside the form."""
        cause = row.get("cause")
        return cause if isinstance(cause, str) and cause in CAUSES else "-"


def _utc_day():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def configure_count(instance, say):
    """Keep the day's count of this service in its instance folder. `say(importance, block, **facts)` writes a line of the log."""
    global PILOT_COUNT, PILOT_DAY
    PILOT_COUNT, PILOT_DAY = (Path(instance) / COUNT_FILE, say), None


def _start_day(configured):
    """Under `owner` and the lock: the UTC day, and at its first use in this process what the disk says was spent on it. A count that
    cannot be read is taken as the whole limit of now, if it was written today: a higher limit still gives the difference, and the next
    day starts clean. A missing one is nothing spent."""
    global PILOT_CHARGED, PILOT_DAY, PILOT_DEAREST
    day = _utc_day()
    if day == PILOT_DAY:
        return day
    PILOT_DAY, PILOT_CHARGED, PILOT_DEAREST = day, 0., 0.
    if PILOT_COUNT is None:
        return day
    path, say = PILOT_COUNT
    outcome = "new_day"
    try:
        kept = json.loads(path.read_text())
        written, charged, dearest = kept["day"], kept["charged_usd"], kept["dearest_usd"]
        if not isinstance(written, str) or None in (_number(charged, float("inf")), _number(dearest, float("inf"))):
            raise ValueError
        if written == day:
            outcome, PILOT_CHARGED, PILOT_DEAREST = "kept", charged, dearest
    except FileNotFoundError:
        outcome = "missing"
    except (OSError, ValueError, KeyError, TypeError):
        outcome = "damaged"
        if _touched(path) in (day, None):
            PILOT_CHARGED = configured
            _write_count()
    say(9, "SPENDING_COUNT_STARTED", outcome=outcome, cost_usd=f"{PILOT_CHARGED:.6f}")
    return day


def _touched(path):
    """The UTC day the file was last written, or None when nobody can say."""
    try:
        return datetime.datetime.fromtimestamp(path.stat().st_mtime, datetime.timezone.utc).date().isoformat()
    except (OSError, ValueError):
        return None


def _write_count():
    """Under the lock: whether the count is on the disk, or needs not to be."""
    if PILOT_COUNT is None:
        return True
    path, say = PILOT_COUNT
    try:
        temporary = path.with_name(path.name + ".tmp")
        with temporary.open("w") as file:
            json.dump({"day": PILOT_DAY, "charged_usd": PILOT_CHARGED, "dearest_usd": PILOT_DEAREST}, file)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)
    except OSError as error:
        say(10, "SPENDING_COUNT_NOT_WRITTEN", error_class=type(error).__name__)
        return False
    return True


def ceiling_left(free=False):
    """What remains of the process or UTC-day ceiling `MEMORY_OS_DSH_PILOT_CAP_USD`, in dollars (SPEC-095, part 8): the cap, less
    what is charged, less a cent so that a limit of exactly the remainder never fails `_reserve`'s check by rounding; floored at 0.
    It parses the cap as `_reserve` does and applies the UTC-day reset under the `owner` profile. A missing or invalid cap
    raises `harness_budget_config`. A `free` recipient, a model on this computer, has the whole cap: it spends nothing, and what the page
    model or an earlier paid description spent does not hold it up. What is held for the descriptions of other files is not left."""
    cap = os.environ.get(PILOT_CAP_ENV)
    if cap is None or len(cap) > 64 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", cap):
        raise RuntimeError("harness_budget_config")
    configured = Decimal(cap)
    if not configured > 0:
        raise RuntimeError("harness_budget_config")
    with PILOT_LOCK:
        if os.environ.get(PROFILE_ENV) == "owner":
            _start_day(float(configured))
        return max(0., round(float(configured) - (0. if free else PILOT_CHARGED + sum(PILOT_HELD.values())) - .01, 6))


@contextmanager
def _reserve(limit, margin=None, *, free=False, **bounds):
    global PILOT_CHARGED
    cap = os.environ.get(PILOT_CAP_ENV)
    owner = os.environ.get(PROFILE_ENV) == "owner"
    if cap is None:
        if owner:
            raise RuntimeError("harness_budget_config")
        yield _PilotBudget(limit, margin, **bounds)
        return
    if len(cap) > 64 or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)", cap):
        raise RuntimeError("harness_budget_config")
    configured = Decimal(cap)
    if not configured > 0:
        raise RuntimeError("harness_budget_config")
    if free:
        yield _PilotBudget(limit, margin, **bounds)      # as `ceiling_left`: nothing to hold and nothing to book
        return
    day = None
    with PILOT_LOCK:
        if owner:
            # The total is the UTC day's: the first reservation of a new day starts from zero (amendment 11, part 5).
            day = _start_day(float(configured))
        if PILOT_CHARGED + sum(PILOT_HELD.values()) + limit > float(configured):
            raise RuntimeError("harness_budget")
        PILOT_CHARGED += limit
        if owner and not _write_count():
            PILOT_CHARGED -= limit
            raise RuntimeError("harness_budget")      # what is not written down could be spent again after a restart
    budget = _PilotBudget(limit, margin, **bounds)
    try:
        yield budget
    finally:
        with PILOT_LOCK:
            # A settlement of a day that has passed is dropped; it never touches the new day's total.
            if not owner or day == PILOT_DAY:
                PILOT_CHARGED += budget.charge() - limit
                if owner:
                    _write_count()


CHILD_PHASES = {"turn/start": "child_started", "turn/end": "child_ended", "step/start": "child_step_start",
                "step/end": "child_step_end", "tool/call": "child_tool_call", "tool/result": "child_tool_result"}
OBSERVED = {*CHILD_PHASES, "subagent/catalog", "subagent/descriptor", "tool-workflow/run-start",
            "tool-workflow/agent-start", "tool-workflow/agent-end", "tool-workflow/run-end", "compaction/start",
            "compaction/summary", "compaction/end", "compaction/prune", "llm/retry", "assistant/attempt"}
READ_TARGETS = re.compile(r"SOURCE|INDEX\.md|other|w\d{2,3}")
MAX_TALLY = 100_000_000


def _tally(values):
    """`name:count,name:count` of a counter, in name order; empty when nothing was counted."""
    return ",".join(f"{name}:{count}" for name, count in sorted(values.items()) if count) or "-"


class Observed:
    """What the observer saw, as counts: never an argument, a result or a summary."""

    def __init__(self):
        self.step_starts = {"lead": 0, "child": 0}
        self.trace = Correlation()
        self.reads = {}
        self.spilled = 0
        self.spill_forms = {}
        self.children = {"spawn": set(), "fork": set(), "workflow": set()}
        self.modes = {}
        self.compactions = {"done": 0, "failed": 0, "summaries": 0}
        self.prunes = 0
        self.retries = 0
        self.failed_attempts = 0
        self.errors = 0

    def add(self, session, parent, event, row):
        who = "lead" if parent is None else "child"
        if event == "step/start":
            self.step_starts[who] += 1
        elif event == "tool/call":
            tool = tool_name(row.get("tool"))
            if tool == "read":
                target = row.get("target") if isinstance(row.get("target"), str) and READ_TARGETS.fullmatch(row["target"]) else "other"
                key = target + ("+range" if row.get("ranged") is True else "")
                # Reserve a bucket for further targets within the relay's 64-entry tally.
                if key not in self.reads and len(self.reads) >= 63:
                    key = "other"
                self.reads[key] = self.reads.get(key, 0) + 1
        elif event == "tool/result":
            if row.get("spilled") is True:
                self.spilled += 1
                form = row.get("spill_via") if row.get("spill_via") in ("footer", "field") else "footer"
                self.spill_forms[form] = self.spill_forms.get(form, 0) + 1
            self.errors += row.get("error") is True
        elif event == "subagent/descriptor":
            self.modes[session] = row.get("mode")
        elif event == "subagent/catalog":
            child = _child_id(row.get("child"))
            if child is not None:
                self.children["spawn"].add(child)
        elif event == "tool-workflow/agent-start":
            child = _child_id(row.get("child"))
            if child is not None:
                self.children["workflow"].add(child)
        elif event == "compaction/summary":
            self.compactions["summaries"] += 1
        elif event == "compaction/end":
            self.compactions["failed" if row.get("failed") is True else "done"] += 1
        elif event == "compaction/prune":
            self.prunes += 1
        elif event == "llm/retry":
            self.retries += 1
        elif event == "assistant/attempt":
            self.failed_attempts += 1

    def measures(self):
        forked = {child for child in self.children["spawn"] if self.modes.get(child) == "fork"}
        return {
            "requests_lead": self.step_starts["lead"], "requests_child": self.step_starts["child"],
            "requests_compaction": self.compactions["summaries"],
            "tool_calls_lead": _tally(self.trace.inventory.tools["lead"]), "tool_calls_child": _tally(self.trace.inventory.tools["child"]),
            "read_calls": _tally(self.reads), **self.trace.totals(),
            "results_spilled": self.spilled, "spill_detected_by": _tally(self.spill_forms), "tool_errors": self.errors,
            "fanout_subagent": len(self.children["spawn"] - forked), "fanout_subagent_fork": len(forked),
            "fanout_workflow_agents": len(self.children["workflow"]),
            "compactions_done": self.compactions["done"], "compactions_failed": self.compactions["failed"],
            "prunes": self.prunes, "retries": self.retries, "failed_attempts": self.failed_attempts,
        }


class _Progress:
    def __init__(self, event, max_steps=MAX_PILOT_STEPS):
        self.emit = event
        self.max_steps = max_steps      # the progress limit: today's 1,000, or the passes route's (R7)
        self.session = None
        self.finals = 0
        self.final = None
        self.steps = 0
        self.calls = 0
        self.results = 0
        self.delegations = 0
        self.children = set()
        self.child_events = 0
        self.proposal = None
        self.invalid = None
        self.proposal_bytes = None
        self.export_count = 0
        self.parts = 0
        self.view_identity = None
        self.seen = Observed()
        self.trace = self.seen.trace
        self.ordinal = 0
        self.parents = self.trace.inventory.parents
        self.rejected = 0
        self.root_conflict = False

    def _emit(self, **fields):
        self.ordinal += 1
        progress = dict(session_id=self.session or "-", steps=self.steps, ordinal=self.ordinal,
                        tool_calls=self.calls, tool_results=self.results, delegations=self.delegations, **fields)
        self.trace.inventory.accept(progress)
        self.emit("harness_progress", **progress)

    def _tool(self, row, session, phase, **fields):
        handle, gap = self.trace.identify(session, row)
        if phase.endswith("result"):
            status = row.get("status")
            fields["status"] = status if status in ("completed", "failed", "cancelled", "error", "interrupted") else "unknown"
        else:
            fields["tool_name"] = tool_name(row.get("tool"))
        self._emit(phase=phase, call_id=handle, identity_gap=gap, **fields)

    def _lead(self, row):
        if not self.session or self.root_conflict:
            return None
        return self.session if row.get("sessionId", self.session) in (self.session, "main-" + self.session) else None

    def receive(self, row):
        kind = row.get("type")
        if kind == "session":
            session = _session_id(row.get("sessionId"))
            if self.session is None and session is not None:
                self.session = session
                self._emit(phase="session")
            elif session != self.session or session is None:
                self.root_conflict = True
                self.trace.lineage_gaps += 1
        elif kind == "status" and row.get("phase") == "step_start":
            self.steps += 1
            if self.steps > self.max_steps:
                raise RuntimeError("harness_progress_limit")
            self._emit(phase="step_start", step=_int(row.get("step"), self.max_steps))
        elif kind == "tool_call":
            self.calls += 1
            if self.calls > self.max_steps:
                raise RuntimeError("harness_progress_limit")
            delegated = row.get("tool") in ("subagent", "subagent_fork")
            self.delegations += delegated
            self._tool(row, self._lead(row), "delegation" if delegated else "tool_call")
        elif kind == "tool_result":
            self.results += 1
            if self.results > self.max_steps:
                raise RuntimeError("harness_progress_limit")
            self._tool(row, self._lead(row), "tool_result")
        elif kind == "final":
            self.finals += 1
            reason = row.get("reason")
            self.final = None
            if _session_id(row.get("sessionId")) == self.session and isinstance(reason, dict):
                self.final = "completed" if reason.get("kind") == "completed" else "failed"
            self._emit(phase="final", status=self.final or "malformed")
        elif isinstance(row.get("carrier_child"), dict):
            self.receive_child(row["carrier_child"])
        elif isinstance(row.get("carrier_observe"), dict):
            self.observe(row["carrier_observe"])
        elif "carrier_export_refused" in row:
            self.export_count += 1
            check = row["carrier_export_refused"]
            self.invalid = check if check in EXPORT_CHECKS else "export_missing"
        elif "carrier_proposal" in row:
            self.export_count += 1
            try:
                self.proposal, self.proposal_bytes = _proposal_object(row["carrier_proposal"])
                self.view_identity = row.get("view_sha256"), row.get("view_bytes")
                self.parts = row.get("parts") or 0
            except _ProposalFault as fault:
                self.proposal, self.invalid, self.proposal_bytes = None, fault.check, fault.size

    def observe(self, row):
        """One observer line: counted for the attempt's measurements, and the old child phases still reported."""
        session = _child_id(row.get("session"))
        parent = row.get("parent")
        event = row.get("event")
        if not isinstance(event, str) or event not in OBSERVED:
            return
        if session is not None and (parent is None or _child_id(parent)):
            self.seen.add(session, parent, event, row)
        if parent is not None and event in CHILD_PHASES:
            self.receive_child({**row, "id": session, "phase": event, "callId": row.get("call")})
        elif event in ("tool/call", "tool/result"):
            root = self.session if self.session and session in (self.session, "main-" + self.session) else None
            self.trace.observe(root, event, {**row, "callId": row.get("call")})

    def receive_child(self, row):
        child = _child_id(row.get("id"))
        parent = _child_id(row.get("parent"))
        phase = row.get("phase")
        if not isinstance(phase, str) or phase not in CHILD_PHASES:
            return
        if self.session and parent == "main-" + self.session:
            parent = self.session
        valid = (self.session is not None and not self.root_conflict and child is not None and parent is not None
                 and not child.startswith("main-") and child not in (parent, self.session)
                 and (parent == self.session or parent in self.children)
                 and self.parents.get(child, parent) == parent)
        if valid and phase == "turn/start":
            self.children.add(child)
        valid = valid and child in self.children
        if not valid:
            self.trace.lineage_gaps += 1
            self.rejected += 1
            if child in self.parents and parent != self.parents[child] and child not in self.trace.inventory.conflicts:
                self._emit(phase="child_conflict", child_id=child, parent_session_id=parent or "-")
            if phase not in ("tool/call", "tool/result") or self.rejected > self.max_steps:
                return
        else:
            self.child_events += 1
            if self.child_events > self.max_steps:
                raise RuntimeError("harness_progress_limit")
        fields = dict(child_id=child or "-", parent_session_id=parent or "-",
                      turn=_int(row.get("turn"), self.max_steps), step=_int(row.get("step"), self.max_steps))
        if phase in ("tool/call", "tool/result"):
            if valid:
                self.trace.observe(child, phase, row)
            self._tool(row, child if valid else None, CHILD_PHASES[phase], **fields)
            return
        status = row.get("status")
        self._emit(phase=CHILD_PHASES[phase], **fields, call_id=None,
                   status=status if status in ("completed", "failed", "cancelled", "error", "interrupted") else None)

    def stopped(self):
        """The proposal of a draft the host stopped by its time, or the check that says why there is none. The agent's status, a
        missing `final` row and parts are no fault here, except that parts of a stopped draft are not taken."""
        check = ("export_missing" if self.export_count == 0 else "export_repeated" if self.export_count > 1
                 else self.invalid or ("parts" if self.parts else None) or (None if self.proposal is not None else "json_invalid"))
        return (None, check) if check else (self.proposal, None)

    def finish(self, returncode):
        if returncode != 0:
            raise RuntimeError("harness_worker_exit")
        if self.finals != 1 or self.session is None or self.final is None:
            raise RuntimeError("harness_terminal_missing")
        if self.final != "completed":
            raise RuntimeError("harness_worker_failed")
        check = ("export_missing" if self.export_count == 0 else "export_repeated" if self.export_count > 1
                 else self.invalid or (None if self.proposal is not None else "json_invalid"))
        if check is not None:
            # Name the failing check before the attempt ends: the cause was invisible in wave B.
            self.emit("harness_proposal_invalid", check=check, proposal_bytes=self.proposal_bytes,
                      steps=self.steps, final_status=self.final)
            raise RuntimeError("harness_proposal_invalid")
        return self.proposal


class _Pipe:
    def __init__(self, docker, args, payload, hold_stdin=False):
        # `hold_stdin` (SPEC-109, C1): the payload is written and the pipe stays open until `close`, so that the child's end of
        # file is this process's end: the broker stops serving when it sees it.
        self.hold_stdin = hold_stdin
        try:
            self.process = subprocess.Popen(
                [docker, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, start_new_session=True, env=_docker_env(),
            )
        except OSError:
            raise RuntimeError("harness_runtime_unavailable") from None
        self.payload = memoryview(payload)
        self.pending = bytearray()
        self.eof = False
        os.set_blocking(self.process.stdin.fileno(), False)
        os.set_blocking(self.process.stdout.fileno(), False)
        if not self.payload and not hold_stdin:
            self.process.stdin.close()

    @property
    def done(self):
        return self.eof and self.process.poll() is not None

    def rows(self, wait=.15):
        readers = [] if self.eof else [self.process.stdout]
        writers = [] if self.process.stdin.closed or not self.payload else [self.process.stdin]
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
        self.pending.extend(block)
        rows = self.pending.split(b"\n")
        self.pending = rows.pop()
        if self.eof and self.pending:
            rows.append(self.pending)
            self.pending = bytearray()
        if len(self.pending) > MAX_LINE or any(len(row) > MAX_LINE for row in rows):
            raise RuntimeError("harness_output_limit")
        parsed = []
        for line in rows:
            try:
                parsed.append(_strict_object(line))
            except (ValueError, TypeError, RecursionError):
                continue
        return parsed

    def close(self):
        refused = None
        try:
            if self.process.poll() is None:
                os.killpg(self.process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except PermissionError as error:
            # T-142: macOS refuses a signal (EPERM) to a group whose only member is exiting or exited and not yet reaped, as
            # the `docker` client is just after its container is removed. That refusal replaced the attempt's own stop, such
            # as its timeout. The wait below reaps such a child; one still running after it is a real fault.
            refused = error
        try:
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                if refused is None:
                    raise
                raise refused from None
        finally:
            self.process.stdin.close()
            self.process.stdout.close()


def _docker():
    command = shutil.which("docker")
    if not command or SANDBOX_ENDPOINT is None:
        raise RuntimeError("harness_runtime_unavailable")
    return command


def _docker_env():
    """The environment of every `docker` child: the process's, without `DOCKER_CONTEXT`, pinned to the verified endpoint
    `E` by `DOCKER_HOST`, which takes precedence over the configured context (amendment 11, part 4)."""
    env = {key: value for key, value in os.environ.items() if key != "DOCKER_CONTEXT"}
    if SANDBOX_ENDPOINT is not None:
        env["DOCKER_HOST"] = SANDBOX_ENDPOINT
    return env


class SandboxRefused(RuntimeError):
    """The container check refused; `check` is one of the fixed codes of `HARNESS_SANDBOX_CHECKED`."""

    def __init__(self, check):
        super().__init__(check)
        self.check = check


def _docker_call(command, args, env):
    try:
        result = subprocess.run([command, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SANDBOX_TIMEOUT,
                                env=env)
    except subprocess.TimeoutExpired:
        raise SandboxRefused("docker_timeout") from None
    except OSError:
        raise SandboxRefused("docker_unavailable") from None
    return result.returncode, result.stdout


def _verify_sandbox():
    """The three checks of amendment 11, part 4. Returns the endpoint `E`, or raises `SandboxRefused`."""
    command = shutil.which("docker")
    if not command:
        raise SandboxRefused("docker_missing")
    status, out = _docker_call(command, ["context", "inspect"], dict(os.environ))
    try:
        host = json.loads(out)[0]["Endpoints"]["docker"]["Host"]
    except (ValueError, TypeError, KeyError, IndexError):
        host = None
    if status != 0 or not isinstance(host, str) or not host.startswith("unix://"):
        raise SandboxRefused("context_not_local")
    declared = os.environ.get("DOCKER_HOST")
    if declared is not None and (not declared.startswith("unix://") or declared != host):
        raise SandboxRefused("context_not_local")
    env = {key: value for key, value in os.environ.items() if key != "DOCKER_CONTEXT"}
    env["DOCKER_HOST"] = host
    def run(args):
        done = subprocess.run([command, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SANDBOX_TIMEOUT, env=env)
        return done.returncode, done.stdout

    # Docker prints `[]` for an image it cannot inspect both when the daemon is out of reach and when the image is absent: the
    # daemon is asked itself (SPEC-324, Amendment 1, C1).
    state, out = container_runtime.image_state(run, IMAGE)
    if state == container_runtime.TIMEOUT:
        raise SandboxRefused("docker_timeout")
    if state == container_runtime.UNAVAILABLE:
        raise SandboxRefused("docker_unavailable")
    if state == container_runtime.MISSING:
        raise SandboxRefused("image_missing")
    try:
        image = json.loads(out)[0]
        same = (image["Id"], image["Os"], image["Architecture"]) == (IMAGE, "linux", "arm64")
    except (ValueError, TypeError, KeyError, IndexError):
        same = False
    if not same:
        raise SandboxRefused("image_mismatch")
    return host


def sandbox_checked(trace, layer="-"):
    """Check once a process that the pinned image runs on a local Docker, and keep the verified endpoint `E`
    (amendment 11, part 4). A refusal is not kept. No container is started and no source byte is involved."""
    global SANDBOX_ENDPOINT
    with SANDBOX_LOCK:
        if SANDBOX_ENDPOINT is not None:
            return SANDBOX_ENDPOINT
        try:
            SANDBOX_ENDPOINT = _verify_sandbox()
        except SandboxRefused as refusal:
            trace(8, "HARNESS_SANDBOX_CHECKED", outcome="refused", check=refusal.check, layer=layer)
            raise
        trace(8, "HARNESS_SANDBOX_CHECKED", outcome="verified", check="-", layer=layer)
        return SANDBOX_ENDPOINT


def sandbox_rechecked(trace, layer="-"):
    """A fresh look at Docker, for the dependency check: the answer is read first and only then replaces the kept endpoint `E`, so
    that a stale `verified` cannot hide an outage and a reader of `E` (the sweep of leftovers, a running start) never finds it cleared
    while the look is on its way. A refusal clears it and is not kept."""
    global SANDBOX_ENDPOINT
    with SANDBOX_LOCK:
        try:
            found = _verify_sandbox()
        except SandboxRefused as refusal:
            SANDBOX_ENDPOINT = None
            trace(8, "HARNESS_SANDBOX_CHECKED", outcome="refused", check=refusal.check, layer=layer)
            raise
        SANDBOX_ENDPOINT = found
        trace(8, "HARNESS_SANDBOX_CHECKED", outcome="verified", check="-", layer=layer)
        return found


def _cleanup(docker, args):
    try:
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=4, env=_docker_env())
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


def _run(docker, args, payload, deadline, cancelled, event, receive, *, container=None):
    _guard(deadline, cancelled, event)
    pipe = _Pipe(docker, args, payload)
    try:
        while not pipe.done:
            _guard(deadline, cancelled, event)
            for row in pipe.rows():
                receive(row)
        _guard(deadline, cancelled, event)
        return pipe.process.returncode
    finally:
        if container and not pipe.done:
            _remove_container(docker, container)
        pipe.close()


def _remove_container(docker, container):
    _cleanup(docker, ["kill", "--signal=TERM", container])
    _cleanup(docker, ["rm", "--force", container])


def _collect(docker, container, worker, broker, receive_broker, state, cancelled):
    """A draft stopped by its time: stops the agent, not the container, then reads the worker's rows until it ends, all within
    `COLLECT_SECONDS`. The worker script runs the exporter after the agent. Returns `ok`, `failed` or `cancelled`; a cancel is looked at
    before the stop command, after it and on every turn."""
    def stop():
        return cancelled is not None and cancelled()
    end = time.monotonic() + COLLECT_SECONDS
    if stop():
        return "cancelled"
    _cleanup(docker, ["exec", "--user", "1000:1000", container, "/bin/sh", "-c", STOP_AGENT])
    while not worker.done and time.monotonic() < end:
        if stop():
            return "cancelled"
        for row in broker.rows(wait=0):
            receive_broker(row)
        for row in worker.rows(wait=.1):
            state.receive(row)
    if not worker.done:
        return "failed"
    while not worker.eof:
        for row in worker.rows(wait=0):
            state.receive(row)
    return "ok"


def _drain_broker(pipe, receive):
    deadline = time.monotonic() + 1
    while not pipe.eof and time.monotonic() < deadline:
        for row in pipe.rows(wait=.05):
            receive(row)
    return pipe.eof


def _wait_broker(pipe, deadline, cancelled, event, receive):
    while not pipe.done:
        _guard(deadline, cancelled, event)
        ready = False
        for row in pipe.rows():
            receive(row)
            ready = ready or row.get("event") == "ready"
        if ready:
            return
    raise RuntimeError("harness_broker_unavailable")






def reduced(row):
    """A new object for a `carrier_proposal` row that holds only the proposal's byte count (amendment 12, part 4); any other row
    is returned as it is. The row itself is never edited."""
    if not isinstance(row, dict) or "carrier_proposal" not in row:
        return row
    value = row["carrier_proposal"]
    if isinstance(value, dict) and set(value) == {"bytes"}:
        return row
    try:
        size = len(base64.b64decode(value, validate=True))
    except (ValueError, TypeError):
        size = len(value) if isinstance(value, (str, bytes)) else len(json.dumps(value, default=str))
    return {**row, "carrier_proposal": {"bytes": size}}


def _hand(sink, source, row):
    """Give one row to the transcript sink: it never changes the row and never reaches the call."""
    if sink is None:
        return
    try:
        sink(source, reduced(row) if source == "worker" else row)
    except Exception:  # noqa: BLE001 - a transcript that fails leaves the call as it is
        pass


def _waits(text, seconds):
    """The bridge's or the overlay's text with the wait of `seconds` in place of the cloud's 45."""
    return text.replace(str(CLOUD_BRIDGE_SECONDS * 1000), str(seconds * 1000)).replace(str(CLOUD_BRIDGE_SECONDS), str(seconds))


def _archive(view, boundaries, previous=None, transcript=False, extra=None, long_overlay=False, passes_runtime=False, local=False):
    # SPEC-095, part 2: `boundaries` None leaves out BOUNDARIES.json, `extra` adds named files, and `long_overlay` gives the long
    # overlay without block files or an index.
    # The passes runtime (SPEC-095 amendment of 2026-12-09, part D) has its own overlay and its own export script, whose view
    # attestation bound is the converted note's.
    data = {"SOURCE": view, **({} if boundaries is None else {"BOUNDARIES.json": _json(boundaries)}),
            "bridge.py": (_waits(BRIDGE, LOCAL_BRIDGE_SECONDS) if local else BRIDGE).encode(),
            "overlay.yml": (_waits(PASSES_OVERLAY if passes_runtime else overlay(long_overlay), LOCAL_BRIDGE_SECONDS) if local
                            else PASSES_OVERLAY if passes_runtime else overlay(long_overlay)).encode(),
            "export.py": PASSES_EXPORT.encode(),
            "observe.mjs": OBSERVER.encode()}
    if previous is not None:
        # A text repair edits its previous proposal (SPEC-081 amendment 4, part 1); it counts toward the archive limits.
        data["PREVIOUS.json"] = previous
    for name, content in (extra or {}).items():
        data[name] = content
    if sum(map(len, data.values())) > (PASSES_ARCHIVE_MAX_BYTES if passes_runtime else MAX_BYTES):
        raise RuntimeError("harness_input_limit")
    if transcript:
        # Amendment 12, part 3: arms the observer; added after the size check, so it never makes an input refused.
        data["transcript.on"] = b""
    archive = BytesIO()
    with tarfile.open(fileobj=archive, mode="w") as files:
        for name, content in data.items():
            item = tarfile.TarInfo(name)
            item.size = len(content)
            item.mode = 0o444
            files.addfile(item, BytesIO(content))
    return archive.getvalue(), {name: len(content) for name, content in data.items()}


def _labels():
    """The `--label` arguments of SPEC-109, C2; none when the process has not configured them."""
    if LABELS is None:
        return []
    return ["--label", f"{INSTANCE_LABEL}={LABELS[0]}", "--label", f"{START_LABEL}={LABELS[1]}"]


def configure_labels(instance):
    """Set this process's labels from the resolved instance directory (its digest, never the path) and a new start value."""
    global LABELS
    LABELS = (sha256(str(Path(instance).resolve()).encode()).hexdigest()[:16], uuid.uuid4().hex[:16])
    return LABELS


def _listing(docker, args):
    """The `name<TAB>start label` rows of a `docker ... --format` listing, or None when the command failed."""
    try:
        result = subprocess.run([docker, *args], stdin=subprocess.DEVNULL, capture_output=True, timeout=SANDBOX_TIMEOUT,
                                env=_docker_env())
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    rows = []
    for line in result.stdout.decode("utf-8", "replace").splitlines():
        name, _, start = line.partition("\t")
        if name:
            rows.append((name.strip(), start.strip()))
    return rows


def sweep_leftovers(trace, layer="-"):
    """SPEC-109, C3: remove the containers, then the volumes, that carry this instance's label and another start's, left by a
    process that died without its cleanup. Never raises; logs `HARNESS_LEFTOVERS_SWEPT` once."""
    if LABELS is None:
        return None
    instance, start = LABELS
    counts = {"containers": 0, "volumes": 0, "failed": 0}

    def swept(reason):
        trace(8, "HARNESS_LEFTOVERS_SWEPT", containers=counts["containers"], volumes=counts["volumes"],
              failed=counts["failed"], reason=reason)
        return counts

    try:
        sandbox_checked(trace, layer)
        docker = _docker()
    except SandboxRefused as refusal:
        return swept(refusal.check)
    except RuntimeError:
        return swept("docker_unavailable")
    label = f"label={INSTANCE_LABEL}={instance}"
    form = "{{%s}}\t{{.Label \"%s\"}}"
    for kind, listing, remove in (
            ("containers", ["ps", "--all", "--filter", label, "--format", form % (".Names", START_LABEL)],
             lambda name: ["rm", "--force", name]),
            ("volumes", ["volume", "ls", "--filter", label, "--format", form % (".Name", START_LABEL)],
             lambda name: ["volume", "rm", "--force", name])):
        rows = _listing(docker, listing)
        if rows is None:
            counts["failed"] += 1
            continue
        for name, made_by in rows:
            if made_by == start or not LEFTOVER_NAME.fullmatch(name):
                continue
            counts[kind if _cleanup(docker, remove(name)) else "failed"] += 1
    return swept("-")


def _container(name):
    return ["run", "--rm", "-i", "--name", name, *_labels(), "--pull", "never", "--platform", "linux/arm64",
            "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
            "--log-driver", "none", "--memory", "1g", "--pids-limit", "100"]


def _trusted(name):
    return [*_container(name), "--user", "0:0", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=8m",
            "--mount", f"type=bind,src={BROKER},dst=/carrier.py,readonly", "--entrypoint", "python3"]


def _prices(table):
    """The broker's control-line form of the models file's `listed_prices` rows: provider, input, output."""
    return [{"provider": name, "input": price_in, "output": price_out} for name, price_in, price_out, *_ in table]


def generate(*, view, prompt, boundaries, key, deadline, cancelled, event,
             prices=None, previous=None, limit=None, transcript=None, extra=None, long_overlay=False, seconds=None,
             uncertain_margin=None, report=None, passes_runtime=False, request_max_bytes=None, max_requests=None,
             max_steps=None, max_messages=None, recipient, collect=False):
    """Run a fresh source-view worker and return its sole JSON assembly proposal.

    `prices` is the models file's `listed_prices` table (None: reserve by the ceiling).
    `previous` (bytes) is a repair's `PREVIOUS.json`, the proposal it edits. `limit` is the attempt's own money ceiling (amendment 6,
    part 3): the broker's budget and the pilot's reservation; `GENERATION_LIMIT` when None.
    `transcript` (amendment 12) is a sink `sink(source, row)` that gets every worker and broker row once, in order, and arms the
    observer's full rows; nothing else of the call changes.
    The passes route (SPEC-095, part 2) also gives: `boundaries` None (no BOUNDARIES.json), `extra` (named files added to the
    archive), `long_overlay` (the long overlay and tools on a source with no block files), `seconds` (the call's own time, in
    place of `MAX_ATTEMPT_SECONDS`), `uncertain_margin` (an uncertain drain books `max(charge, min(limit, reservations + margin))`
    in place of `max(limit, charge)`) and `report`, a dict that gets `uncertain` once the drain is known.
    The passes route of the amendment of 2026-12-09 (parts A and D) also gives: `passes_runtime` (`PASSES_OVERLAY` and the long
    tools, the passes export, the archive bound `PASSES_ARCHIVE_MAX_BYTES`), `request_max_bytes`, `max_requests` and `max_messages` (written into
    the broker's control line and taken by the worker's meter as its bounds) and `max_steps` (the progress limit). `recipient` is required: the
    Harness route's recipient, taken from the models file's start-time load (`ModelRoles.harness_recipients`), which the host puts on the
    broker's control line (SPEC-099's amendment of 2026-12-12); the worker never sees it, and a call without one is a `TypeError`, never
    a silent default to OpenRouter. With none of the other optional fields
    the call is today's. `report` then also gets `booked`, what the meter booked for the call (`_PilotBudget.charge()`, the same
    amount the ceiling is charged), and `budget_permanent`, whether the refusal that ended the pass was a permanent `budget` row.
    `collect` (a draft of the passes route, with a `report`): when the call's own time ends, the host stops the agent and takes
    the file it wrote (`_collect`); `report["stopped"]` is then true. A draft it cannot take ends `harness_timeout` as before."""
    if LOCAL_ONLY in os.environ and (os.environ[LOCAL_ONLY] != "1" or not (recipient or {}).get("free")):
        # SPEC-327 B1, the second check for a caller that forgot the recipient: with the setting on, no container starts for a recipient
        # that is not local (a value other than `1` is the loader's refusal, and this check never lets it through).
        raise RuntimeError("harness_cloud_forbidden")
    limit = GENERATION_LIMIT if limit is None else limit
    if report is not None:
        report.update(booked=0., budget_permanent=False)
    deadline = min(deadline, time.monotonic() + (MAX_ATTEMPT_SECONDS if seconds is None else seconds))
    _guard(deadline, cancelled, event)
    docker = _docker()
    identity = "mdfy-harness-" + uuid.uuid4().hex[:16]
    broker_name, input_name, setup_name = identity + "-broker", identity + "-input", identity + "-setup"
    socket_name = identity + "-socket"
    wide = long_overlay or passes_runtime    # the long tools
    bundle, sizes = _archive(view, boundaries, previous, transcript is not None, extra, long_overlay,
                             passes_runtime=bool(passes_runtime), local=bool(recipient.get("free")))
    state = _Progress(event, *((max_steps,) if max_steps is not None else ()))
    volumes = []
    # The meter's bounds are the pass's own (B1); a call that gives none is reserved exactly as today.
    bounds = {**({} if max_requests is None else {"max_requests": max_requests}),
              **({} if request_max_bytes is None else {"max_bytes": request_max_bytes}),
              **({"free": True} if recipient.get("free") else {})}
    if bounds:
        reserving = _reserve(limit, uncertain_margin, **bounds)
    else:
        reserving = _reserve(limit) if uncertain_margin is None else _reserve(limit, uncertain_margin)
    with reserving as budget:
        broker = None
        broker_reason = None

        signs = False    # the worker's first sign of life: a row of its own, or its first request seen by the broker

        def receive_broker(row):
            nonlocal broker_reason, signs
            signs = signs or row.get("event") == "request"
            _hand(transcript, "broker", row)
            reason = budget.receive(row, event, "generation")
            if row.get("event") == "outcome" and row.get("complete") is True and broker_reason in PASSING_CAUSES:
                # SPEC-109, K4: an upstream fault the model answered after is not what ended the attempt; a ceiling or
                # a refusal of the request itself still is, whatever a request in flight answered after it.
                broker_reason = None
            broker_reason = reason or broker_reason

        try:
            for name in (input_name, socket_name):
                volumes.append(name)
                if _run(docker, ["volume", "create", *_labels(), name], b"", deadline, cancelled, event, lambda row: None):
                    raise RuntimeError("harness_runtime_unavailable")
            setup_args = [
                *_container(setup_name), "--network", "none", "--user", "0:0",
                "--mount", f"type=volume,src={input_name},dst=/input", "--entrypoint", "/bin/sh",
                IMAGE, "-ec", "tar -xf - -C /input && chmod 0555 /input",
            ]
            if _run(docker, setup_args, bundle, deadline, cancelled, event, lambda row: None, container=setup_name):
                raise RuntimeError("harness_sandbox_setup")
            _guard(deadline, cancelled, event)
            broker_args = [
                *_trusted(broker_name),
                *(["--add-host", "host.docker.internal:host-gateway"] if recipient.get("free") else []),
                "--mount", f"type=volume,src={socket_name},dst=/broker",
                IMAGE, "/carrier.py", "generation",
            ]
            # One random ID per generation attempt, never derived from content: the broker sends it as the
            # provider's session on every upstream request of the attempt.
            session = str(uuid.uuid4())
            control = {"key": key, "seconds": _seconds(deadline), "session_id": session,
                       "tools": list(LONG_TOOLS if wide else SHORT_TOOLS), "limit": limit,
                       **({} if request_max_bytes is None else {"request_max_bytes": request_max_bytes}),
                       **({} if max_requests is None else {"max_requests": max_requests}),
                       **({} if max_messages is None else {"max_messages": max_messages})}
            if prices:
                control["listed_prices"] = _prices(prices)
            control["recipient"] = recipient
            event("harness_lead_input", provider=recipient["provider"], files=_tally(sizes), overlay_sha256=sha256((PASSES_OVERLAY if passes_runtime else overlay(wide)).encode()).hexdigest(),
                  session_id=session, long_source=wide)
            broker = _Pipe(docker, broker_args, _json(control) + b"\n", hold_stdin=True)
            _wait_broker(broker, deadline, cancelled, event, receive_broker)
            event("harness_broker_ready", role="generation")
            worker_args = [
                *_container(identity), "--network", "none", "--user", "1000:1000", "--workdir", "/work",
                "--tmpfs", "/work:rw,exec,nosuid,nodev,size=64m,uid=1000,gid=1000",
                "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=32m,uid=1000,gid=1000",
                "-e", "TMPDIR=/work", "-e", "DSH_HOME=/work/dsh", "-e", "HOME=/work/home",
                "-e", "DSH_TELEMETRY_MODE=DISABLED", "-e", "DEEPSEEK_API_KEY=local-transport-only",
                # SPEC-109, C1: the worker ends by its own clock, so a service that died cannot leave it running.
                "-e", f"KOS_WORKER_SECONDS={max(1, int(_seconds(deadline)) + 1)}",
                "--mount", f"type=volume,src={socket_name},dst=/broker,readonly",
                "--mount", f"type=volume,src={input_name},dst=/work/inputs,readonly",
                "--entrypoint", "/bin/sh", IMAGE, "-ec", WORKER,
            ]
            prompt_bytes = prompt.encode()
            if not 0 < len(prompt_bytes) <= MAX_BYTES:
                raise RuntimeError("harness_input_limit")
            worker = _Pipe(docker, worker_args, prompt_bytes)
            began = time.monotonic()
            stopped = False
            at_stop = None
            try:
                while not worker.done:
                    if collect and report is not None and _seconds(deadline) <= 0 and not (cancelled is not None and cancelled()):
                        at_stop = (broker_reason, budget.latched)      # what stood before the deadline; the broker's rows after it count for money only
                        event("harness_stop", reason="timeout")
                        began_stop = time.monotonic()
                        stopped = True
                        if _collect(docker, identity, worker, broker, receive_broker, state, cancelled) == "cancelled":
                            event("harness_stop", reason="cancelled")
                            raise RuntimeError("harness_cancelled")
                        break
                    _guard(deadline, cancelled, event)
                    for row in broker.rows(wait=0):
                        receive_broker(row)
                    if broker.done:
                        raise RuntimeError("harness_broker_unavailable")
                    if budget.latched == "upstream_silent":
                        break      # SPEC-327 B0: the broker's wait passed without a byte; the agent's own limit is 15 s later and must not be waited for
                    if not signs and time.monotonic() - began >= WORKER_SILENT_SECONDS:
                        # T-419: no row and no request since the start: whatever stands still in the container, the pass does not wait on it
                        event("harness_worker_silent", elapsed_ms=int((time.monotonic() - began) * 1000))
                        raise RuntimeError("harness_worker_silent")
                    for row in worker.rows():
                        signs = True
                        _hand(transcript, "worker", row)
                        state.receive(row)
                for row in broker.rows(wait=0):
                    receive_broker(row)
                if not stopped:
                    _guard(deadline, cancelled, event)
                if stopped:
                    # The stop reason is fixed at the deadline: the broker's seconds end with the pass, so what it says after
                    # that (a refusal of the request in flight, its end) is no fault of the draft.
                    broker_reason, latched = at_stop
                    if broker_reason in PASSING_CAUSES:
                        broker_reason = None
                else:
                    latched = budget.latched
                if broker_reason == "tools":
                    # The first request lacked a required tool: the overlay did not activate, a configuration stop.
                    raise RuntimeError("harness_overlay_inactive")
                if latched is not None:
                    # A latched refusal ends the attempt whatever the worker's exit status (SPEC-099, E4 (b)).
                    raise RuntimeError("harness_" + latched)
                if (stopped or worker.process.returncode) and broker_reason in BROKER_CAUSES:
                    # The broker's per-attempt ceilings are this attempt's own stops: the money ceiling
                    # (budget) and the request cap (requests) are two causes. The epoch's budget
                    # (the pilot cap, the deadline) ends the epoch under harness_budget / harness_deadline.
                    raise RuntimeError({"budget": "harness_attempt_budget", "requests": "harness_attempt_requests",
                                        "rate_limited": "harness_upstream"}
                                       .get(broker_reason) or "harness_" + broker_reason)
                if stopped:
                    proposal, check = state.stopped() if worker.done else (None, "export_missing" if not state.export_count else "worker_not_ended")
                    event("harness_draft_collected", outcome="none" if proposal is None else "whole", check=check or "-",
                          proposal_bytes=state.proposal_bytes, elapsed_ms=int((time.monotonic() - began_stop) * 1000))
                    if proposal is None:
                        raise RuntimeError("harness_timeout")
                    report["stopped"] = True
                else:
                    proposal = state.finish(worker.process.returncode)
                view_digest = sha256(view).hexdigest()
                if state.view_identity != (view_digest, len(view)):
                    raise RuntimeError("harness_view_attestation")
                event("harness_worker_view_verified", view_sha256=view_digest, view_bytes=len(view))
                return proposal
            finally:
                if not worker.done:
                    _remove_container(docker, identity)
                worker.close()
                event("harness_tool_summary", progress_events=state.ordinal, **state.trace.inventory.counts())
                event("harness_attempt_measured", **state.seen.measures(), **budget.measures())
        finally:
            try:
                if broker is not None:
                    try:
                        if not broker.done:
                            _remove_container(docker, broker_name)
                        budget.uncertain = not _drain_broker(broker, receive_broker)
                    finally:
                        broker.close()
                        if report is not None:
                            report["uncertain"] = budget.uncertain
                            # What the meter booked and whether the budget refused permanently: read once the drain is known
                            # (the same amount `_reserve` charges the ceiling when the call ends).
                            report["booked"] = budget.charge()
                            report["budget_permanent"] = budget.budget_permanent
            finally:
                if volumes and not _cleanup(docker, ["volume", "rm", *volumes]):
                    event("harness_cleanup", reason="volume_remove")




