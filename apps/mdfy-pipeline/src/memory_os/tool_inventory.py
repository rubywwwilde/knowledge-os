"""Pass-local tool evidence. Only safe handles and counts cross the event boundary."""

from collections import Counter
from dataclasses import dataclass
import json
import uuid


LIMIT = 4096
TOOLS = frozenset({"read", "bash", "grep", "glob", "write", "workflow", "subagent", "subagent_fork", "other"})
OUTCOMES = ("completed", "failed", "cancelled", "unknown")
GAPS = ("missing_id", "conflict", "overflow", "unverified", "duplicate", "missing_result", "orphan")
CALLS = ("tool_call", "delegation", "child_tool_call")
RESULTS = ("tool_result", "child_tool_result")
BLOCKS = ("HARNESS_PASS_STARTED", "HARNESS_PROGRESS", "HARNESS_TOOL_SUMMARY",
          "HARNESS_ATTEMPT_MEASURED", "HARNESS_PASS_ENDED")


def tool_name(value):
    return value if isinstance(value, str) and value in TOOLS else "other"


def native(value):
    if not isinstance(value, str) or len(value) > 128 or value.strip().lower() in ("", "-", "none", "null"):
        return None
    try:
        return value if len(value.encode()) <= 128 else None
    except UnicodeError:
        return None


def identity(row):
    if row.get("identity_conflict") is True:
        return None, "conflict"
    message = row.get("message")
    value = row.get("callId")
    if isinstance(message, dict) and "toolCallId" in message:
        if "callId" in row and value != message["toolCallId"]:
            return None, "conflict"
        value = message["toolCallId"]
    key = native(value)
    return key, "-" if key else "missing_id"


def fingerprint(digest, block, fields):
    """The relay converts nullable counters to null and other absent facts to a dash."""
    row = {k: "-" if v is None else str(v) for k, v in fields.items()}
    digest.update(json.dumps([block, row], sort_keys=True, separators=(",", ":")).encode())


@dataclass(slots=True)
class Pair:
    call: int = 0
    result: int = 0
    tool: str = "other"
    outcome: str = "unknown"
    child: str | None = None
    duplicate: bool = False
    unverified: bool = False

    def gap(self):
        if self.unverified:
            return "unverified"
        if self.duplicate:
            return "duplicate"
        if not self.call:
            return "orphan"
        if not self.result:
            return "missing_result"
        if self.result < self.call:
            return "conflict"
        return None


class Inventory:
    """Keep completed keys to catch late ambiguity. No pending or rejected row list."""

    def __init__(self):
        self.pairs = {}
        self.calls = self.results = 0
        self.reasons = Counter()
        self.statuses = Counter()
        self.parents = {}
        self.conflicts = set()
        self.tools = {"lead": Counter(), "child": Counter()}

    def accept(self, row):
        phase = row["phase"]
        if phase == "child_started":
            self.parents[row["child_id"]] = row["parent_session_id"]
        if phase == "child_conflict":
            self.conflicts.add(row["child_id"])
        if phase not in CALLS + RESULTS:
            return
        call = phase in CALLS
        if call:
            self.calls += 1
            self.tools["child" if phase.startswith("child_") else "lead"][row["tool_name"]] += 1
        else:
            self.results += 1
            status = row["status"]
            outcome = "failed" if status == "error" else status if status in OUTCOMES else "unknown"
            self.statuses[outcome] += 1
        if row["identity_gap"] != "-":
            self.reasons[row["identity_gap"]] += 1
            return
        handle = row["call_id"]
        if handle not in self.pairs:
            if len(self.pairs) >= LIMIT:
                raise ValueError("overflow")
            self.pairs[handle] = Pair(child=row.get("child_id"))
        pair = self.pairs[handle]
        if pair.child != row.get("child_id"):
            raise ValueError("session")
        if (pair.call if call else pair.result):
            self.reasons["duplicate"] += 1
            pair.duplicate = True
        elif call:
            pair.call, pair.tool = row["ordinal"], row["tool_name"]
        else:
            pair.result = row["ordinal"]
            pair.outcome = outcome

    def close(self):
        # Parents must have started first. Insertion order gives a bounded walk down the tree.
        for child, parent in self.parents.items():
            if parent in self.conflicts:
                self.conflicts.add(child)
        for pair in self.pairs.values():
            pair.unverified = pair.child in self.conflicts

    def counts(self):
        self.close()
        gaps = self.reasons.copy()
        outcomes = Counter()
        for pair in self.pairs.values():
            reason = pair.gap()
            if reason:
                gaps[reason] += bool(pair.call) + bool(pair.result)
            else:
                outcomes[pair.outcome] += 1
        return ({"observed_calls": self.calls, "observed_results": self.results}
                | {"pairs_" + k: outcomes[k] for k in OUTCOMES}
                | {"gap_" + k: gaps[k] for k in GAPS})


@dataclass(slots=True)
class Measurement:
    tool: str | None = None
    size: int | None = None
    capped: bool = False
    status: str | None = None
    conflict: bool = False


class Correlation:
    """Only this table knows the original keys. Observer copies never create progress pairs."""

    def __init__(self):
        self.handles = {}
        self.inventory = Inventory()
        self.measurements = {}
        self.mirror_gaps = 0
        self.lineage_gaps = 0

    def identify(self, session, row):
        value, gap = identity(row)
        if not session:
            return "-", "unverified"
        if not value:
            return "-", gap
        key = session, value
        if key not in self.handles:
            if len(self.handles) >= LIMIT:
                return "-", "overflow"
            self.handles[key] = "pair_" + uuid.uuid4().hex
        return self.handles[key], "-"

    def observe(self, session, event, row):
        handle, gap = self.identify(session, row)
        if gap != "-":
            self.mirror_gaps += 1
            return
        measurement = self.measurements.setdefault(handle, Measurement())
        if event == "tool/call":
            measurement.conflict |= measurement.tool is not None
            measurement.tool = tool_name(row.get("tool"))
        else:
            size = row.get("size")
            if type(size) is not int or not 0 <= size <= 100_000_000 or measurement.size is not None:
                measurement.conflict = True
            else:
                measurement.size = size
            measurement.capped = row.get("capped") is True
            measurement.status = row.get("status")

    def totals(self):
        # Delay all attribution until no later duplicate can change the answer.
        self.inventory.close()
        read = workflow = largest = capped = 0
        gaps = self.mirror_gaps
        for handle, data in self.measurements.items():
            pair = self.inventory.pairs.get(handle)
            if (not pair or pair.gap() or data.conflict or data.tool != pair.tool or data.size is None
                    or (data.status in OUTCOMES[:-1] and data.status != pair.outcome)):
                gaps += 1
                continue
            if data.tool == "read":
                read += data.size
                largest = max(largest, data.size)
                capped += data.capped
            elif data.tool == "workflow":
                workflow += data.size
        gaps += sum(pair.tool in ("read", "workflow") and handle not in self.measurements
                    for handle, pair in self.inventory.pairs.items())
        return dict(read_result_bytes=read, read_result_largest=largest, reads_capped=capped,
                    workflow_result_bytes=workflow, mirror_gaps=gaps, lineage_gaps=self.lineage_gaps)
