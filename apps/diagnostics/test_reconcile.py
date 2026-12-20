"""End-to-end CLI checks with independent expectations and producer-shaped observations."""

import json
from pathlib import Path
import random
import subprocess
import sys
import unittest
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
A, G, P, C, ORIGINAL = (str(uuid4()) for _ in range(5))
R, T, H, LINK = (str(uuid4()) for _ in range(4))
RUN = "01a00000-0000-7000-8000-0000000000aa"
NOTE = "01a00000-0000-7000-8000-0000000000ab"
MODEL = dict(provider_stage="answer", request_id=R)
NOTE_KEY = dict(run_id=RUN, run=NOTE)
STEP = dict(unit="b"*32, epoch=0, item_id=NOTE, sha256="c"*64, step="convert")
SCOPE = dict(workspace="demo", capture="rehearsal")


def inventory(*ops, internal=(), links=()):
    return dict(**SCOPE, kind="inventory", empty=not ops, build="abcdef0",
                operations=ops, internal=internal, links=links)


def expect(op, block, **fields):
    return dict(**SCOPE, kind="expect", event=dict(operation_id=op, block=block, **fields))


def event(op, block, **fields):
    operation = {"operation": op} if op == P else {"operation_id": op}
    return dict(**SCOPE, kind="event", event=dict(workspace="demo", block=block, **operation, **fields))


def client(op, outcome="ok", **fields):
    return dict(**SCOPE, kind="client", operation_id=op, outcome=outcome, **fields)


def transport(attempt, outcome):
    return dict(**SCOPE, kind="transport", attempt_id=attempt, outcome=outcome, http_status=200)


def capture():
    # A controlled two-attempt writer with the hedge winning, the first
    # attempt locally cancelled and its physical completion still observed.
    manifest = [
        inventory(A, G, P, C, ORIGINAL, internal=[P, ORIGINAL], links=[[P, G]]),
        expect(A, "PROVIDER_REQUESTED", **MODEL),
        expect(A, "PROVIDER_DISPATCHED", **MODEL, attempt_id=T, attempt_kind="initial"),
        expect(A, "PROVIDER_DISPATCHED", **MODEL, attempt_id=H, attempt_kind="hedge", parent_attempt_id=T),
        expect(A, "PROVIDER_FINISHED", **MODEL, attempt_id=T, provider_outcome="cancelled"),
        expect(A, "PROVIDER_FINISHED", **MODEL, attempt_id=H, provider_outcome="ok"),
        expect(A, "PROVIDER_CANCELLED", **MODEL, attempt_id=T),
        expect(A, "PROVIDER_CLOSED", **MODEL, winner_id=H, dispatch_count=2),
        expect(A, "QUERY_ANSWERED", units=1),
        expect(A, "ANSWER_SEARCH", search_operation_id=A),
        expect(A, "ANSWER_ROUND", writer_round=1, attempt_id=H, statements=1),
        expect(A, "ANSWER_CANDIDATE", writer_round=1, request_id=R, attempt_id=H, candidate=1),
        expect(A, "ANSWER_RETAINED", writer_round=1, request_id=R, attempt_id=H, candidate=1, statement_id="s1"),
        expect(A, "ANSWER_PASSAGES"),
        expect(A, "ANSWER_WRITTEN", kept=1, state="answered"),
        expect(A, "CLIENT", outcome="ok"),
        expect(P, "START_COMMITTED", **STEP, event=3),
        expect(P, "RESULT_COMMITTED", **STEP, event=4, outcome="done", note_sha256="e"*64),
        expect(G, "NOTE_RUN_STARTED", **NOTE_KEY, epoch=0),
        expect(G, "NOTE_RUN_FINISHED", **NOTE_KEY, result="done", claims=1),
        expect(G, "GRAPH_ASSERTION_RESULT", **NOTE_KEY, batch=0, claim=0, outcome="recorded", assertion_sha256="a"*64),
        expect(G, "CLAIMS_HANDED", **NOTE_KEY, recorded=1),
        expect(G, "CLIENT", outcome="ok"),
        expect(A, "CITATION_ISSUED", citation_id=LINK, passage=1),
        expect(C, "CITATION_REQUESTED", channel="http"),
        expect(C, "CITATION_DECODED", citation_id=LINK, answer_operation_id=A),
        expect(C, "CITATION_VALIDATED", version_sha256="f"*64),
        expect(C, "CITATION_RETURNED", page=2, fragment_sha256="a"*64),
        expect(C, "CLIENT", outcome="ok", target="1"*64),
        expect(ORIGINAL, "ORIGINAL_STARTED", preview_operation_id=C),
        expect(ORIGINAL, "ORIGINAL_FINISHED", outcome="completed"),
    ]
    caller = dict(job="answer", purpose="query", writer_round=1, provider_stage="answer", request_id=R)
    candidate = dict(request_id=R, attempt_id=H, writer_round=1, candidate=1)
    cite = dict(citation_id=LINK, purpose="citation", channel="http", statement="s1", passage=1,
                version_sha256="f"*64, digest="c"*64, note_sha256="e"*64, epoch=0)
    read = dict(**cite, answer_operation_id=A, mode="exact")
    original = dict(channel="http", answer_operation_id=A, preview_operation_id=C, citation_id=LINK)
    observations = [
        event(A, "PROVIDER_REQUESTED", **caller),
        event(A, "PROVIDER_DISPATCHED", **caller, attempt_id=T, attempt_kind="initial"),
        event(A, "PROVIDER_DISPATCHED", **caller, attempt_id=H, attempt_kind="hedge", parent_attempt_id=T),
        event(A, "PROVIDER_FINISHED", **caller, attempt_id=H, http_status=200, body_complete=True, provider_outcome="ok"),
        event(A, "PROVIDER_CANCELLED", **caller, attempt_id=T, dispatched=True),
        event(A, "PROVIDER_CLOSED", **caller, dispatch_count=2, provider_outcome="ok", winner_id=H),
        event(A, "PROVIDER_FINISHED", **caller, attempt_id=T, http_status=200, body_complete=False, local_cancel=True,
              provider_outcome="cancelled", provider_reason="local_cancel"),
        event(A, "QUERY_ANSWERED", notes=1, units=1),
        event(A, "ANSWER_SEARCH", search_operation_id=A, search_reused=False, units=1),
        event(A, "ANSWER_ROUND", writer_round=1, request_id=R, attempt_id=H, parse_state="parsed", statements=1),
        event(A, "ANSWER_CANDIDATE", **candidate, reply_cites=1, reply_facts_listed=0),
        event(A, "ANSWER_RETAINED", **candidate, statement_id="s1"),
        event(A, "ANSWER_PASSAGES", sent_passages="sha256:" + "c"*64 + ":lead1"),
        event(A, "ANSWER_WRITTEN", search_operation_id=A, search_reused=False, state="answered", kept=1, statements=1),
        event(P, "START_COMMITTED", **STEP, event=3, recovering=False),
        event(P, "RESULT_COMMITTED", **STEP, event=4, outcome="done", reason="-", note_sha256="e"*64),
        event(G, "NOTE_RUN_STARTED", **NOTE_KEY, content_id="sha256:"+"c"*64, epoch=0, note_sha256="e"*64),
        event(G, "NOTE_RUN_FINISHED", **NOTE_KEY, result="done", reason="-", claims=1),
        event(G, "GRAPH_ASSERTION_RESULT", **NOTE_KEY, batch=0, claim=0, action="written", outcome="recorded",
              assertion_sha256="a"*64),
        event(G, "CLAIMS_HANDED", **NOTE_KEY, claims=1, recorded=1, unchanged=0, refused=0),
        event(A, "CITATION_ISSUED", **cite, kind="page"),
        event(C, "CITATION_REQUESTED", channel="http"),
        event(C, "CITATION_DECODED", **read, kind="page"),
        event(C, "CITATION_VALIDATED", **read),
        event(C, "CITATION_RETURNED", **read, fallback=False, kind="page", page=2, fragment_sha256="a"*64,
              fragment_bytes=12, reason="ready"),
        event(ORIGINAL, "ORIGINAL_STARTED", **original, stage="request"),
        event(ORIGINAL, "ORIGINAL_FINISHED", **original, stage="read", outcome="completed"),
        transport(H, "ok"), transport(T, "cancelled"), client(C, target="1"*64), client(A), client(G)
    ]
    return manifest, observations


def repair_capture(parse):
    """One rejected candidate, then two new candidates or a failed second call."""
    rows = [inventory(A), client(A), expect(A, "CLIENT", outcome="ok")]

    def pair(block, key=None, **fields):
        rows.extend([expect(A, block, **(key or {})), event(A, block, **(key or {}), **fields)])

    def call(request, attempt, purpose, number, result, **extra):
        stage = "check" if purpose == "check" else "answer"
        caller = dict(request_id=request, provider_stage=stage, writer_round=number, purpose=purpose, job="answer", **extra)
        send = dict(**caller, attempt_id=attempt)
        reason = {} if result == "ok" else dict(provider_reason="timeout" if result == "timeout" else "bad_answer")
        pair("PROVIDER_REQUESTED", caller)
        pair("PROVIDER_DISPATCHED", send, attempt_kind="initial")
        pair("PROVIDER_FINISHED", send, provider_outcome=result, http_status=200, body_complete=result != "timeout", **reason)
        close = reason or dict(winner_id=attempt)
        pair("PROVIDER_CLOSED", caller, dispatch_count=1, provider_outcome=result, **close)
        rows.append(transport(attempt, result))
        return dict(request_id=request, attempt_id=attempt, writer_round=number)

    pair("QUERY_ANSWERED", notes=1, units=1)
    pair("ANSWER_SEARCH", search_operation_id=A, search_reused=False, units=1)
    one = call(R, H, "query", 1, "ok")
    pair("ANSWER_ROUND", one, parse_state="parsed", statements=1)
    pair("ANSWER_CANDIDATE", dict(**one, candidate=1), reply_cites=1, reply_facts_listed=0)
    pair("ANSWER_REMOVAL", dict(**one, candidate=1), writer_attempt=1, stage="language", category="wrong_language")
    result = {"parsed": "ok", "invalid": "failed", "unavailable": "timeout"}[parse]
    two = call(str(uuid4()), str(uuid4()), "retry", 2, result, repair_of=H)
    parsed = parse == "parsed"
    pair("ANSWER_ROUND", two, parse_state=parse, **({"statements": 2} if parsed else {}))
    if parsed:
        first = dict(**two, candidate=1)
        second = dict(**two, candidate=2)
        for candidate in (first, second):
            pair("ANSWER_CANDIDATE", candidate, reply_cites=1, reply_facts_listed=0)
        checker = call(str(uuid4()), str(uuid4()), "check", 2, "ok")
        pair("ANSWER_VERDICT", first, check_ordinal=1, check_state="done", verdict="supported",
             check_request_id=checker["request_id"], check_attempt_id=checker["attempt_id"])
        pair("ANSWER_CHECKED", check_state="done", checkable=1, supported=1)
        pair("ANSWER_RETAINED", first, statement_id="s1")
        pair("ANSWER_REMOVAL", second, writer_attempt=2, stage="citation", category="passage")
    pair("ANSWER_PASSAGES", sent_passages="sha256:" + "c"*64 + ":lead1")
    pair("ANSWER_WRITTEN", search_operation_id=A, search_reused=False, state="answered" if parsed else "rejected",
         kept=int(parsed), statements=2 if parsed else 1, check_state="done" if parsed else "not_run", retried=1)
    return rows


def stream(rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


class Reader(unittest.TestCase):
    def invoke(self, rows, code, operation=None):
        cmd = [sys.executable, "-B", str(ROOT / "reconcile.py"), "--workspace", "demo", "--capture", "rehearsal"]
        if operation:
            cmd.extend(["--operation", operation])
        proc = subprocess.run(cmd, input=rows if isinstance(rows, bytes) else stream(rows),
                              capture_output=True, timeout=10)
        self.assertNotIn(b"private_marker", proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, code, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        start, end = map(json.loads, proc.stderr.splitlines())
        self.assertEqual(start["block"], "RECONCILIATION_STARTED")
        self.assertEqual(start["operation_id"], report["operation_id"])
        self.assertEqual(end["operation_id"], report["operation_id"])
        self.assertEqual(end["exit_code"], code)
        self.assertEqual(report["coverage"], ("complete", "incomplete", "invalid")[code])
        return report

    def test_order_workspace_and_link_selection(self):
        manifest, observed = capture()
        rows = manifest + observed + [dict(row, workspace="other") for row in observed]
        random.Random(819).shuffle(rows)
        self.assertEqual(self.invoke(rows, 0)["destination"][C], "correct")
        focused = self.invoke(rows[::-1], 0, ORIGINAL)
        self.assertEqual(set(focused["operations"]), {C, ORIGINAL, A})
        self.assertEqual(set(self.invoke(rows, 0, P)["operations"]), {P, G})
        self.invoke(rows, 1, str(uuid4()))

    def test_remove_each_boundary(self):
        manifest, observed = capture()
        for i, row in enumerate(observed):
            with self.subTest(i=i, kind=row["kind"]):
                report = self.invoke(manifest + observed[:i] + observed[i+1:], 1)
                self.assertGreater(report["counts"].get("missing", 0), 0)

    def test_entire_operation_and_pair(self):
        manifest, observed = capture()
        for op in (G, P):
            keep = [r for r in observed if op not in r.get("event", r).values()]
            self.assertFalse(self.invoke(manifest+keep, 1)["operations"][op]["observed"])
            self.invoke([r for r in manifest if op not in r.get("event", {}).values()] + keep, 1)
        self.invoke(manifest + observed + [r for r in observed if P in r.get("event", {}).values()], 1)

    def test_balanced_replacement_and_parent_swap(self):
        for target, fields in (("PROVIDER_FINISHED", {"attempt_id": T}),
                               ("PROVIDER_DISPATCHED", {"parent_attempt_id": H}),
                               ("NOTE_RUN_FINISHED", {"run": RUN}),
                               ("RESULT_COMMITTED", {"note_sha256": "a"*64}),
                               ("CITATION_RETURNED", {"page": 3})):
            manifest, observed = capture()
            rows = [r["event"] for r in observed if r.get("event", {}).get("block") == target]
            rows[-1 if target == "PROVIDER_DISPATCHED" else 0].update(fields)
            report = self.invoke(manifest + observed, 1)
            self.assertTrue(any(i["block"] == target for i in report["issues"]))

    def test_wrong_is_separate_from_unobserved_and_conflicting(self):
        manifest, observed = capture()
        observed = [r for r in observed if r.get("operation_id") != C]
        rows = manifest + observed
        self.assertEqual(self.invoke(rows, 1)["destination"][C], "unknown")
        wrong = rows + [client(C, target="2"*64)]
        self.assertEqual(self.invoke(wrong, 0)["destination"][C], "wrong")
        self.invoke(wrong + [client(C, target="1"*64)], 1)
        self.invoke(rows + [client(C)], 1)
        self.invoke(wrong + [transport(H, "cut")], 1)

    def test_refused_unsent_and_unknown(self):
        denied = dict(provider_stage="embed", request_id=R, purpose="probe", job="embed")
        rows = [inventory(A), expect(A, "PROVIDER_REQUESTED", **denied),
                expect(A, "PROVIDER_CLOSED", **denied, dispatch_count=0),
                expect(A, "CLIENT", outcome="refused"), client(A, "refused"),
                event(A, "PROVIDER_REQUESTED", **denied),
                event(A, "PROVIDER_CLOSED", **denied, dispatch_count=0, provider_outcome="refused", provider_reason="held")]
        self.assertEqual(self.invoke(rows, 0)["stages"]["PROVIDER_CLOSED"]["refused"], 1)
        rows[-1]["event"]["provider_outcome"] = "unknown"
        self.invoke(rows, 1)

    def test_distinguish_skipped_checks_and_ignored_quotes_from_missing_evidence(self):
        manifest, observed = capture()
        writer = dict(request_id=R, attempt_id=H, candidate=1, writer_round=1)
        for block, keys, fields, code in (
            ("ANSWER_VERDICT", {}, dict(check_ordinal=0, verdict="not_needed"), 0),
            ("ANSWER_VERDICT", {}, dict(check_ordinal=1, verdict="not_needed"), 2),
            ("ANSWER_VERDICT", {}, dict(check_ordinal=0, verdict="not_needed", check_state="done"), 2),
            ("ANSWER_VERDICT", {}, dict(check_ordinal=1, verdict="unchecked"), 1),
            ("ANSWER_VERDICT", {}, dict(check_ordinal=1, verdict="unchecked", check_state="no_time"), 1),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="ignored"), 0),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="ignored", passage=0), 2),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="text"), 1),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="context", passage=0), 2),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="miss", passage=1), 2),
            ("ANSWER_QUOTE", dict(quote_ordinal=1), dict(quote_state="miss", passage=0), 1),
        ):
            with self.subTest(block=block, fields=fields):
                self.invoke(manifest + observed + [
                    expect(A, block, **writer, **keys), event(A, block, **writer, **keys, **fields)], code)

    def test_product_check_precedes_claim_and_retains_multiplicity(self):
        def held(offset):
            return dict(**NOTE_KEY, reason="product_not_named", **{"from": offset})

        first, second = held(31), held(96)
        manifest = [inventory(G, internal=[G])] + [
            expect(G, "CLAIM_WITHHELD", **fields) for fields in (first, second, first)]
        observed = [event(G, "CLAIM_WITHHELD", **fields) for fields in (second, first, first)]
        intact = self.invoke(manifest + observed, 0)
        self.assertEqual(intact["stages"]["CLAIM_WITHHELD"]["matched"], 3)
        self.invoke(manifest + observed[:-1], 1)
        self.invoke(manifest + observed[:-1] + observed[:1], 1)
        self.invoke(manifest + observed + observed[:1], 1)
        self.invoke(manifest + observed + [event(G, "CLAIM_WITHHELD", **first, claim=1)], 2)
        self.invoke(manifest + observed + [event(G, "CLAIM_WITHHELD", **first, bytes=4)], 2)
        self.invoke([inventory(G), event(G, "CLAIM_WITHHELD", **NOTE_KEY,
                                         reason="span_ambiguous", **{"from": 31})], 2)

    def test_cut_and_caller_acceptance_are_independent(self):
        for reason, complete in (("length", True), ("incomplete", False)):
            manifest, observed = capture()
            close = next(r["event"] for r in manifest if r.get("event", {}).get("block") == "PROVIDER_CLOSED")
            close["provider_outcome"] = "ok"
            for row in manifest + observed:
                fields = row.get("event", {})
                if fields.get("block") == "PROVIDER_FINISHED" and fields["attempt_id"] == H:
                    fields["provider_outcome"] = "cut"
                    if row["kind"] == "event":
                        fields.update(provider_reason=reason, body_complete=complete)
                        finish = fields
                if row["kind"] == "transport" and row["attempt_id"] == H:
                    row["outcome"] = "cut"
                    witness = row
            rows = manifest + observed
            report = self.invoke(rows[::-1], 0)
            self.assertEqual(report["providers"]["answer"]["PROVIDER_FINISHED.cut"], 1)
            self.assertEqual(report["providers"]["answer"]["PROVIDER_CLOSED.ok"], 1)
            self.assertEqual(report["providers"]["answer"]["accepted_cut"], 1)
            self.invoke([r for r in rows if r.get("event", {}).get("block") != "ANSWER_ROUND"], 1)
            witness["outcome"] = "ok"
            self.invoke(rows, 1)
            witness["outcome"] = "cut"
            finish["body_complete"] = not complete
            self.invoke(rows, 1)
            finish["body_complete"] = complete
            finish["provider_reason"] = "stream_cut"
            self.invoke(rows, 1)
            finish["provider_reason"] = reason
            del close["winner_id"]
            self.invoke(rows, 1)

    def test_success_requires_transport_completion(self):
        for patch in ({"body_complete": False}, {"provider_reason": "incomplete"}, {"http_status": 500}, {}):
            manifest, observed = capture()
            finish = next(r["event"] for r in observed if r.get("event", {}).get("block") == "PROVIDER_FINISHED")
            if patch:
                finish.update(patch)
            else:
                del finish["body_complete"]
            with self.subTest(patch=patch):
                report = self.invoke(manifest + observed, 1)
                self.assertTrue(any(i["block"] == "PROVIDER_FINISHED" for i in report["issues"]))

    def test_summary_uses_last_parsed_writer_and_reconciles_decisions(self):
        for parse in ("parsed", "invalid", "unavailable"):
            with self.subTest(parse=parse):
                rows = repair_capture(parse)
                self.invoke(rows[::-1], 0)
                summary = next(r["event"] for r in rows if r["kind"] == "event" and r["event"]["block"] == "ANSWER_WRITTEN")
                for field, changed in (("statements", 1 if parse == "parsed" else 0),
                                       ("kept", 0 if parse == "parsed" else 1), ("retried", 0)):
                    original = summary[field]
                    summary[field] = changed
                    self.assertIn("answer_totals", [i["reason"] for i in self.invoke(rows, 1)["issues"]])
                    summary[field] = original
        rows = repair_capture("parsed")
        for block, field, wrong in (("ANSWER_REMOVAL", "writer_attempt", 2), ("ANSWER_RETAINED", "statement_id", "s2"),
                                    ("ANSWER_CHECKED", "supported", 0), ("ANSWER_WRITTEN", "check_state", "not_run")):
            item = next(r["event"] for r in rows if r["kind"] == "event" and r["event"]["block"] == block)
            original = item[field]
            item[field] = wrong
            self.invoke(rows, 1)
            item[field] = original

    def test_checker_needs_its_own_call_and_winning_attempt(self):
        rows = repair_capture("parsed")
        verdict = next(r["event"] for r in rows if r["kind"] == "event" and r["event"]["block"] == "ANSWER_VERDICT")
        original = verdict.copy()
        for dropped in (("check_request_id",), ("check_attempt_id",), ("check_request_id", "check_attempt_id")):
            for name in dropped:
                del verdict[name]
            self.invoke(rows, 1)
            verdict.update(original)
        for wrong in (dict(check_attempt_id=T), dict(check_request_id=R, check_attempt_id=H), dict(check_ordinal=2),
                      dict(verdict="unsupported"), dict(check_state="failed")):
            verdict.update(wrong)
            self.invoke(rows, 1)
            verdict.update(original)
        missing = [r for r in rows if r.get("event", {}).get("provider_stage") != "check"
                   and r.get("attempt_id") != verdict["check_attempt_id"]]
        self.invoke(missing, 1)
        self.invoke([r for r in rows if r.get("event", {}).get("block") != "ANSWER_VERDICT"], 1)

    def test_checker_cannot_use_another_completed_hedge(self):
        rows = repair_capture("parsed")
        trace = [r["event"] for r in rows if r["kind"] == "event" and r["event"].get("provider_stage") == "check"]
        close = next(r for r in trace if r["block"] == "PROVIDER_CLOSED")
        close["dispatch_count"] = 2
        request = dict(request_id=close["request_id"], provider_stage="check", attempt_id=T)
        caller = dict(**request, writer_round=2, purpose="check", job="answer")
        parent = dict(parent_attempt_id=close["winner_id"])
        rows.extend([expect(A, "PROVIDER_DISPATCHED", **request, **parent),
                     event(A, "PROVIDER_DISPATCHED", **caller, attempt_kind="hedge", **parent),
                     expect(A, "PROVIDER_FINISHED", **request),
                     event(A, "PROVIDER_FINISHED", **caller, http_status=200, body_complete=True, provider_outcome="ok"),
                     transport(T, "ok")])
        self.invoke(rows, 0)
        verdict = next(r["event"] for r in rows if r["kind"] == "event" and r["event"]["block"] == "ANSWER_VERDICT")
        verdict["check_attempt_id"] = T
        self.assertIn("checker_attempt", [i["reason"] for i in self.invoke(rows, 1)["issues"]])

    def test_unchecked_without_time_is_removed_without_a_send(self):
        rows = repair_capture("parsed")
        check = next(r["event"] for r in rows if r["kind"] == "event" and r["event"]["block"] == "ANSWER_VERDICT")
        missing = check.pop("check_attempt_id")
        del check["check_request_id"]
        check.update(verdict="unchecked", check_state="no_time")
        rows = [r for r in rows if r.get("event", {}).get("provider_stage") != "check" and r.get("attempt_id") != missing]
        for row in rows:
            fields = row.get("event", {})
            if fields.get("block") == "ANSWER_RETAINED":
                fields["block"] = "ANSWER_REMOVAL"
                if row["kind"] == "event":
                    del fields["statement_id"]
                    fields.update(writer_attempt=2, stage="meaning", category="meaning")
            if row["kind"] == "event" and fields.get("block") == "ANSWER_CHECKED":
                fields.update(check_state="no_time", supported=0, unchecked=1)
            if row["kind"] == "event" and fields.get("block") == "ANSWER_WRITTEN":
                fields.update(check_state="no_time", state="rejected", kept=0)
        self.invoke(rows, 0)
        check.update(verdict="supported")
        self.invoke(rows, 1)

    def test_unwitnessed_empty_and_overflow(self):
        self.invoke([], 1)
        self.invoke([inventory()], 0)
        self.invoke([inventory(), inventory()], 1)
        self.invoke([inventory(A)], 1)
        for gap in ("RELAY_DROPPED", "RELAY_LINE_TOO_LONG", "SEARCH_TRACE_GAP", "GRAPH_PROVIDER_GAP"):
            self.invoke([inventory(), event(A, gap)], 1)
        self.invoke(stream([inventory()])[:-1], 1)
        self.invoke(stream([inventory()]) + b"x"*16385, 1)
        self.invoke(stream([inventory()]) + b'{"workspace":"private_marker","workspace":"demo"}\n', 2)

    def test_never_echo_input(self):
        for row in (event(A, "private_marker"), event(A, "ANSWER_SEARCH", header="private_marker"),
                    event("private_marker", "ANSWER_FAILED", reason="unexpected"),
                    dict(client(A), prompt="private_marker"),
                    dict(transport(T, "ok"), path="private_marker")):
            self.invoke([inventory(), row], 2)
        self.invoke([inventory(), event(A, "ANSWER_FAILED", reason="private_marker")], 1)
        self.invoke([inventory(), event(A, "NOTE_RUN_STARTED", run_id=RUN, run="-")], 2)
        self.invoke(b'{"raw":"private_marker"}\n', 2)

    def test_fully_witnessed_cancel_before_decode_and_wrong_channel(self):
        for result, terminal, reason in (("cancelled", "CITATION_CANCELLED", "cancelled"),
                                         ("refused", "CITATION_REJECTED", "reference_unavailable")):
            rows = [inventory(C), expect(C, "CITATION_REQUESTED", channel="http"),
                    expect(C, terminal, reason=reason), expect(C, "CLIENT", outcome=result),
                    event(C, "CITATION_REQUESTED", channel="http", attempt=1, client_attempt_id=H),
                    event(C, terminal, channel="http", reason=reason), client(C, result)]
            self.invoke(rows, 0)
            self.invoke(rows[:-1], 1)

    def test_conflicting_action_alias_and_unknown_provider_field(self):
        manifest, observed = capture()
        row = event(P, "START_COMMITTED", **STEP, event=3)
        row["event"]["operation_id"] = A
        self.invoke(manifest + observed + [row], 2)
        observed[0]["event"]["model"] = "private_marker"
        self.invoke(manifest + observed, 2)

    def test_bounded_issues_and_record_limit(self):
        data = stream([inventory()]) + stream([event(A, "RELAY_DROPPED")]) * 525
        report = self.invoke(data, 1)
        self.assertEqual(len(report["issues"]), 512)
        self.assertEqual(report["omitted"], 13)
        other = stream([dict(inventory(), workspace="other")])
        report = self.invoke(stream([inventory()]) + other * 50000, 1)
        self.assertEqual(report["issues"][0]["reason"], "capture_limit")

    def test_coverage_of_partial_health(self):
        rows = [inventory(A), expect(A, "WORKSPACE_HEALTH_READ", channel="mcp", completeness="partial"),
                expect(A, "CLIENT", outcome="ok"), client(A),
                event(A, "WORKSPACE_HEALTH_READ", channel="mcp", completeness="partial", reason="no_policy")]
        self.assertEqual(self.invoke(rows, 0)["stages"]["WORKSPACE_HEALTH_READ"]["partial"], 1)

    def test_documented_example(self):
        data = (ROOT / "README.md").read_text().split("```jsonl\n")[1].split("```")[0]
        self.invoke(data.encode(), 0)


if __name__ == "__main__":
    unittest.main()
