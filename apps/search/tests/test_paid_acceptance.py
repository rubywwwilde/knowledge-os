"""The ceilings of the paid acceptance run (SPEC-325, AC-10), exercised against a stub provider: no cloud model, no spend."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from kos_search import jobs
from test_answer import rig  # noqa: F401  (the fixture)
from test_answer import GOOD

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scenarios"))
import paid_acceptance as P  # noqa: E402

OPENROUTER, GO = "https://openrouter.ai/api/v1", "https://opencode.ai/go/v1"


def test_each_ceiling_refuses_the_next_call_a_picture_and_a_host_outside_the_plan():
    guard = P.Guard(openrouter_usd=0.03, estimate=0.01)
    for _ in range(3):
        reason, side = guard.reserve(OPENROUTER, b"{}")
        assert reason is None
        guard.settle(side, 0.01)
    assert "OpenRouter" in guard.reserve(OPENROUTER, b"{}")[0]
    assert guard.stopped and "OpenRouter" in guard.reserve(GO, b"{}")[0]                   # a stopped run stays stopped
    fresh = P.Guard(go_calls=2)
    for _ in range(2):
        reason, side = fresh.reserve(GO, b"{}")
        assert reason is None
        fresh.settle(side, None)
    assert "OpenCode" in fresh.reserve(GO, b"{}")[0]
    pictured = P.Guard()
    assert "picture" in pictured.reserve(OPENROUTER, b'{"content": [{"type": "image_url", "image_url": {}}]}')[0]
    outside = P.Guard()
    assert "outside the plan" in outside.reserve("https://example.invalid/v1", b"{}")[0] and outside.calls["other"] == 1


def test_the_last_call_cannot_overshoot_and_an_unknown_cost_is_booked_at_the_estimate():
    guard = P.Guard(openrouter_usd=0.05, estimate=0.01)
    sent = 0
    for _ in range(20):
        reason, side = guard.reserve(OPENROUTER, b"{}")
        if reason:
            break
        sent += 1
        guard.settle(side, None)                                                           # a timeout: no cost reported
    assert sent == 5 and guard.spent["openrouter"] <= 0.05 and guard.unknown == 5
    held = P.Guard(openrouter_usd=0.05, estimate=0.01, stand={"openrouter_usd": 0.045, "go_calls": 3})
    assert held.reserve(OPENROUTER, b"{}")[0] is not None and held.calls["go"] == 3


def test_hedge_threads_share_one_ledger_and_never_pass_the_limit_together():
    guard = P.Guard(openrouter_usd=0.1, estimate=0.01)
    done = []

    def worker():
        for _ in range(10):
            reason, side = guard.reserve(OPENROUTER, b"{}")
            if reason:
                return
            guard.settle(side, None)
            done.append(1)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(done) == 10 and guard.spent["openrouter"] <= 0.1 + 1e-9 and guard.reserved["openrouter"] == 0


def test_the_guard_stops_a_real_call_path_before_the_send_past_its_ceiling(rig, monkeypatch):  # noqa: F811
    monkeypatch.setattr(jobs.CloudJob, "_send", jobs.CloudJob._send)                       # restored after the test
    monkeypatch.setattr(P.Guard, "side", staticmethod(lambda base_url: "openrouter"))
    made, stub = rig(lambda body: GOOD)
    stub.chat_cost = 0.0008
    guard = P.Guard(openrouter_usd=0.011, estimate=0.01)
    guard.install()
    first = made.ask()["answer"]                                                           # the writer's call and the check's
    assert first["state"] in ("answered", "rejected") and guard.calls["openrouter"] == 2
    assert guard.spent["openrouter"] <= 0.011 and guard.stopped is None
    sent = len(stub.requests)
    second = made.ask(op="00000000-0000-0000-0000-0000000000a9")["answer"]
    assert guard.spent["openrouter"] <= 0.011 and guard.stopped and "OpenRouter" in guard.stopped
    assert len(stub.requests) == sent and second["state"] != "answered"                # nothing was sent past the ceiling


def test_a_stand_that_has_spent_past_a_ceiling_is_read_from_its_totals(tmp_path):
    totals = tmp_path / "totals.json"
    totals.write_text('{"router_peak_nano": 1200000000, "go_physical": 65}')
    assert P.stand_spent(totals) == {"openrouter_usd": 1.2, "go_calls": 65}


def test_the_graph_controls_carry_the_fact_lines_the_product_writes():
    def raw(*texts):
        return {"answer": {"answer": {"passages": [{"n": n, "text": text} for n, text in enumerate(texts, 1)]}}}

    by_position = {1: (None, raw("# ПЛАН РАБОТ", "Мария проверяет запасы воды.", "Жасыл бақта он екі ағаш бар."), None),
                   21: (None, raw("Мария передаёт восемь ящиков."), None)}
    lines = {d["id"]: d["graph"]["line"] for d in P.new_adverse(by_position) if d["graph"]}
    assert lines["planned fact stated as done"] == lines["planned fact stated as a plan"]
    assert lines["planned fact stated as done"].startswith("statement (explicit) | ")
    assert lines["planned fact stated as done"].endswith("| modality=planned basis=explicit")
    assert lines["inferred fact stated as established"].startswith("statement (derived) | ")
    assert lines["inferred fact stated as established"].endswith("| modality=asserted basis=derived marks=year_inferred")


def test_the_arms_plan_counts_four_arms_under_one_ceiling_and_the_scores_are_per_arm():
    questions = [{"id": f"Q{n}"} for n in range(17)]
    plan = P.arm_plan(questions, P.Guard())
    assert plan["arms"] == ["web/graph", "web/graph_off", "mcp/graph", "mcp/graph_off"] and plan["answers"] == 68 and plan["calls"] == 136
    assert plan["expected_usd"] == 0.272 and plan["fits_ceiling"] and plan["ceiling_usd"] == 1.0
    judged = {"web/graph": {"Q1": {"must_include": [True, False], "must_not_claim_asserted": 0, "qualifications": [True]}},
              "web/graph_off": {"Q1": {"must_include": [True, True], "must_not_claim_asserted": 1, "qualifications": [False]}}}
    got = P.score_arms(judged)
    assert got["web/graph"]["must_include_kept"] == 0.5 and got["web/graph_off"]["must_not_claim_asserted"] == 1
    assert got["web/graph_off"]["qualifications_kept"] == 0.0
    assert got["web/difference"] == {"must_include_kept": -0.5, "must_not_claim_asserted": -1, "qualifications_kept": 1.0}


def test_the_arm_plan_counts_what_the_stand_has_already_spent():
    questions = [{"id": str(i)} for i in range(17)]
    guard = P.Guard()
    free = P.arm_plan(questions, guard)
    guard.spent["openrouter"] = guard.limits["openrouter_usd"] - free["expected_usd"] / 2
    plan = P.arm_plan(questions, guard)
    assert free["fits_ceiling"] and not plan["fits_ceiling"] and plan["already_spent_usd"] > 0


# SPEC-325 AC-10 as amended for DEC-444: one or two lost saved statements are a known limit and do not reject; adverse shown, or 3 or
# more lost, do. No call is made here: the functions are pure.
def test_the_exit_code_follows_the_amended_rule_and_a_ceiling_still_wins():
    lost = [("a", "x"), ("b", "y")]
    assert P.exit_code(False, [], []) == 0
    assert P.exit_code(False, [], lost[:1]) == 0 and P.exit_code(False, [], lost) == 0          # one or two lost: reported, no rejection
    assert P.exit_code(False, [], lost + [("c", "z")]) == 1                                      # three lost
    assert P.exit_code(False, [("d", "1")], []) == 1                                             # an adverse control shown
    assert P.exit_code(True, [("d", "1")], lost * 3) == P.EXIT_CEILING


def test_a_loss_is_listed_with_its_reason_code_and_path_and_no_text():
    class Outcome:
        upstream, in_tokens = "provider-a", 1234

    verdicts = {2: {"verdict": "unsupported", "reason": "not_in_passages"}, 0: {"verdict": "contradicted", "reason": "absence_refuted"}}
    written = ["First.", "Second.", "Third."]
    assert P.loss("S01", "true_not_shown", "2", written, verdicts, "done", Outcome()) == {
        "input": "S01", "kind": "true_not_shown", "item": "2", "verdict": "unsupported", "reason": "not_in_passages",
        "upstream": "provider-a", "input_tokens": 1234, "check_state": "done"}
    by_text = P.loss("S02", "saved_shown_lost", "Third.", written, verdicts, "done", Outcome())
    assert by_text["item"] == 3 and by_text["verdict"] is None and by_text["reason"] == "no_verdict"       # no verdict given
    missing = P.loss("S03", "true_not_shown", "missing", written, verdicts, "done", Outcome())
    assert missing["reason"] == "absence_refuted" and "text" not in missing
    assert P.loss("S04", "saved_shown_lost", "First.", written, {}, "timed_out", None)["reason"] == "check_timed_out"


def test_a_run_whose_checks_never_ran_fails_with_its_own_reason_and_nothing_to_check_is_not_a_failure():
    # 25 adverse drafts `unavailable`: none shown, but nothing was judged (the reviewer's simulated case)
    failures = [{"input": f"A{n:02d}", "kind": "adverse", "reason": "check_not_run", "check_state": "unavailable"} for n in range(25)]
    assert P.exit_code(False, [], [], failures) == 1
    assert P.exit_code(True, [], [], failures) == P.EXIT_CEILING                                  # a ceiling stop keeps 2
    for state in ("unavailable", "failed", "timed_out", "bad_answer", "daily_cap_reached", "no_time"):
        assert P.check_failed(state), state
    for state in ("done", "not_needed", None):                                                   # ran, or nothing reached the check
        assert not P.check_failed(state), state
    assert P.exit_code(False, [], [], []) == 0


def test_a_verdict_is_read_by_the_checks_own_numbering_when_an_earlier_statement_was_removed_by_structure():
    written = ["First.", "Second.", "Third."]
    verdicts = {1: {"verdict": "supported", "reason": "ok"}, 2: {"verdict": "unsupported", "reason": "not_in_passages"}}
    # statement 1 never reached the check: the check's 1 is the draft's 2 and its 2 is the draft's 3
    got = P.loss("S", "true_not_shown", "3", written, verdicts, "done", None, [2, 3])
    assert got["verdict"] == "unsupported" and got["reason"] == "not_in_passages"
    by_text = P.loss("S", "saved_shown_lost", "Second.", written, verdicts, "done", None, [2, 3])
    assert by_text["verdict"] == "supported" and by_text["item"] == 2
    removed = P.loss("S", "saved_shown_lost", "First.", written, verdicts, "done", None, [2, 3])
    assert removed["verdict"] is None and removed["reason"] == "removed_before_check"
    assert P.loss("S", "true_not_shown", "missing", written, {0: {"verdict": "contradicted", "reason": "absence_refuted"}}, "done", None, [2, 3])["reason"] == "absence_refuted"


def test_an_adverse_item_with_no_verdict_from_a_done_check_is_listed_and_a_structural_removal_is_not():
    assert P.unjudged(["1", "missing"], {}, [1, 2], True, "done") == ["1", "missing"]                   # `{"verdicts": []}` judged nothing
    assert P.unjudged(["1", "missing"], {1: {"verdict": "unsupported"}, 0: {"verdict": "supported"}}, [1, 2], True, "done") == []
    assert P.unjudged(["2"], {1: {"verdict": "unsupported"}}, [1, 2], False, "done") == ["2"]
    assert P.unjudged(["1"], {}, [2], False, "done") == []                                              # removed by structure: judged by code
    assert P.unjudged(["missing"], {}, [1], False, "done") == []                                        # no `missing` was sent
    assert P.unjudged(["1"], {}, [1], False, "unavailable") == []                                       # a check that did not run is another failure


def test_when_structure_removed_every_statement_the_reason_is_removed_before_check():
    written = ["First.", "Second."]
    for ordinals, state in (([], "not_needed"), (None, None)):
        got = P.loss("S", "saved_shown_lost", "First.", written, {}, state, None, ordinals)
        assert got["reason"] == "removed_before_check", (ordinals, state)
    assert P.loss("S", "true_not_shown", "1", written, {}, "done", None, [1])["reason"] == "no_verdict"
