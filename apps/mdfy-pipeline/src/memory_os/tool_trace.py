"""Check one supplied server JSONL capture offline. See docs/tool-trace.md."""

from collections import Counter
from datetime import datetime
from hashlib import sha256
import json
import re
import sys
import uuid

from .tool_inventory import BLOCKS, CALLS, GAPS, OUTCOMES, RESULTS, TOOLS, Inventory, fingerprint

MAX_BYTES = 256 * 1024 * 1024
MAX_LINES = 262144
MAX_LINE = 8192
IDENTIFIER = r"(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})"
WORKSPACE = r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?"
SESSION = r"session-[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
ENVELOPE = {"source", "function", "operation", "workspace", "item_id", "sha256", "epoch", "unit",
            "child_timestamp", "timestamp", "importance", "block"}
PHASES = CALLS + RESULTS + ("session", "step_start", "final", "child_conflict", "child_started", "child_ended",
                           "child_step_start", "child_step_end")


def require(condition):
    if not condition:
        raise ValueError("invalid")


def scope_of(args):
    require(len(args) == 8)
    options = dict(zip(args[::2], args[1::2]))
    require(set(options) == {"--workspace", "--operation", "--unit", "--harness-attempt"})
    require(re.fullmatch(WORKSPACE, options["--workspace"]))
    for key in ("--operation", "--unit"):
        require(re.fullmatch(IDENTIFIER, options[key]))
    require(options["--harness-attempt"] in ("1", "2", "3"))
    return dict(workspace=options["--workspace"], operation=options["--operation"],
                unit=options["--unit"], harness_attempt=int(options["--harness-attempt"]))


def unique(items):
    obj = dict(items)
    require(len(obj) == len(items))
    return obj


def rows(stream):
    total = 0
    for index in range(MAX_LINES + 1):
        raw = stream.readline(MAX_LINE + 1)
        if not raw:
            return
        total += len(raw)
        require(index < MAX_LINES and len(raw) <= MAX_LINE and total <= MAX_BYTES)
        row = json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=lambda _: require(False))
        require(isinstance(row, dict) and isinstance(row.get("block"), str))
        yield row


def number(value):
    return type(value) is int and 0 <= value < 10**15


def check_fields(row):
    require(ENVELOPE <= row.keys() and row["source"] == "python" and row["function"] == "describe")
    require(number(row["harness_attempt"]) and number(row["importance"]) and row["importance"] == 8)
    require(re.fullmatch(IDENTIFIER, row["item_id"]) and re.fullmatch("[a-f0-9]{64}", row["sha256"]))
    require(number(row["epoch"]))
    for field, pattern in (("timestamp", "%Y-%m-%dT%H:%M:%S.%fZ"),
                           ("child_timestamp", "%Y-%m-%d %H:%M:%S,%f")):
        datetime.strptime(row[field], pattern)
    facts = {k: v for k, v in row.items() if k not in ENVELOPE}
    strings = {"session_id", "child_id", "parent_session_id", "call_id", "phase", "tool_name", "identity_gap",
               "mode", "class_contract_sha256", "tool_calls_lead", "tool_calls_child", "read_calls",
               "spill_detected_by", "cached_share", "outcome", "reason", "changed", "progress_sha256"}
    for key, value in facts.items():
        if key in strings or key.endswith("_usd"):
            require(isinstance(value, str))
        elif key == "status":
            require(value is None or value in (*OUTCOMES, "error", "interrupted", "malformed"))
        elif key in ("step", "turn"):
            require(value is None or number(value))
        else:
            require(number(value))
    require(("progress_sha256" in facts) == (row["block"] == "HARNESS_PASS_ENDED"))
    return facts


def inspect(stream, scope):
    inventory = Inventory()
    digest = sha256()
    gaps = Counter()
    ordinal = 0
    parents = {}
    identity = root = terminal = summary = measured = ended = None
    started = False
    for row in rows(stream):
        block = row["block"]
        if block not in BLOCKS or any(row.get(k) != v for k, v in scope.items()):
            continue
        facts = check_fields(row)
        current = row["item_id"], row["sha256"], row["epoch"]
        require(identity is None or identity == current)
        identity = current
        checksum = facts.pop("progress_sha256", None)
        fingerprint(digest, block, facts)
        if block == "HARNESS_PASS_STARTED":
            require(not started and not ordinal and not summary and not measured and not ended)
            started = True
        elif block == "HARNESS_PROGRESS":
            require(not summary and not measured and not ended)
            ordinal += 1
            phase = row["phase"]
            require(phase in PHASES and number(row["ordinal"]))
            if ordinal != row["ordinal"]:
                gaps["sequence"] += 1
            session = row["session_id"]
            if session == "-":
                gaps["session"] += 1
            else:
                require(re.fullmatch(SESSION, session))
                if phase == "session":
                    require(root is None)
                    root = session
                if root is None:
                    gaps["session"] += 1
                else:
                    require(session == root)
            if phase == "final":
                require(terminal is None and row["status"] in ("completed", "failed", "malformed"))
                terminal = row["status"]
            if phase == "child_conflict":
                require(row["child_id"] in parents)
            elif phase.startswith("child_") and row.get("identity_gap") != "unverified":
                child, parent = row["child_id"], row["parent_session_id"]
                require(re.fullmatch(r"(?:session-)?[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", child))
                require(child != root and child != parent)
                if parent != root and parent not in parents:
                    gaps["parent"] += 1
                if phase == "child_started":
                    require(len(parents) < 40000 or child in parents)
                    require(parents.setdefault(child, parent) == parent)
                elif parents.get(child) != parent:
                    gaps["parent"] += 1
            if phase in CALLS + RESULTS:
                require(row["identity_gap"] in ("-", *GAPS[:4]))
                if row["identity_gap"] == "-":
                    require(re.fullmatch("pair_[0-9a-f]{32}", row["call_id"]))
                else:
                    require(row["call_id"] == "-")
                if phase in CALLS:
                    require(row["tool_name"] in TOOLS)
                else:
                    require(row["status"] in (*OUTCOMES, "error", "interrupted"))
            inventory.accept(row)
        elif block == "HARNESS_TOOL_SUMMARY":
            require(not summary and not measured and not ended)
            summary = row
        elif block == "HARNESS_ATTEMPT_MEASURED":
            require(not measured and not ended)
            measured = row
        else:
            require(not ended and row["outcome"] in ("described", "no_output", "unchanged"))
            ended = row
            if checksum != digest.hexdigest():
                gaps["checksum"] += 1
    counts = inventory.counts()
    if summary:
        for key, value in dict(progress_events=ordinal, **counts).items():
            require(number(summary[key]))
            if summary[key] != value:
                gaps["counts"] += 1
    for label, boundary in (("start", started), ("session", root), ("final", terminal),
                            ("summary", summary), ("measured", measured), ("end", ended)):
        if not boundary:
            gaps[label] += 1
    sizes = {}
    if measured:
        for key in ("read_result_bytes", "workflow_result_bytes", "lineage_gaps", "mirror_gaps"):
            require(number(measured[key]))
            if key.endswith("_gaps"):
                if measured[key]:
                    gaps[key] += measured[key]
            else:
                sizes[key] = measured[key]
    if terminal == "malformed":
        gaps["terminal"] += 1
    unmatched = {k: counts["gap_" + k] for k in GAPS}
    matched = {k: counts["pairs_" + k] for k in OUTCOMES}
    if matched["unknown"]:
        gaps["unknown_outcome"] += matched["unknown"]
    details = [dict(call_id=k, call=v.call, result=v.result, tool=v.tool, outcome=v.outcome)
               for k, v in inventory.pairs.items() if not v.gap()]
    incomplete = any(unmatched.values()) or gaps
    return dict(state="incomplete" if incomplete else "complete", scope=scope,
                calls=inventory.calls, results=inventory.results, matched=matched, unresolved=unmatched,
                gaps=dict(gaps), result_outcomes=dict(inventory.statuses), pairs=details, sizes=sizes, terminal=terminal,
                pass_outcome=ended["outcome"] if ended else None)


def main():
    operation = uuid.uuid4().hex

    def report(state, reason):
        print(json.dumps(dict(operation=operation, state=state, reason=reason)), file=sys.stderr)

    report("started", "-")
    try:
        scope = scope_of(sys.argv[1:])
        result = inspect(sys.stdin.buffer, scope)
    except (ValueError, KeyError, TypeError, RecursionError, OSError, OverflowError):
        result = {"state": "invalid"}
    code = {"complete": 0, "incomplete": 1, "invalid": 2}[result["state"]]
    report(result["state"], ("-", "evidence_gap", "input_invalid")[code])
    print(json.dumps(result, separators=(",", ":")))
    return code


if __name__ == "__main__":
    sys.exit(main())
