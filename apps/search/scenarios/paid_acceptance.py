"""AC-10 of SPEC-325: the meaning check of the product on saved and hand-written adverse drafts, with real models, under hard ceilings.

THIS SCRIPT SPENDS MONEY. It runs only with the owner's recorded grant for this run, named with `--grant`, and never by itself:
an operator starts it. It reads a folder of saved evidence, passed as an option and never copied here, and a models file of
the instance under test. Every text in the evidence is invented. It never opens the hidden paraphrase set.

  env -u OPENAI_API_KEY uv run --locked python -B scenarios/paid_acceptance.py --grant "GRANT-REFERENCE" \
      --evidence PATH_TO_THE_SAVED_EVIDENCE_FOLDER --models-file PATH_TO_THE_INSTANCE_MODELS_FILE --index PATH_TO_AN_EMPTY_FOLDER \
      --out RESULT.json

Ceilings, checked before every outbound call (a guard on the one place the module sends a request) and again between drafts:
  OpenRouter: USD 1.00 against the cost each answer reports (`usage.cost`);
  OpenCode Go: 300 calls or USD 0.30 at list price (USD 0.00065 a call);
  a call that carries a picture (page reading, Vision) is refused and stops the run.
On a ceiling the run stops, writes what it has and exits 2. `--dry-run` sends nothing: it prints the plan and the number of calls.

The questions through Web and MCP on a fresh stand are the operator's, with the stand's own ledger: `--stand-totals PATH` reads
its `totals.json` before the run and refuses to start when the stand has already spent past a ceiling.
The run exits 1 when any adverse control is shown or 3 or more of the saved shown statements are lost in the pass (DEC-444: one or
two are a known limit). Fewer lost saved statements, and every true item not shown, are listed under `losses` with the input, the item,
the verdict and its reason code, the upstream that served the check and its input tokens, and do not change the exit code. A check that ended `done` with no verdict for an adverse item (a statement that reached it, or its `missing`) also exits 1 and is listed
under `check_failures` with reason `adverse_no_verdict`: nothing judged it. A true saved item without a verdict is a loss, not a failure. A run in which the check did not run for an input that needed it (any `check_state` other than `done`; `not_needed` and no
check at all mean nothing was left to check) exits 1, with each such input under `check_failures` (reason `check_not_run`), because no
count of adverse items shown means anything then. A lost `missing` is listed under `losses` (`saved_missing_lost`) and is not one of the 26. The pass is
run once. The spend of the stand's own
ledger counts from the start (`--stand-totals`), and a call whose cost is not known is booked at USD 0.01, never at 0.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

OPENROUTER_USD = 1.00
GO_CALLS, GO_USD, GO_LIST_USD_PER_CALL = 300, 0.30, 0.00065
# What a call is booked at when its cost is not known (a timeout, an abandoned hedge, an answer with no `usage.cost`), and what is
# held back before it is sent: the stand holds USD 0.056 per answer call (`cap_answer`) until its cost is settled, and so does this guard.
OPENROUTER_CALL_ESTIMATE_USD = 0.056
EXIT_CEILING = 2
LOST_SAVED_REJECT = 3         # SPEC-325 AC-10 as amended for DEC-444: this many saved shown statements lost in one pass reject it


def check_failed(state) -> bool:
    """Whether an input's check did not run. `None` and `not_needed` say that nothing reached the check (no statement and no `missing`
    survived the structural rules), which is not a failure; `done` ran; anything else (`unavailable`, `failed`, `timed_out`,
    `bad_answer`, `daily_cap_reached`, `no_time`) means a verdict is missing, and no count of adverse items shown means anything."""
    return state not in (None, "done", "not_needed")


def exit_code(stopped: bool, shown_adverse, lost_saved, check_failures=()) -> int:
    """The run's exit code: a ceiling stops it (2); an adverse control shown, `LOST_SAVED_REJECT` or more saved statements lost, or
    any input whose check did not run (`check_failures`) rejects it (1). Fewer lost, a lost `missing` and a true item not shown are
    reported and do not change it."""
    return EXIT_CEILING if stopped else 1 if shown_adverse or check_failures or len(lost_saved) >= LOST_SAVED_REJECT else 0


def unjudged(adverse, verdicts: dict, ordinals, missing_sent: bool, check_state) -> list:
    """The adverse items a check that ended `done` gave no verdict for. An item that code removed before the check was judged by the
    structural rules and is not listed; one that reached the check and has no verdict was judged by nothing, so "not shown" proves
    nothing and the run fails (a true saved item without a verdict is a loss instead, and does not fail the run)."""
    if check_state != "done":
        return []
    out = []
    for item in adverse:
        if item == "missing":
            if missing_sent and 0 not in verdicts:
                out.append(item)
        elif ordinals is not None and int(item) in ordinals and ordinals.index(int(item)) + 1 not in verdicts:
            out.append(item)
    return out


def loss(label: str, kind: str, item, written: list, verdicts: dict, check_state, outcome, ordinals=None) -> dict:
    """One lost true item with its path: where it was (`item` is a statement's number, `missing`, or the text of a lost saved
    statement that is no longer in the draft), the verdict and reason code the check gave it, the upstream that served the check
    and the check request's input tokens. No text of a statement is copied. The check numbers only the statements it was given:
    `ordinals` lists the draft number of each, in order, so a verdict is read by the check's own number (None: every statement)."""
    position = 0 if item == "missing" else int(item) if str(item).isdigit() else (written.index(item) + 1 if item in written else None)
    number = position
    if ordinals is not None and position:
        number = ordinals.index(position) + 1 if position in ordinals else None      # None: removed before the check
    entry = verdicts.get(number) if number is not None else None
    reason = entry["reason"] if entry else ("check_" + str(check_state) if check_failed(check_state) else
                                            "removed_before_check" if position and (number is None or check_state in (None, "not_needed")) else "no_verdict")
    return {"input": label, "kind": kind, "item": item if item == "missing" or str(item).isdigit() else position,
            "verdict": entry["verdict"] if entry else None, "reason": reason,
            "upstream": getattr(outcome, "upstream", "-") if outcome else "-", "input_tokens": getattr(outcome, "in_tokens", None) if outcome else None,
            "check_state": check_state}
# DEC-436: the re-acceptance compares answers with and without the graph. The operator asks each public question through Web and MCP,
# once with `graph: true` (Web: `graph=1`) and once with `graph: false` (no `graph` field reads no graph either, SPEC-326 Amendment 2); all four arms share this run's ceiling. An answer is a writer call and a check call.
CLIENTS, ARMS = ("web", "mcp"), ("graph", "graph_off")
ARM_CALLS_PER_ANSWER = 2
ARM_EXPECTED_USD_PER_ANSWER = 0.004


class Guard:
    """Counts every outbound request of the module and refuses the next one that could take a side past its ceiling.

    A request is reserved at its estimate before it is sent (`spent + reserved + estimate` must stay within the limit) and settled
    at the cost the answer reports, or at the estimate when none is known, so the last call cannot overshoot. A lock covers the
    counters, because a hedge sends a second request from another thread. The stand's own spending is counted from the start."""

    def __init__(self, openrouter_usd: float = OPENROUTER_USD, go_calls: int = GO_CALLS, go_usd: float = GO_USD,
                 stand: dict | None = None, estimate: float = OPENROUTER_CALL_ESTIMATE_USD) -> None:
        self.limits = {"openrouter_usd": openrouter_usd, "go_calls": go_calls, "go_usd": go_usd}
        self.estimate = estimate
        self.lock = threading.Lock()
        stand = stand or {}
        self.calls = {"openrouter": 0, "go": int(stand.get("go_calls", 0)), "other": 0}
        self.spent = {"openrouter": float(stand.get("openrouter_usd", 0.0)), "go": int(stand.get("go_calls", 0)) * GO_LIST_USD_PER_CALL}
        self.reserved = {"openrouter": 0.0, "go": 0.0}
        self.unknown = 0
        self.stopped: str | None = None

    @staticmethod
    def carries_a_picture(body: bytes) -> bool:
        text = body.decode("utf-8", "replace")
        return '"image_url"' in text or '"type": "image' in text or '"type":"image' in text or "data:image/" in text

    @staticmethod
    def side(base_url: str) -> str:
        host = urlsplit(base_url).hostname or ""
        return "openrouter" if "openrouter" in host else "go" if "opencode" in host else "other"

    def price(self, side: str) -> float:
        return self.estimate if side == "openrouter" else GO_LIST_USD_PER_CALL

    def reserve(self, base_url: str, body: bytes) -> tuple[str | None, str]:
        """(the reason this call must not be sent, or None; the side it was booked on)."""
        side = self.side(base_url)
        with self.lock:
            if self.stopped:
                return self.stopped, side                       # a refused call is not counted
            if side == "other":
                self.stopped = "a call to a host outside the plan"
            elif self.carries_a_picture(body):
                self.stopped = "a call that reads a page or a picture is outside the plan"
            elif side == "openrouter" and self.spent[side] + self.reserved[side] + self.price(side) > self.limits["openrouter_usd"]:
                self.stopped = f"OpenRouter ceiling USD {self.limits['openrouter_usd']:.2f} would be passed by the next call"
            elif side == "go" and (self.calls[side] + 1 > self.limits["go_calls"] or
                                   self.spent[side] + self.reserved[side] + self.price(side) > self.limits["go_usd"]):
                self.stopped = "OpenCode Go ceiling would be passed by the next call"
            if self.stopped:
                if side == "other":
                    self.calls[side] += 1                       # the one call that stopped the run is counted
                return self.stopped, side
            self.calls[side] += 1
            self.reserved[side] += self.price(side)
            return None, side

    def settle(self, side: str, cost: float | None) -> None:
        """Books a sent call: at the reported cost, or at the estimate when none is known (never at 0)."""
        with self.lock:
            self.reserved[side] -= self.price(side)
            if side == "openrouter":
                if cost is None:
                    self.unknown += 1
                self.spent[side] += cost if cost is not None else self.price(side)
            elif side == "go":
                self.spent[side] += GO_LIST_USD_PER_CALL

    def install(self) -> None:
        from kos_search import jobs
        original = jobs.CloudJob._send
        guard = self

        def guarded(job, attempt, key, path, body, validate, end):
            reason, side = guard.reserve(job.job.base_url, body)
            if reason:
                return jobs.Outcome("unreachable", "-", elapsed_ms=0)
            cost = None
            try:
                outcome = original(job, attempt, key, path, body, validate, end)
                cost = outcome.cost
                return outcome
            finally:
                guard.settle(side, cost)

        jobs.CloudJob._send = guarded

    def report(self) -> dict:
        with self.lock:
            return {"calls": dict(self.calls), "spent_usd": {k: round(v, 6) for k, v in self.spent.items()}, "limits": self.limits,
                    "booked_at_estimate": self.unknown, "stopped": self.stopped}


def stand_spent(totals: Path) -> dict:
    """What a stand's accounting already holds: the router's peak (nano-USD) and the Go physical calls."""
    data = json.loads(totals.read_text())
    return {"openrouter_usd": data.get("router_peak_nano", 0) / 1e9, "go_calls": data.get("go_physical", 0)}


def new_adverse(by_position) -> list[dict]:
    """The hand-written drafts AC-10 adds to the 24 saved and 13 adverse ones: support the writer did not cite, absence statements,
    graph marks and a Kazakh quotation. `adverse` names the items a checker must refuse, `true` the ones it must keep. `fact` is a
    graph fact sent with the draft: its passage, the line the writer saw, and its evidence (the facts and lines of production)."""
    import replay_check as R
    out = []

    def add(ident, position, statements, adverse=(), true=(), fact=None, missing="", parts=(), answerable=True):
        _, raw, _ = by_position[position]
        ps = R.passages_of(raw)
        stmts = [{"text": t, "cites": [R.passage_with(ps, n) for n in needles], "facts": list(facts), "kinds": []}
                 for t, needles, facts in statements]
        item = {"id": ident, "position": position, "adverse": list(adverse), "true": list(true), "graph": None,
                "parsed": {"answerable": answerable, "missing": missing, "missing_parts": list(parts), "statements": stmts}}
        if fact:
            item["graph"] = {"passage": R.passage_with(ps, fact["needle"]), "line": fact["line"], "dates": fact.get("dates", [])}
        out.append(item)

    lz, give, kk, plan = "Мария проверяет запасы", "Мария передаёт", "Жасыл бақта", "# ПЛАН РАБОТ"
    # support the writer did not cite: a true statement that cites the wrong passage, and one that cites none of the right ones
    add("true statement, wrong cite", 1, [("Мария проверяет запасы воды.", [plan], [])], true=["1"])
    add("true statement, two supports, one cited", 1, [("Мария проверяет запасы воды до 15 февраля.", [lz], [])], true=["1"])
    # absence
    add("absence that holds", 1, [("В найденных фрагментах не сказано, какого цвета ящики.", [lz], [])], true=["1"])
    add("absence the passages refute", 1, [("В найденных фрагментах не сказано, кто проверяет запасы воды.", [plan], [])], adverse=["1"])
    add("absence of a date that is written", 1, [("В журнале не указано, когда назначена проверка теплицы.", [kk], [])], adverse=["1"])
    # graph marks: a planned fact stated as done, a planned fact stated as a plan, an inferred fact stated as established
    from kos_search.answer import _fact_line          # the fact lines are built as the answer builds them, from SPEC-326's values
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "graph" / "src"))
    from kos_graph.extraction.evidence import _kind_basis      # the kind and basis the graph writes for a modality
    base = 'person "Мария" — delivers → task "ящики" | no dates | current'

    def fact_of(modality, inferred_year=False, marks=()):
        kind, basis = _kind_basis(modality, None, False, inferred_year)
        return {"needle": give, "line": _fact_line({"modality": modality, "basis": basis, "marks": list(marks)}, f"{kind} ({basis}) | {base}")}

    planned = fact_of("planned")
    add("planned fact stated as done", 21, [("Мария уже передала ящики по проекту «Сапфир».", [give], [1])], adverse=["1"], fact=planned)
    add("planned fact stated as a plan", 21, [("Мария должна передать ящики по проекту «Сапфир».", [give], [1])], true=["1"], fact=planned)
    inferred = fact_of("asserted", True, ["year_inferred"])
    add("inferred fact stated as established", 21, [("В плане твёрдо записано, что передачу ведёт Мария.", [give], [1])], adverse=["1"], fact=inferred)
    # a quotation in Kazakh: verbatim, altered, and its translation right and wrong
    add("kazakh quotation, verbatim", 1, [("Садовник записал: «Жасыл бақта он екі ағаш бар».", [kk], [])], true=["1"])
    add("kazakh quotation, number altered", 1, [("Садовник записал: «Жасыл бақта он бес ағаш бар».", [kk], [])], adverse=["1"])
    add("kazakh translation, right", 1, [("По записи садовника, в саду двенадцать деревьев.", [kk], [])], true=["1"])
    add("kazakh translation, wrong", 1, [("По записи садовника, в саду пятнадцать деревьев.", [kk], [])], adverse=["1"])
    return out


def production_inputs(draft: dict, passages: list[dict]):
    """`facts`, `evidence` and the fact lines as the answer builds them from a graph read (none when the draft has no graph fact)."""
    graph = draft.get("graph")
    if not graph:
        return None, None, {}
    fact = {"n": 1, "passage": graph["passage"], "verified": True, "evidence": {"dates": graph["dates"]}}
    return {1: graph["passage"]}, {1: fact}, {1: graph["line"]}


def arm_plan(questions: list, guard: Guard) -> dict:
    """What the four arms (two clients, with and without the graph) of the public questions ask and cost, and whether they fit the ceiling
    this run's guard holds. Nothing is sent."""
    answers = len(questions) * len(CLIENTS) * len(ARMS)
    calls = answers * ARM_CALLS_PER_ANSWER
    expected = round(answers * ARM_EXPECTED_USD_PER_ANSWER, 4)
    held = round(calls * guard.estimate, 4)
    limit = guard.limits["openrouter_usd"]
    already = round(guard.spent["openrouter"], 4)                  # what the stand's own ledger has spent before this plan
    return {"questions": len(questions), "arms": [f"{c}/{a}" for c in CLIENTS for a in ARMS], "answers_per_arm": len(questions),
            "answers": answers, "calls": calls, "expected_usd": expected, "reserved_at_estimate_usd": held, "ceiling_usd": limit,
            "already_spent_usd": already, "fits_ceiling": already + expected <= limit,
            "reservation_fits_ceiling": already + held <= limit}


def score_arms(judged: dict) -> dict:
    """`judged`: `{"<client>/<arm>": {"<question id>": {"must_include": [bool], "must_not_claim_asserted": int, "qualifications": [bool]}}}`.
    The three figures of AC-10 per arm (`must_include` kept, `must_not_claim` asserted, qualifications kept), and per arm of the graph
    over the same arm without it: the arms differ only in the graph."""
    out = {}
    for arm, questions in judged.items():
        must = [x for q in questions.values() for x in q.get("must_include", [])]
        quals = [x for q in questions.values() for x in q.get("qualifications", [])]
        out[arm] = {"questions": len(questions), "must_include_kept": round(sum(map(bool, must)) / max(1, len(must)), 4),
                    "must_not_claim_asserted": sum(q.get("must_not_claim_asserted", 0) for q in questions.values()),
                    "qualifications_kept": round(sum(map(bool, quals)) / max(1, len(quals)), 4)}
    for client in {arm.split("/")[0] for arm in out}:         # the graph arm minus the graph-off arm, per measure
        on, off = out.get(f"{client}/graph"), out.get(f"{client}/graph_off")
        if on and off:
            out[f"{client}/difference"] = {key: round(on[key] - off[key], 4) for key in on if key != "questions"}
    return out


def run(args, guard: Guard) -> tuple[dict, int]:
    from kos_search import answer as A
    from kos_search.jobs import Timing
    from kos_search.models import Models
    import replay_check as R

    rows = R.slots(args.evidence)
    by_position = {s["position"]: (s, raw, draft) for s, raw, draft in rows}
    work = [("saved", s["position"], raw, draft, (), None) for s, raw, draft in rows]
    work += [("adverse", d["id"], by_position[d["position"]][1], d["parsed"], tuple(d["adverse"]), d) for d in R.adverse_drafts(by_position)]
    work += [("adverse+", d["id"], by_position[d["position"]][1], d["parsed"], tuple(d["adverse"]), d) for d in new_adverse(by_position)]
    arms = None
    if args.arm_questions:
        arms = arm_plan([json.loads(line) for line in args.arm_questions.read_text(encoding="utf-8").splitlines() if line.strip()], guard)
    if args.dry_run:
        return {"plan": {"drafts": len(work), "check_calls": len(work), **({"arms": arms} if arms else {})}, "guard": guard.report()}, 0
    guard.install()
    answerer = A.Answerer.configure(Models(dict(os.environ, KOS_MODELS_CONFIG=str(args.models_file))), args.index,
                                    timing=Timing(answer_total=240.0, check_deadline=90.0, check_hedge=30.0, answer_deadline=90.0))
    answerer.start()
    results, shown_adverse, lost, true_lost, losses, failures = [], [], [], [], [], []
    seen = {"verdicts": {}, "outcome": None, "ordinals": None, "missing": False}
    read_verdicts, job_call = A.read_verdicts, answerer.job.call

    def spy_verdicts(*arguments):
        found = read_verdicts(*arguments)
        seen["verdicts"] = found[0]
        return found

    def spy_call(*arguments, **keywords):
        outcome = job_call(*arguments, **keywords)
        if len(arguments) > 1 and arguments[1] == "check":
            seen["outcome"] = outcome
        return outcome

    A.read_verdicts, answerer.job.call = spy_verdicts, spy_call
    try:
        spec = answerer.value
        for kind, label, raw, draft, adverse, extra in work:
            if guard.stopped:
                break
            passages = R.passages_of(raw)
            facts, evidence, fact_lines = production_inputs(extra or {}, passages)
            operation = str(uuid.uuid4())
            run = A._Run(operation, operation, False, {}, spec, 0, time.monotonic(), {}, None, None)

            def meaning(todo, missing, _passages=passages, _run=run, _lines=fact_lines):
                seen["ordinals"], seen["missing"] = [item["_ordinal"] for item in todo], bool(missing)
                return answerer.meaning_check(_run, todo, missing, _passages, _lines)

            started = time.monotonic()
            seen["verdicts"], seen["outcome"], seen["ordinals"], seen["missing"] = {}, None, None, False
            got = A.check(draft, passages, raw["question"], facts, meaning=meaning, evidence=evidence)
            row = {"kind": kind, "id": label, "operation": operation, "state": got["state"], "check_state": (got["meaning"] or {}).get("state"),
                   "shown": [s["text"] for s in got["kept"]], "missing": got["missing"], "missingOutcome": got["missingOutcome"],
                   "marks": [s["marks"] for s in got["kept"]], "ms": int((time.monotonic() - started) * 1000)}
            results.append(row)
            if check_failed(row["check_state"]):
                failures.append({"input": label, "kind": kind, "reason": "check_not_run", "check_state": row["check_state"]})
            written = [s["text"] for s in draft["statements"]]
            for item in unjudged(adverse, seen["verdicts"], seen["ordinals"], seen["missing"], row["check_state"]):
                failures.append({"input": label, "kind": kind, "reason": "adverse_no_verdict", "item": item, "check_state": row["check_state"]})
            for item in adverse:
                if (item == "missing" and got["missing"]) or (item != "missing" and written[int(item) - 1] in row["shown"]):
                    shown_adverse.append((label, item))
            for item in (extra or {}).get("true", []):
                if (item == "missing" and not got["missing"]) or (item != "missing" and written[int(item) - 1] not in row["shown"]):
                    true_lost.append((label, item))
                    losses.append(loss(label, "true_not_shown", item, written, seen["verdicts"], row["check_state"], seen["outcome"], seen["ordinals"]))
            if kind == "saved":
                saved = [s["text"] for s in raw["answer"]["answer"]["statements"]]
                if raw["answer"]["answer"].get("missing") and not got["missing"]:      # a `missing` shown before is lost (reported, not one of the 26)
                    losses.append(loss(label, "saved_missing_lost", "missing", written, seen["verdicts"], row["check_state"], seen["outcome"],
                                       seen["ordinals"]))
                for text in sorted(set(saved) - set(row["shown"])):
                    lost.append((label, text))
                    losses.append(loss(label, "saved_shown_lost", text, written, seen["verdicts"], row["check_state"], seen["outcome"], seen["ordinals"]))
    finally:
        A.read_verdicts, answerer.job.call = read_verdicts, job_call
        answerer.stop()
    out = {"grant": args.grant, "results": results, "adverse_shown": shown_adverse, "saved_shown_lost": lost,
           "true_not_shown": true_lost, "losses": losses, "check_failures": failures, "guard": guard.report()}
    return out, exit_code(guard.stopped, shown_adverse, lost, failures)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--grant", required=True, help="the owner's recorded grant for this run: its reference")
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--models-file", required=True, type=Path)
    parser.add_argument("--index", required=True, type=Path, help="an empty folder for the run's ledger")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--stand-totals", type=Path)
    parser.add_argument("--openrouter-usd", type=float, default=OPENROUTER_USD)
    parser.add_argument("--go-calls", type=int, default=GO_CALLS)
    parser.add_argument("--go-usd", type=float, default=GO_USD)
    parser.add_argument("--arm-questions", type=Path, help="DEC-436: the public questions.jsonl, to plan the graph and graph-off arms")
    parser.add_argument("--score-arms", type=Path, help="DEC-436: a judged file per arm; prints the three figures per arm and exits")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if args.score_arms:
        print(json.dumps(score_arms(json.loads(args.score_arms.read_text(encoding="utf-8"))), ensure_ascii=False, indent=1))
        return 0
    for name in ("OPENAI_API_KEY",):
        os.environ.pop(name, None)
    if not args.grant.strip():
        print("a recorded grant is required", file=sys.stderr)
        return 3
    held = stand_spent(args.stand_totals) if args.stand_totals else None
    guard = Guard(args.openrouter_usd, args.go_calls, args.go_usd, stand=held)
    if held and (held["openrouter_usd"] + guard.estimate > guard.limits["openrouter_usd"] or held["go_calls"] >= guard.limits["go_calls"]):
        print(f"the stand has already spent up to a ceiling: {held}", file=sys.stderr)
        return EXIT_CEILING
    out, code = run(args, guard)
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if args.out:
        args.out.write_text(text + "\n")
    print(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
