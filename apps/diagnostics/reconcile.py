#!/usr/bin/env python3
"""Reconcile a bounded JSON Lines capture on stdin. See README.md."""

from collections import Counter, defaultdict
import hashlib
import json
import re
import sys
import uuid

from vocabulary import CALLER, GAPS, ID, OUTCOMES, RESULTS, decode, require, typed

MAX_LINE = 16384
MAX_BYTES = 32 << 20
MAX_RECORDS = 50000
MAX_FIELDS = 500000
MAX_DETAILS = 512
MAX_OPERATIONS = 256
COMMON = {"capture", "workspace", "kind"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, separators=(",", ":")).encode()).hexdigest()


def arguments(args):
    require(len(args) in (4, 6))
    options = dict(zip(args[::2], args[1::2]))
    require(len(options) == len(args) // 2 and set(options) <= {"--workspace", "--capture", "--operation"})
    workspace, capture = options["--workspace"], options["--capture"]
    require(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", workspace))
    require(re.fullmatch(r"[a-zA-Z0-9._-]{1,96}", capture))
    operation = options.get("--operation")
    require(operation is None or ID.fullmatch(operation))
    return workspace, capture, operation


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def ids(group):
    require(isinstance(group, list) and len(group) <= MAX_OPERATIONS)
    require(all(isinstance(op, str) and ID.fullmatch(op) for op in group))
    require(len(group) == len(set(group)))
    return set(group)


def outcome(row, block):
    if block.endswith("_REFUSED") or block == "CITATION_REJECTED":
        return "refused"
    if block.endswith("_FAILED"):
        return "failed"
    if block.endswith("_CANCELLED"):
        return "cancelled"
    if block == "CITATION_RETURNED":
        return "fallback" if row.get("fallback") else "returned"
    for field in ("provider_outcome", "completeness", "outcome", "result", "state", "parse_state", "category", "verdict",
                  "selection_result", "quote_state", "rank_result", "action", "spend_state"):
        if field in row:
            return row[field] if row[field] in RESULTS else "unknown"
    return "observed"


class Report:
    def __init__(self, workspace, capture, focus):
        self.scope = dict(workspace_sha256=fingerprint(workspace), capture_sha256=fingerprint(capture), operation_id=focus)
        self.counts = Counter()
        self.details = []
        self.stages = defaultdict(Counter)
        self.providers = defaultdict(Counter)
        self.arrivals = {}
        self.operations = {}

    def issue(self, kind, reason, key=None, **facts):
        self.counts[kind] += 1
        if len(self.details) >= MAX_DETAILS:
            return
        if key:
            op, block, *_ = key
            facts.update(operation_id=op, block=block, key_sha256=fingerprint(key))
            if block.startswith("PROVIDER_") and len(key) >= 3:
                facts["request_id"] = key[2]
                if len(key) > 3:
                    facts["attempt_id"] = key[3]
        self.details.append(dict(type=kind, reason=reason, **facts))

    def render(self, operation):
        state = "invalid" if self.counts["invalid"] else "incomplete" if self.counts else "complete"
        return dict(operation_id=operation, coverage=state, scope=self.scope, stages=self.stages,
                    operations=self.operations, providers=self.providers, destination=self.arrivals, counts=self.counts,
                    issues=self.details, omitted=sum(self.counts.values()) - len(self.details))


class Capture:
    def __init__(self, workspace, capture, focus):
        self.workspace, self.capture, self.focus = workspace, capture, focus
        self.report = Report(workspace, capture, focus)
        self.expected, self.actual = defaultdict(list), defaultdict(list)
        self.receipts = defaultdict(list)
        self.links = defaultdict(set)
        self.inventory = None
        self.internal = set()
        self.partial = set()

    def link(self, a, b):
        self.links[a].add(b)
        self.links[b].add(a)

    def record(self, data):
        require(COMMON <= data.keys())
        if data["workspace"] != self.workspace or data["capture"] != self.capture:
            return
        kind = data["kind"]
        row = {k: v for k, v in data.items() if k not in COMMON}
        if kind == "inventory":
            require(row.keys() <= {"build", "empty", "operations", "internal", "links"})
            if self.inventory is not None:
                self.report.issue("duplicate", "inventory")
                return
            require(re.fullmatch("[a-f0-9]{7,64}", row["build"]))
            ops = ids(row["operations"])
            internal = ids(row.get("internal", []))
            require(internal <= ops and row["empty"] is (not ops))
            require(isinstance(row.get("links", []), list))
            for pair in row.get("links", []):
                require(isinstance(pair, list) and len(pair) == 2 and ids(pair) <= ops)
                self.link(*pair)
            self.inventory, self.internal = ops, internal
            self.report.scope["build"] = row["build"]
            return
        if kind == "transport":
            require(row.keys() <= {"attempt_id", "outcome", "http_status", "operation_id"})
            require(typed("attempt_id", row["attempt_id"], "") and row["outcome"] in OUTCOMES)
            require(all(typed(k, v, "") for k, v in row.items()))
            self.receipts[row["attempt_id"]].append(row)
            return
        expect = kind == "expect"
        if kind == "client":
            require(row.keys() <= {"operation_id", "outcome", "target"})
            row.update(block="CLIENT", workspace=self.workspace)
        else:
            require(kind in ("event", "expect") and row.keys() == {"event"})
            row = row["event"]
            require(expect or row["block"] != "CLIENT")
        key, complete = decode(row, self.workspace, expect)
        op, block = key[:2]
        if block in GAPS:
            # A relay may only identify the launcher. Never assign its loss to
            # one caller just because it was the last event to be logged.
            self.report.issue("unresolved", block, key)
            return
        (self.expected if expect else self.actual)[key].append(row)
        if not expect and not complete:
            self.partial.add(key)
        for field in ("search_operation_id", "answer_operation_id", "preview_operation_id", "offered_by"):
            if field in row:
                self.link(op, row[field])

    def read(self, stream):
        size = fields = 0
        for n in range(1, MAX_RECORDS + 2):
            raw = stream.readline(MAX_LINE + 1)
            if not raw:
                return
            size += len(raw)
            if size > MAX_BYTES or len(raw) > MAX_LINE or n > MAX_RECORDS:
                self.report.issue("unresolved", "capture_limit", line=n)
                return
            if not raw.endswith(b"\n"):
                self.report.issue("unresolved", "truncated", line=n)
                return
            try:
                data = json.loads(raw.decode(), object_pairs_hook=unique, parse_constant=lambda _: require(False))
                require(isinstance(data, dict))
                fields += len(data) + (len(data["event"]) if isinstance(data.get("event"), dict) else 0)
                if fields > MAX_FIELDS:
                    self.report.issue("unresolved", "field_limit", line=n)
                    return
                self.record(data)
            except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
                self.report.issue("invalid", "record", line=n)

    def select(self):
        issue = self.report.issue
        if self.inventory is None:
            issue("missing", "inventory")
        declared = self.inventory or set()
        wanted = {k[0] for k in self.expected if k[1] != "CLIENT"}
        seen = {k[0] for k in self.actual if k[1] != "CLIENT"}
        all_ops = declared | {k[0] for k in self.expected} | {k[0] for k in self.actual} | set(self.links)
        if self.focus:
            selected, queue = {self.focus}, [self.focus]
            while queue:
                for other in self.links[queue.pop()] - selected:
                    queue.append(other)
                    selected.add(other)
        else:
            selected = all_ops
        if len(selected) > MAX_OPERATIONS:
            issue("unresolved", "operation_limit")
            return set()
        for op in sorted(selected):
            self.report.operations[op] = {"declared": op in declared, "expected": op in wanted, "observed": op in seen}
            for group, label in ((declared, "inventory"), (wanted, "expected_actions"), (seen, "operation")):
                if op not in group:
                    issue("missing", label, (op, "OPERATION"))
            if op not in self.internal and (op, "CLIENT") not in self.expected:
                issue("missing", "client_expectation", (op, "CLIENT"))
        return selected

    def compare(self, key):
        op, block = key[:2]
        expected, actual = self.expected.get(key, []), self.actual.get(key, [])
        tally = self.report.stages[block]
        tally.update(expected=len(expected), observed=len(actual))
        for row in actual:
            status = outcome(row, block)
            if "provider_stage" in row:
                stage = self.report.providers[row["provider_stage"]]
                stage[block] += 1
                if block in {"PROVIDER_FINISHED", "PROVIDER_CLOSED"}:
                    stage[block + "." + status] += 1
            if status != "observed":
                info = self.report.operations[op]
                info.setdefault("outcomes", Counter())[block + "." + status] += 1
            tally[status if status != "observed" else "seen"] += 1
            if status == "unknown":
                self.report.issue("unresolved", "unknown_outcome", key)
        issue = self.report.issue
        if key in self.partial:
            issue("unresolved", "missing_field", key)
        repeat = block == "HARNESS_MODEL_REFUSED" or (
            block == "CLAIM_WITHHELD" and key[-1] == "product_not_named")
        if not repeat and len(expected) > 1:
            issue("duplicate", "expectation", key)
        if len(actual) > max(1, len(expected) if repeat else 1):
            issue("duplicate", "observation", key)
            if any(r != actual[0] for r in actual):
                issue("conflicting", "observations", key)
        if len(expected) > len(actual):
            issue("missing", "observation", key, count=len(expected) - len(actual))
        if len(expected) < len(actual):
            issue("unresolved", "unexpected", key, count=len(actual) - len(expected))
        if block == "CLIENT" and any("target" in r for r in expected + actual):
            self.report.arrivals[op] = "unknown"
        if not expected or not actual:
            return
        # Pre-claim product checks and pass refusals have no separate ordinal.
        # Compare their multiplicity under a consistent projection.
        projection = set(expected[0])
        if block == "CLIENT":
            projection.discard("target")
            if len(expected) == len(actual) == 1 and op in self.report.arrivals:
                if "target" not in expected[0] or "target" not in actual[0]:
                    issue("unresolved", "target_missing", key)
                else:
                    self.report.arrivals[op] = "correct" if expected[0]["target"] == actual[0]["target"] else "wrong"
        if repeat and any(set(row) != projection for row in expected):
            issue("invalid", "mixed_projection", key)
        def counts(rows):
            return Counter(tuple((k in r, r.get(k)) for k in sorted(projection)) for r in rows)
        left, right = counts(expected), counts(actual)
        matched = sum((left & right).values())
        tally["matched"] += matched
        if matched < min(len(expected), len(actual)):
            issue("conflicting", "expected_fields", key)

    def run(self):
        selected = self.select()
        keys = {k for k in self.expected.keys() | self.actual.keys() if k[0] in selected}
        for key in sorted(keys, key=str):
            self.compare(key)
        events = {k: rows[0] for k, rows in self.actual.items() if k[0] in selected and k not in self.partial}
        providers(self, events, selected)
        lineage(self.report, events)



def search_cut(row):
    return (row.get("provider_reason"), row.get("body_complete")) in {("length", True), ("incomplete", False)}


def providers(capture, events, selected):
    """A transport observation belongs to an attempt, never to the nearest request."""
    report = capture.report
    issue = report.issue
    requests, sends, owners = defaultdict(dict), defaultdict(set), {}
    receipts = report.stages["TRANSPORT"]
    for k in capture.expected.keys() | capture.actual.keys():
        if k[1] == "PROVIDER_DISPATCHED":
            if k[3] in owners and owners[k[3]] != k:
                if k[0] in selected or owners[k[3]][0] in selected:
                    issue("conflicting", "attempt_reused", k)
            owners[k[3]] = k
    request_ops = {}
    ledger = {}
    parents = {}
    # A valid payload can have been used despite a provider length limit or
    # unfulfilled Content-Length. Index the independent downstream decisions.
    parsed = set()
    for key, row in events.items():
        op, block = key[:2]
        if block == "ANSWER_ROUND" and row["parse_state"] == "parsed":
            parsed.add((op, "answer", row["writer_round"], row.get("request_id"), row.get("attempt_id")))
        if block == "ANSWER_VERDICT" and row.get("check_state") == "done":
            parsed.add((op, "check", row["writer_round"], row.get("check_request_id"), row.get("check_attempt_id")))
        if not block.startswith("PROVIDER_"):
            continue
        req = key[2]
        if request_ops.setdefault(req, op) != op:
            issue("conflicting", "request_reused", key)
        scope = requests[op, req]
        if block == "PROVIDER_REQUESTED":
            scope["requested"] = row
        if block == "PROVIDER_CLOSED":
            scope["closed"] = row
        if "ledger_row" in row:
            ledger_key = (op, "ANSWER_SPEND", row["ledger_row"], "reserved")
            if ledger.setdefault(ledger_key, req) != req:
                issue("conflicting", "ledger_reused", key)
            if ledger_key not in events and block == "PROVIDER_REQUESTED":
                issue("missing", "reservation", key)
        if row.get("provider_outcome", "ok") != "ok" and row.get("provider_reason") in {None, "unknown"}:
            issue("unresolved", "missing_reason", key)
        if block == "PROVIDER_FINISHED" and "body_complete" in row:
            if row["provider_outcome"] == "ok" and (
                    not row["body_complete"] or not 200 <= row.get("http_status", 0) < 300 or "provider_reason" in row):
                issue("conflicting", "physical_success", key)
            if row["provider_outcome"] == "cut" and not search_cut(row):
                issue("conflicting", "physical_cut", key)
        if block == "PROVIDER_DISPATCHED":
            attempt = key[3]
            sends[op, req].add(attempt)
            if (op, "PROVIDER_FINISHED", req, attempt) not in events:
                issue("missing", "physical_outcome", key)
            kind, parent = row["attempt_kind"], row.get("parent_attempt_id")
            if kind == "initial":
                if parent or row.get("retry_of") or "initial" in scope:
                    issue("conflicting", "initial", key)
                scope["initial"] = attempt
            else:
                parents[attempt] = parent
                prior = owners.get(parent)
                same = prior and prior[:3] == key[:3]
                retry = (prior and kind == "retry" and parent == row.get("retry_of")
                         and row["provider_stage"] == "embed" and row["purpose"] == "fill"
                         and events.get(prior, {}).get("purpose") == "fill")
                if not (prior in events and (same or retry)):
                    issue("unresolved", "attempt_parent", key)
                if not any(r.get("parent_attempt_id") == parent for r in capture.expected.get(key, [])):
                    issue("missing", "independent_parent", key)
        if block == "PROVIDER_FINISHED" or block == "PROVIDER_CANCELLED" and row["dispatched"]:
            if (op, "PROVIDER_DISPATCHED", req, key[3]) not in events:
                issue("missing", "dispatch", key)
        if row.get("local_cancel") and (op, "PROVIDER_CANCELLED", req, key[3]) not in events:
            issue("missing", "cancellation", key)
        if block == "PROVIDER_REQUESTED" and row.get("repair_of"):
            prev = owners.get(row["repair_of"])
            previous = events.get((op, "PROVIDER_CLOSED", prev[2]), {}) if prev else {}
            if not (prev and previous.get("winner_id") == row["repair_of"] and prev[0] == op and events.get(prev, {}).get("writer_round") == 1
                    and row.get("writer_round") == 2 and events[prev]["provider_stage"] == row["provider_stage"] == "answer"):
                issue("unresolved", "repair_parent", key)
        caller = events.get((op, "PROVIDER_REQUESTED", req))
        if caller:
            required, extra = CALLER[caller["provider_stage"]]
            if any(caller.get(x) != row.get(x) for x in ("provider_stage " + required + " " + extra).split()):
                issue("conflicting", "caller", key)
    # Drop each traversed chain once, including cycles with no root.
    for attempt in list(parents):
        visited = set()
        while attempt in parents:
            visited.add(attempt)
            attempt = parents.pop(attempt)
        if attempt in visited:
            issue("unresolved", "parent_cycle", owners[attempt])

    for (op, req), scope in requests.items():
        key = (op, "PROVIDER_CLOSED", req)
        if "requested" not in scope:
            issue("missing", "logical_start", key)
        if "closed" not in scope:
            issue("missing", "logical_outcome", key)
            continue
        close = scope["closed"]
        if close["dispatch_count"] != len(sends[op, req]):
            issue("conflicting", "dispatch_count", key)
        winner = close.get("winner_id")
        if winner is not None or close["provider_outcome"] == "ok":
            end = events.get((op, "PROVIDER_FINISHED", req, winner))
            if not end or close["provider_outcome"] != "ok":
                issue("conflicting", "winner", key)
            elif end["provider_outcome"] == "cut":
                stage = end["provider_stage"]
                # The normal transport reconciliation below still requires
                # the physical receipt to say cut, never ok.
                proof = capture.expected.get(key, [])
                witnessed = any(r.get("winner_id") == winner and r.get("provider_outcome") == "ok" for r in proof)
                if (stage not in {"answer", "check", "route", "select", "embed", "rerank"}
                        or not search_cut(end) or not 200 <= end.get("http_status", 0) < 300):
                    issue("conflicting", "cut_winner", key)
                elif not witnessed or (stage in {"answer", "check"} and
                                       (op, stage, end.get("writer_round"), req, winner) not in parsed):
                    issue("unresolved", "cut_acceptance", key)
                else:
                    report.providers[stage]["accepted_cut"] += 1
            elif end["provider_outcome"] != "ok":
                issue("conflicting", "winner", key)
        if "pending_attempt_id" in close:
            issue("unresolved", "pending_attempt", key)

    for attempt in sorted(owners.keys() | capture.receipts.keys()):
        key = owners.get(attempt)
        rows = capture.receipts.get(attempt, [])
        if key and key[0] not in selected:
            continue
        receipts.update(expected=int(bool(key and key in capture.expected)), observed=len(rows))
        if not key or key not in events:
            if rows:
                issue("unresolved", "orphan_transport", key, attempt_id=attempt)
            continue
        if not rows:
            issue("missing", "transport", key)
            continue
        if len(rows) > 1:
            issue("duplicate", "transport", key)
            if any(r != rows[0] for r in rows):
                issue("conflicting", "transport", key)
            continue
        op, _, req, _ = key
        receipt = rows[0]
        status = receipt["outcome"]
        receipts[status] += 1
        end = events.get((op, "PROVIDER_FINISHED", req, attempt))
        if status == "unknown" or not end:
            issue("unresolved", "transport", key)
        elif (receipt.get("operation_id", op) != op or status != end["provider_outcome"] or
              "http_status" in receipt and receipt["http_status"] != end.get("http_status")):
            issue("conflicting", "transport", key)
        else:
            receipts["matched"] += 1



PAIRS = {
    "START_COMMITTED": "RESULT_COMMITTED", "NOTE_RUN_STARTED": "NOTE_RUN_FINISHED",
    "GRAPH_RUN_STARTED": "GRAPH_RUN_FINISHED", "HARNESS_MODEL_REQUEST": "HARNESS_MODEL_OUTCOME",
    "HARNESS_PASS_STARTED": "HARNESS_PASS_ENDED", "ORIGINAL_STARTED": "ORIGINAL_FINISHED",
}
PAIRS.update({v: k for k, v in PAIRS.items()})


def caller_matches(events, op, close, attempt, number, stage, success):
    """Bind a writer or checker to its own result, including coordinator timeouts."""
    if not close or close.get("writer_round") != number or close["provider_stage"] != stage:
        return False
    purpose = "check" if stage == "check" else "retry" if number == 2 else "query"
    if close["job"] != "answer" or close["purpose"] != purpose:
        return False
    if success:
        return bool(attempt and close.get("winner_id") == attempt and close["provider_outcome"] == "ok")
    if close["provider_outcome"] == "ok":
        return False
    if attempt:
        return (op, "PROVIDER_FINISHED", close["request_id"], attempt) in events
    # A refusal before sending or an unattributable timeout across two sends.
    return not close["dispatch_count"] or (close["dispatch_count"] > 1 and close["provider_outcome"] == "timeout")


def checker_matches(events, op, closes, number, verdict):
    state = verdict["check_state"]
    request, attempt = verdict.get("check_request_id"), verdict.get("check_attempt_id")
    if state != "done" and verdict["verdict"] != "unchecked":
        return False
    if state == "no_time":
        return not closes and not request and not attempt
    if len(closes) != 1:
        return False
    close = closes[0]
    if not caller_matches(events, op, close, attempt, number, "check", state == "done"):
        return False
    reason = close.get("provider_reason")
    if not request:
        # A gate or the ledger denied the check before CloudJob.call.
        return (close["provider_outcome"] == "refused" and not close["dispatch_count"] and
                (reason == "cap" and state == "daily_cap_reached" or
                 reason == "held" and state in {"failed", "unavailable"}))
    if request != close["request_id"]:
        return False
    return state == "done" or reason in {
        "timed_out": {"timeout"}, "bad_answer": {"bad_answer", "length"},
        "failed": {"key", "unauthorized"}, "unavailable": {"rate_limited", "server_error", "unreachable", "other"},
    }.get(state, ())


def answer_lineage(report, events, op, candidates, checkers):
    """Compare each judged round separately. A failed retry leaves the first judgment in effect."""
    issue = report.issue
    written = events.get((op, "ANSWER_WRITTEN"))
    checked = events.get((op, "ANSWER_CHECKED"))
    first, retry = (events.get((op, "ANSWER_ROUND", n)) for n in (1, 2))
    if retry and (not first or first["parse_state"] != "parsed"):
        issue("unresolved", "repair_round", (op, "ANSWER_ROUND", 2))

    statements = kept = 0
    verdicts = Counter()
    state = "not_run"
    for number, writer in enumerate((first, retry), 1):
        if not writer:
            continue
        key = (op, "ANSWER_ROUND", number)
        close = events.get((op, "PROVIDER_CLOSED", writer["request_id"]))
        parsed = writer["parse_state"] == "parsed"
        if not caller_matches(events, op, close, writer.get("attempt_id"), number, "answer", parsed):
            issue("unresolved", "writer_attempt", key)
        ordered = sorted(candidates[number], key=lambda k: k[-1])
        if not parsed:
            if ordered or writer.get("statements", 0):
                issue("conflicting", "writer_count", key)
            continue
        statements, kept = len(ordered), 0
        if statements != writer["statements"]:
            issue("conflicting", "writer_count", key)
        check_number = 0
        checker = None
        for ordinal, candidate in enumerate(ordered, 1):
            suffix = candidate[2:]
            if ordinal != suffix[-1] or (writer["request_id"], writer["attempt_id"]) != suffix[1:3]:
                issue("conflicting", "writer_candidate", candidate)
            retained = events.get((op, "ANSWER_RETAINED", *suffix))
            removal = events.get((op, "ANSWER_REMOVAL", *suffix))
            verdict = events.get((op, "ANSWER_VERDICT", *suffix))
            if bool(retained) == bool(removal):
                issue("unresolved", "statement_decision", candidate)
                continue
            if retained:
                kept += 1
                if retained["statement_id"] != f"s{kept}":
                    issue("conflicting", "statement_id", (op, "ANSWER_RETAINED", *suffix))
            elif removal["writer_attempt"] != number:
                issue("conflicting", "removal_round", (op, "ANSWER_REMOVAL", *suffix))
            meaning = bool(removal) and removal["category"] == "meaning"
            if retry and number == 1 and (retained or meaning or verdict):
                issue("conflicting", "repair_decision", candidate)
            if not verdict:
                if meaning or retained and (checked or checkers or written and "check_state" in written):
                    issue("missing", "verdict", candidate)
                continue
            key = (op, "ANSWER_VERDICT", *suffix)
            result = verdict["verdict"]
            if not (retained if result in {"supported", "not_needed"} else meaning):
                issue("conflicting", "verdict_decision", key)
            verdicts[result] += 1
            if result == "not_needed":
                if state == "not_run":
                    state = "not_needed"
                continue
            check_number += 1
            state = verdict["check_state"]
            identity = (state, verdict.get("check_request_id"), verdict.get("check_attempt_id"))
            if check_number != verdict["check_ordinal"] or checker and checker != identity:
                issue("conflicting", "checker_sequence", key)
            checker = identity
            if not checker_matches(events, op, checkers, number, verdict):
                issue("unresolved", "checker_attempt", key)

    checkable = sum(verdicts.values()) - verdicts["not_needed"]
    if checkers and not checkable:
        issue("missing", "checker_verdict", (op, "ANSWER_VERDICT"))
    if checked:
        counts = {name: verdicts[name] for name in ("supported", "contradicted", "unsupported", "overstated", "unchecked")}
        counts.update(checkable=checkable, check_state=state)
        if not verdicts or any(checked.get(k, v) != v for k, v in counts.items()):
            issue("conflicting", "checker_summary", (op, "ANSWER_CHECKED"))
    if written:
        totals = dict(statements=statements, kept=kept, retried=int(bool(retry)), check_state=state)
        parsed = bool(first and first["parse_state"] == "parsed")
        if (any(written.get(k, v) != v for k, v in totals.items()) or
                (written["state"] == "answered") != bool(kept) or
                (written["state"] in {"answered", "not_found", "rejected"}) != parsed):
            issue("conflicting", "answer_totals", (op, "ANSWER_WRITTEN"))


def lineage(report, events):
    issue = report.issue
    groups = defaultdict(Counter)
    by_note = defaultdict(Counter)
    by_round = defaultdict(lambda: defaultdict(list))
    checkers = defaultdict(list)
    citations = {}
    for key, row in events.items():
        op, block = key[:2]
        groups[op][block] += 1
        if block == "GRAPH_ASSERTION_RESULT":
            by_note[op, row["run_id"], row["run"]][row["outcome"]] += 1
        if block == "ANSWER_CANDIDATE":
            by_round[op][row["writer_round"]].append(key)
        if block == "PROVIDER_CLOSED" and row["provider_stage"] == "check":
            checkers[op].append(row)
        if block in ("CITATION_ISSUED", "CITATION_CONTEXT_ISSUED"):
            if key[2] in citations:
                issue("conflicting", "citation_reused", key)
            citations[key[2]] = row.get("answer_operation_id", op), row

    for op, tally in groups.items():
        if tally["CITATION_REQUESTED"]:
            requested = events[op, "CITATION_REQUESTED"]
            for block in ("CITATION_DECODED", "CITATION_REJECTED", "CITATION_FAILED", "CITATION_CANCELLED", "CITATION_RETURNED"):
                result = events.get((op, block))
                if result and requested["channel"] != result["channel"]:
                    issue("conflicting", "citation_channel", (op, block))
        if tally["GRAPH_RUN_REQUESTED"]:
            if tally["GRAPH_RUN_REFUSED"] + tally["GRAPH_RUN_STARTED"] + tally["GRAPH_SCHEDULE_FAILED"] != 1:
                issue("unresolved", "admission", (op, "GRAPH_RUN_REQUESTED"))
        elif tally["GRAPH_RUN_STARTED"] or tally["GRAPH_RUN_REFUSED"] or tally["GRAPH_SCHEDULE_DUE"]:
            issue("missing", "admission_request", (op, "GRAPH_RUN_REQUESTED"))
        if tally["ANSWER_WRITTEN"] or tally["ANSWER_ROUND"] or tally["ANSWER_CHECKED"]:
            answer_lineage(report, events, op, by_round[op], checkers[op])
        if tally["ANSWER_SEARCH"] or tally["ANSWER_ROUND"]:
            if tally["ANSWER_WRITTEN"] + tally["ANSWER_REFUSED"] + tally["ANSWER_FAILED"] != 1:
                issue("unresolved", "answer_summary", (op, "ANSWER_SEARCH"))
        terminals = sum(tally[k] for k in ("CITATION_RETURNED", "CITATION_REJECTED", "CITATION_CANCELLED", "CITATION_FAILED"))
        if terminals != tally["CITATION_REQUESTED"] or tally["CITATION_DECODED"] and not terminals:
            issue("unresolved", "citation_terminal", (op, "CITATION_REQUESTED"))

    for key, row in events.items():
        op, block, *suffix = key
        if block == "BLOB_OPENED":
            if sum((op, b, *suffix) in events for b in ("BLOB_CLOSED", "BLOB_CLOSE_FAILED")) != 1:
                issue("unresolved", "descriptor", key)
        if block in ("BLOB_CLOSED", "BLOB_CLOSE_FAILED", "BLOB_VERIFIED") and (op, "BLOB_OPENED", *suffix) not in events:
            issue("missing", "descriptor", key)
        if block == "HARNESS_PASS_ENDED" and row.get("uncertain"):
            issue("unresolved", "budget", key)
        if block == "GRAPH_RUN_FINISHED" and row.get("evidence_issue"):
            issue("unresolved", "graph_summary", key)
        if block in ("NOTE_RUN_FINISHED", "GRAPH_RUN_FINISHED") and row["reason"] == "unknown":
            issue("unresolved", "reason", key)
        if block in PAIRS and (op, PAIRS[block], *suffix) not in events:
            issue("missing", "pair", (op, PAIRS[block], *suffix))
        if (block == "PROVIDER_CLOSED" and row["provider_stage"] == "answer"
                and row["purpose"] in {"query", "retry"} and (op, "ANSWER_WRITTEN") in events):
            writer = events.get((op, "ANSWER_ROUND", row.get("writer_round")))
            held = row["provider_outcome"] == "refused" and row.get("provider_reason") == "held" and not row["dispatch_count"]
            if not held and (not writer or writer["request_id"] != row["request_id"]):
                issue("unresolved", "writer_call", key)
        if block == "PROVIDER_DISPATCHED" and row["provider_stage"] == "graph_harness":
            reservation = (op, "HARNESS_MODEL_REQUEST", row["run_id"], row["run"], row["stage"],
                           row["pass"], row["request_id"], row["request"])
            if reservation not in events:
                issue("missing", "reservation", key)
        if block == "ANSWER_SPEND":
            other = "reserved" if row["spend_state"] == "settled" else "settled"
            if (op, block, row["ledger_row"], other) not in events:
                issue("missing", "ledger", key)
        if block == "CLAIMS_HANDED":
            counts = by_note[(op, *suffix)]
            if sum(counts.values()) != row["claims"] or any(counts[k] != row[k] for k in ("recorded", "unchanged", "refused")):
                issue("conflicting", "assertion_summary", key)
        if block == "GRAPH_ASSERTION_RESULT" and (op, "CLAIMS_HANDED", *suffix[:2]) not in events:
            issue("missing", "assertion_summary", key)
        if block == "ANSWER_SEARCH" and (row["search_operation_id"], "QUERY_ANSWERED") not in events:
            issue("missing", "retrieval", key)
        if block == "ANSWER_WRITTEN":
            search = events.get((op, "ANSWER_SEARCH"))
            if not search or any(search[name] != row[name] for name in ("search_operation_id", "search_reused")):
                issue("conflicting", "retrieval_link", key)
            if (op, "ANSWER_PASSAGES") not in events:
                issue("missing", "passage_summary", key)
        if block == "ANSWER_CANDIDATE" and (op, "ANSWER_ROUND", row["writer_round"]) not in events:
            issue("missing", "writer_round", key)
        if block == "ANSWER_QUOTE" and row["quote_state"] == "miss":
            if events.get((op, "ANSWER_REMOVAL", *suffix[:4]), {}).get("category") != "quote":
                issue("conflicting", "quote_decision", key)
        if "candidate" in row and (op, "ANSWER_CANDIDATE", *suffix[:4]) not in events:
            issue("missing", "candidate", key)
        if block in ("CITATION_RETURNED", "CITATION_VALIDATED", "CITATION_CANCELLED", "CITATION_FAILED", "CITATION_REJECTED"):
            decoded = events.get((op, "CITATION_DECODED"))
            if decoded and any(row.get(k) != decoded.get(k) for k in
                               ("channel", "citation_id", "answer_operation_id", "mode", "purpose", "statement", "passage", "choice")):
                issue("conflicting", "citation_read", key)
        if block == "CITATION_RETURNED":
            if row["fallback"] != (row["kind"] == "passage"):
                issue("conflicting", "fallback", key)
            if (op, "CITATION_VALIDATED") not in events or (op, "CITATION_DECODED") not in events:
                issue("unresolved", "validation", key)
            if not row["fallback"]:
                if "fragment_sha256" not in row or "fragment_bytes" not in row:
                    issue("missing", "fragment", key)
                if report.arrivals.setdefault(op, "unknown") == "unknown":
                    issue("unresolved", "arrival", key)
        if "citation_id" in row and "answer_operation_id" in row:
            owner, parent = citations.get(row["citation_id"], (None, {}))
            if owner != row["answer_operation_id"] or any(
                    row[k] != parent[k] for k in ("channel", "passage", "statement", "purpose", "version_sha256",
                                                   "note_sha256", "epoch", "file_sha256", "digest")
                    if k in row and k in parent):
                issue("conflicting", "citation_owner", key)
        if "preview_operation_id" in row:
            read = events.get((row["preview_operation_id"], "CITATION_VALIDATED"))
            if not read or read.get("citation_id") != row.get("citation_id"):
                issue("unresolved", "original_parent", key)
        if "offered_by" in row and row.get("reason") != "invalid_choice":
            if (row["offered_by"], "CITATION_CHOICE", row.get("citation_id"), row.get("choice")) not in events:
                # Invalid choices can be decoded and then rejected.
                if events.get((op, "CITATION_REJECTED"), {}).get("reason") != "invalid_choice":
                    issue("missing", "choice", key)


def main():
    operation = str(uuid.uuid4())

    def log(block, **facts):
        print(json.dumps(dict(block=block, operation_id=operation, **facts)), file=sys.stderr, flush=True)

    log("RECONCILIATION_STARTED")
    try:
        capture = Capture(*arguments(sys.argv[1:]))
        capture.read(sys.stdin.buffer)
        capture.run()
        result = capture.report.render(operation)
    except (OSError, MemoryError, KeyboardInterrupt):
        result = dict(operation_id=operation, coverage="incomplete", reason="interrupted")
    except (ValueError, KeyError, TypeError, OverflowError):
        result = dict(operation_id=operation, coverage="invalid", reason="invalid_input")
    code = {"complete": 0, "incomplete": 1, "invalid": 2}[result["coverage"]]
    print(json.dumps(result, sort_keys=True, separators=(",", ":")), flush=True)
    log("RECONCILIATION_FAILED" if code else "RECONCILIATION_COMPLETED", coverage=result["coverage"], exit_code=code)
    return code


if __name__ == "__main__":
    sys.exit(main())
