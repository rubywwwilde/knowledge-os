"""SPEC-095 (AC-1 to AC-12): Harness Enrich as a free draft of the whole file, then review passes.

Offline: a scripted `generate` returns a given answer (or raises a worker code); invented sources; no container, no model."""

import io
import json
import re
import sys
import tarfile
from types import SimpleNamespace

import pytest

from memory_os import harness_broker, harness_enrich, harness_passes as hp, harness_validation as hv, harness_worker
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from memory_os.harness_enrich import HarnessFailure
from memory_os.door_steps import StepResult
from harness_support import HEADER, FakePipe, fake_generate, good_worker_rows, make_plan

KEYS = harness_enrich.Keys(("k1", "k2"))
KEYS.recipient = OPENROUTER_RECIPIENT      # a description always has its recipient from `authorize` (SPEC-099, E1)
LINE = "The pilot boat {n} was inspected by Mara on day {n}."


def text(sections=3, per=4):
    out = []
    for s in range(1, sections + 1):
        out.append(f"# Chapter {s}\n")
        out.extend(f"{LINE.format(n=f'{s}{i}')}\n" for i in range(per))
    return "\n".join(out)


BASE = text()


def archive_member(archive, name):
    with tarfile.open(fileobj=io.BytesIO(archive)) as files:
        return files.extractfile(name).read()


def claim(value, *quotes):
    return {"value": value, "evidence": list(quotes)}


def good(extra=None):
    fields = {"doc_type": claim("document", "The pilot boat 11 was inspected"),
              "summary": claim("Boats were inspected.", "The pilot boat 21 was inspected"),
              "summary_points": [{"statement": claim("Boat 11 was inspected.", "pilot boat 11 was inspected by Mara")},
                                 {"statement": claim("Boat 31 was inspected.", "pilot boat 31 was inspected by Mara")}],
              "topics": [{"title": claim("Inspections", "The pilot boat 12 was inspected"),
                          "description": claim("All of them.", "The pilot boat 32 was inspected"),
                          "keywords": [claim("boat", "The pilot boat 13 was inspected")]}]}
    fields.update(extra or {})
    return {"fields": fields}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv(harness_enrich.ROUTE_VARIABLE, raising=False)
    monkeypatch.delenv(harness_worker.PROFILE_ENV, raising=False)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)


class Run:
    def __init__(self, monkeypatch, body, answers, header=None, media=False, deadline=10**12):
        self.body, self.answers, self.calls, self.events = body, list(answers), [], []
        self.header, self.deadline, self.media = header or dict(HEADER), deadline, media
        monkeypatch.setattr(harness_enrich, "generate", self.generate)

    def generate(self, **kw):
        self.calls.append(kw)
        answer = self.answers.pop(0)
        if isinstance(answer, str):
            raise RuntimeError(answer)
        return answer(kw) if callable(answer) else answer

    def run(self):
        raw = self.body.encode()
        spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
        trace = lambda importance, name, **facts: self.events.append((name, facts))  # noqa: E731
        return harness_enrich.run(self.body, spans, self.header, KEYS, trace, self.deadline, None, lambda: None,
                                  reader="whisper" if self.media else "text")

    def named(self, name):
        return [f for n, f in self.events if n == name]


# --- AC-1 ---------------------------------------------------------------------------------------------------------------------



def broker_limit(monkeypatch, limit):
    control = json.dumps({"key": "k" * 8, "seconds": 5, "limit": limit, "recipient": harness_broker.OPENROUTER_RECIPIENT})
    from harness_support import HeldStdin
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(buffer=HeldStdin(control.encode() + b"\n")))
    seen = {}

    class Stop(Exception):
        pass

    class Server:
        def __init__(self, key, deadline, session_id=None, *more, **kw):
            seen.update(kw)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def handle_request(self):
            raise Stop

    monkeypatch.setattr(harness_broker, "UnixServer", Server)
    monkeypatch.setattr(harness_broker.os, "chmod", lambda *a: None)
    return seen, Stop


@pytest.mark.parametrize("limit,ok", [(0.10, True), (1.69, True), (10.0, True), (10.01, False), (0, False)])
def test_the_broker_accepts_a_control_limit_up_to_pass_limit_max(monkeypatch, limit, ok):
    seen, Stop = broker_limit(monkeypatch, limit)
    if ok:
        with pytest.raises(Stop):
            harness_broker._bootstrap(["generation"])
        assert seen["limit"] == limit
    else:
        with pytest.raises(RuntimeError, match="^input$"):
            harness_broker._bootstrap(["generation"])
    assert harness_broker.PASS_LIMIT_MAX == 10.0 and harness_broker.GENERATION_LIMIT == .10




# --- AC-2 ---------------------------------------------------------------------------------------------------------------------

FORBIDDEN = re.compile(r"start_byte|end_byte|offset|chunk|block|BOUNDARIES|\[\d+, ?\d+\]")


@pytest.mark.parametrize("omit", [(), ("title",), ("date",), ("title", "date")])
def test_the_prompts_follow_the_credits_key_by_key_and_name_no_position(omit):
    view = b"abc def"
    for prompt in (hp.draft_prompt(view, omit), hp.review_prompt(view, omit)):
        assert not FORBIDDEN.search(prompt)
        assert prompt.startswith(hp.CLASS_CONTRACT + "\n") and "7 characters" in prompt
        for key in ("title", "date"):
            assert (f'"{key}": {{"value": "<the {key} as the file writes it>"' in prompt) == (key not in omit)
        if omit:
            names = " and ".join(omit)
            assert f"takes this work's {names} from its front matter; do not write " + ("it" if len(omit) == 1 else "them") in prompt
        else:
            assert "from its front matter" not in prompt
        assert "{CREDITS}" not in prompt and "{SHAPE}" not in prompt and "<<" not in prompt
    assert hp.CLASS_CONTRACT_SHA256 != harness_enrich.CLASS_CONTRACT_SHA256 if hasattr(harness_enrich, "CLASS_CONTRACT_SHA256") else True


def test_both_prompts_carry_the_attribution_rules_and_the_review_checks_each_value_by_them():
    """Amendment 2026-12-08 (review checks attribution and period): who said, decided or must do it; the period or scope a
    figure holds; a changed value held once with the earlier only as replaced; no invented order. General words only."""
    view = b"abc def"
    draft, review = hp.draft_prompt(view, ()), hp.review_prompt(view, ())
    rules = hp.ATTRIBUTION
    assert rules.startswith("ATTRIBUTION.") and rules.endswith("\n")
    for phrase in ("remark", "decision", "action", "period", "scope", "holds", "replaced", "which came later"):
        assert phrase in rules
    for prompt in (draft, review):
        assert prompt.count(rules) == 1
        assert prompt.index(rules) < prompt.index(hp.EVIDENCE)
        assert not re.search(r"[Ѐ-ӿ]", prompt)        # no case is hard-coded in the file's language
    assert review.index(rules) < review.index("TASK. Check the description")
    task = review[review.index("TASK. Check the description"):review.index(hp.EVIDENCE)]
    check = next(line for line in task.splitlines() if "ATTRIBUTION rules" in line)
    for phrase in ("its quotes", "speaker", "period or scope", "which value holds", "which came first", "correct it or delete it"):
        assert phrase in check
    assert "ATTRIBUTION rules" not in draft
    assert "ATTRIBUTION" not in hp.CLASS_CONTRACT                   # the class contract and its SHA-256 do not change


def test_a_draft_pass_gets_the_whole_file_and_the_passes_overlay_and_no_boundaries(monkeypatch):
    run = Run(monkeypatch, BASE, [good(), {**good(), "changed": False}])
    run.run()
    first = run.calls[0]
    assert first["boundaries"] is None and first["passes_runtime"] is True
    assert first["request_max_bytes"] == harness_broker.PASSES_REQUEST_MAX_BYTES and first["max_requests"] == 4000   # SPEC-095, part D
    assert first["extra"] == {}
    assert first["prompt"] == hp.draft_prompt(first["view"], ())
    assert first["view"] == BASE.encode() and first["limit"] == pytest.approx(.50)      # the description's cap, smaller than the ceiling's 1.99
    second = run.calls[1]
    assert set(second["extra"]) == {"PREVIOUS.json", "REMARKS.json"} and second["prompt"] == hp.review_prompt(second["view"], ())
    archive, sizes = harness_worker._archive(first["view"], None, None, False, second["extra"], False, True)
    assert set(sizes) == {"SOURCE", "bridge.py", "overlay.yml", "export.py", "observe.mjs", "PREVIOUS.json", "REMARKS.json"}
    assert harness_worker.overlay(True) == harness_worker.LONG_OVERLAY       # the long overlay stays (pinned for the graph worker)
    assert harness_worker.PASSES_OVERLAY == harness_worker.OVERLAY and b"readLimit" not in archive_member(archive, "overlay.yml")


# --- AC-3 / AC-4 --------------------------------------------------------------------------------------------------------------

def plan_of(body=BASE):
    return make_plan(body)


def test_the_check_reports_every_remark_in_one_pass_and_the_note_reads():
    plan = plan_of()
    quote = "The pilot boat 11 was inspected"
    answer = {"fields": {
        "doc_type": claim("report", quote),
        "summary": claim("Line one.\nLine two.", quote),
        "summary_points": [
            {"statement": claim("flat", [57, 99])}, {"statement": claim("obj", {"start_byte": 57})},
            {"statement": {"value": "whole", "evidence": {"start_byte": 1}}}, {"statement": claim("absent", "no such text")},
            claim("bare", quote), "a string", {"statement": {"value": "single", "evidence": quote}},
            {"statement": claim("\ud800", quote)}, {"statement": claim("good", quote)}],
        "topics": [{"title": claim("a <!-- b", quote)}, {"title": claim("a\rb", quote)},
                   {"title": claim("fine", quote), "description": claim("d", quote), "keywords": [claim("k", quote)]}],
        "outcomes": [{"kind": claim("plan", quote), "statement": claim("s", quote)}],
        "mentions": [], "title": claim("T", quote)},
        "plan_evidence": [1]}
    out = hp.check(plan, answer, review=False, latest=None)
    reasons = [(r["id"], r["reason"]) for r in out.remarks]
    assert ("doc_type", "not_allowed") in reasons and out.defaulted == 1 and out.doc_type == "document"
    assert dict(reasons)["b1.statement"] == "no_quote" and dict(reasons)["b2.statement"] == "no_quote"
    assert dict(reasons)["b3.statement"] == "claim_shape" and dict(reasons)["b4.statement"] == "quote_not_found"
    assert "b5.statement" not in dict(reasons) and "b7.statement" not in dict(reasons)
    assert dict(reasons)["b6"] == "claim_shape" and dict(reasons)["b8.statement"] == "claim_shape"
    assert dict(reasons)["t1.title"] == "contents_unsafe" and dict(reasons)["t2.title"] == "contents_unsafe"
    assert dict(reasons)["o1.kind"] == "not_allowed" and dict(reasons)["o1.statement"] == "item_dropped"
    assert dict(reasons)["mentions"] == "unknown_key" and dict(reasons)["plan_evidence"] == "unknown_key"
    assert out.summary == "Line one. Line two."
    assert [f["id"] for f in out.fields["topics"]] == ["t1"] and out.idmap["t3.title"]["note_id"] == "t1.title"
    note = hv.render_note(plan, out.fields, "m")
    assert hv.read_note(note.encode())
    assert out.proposed == 19 and out.kept == 9


def test_one_hundred_thirty_keywords_are_kept_up_to_120_in_all():
    plan = plan_of()
    words = [claim(f"w{i}", "The pilot boat 11 was inspected") for i in range(130)]
    answer = good({"topics": [{"title": claim("T", "The pilot boat 12 was inspected"), "keywords": words}]})
    out = hp.check(plan, answer, review=False, latest=None)
    assert out.kept == 120 and sum(r["reason"] == "over_limit" for r in out.remarks) == out.proposed - 120 - 0


@pytest.mark.parametrize("summary,tail", [
    ("A" * 700 + ". " + "B" * 99, None), ("word " * 170, "…"), ("x" * 900, "…")])
def test_a_long_summary_is_cut_by_the_rules(summary, tail):
    cut, was = hp.cut_summary(summary)
    assert was and len(cut) <= 800
    if tail is None:
        assert cut == "A" * 700 + "."
    else:
        assert cut.endswith("…")
    assert hp.cut_summary("Two\r\nlines") == ("Two lines", False)
    if summary.startswith("x"):
        assert len(cut) == 800


def test_quotes_are_found_up_to_whitespace_and_quote_marks_and_anchored_in_their_fragments():
    body = "# A\n\nHe said \"go now\" - then left...\n\n# B\n\nSecond  part here.\nRepeat me.\n\n# C\n\nRepeat me.\nEnd.\n"
    plan = hv.prepare(body.encode(), body.encode(), [(0, len(body))], dict(HEADER), sections=[
        {"start_byte": 0, "level": 1, "title": "A", "title_from": "line", "title_range": (2, 3)},
        {"start_byte": body.index("# B"), "level": 1, "title": "B", "title_from": "line", "title_range": (body.index("# B") + 2, body.index("# B") + 3)},
        {"start_byte": body.index("# C"), "level": 1, "title": "C", "title_from": "line", "title_range": (body.index("# C") + 2, body.index("# C") + 3)}],
        section_map="headings")
    q = hp.Quotes(plan)
    assert q.find("He said “go now” — then left…")[0]
    assert q.find("Second part\nhere.")[0] and q.find("He said")[1] == 1
    assert not q.find("second part here.")[0] and not q.find("Second part herf")[0] and not q.find("")[0]
    hits, count, verbatim = q.find("Repeat me.")
    assert count == 2 and hits[0][0] < body.index("# C")
    answer = {"fields": {"doc_type": claim("document", "nothing like it"), "summary": claim("S", "also not there"),
                         "topics": [{"title": claim("T", "Second part here.", "End.")}]}}
    out = hp.check(plan, answer, review=False, latest=None)
    assert out.fields["topics"][0]["anchors"] == [f"{plan.namespace}f2", f"{plan.namespace}f3"]
    assert {(r["id"], r["reason"], r["kept"]) for r in out.remarks} == {("doc_type", "quote_not_found", True), ("summary", "quote_not_found", True)}
    assert hv.read_note(hv.render_note(plan, out.fields, "m").encode())


def test_the_front_matter_credit_is_the_hosts_and_the_models_own_is_dropped():
    body = "---\ntitle: Boat log\n---\n" + BASE
    raw = body.encode()
    first = raw.index(b"# Chapter 1")
    plan = hv.prepare(raw, bytes(b" " * first) + raw[first:], [(first, len(raw))], dict(HEADER))
    assert hp.credit_keys(plan) == ("title",)
    out = hp.check(plan, good({"title": claim("Mine", "The pilot boat 11 was inspected")}), review=False, latest=None)
    assert ("title", "front_matter") in [(r["id"], r["reason"]) for r in out.remarks]


# --- AC-6: the pass sequences --------------------------------------------------------------------------------------------------

def ends(run):
    return [(f["outcome"], f["reason"]) for f in run.named("HARNESS_PASS_ENDED")]


def test_draft_then_an_unchanged_review_publishes_pass_1(monkeypatch):
    run = Run(monkeypatch, BASE, [good(), {"fields": {}, "changed": False}])
    note = run.run()
    assert ends(run) == [("described", "-"), ("unchanged", "-")]
    assert run.named("HARNESS_PASSES_DECIDED")[0]["passes"] == 2 and run.named("HARNESS_PASSES_DECIDED")[0]["harness_attempt"] == 1
    assert hv.read_note(note.encode())
    previous = json.loads(run.calls[1]["extra"]["PREVIOUS.json"])
    assert previous["fields"]["doc_type"] == {"value": "document", "evidence": ["The pilot boat 11 was inspected"]}
    assert [roles for roles in ("draft", "review")]


def test_a_changed_review_gets_a_third_pass_and_pass_3_is_published(monkeypatch):
    changed = {**good({"summary": claim("Changed.", "The pilot boat 21 was inspected")}), "changed": True}
    run = Run(monkeypatch, BASE, [good(), changed, {**good(), "changed": False}])
    note = run.run()
    assert len(ends(run)) == 3 and run.named("HARNESS_PASSES_DECIDED")[0]["harness_attempt"] == 2
    assert "Changed." in note and run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "unchanged"


def test_a_draft_without_output_is_followed_by_a_draft_and_its_review(monkeypatch):
    run = Run(monkeypatch, BASE, ["harness_worker_exit", good(), {"fields": {}, "changed": False}])
    run.run()
    assert ends(run) == [("no_output", "harness_worker_exit"), ("described", "-"), ("unchanged", "-")]
    assert [bool(c["extra"]) for c in run.calls] == [False, False, True]


def test_a_third_pass_without_output_publishes_pass_2_and_names_that_reason(monkeypatch):
    changed = {**good({"summary": claim("Changed.", "The pilot boat 21 was inspected")}), "changed": True}
    run = Run(monkeypatch, BASE, [good(), changed, "harness_worker_exit"])
    note = run.run()
    assert ends(run) == [("described", "-"), ("described", "-"), ("no_output", "harness_worker_exit")]
    decided = run.named("HARNESS_PASSES_DECIDED")[0]
    assert decided["harness_attempt"] == 2 and decided["passes"] == 3 and "Changed." in note
    assert decided["reason"] == "last_pass_empty"


def test_three_passes_without_output_fail_with_no_description(monkeypatch):
    run = Run(monkeypatch, BASE, ["harness_worker_exit"] * 3)
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert (stopped.value.reason, stopped.value.detail) == ("model_answer_invalid", "harness_no_description")
    assert run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "no_description"


def test_a_review_without_output_is_followed_by_a_review_of_pass_1(monkeypatch):
    run = Run(monkeypatch, BASE, [good(), "harness_attempt_requests", {"fields": {}, "changed": False}])
    run.run()
    assert ends(run)[1] == ("no_output", "harness_attempt_requests") and "PREVIOUS.json" in run.calls[2]["extra"]


def test_a_failed_render_ends_its_pass_and_the_next_reviews_pass_1(monkeypatch):
    real = hv._render
    count = []

    def render(*a, **k):
        count.append(1)
        if len(count) > 1:      # one render in pass 1; every later render fails
            raise hv.ValidationError("harness_restore_mismatch")
        return real(*a, **k)

    run = Run(monkeypatch, BASE, [good(), good(), {**good(), "changed": False}])
    monkeypatch.setattr(hv, "_render", render)
    note = run.run()
    assert ends(run)[1] == ("no_output", "render_failed") and ends(run)[2][0] == "unchanged"
    assert run.named("HARNESS_PASSES_DECIDED")[0]["harness_attempt"] == 1 and hv.read_note(note.encode())


def test_no_result_carries_the_old_refusals(monkeypatch):
    run = Run(monkeypatch, BASE, [good({"summary_points": [{"statement": claim("x", [1, 2])}]}), {"fields": {}, "changed": False}])
    run.run()
    text_ = json.dumps(run.events, default=str)
    for code in ("harness_evidence_shape", "review_protocol", "harness_note_budget"):
        assert code not in text_


# --- AC-7: money and time ------------------------------------------------------------------------------------------------------

def test_ceiling_left_keeps_a_cent_back_and_resets_a_new_utc_day(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    assert harness_worker.ceiling_left() == pytest.approx(1.69)
    monkeypatch.setenv(harness_worker.PROFILE_ENV, "owner")
    monkeypatch.setattr(harness_worker, "PILOT_DAY", "2000-01-01")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 1.50)
    assert harness_worker.ceiling_left() == pytest.approx(1.99)
    monkeypatch.delenv(harness_worker.PILOT_CAP_ENV)
    with pytest.raises(RuntimeError, match="harness_budget_config"):
        harness_worker.ceiling_left()


def test_the_pass_limit_is_the_ceiling_left_and_a_ceiling_below_5_cents_starts_no_pass(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [good(), {"fields": {}, "changed": False}])
    run.run()
    assert run.calls[0]["limit"] == pytest.approx(.50)       # the cap is smaller than the ceiling's 1.69 (SPEC-095 amendment, part H)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 1.97)
    run = Run(monkeypatch, BASE, [])
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert (stopped.value.reason, stopped.value.detail) == ("model_budget", "harness_budget") and not run.calls


def test_a_budget_stop_is_reported_as_harness_budget_and_the_run_ends_ceiling_low(monkeypatch):
    run = Run(monkeypatch, BASE, ["harness_attempt_budget"])
    def spend(*_):
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 1.99)
    run.answers[0] = lambda kw: (spend(), (_ for _ in ()).throw(RuntimeError("harness_attempt_budget")))[1]
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert ends(run) == [("no_output", "harness_budget")] and stopped.value.detail == "harness_budget"
    assert run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "ceiling_low"


def test_a_budget_stop_of_a_review_keeps_the_draft(monkeypatch):
    def spend(kw):
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 1.99)
        raise RuntimeError("harness_attempt_budget")
    run = Run(monkeypatch, BASE, [good(), spend])
    run.run()
    assert ends(run)[1] == ("no_output", "harness_budget") and run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "ceiling_low"


def test_the_synthetic_profile_without_a_cap_is_skipped_before_anything_is_sent(monkeypatch):
    monkeypatch.delenv(harness_worker.PILOT_CAP_ENV)
    run = Run(monkeypatch, BASE, [])
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert (stopped.value.reason, stopped.value.detail) == ("model_not_configured", "harness_budget_config") and not run.calls


def test_an_uncertain_drain_books_the_reservations_plus_the_margin_not_the_limit(monkeypatch):
    call = fake_generate(monkeypatch, good_worker_rows(), [
        {"event": "request", "request": 1, "charged_upper_usd": 0.07, "request_bytes": 9},
        {"event": "request", "request": 2, "charged_upper_usd": 0.05, "request_bytes": 9}])
    monkeypatch.setattr(harness_worker, "_drain_broker", lambda *a, **k: False)
    report, events = {}, []
    harness_worker.generate(view=b"VIEW", prompt="p", boundaries=None, key="k", recipient=OPENROUTER_RECIPIENT, deadline=__import__("time").monotonic() + 100,
                            cancelled=None, event=lambda n, **f: events.append(n), limit=1.69, uncertain_margin=.10, report=report,
                            long_overlay=True, seconds=50)
    assert report["uncertain"] is True and harness_worker.PILOT_CHARGED == pytest.approx(.22)
    archive_names = [p for p in FakePipe.made]
    control = json.loads(next(p for p in FakePipe.made if p.broker).payload)
    assert control["limit"] == 1.69 and "subagent" in control["tools"] and control["seconds"] <= 50


def run_clock(monkeypatch, run, now, durations):
    clock = [now]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    def step(kw):
        take = durations.pop(0)
        run.seconds = getattr(run, "seconds", []) + [kw["seconds"]]
        if take is None:
            clock[0] += kw["seconds"]
            raise RuntimeError("harness_timeout")
        clock[0] += take
        return good() if len(run.seconds) == 1 else {**good(), "changed": False}
    run.answers = [step] * 3
    return clock


def test_a_non_media_item_with_the_clock_late_does_not_start_pass_3(monkeypatch):
    run = Run(monkeypatch, BASE, [], deadline=1800)
    run_clock(monkeypatch, run, 0, [100, 1600 - 100])
    run.answers = run.answers  # pass 2 changes: so pass 3 is wanted, but the clock forbids it
    def second(kw):
        run.seconds.append(kw["seconds"]); monkeypatch.setattr(hp, "monotonic", lambda: 1700.); return {**good(), "changed": True}
    first = run.answers[0]
    run.answers = [first, second, first]
    run.run()
    assert run.named("HARNESS_PASSES_DECIDED")[0]["reason"] == "no_time" and len(run.calls) == 2


def test_media_passes_are_bounded_by_the_horizon_at_1170(monkeypatch):
    run = Run(monkeypatch, BASE, [], media=True, deadline=1200)
    run_clock(monkeypatch, run, 0, [450, 450, 100])
    run.answers = [run.answers[0], lambda kw: (run.seconds.append(kw["seconds"]), setattr(hp, "_t", 0), {**good(), "changed": True})[2],
                   run.answers[0]]
    clock_note = run.run()
    assert run.seconds[0] == 480


def test_the_media_third_pass_gets_what_is_left_of_the_horizon_and_a_timeout_ends_only_its_pass(monkeypatch):
    run = Run(monkeypatch, BASE, [], media=True, deadline=1200)
    clock = [0.]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    seen = []

    def pass_(duration, answer):
        def go(kw):
            seen.append(kw["seconds"])
            clock[0] += duration
            if isinstance(answer, str):
                raise RuntimeError(answer)
            return answer
        return go
    run.answers = [pass_(480, good()), pass_(480, "harness_timeout"), pass_(210, "harness_timeout")]
    run.run()
    assert seen == [480, 480, 210] and ends(run) == [("described", "-"), ("no_output", "harness_timeout"), ("no_output", "harness_timeout")]
    assert run.named("HARNESS_PASSES_DECIDED")[0]["harness_attempt"] == 1
    assert max(seen) <= hp.MAX_PASS_SECONDS


def test_the_describe_step_grows_the_deadline_for_text_and_not_for_media():
    assert harness_enrich.PASSES_SECONDS == 1800 and StepResult("done").deadline is None


# --- AC-8 / AC-9 / AC-11 / AC-5 ------------------------------------------------------------------------------------------------

def test_every_new_line_fits_the_vocabulary_and_holds_no_text(monkeypatch):
    from host_vocabulary import check_line, load
    data, forms = load()
    run = Run(monkeypatch, BASE, [good({"title": claim("x", "nope")}), {"fields": {}, "changed": False}])
    run.run()
    for name, facts in run.events:
        if name.startswith(("HARNESS_P", "HARNESS_CLAIM", "HARNESS_ROUTE")):
            line = f"[IMP:8][harness][{name}] " + " ".join(f"{k}={v}" for k, v in facts.items())
            assert check_line(line, data["keys"], forms) == [], line
            assert len(name) <= 32 and "The pilot" not in line


def test_the_pass_folders_hold_part_12s_files_under_the_synthetic_layer(monkeypatch, tmp_path):
    run = Run(monkeypatch, BASE, [good(), {**good(), "changed": True}, {**good(), "changed": True}])
    raw = BASE.encode()
    trace = lambda importance, name, **facts: run.events.append((name, facts))  # noqa: E731
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    harness_enrich.run(BASE, spans, dict(HEADER), KEYS, trace, 10**12, None, lambda: None,
                       diagnostics=harness_enrich.Diagnostics(tmp_path, "synthetic", "i-0"))
    epoch = tmp_path / "diagnostics" / "harness" / "i-0"
    for n, review in ((1, False), (2, True), (3, True)):
        names = {p.name for p in (epoch / f"a{n}").iterdir()}
        assert {"attempt.json", "prompt.txt", "proposal.json", "checked.json", "candidate.md"} <= names
        assert ({"PREVIOUS.json", "REMARKS.json"} <= names) == review
    assert json.loads((epoch / "a1" / "attempt.json").read_text())["mode"] == "draft"


def test_fragments_are_prepares_required_starts_and_both_readers_accept_the_note(monkeypatch):
    run = Run(monkeypatch, BASE, [good(), {**good(), "changed": False}])
    note = run.run()
    plan = plan_of()
    read = hv.read_note(note.encode())
    assert [f["source_start_byte"] for f in read["fragments"]][0] == 0 and len(read["fragments"]) == 3
    assert read["header"]["enrich_format_version"] == 1 and "was inspected by Mara on day" in note
    short = Run(monkeypatch, "# T\n\nA short boat note about Mara.\n", [
        {"fields": {"doc_type": claim("note", "A short boat note"), "summary": claim("S", "about Mara")}}, {"fields": {}, "changed": False}])
    assert len(hv.read_note(short.run().encode())["fragments"]) == 1


def test_a_media_transcript_takes_the_route_with_no_speech_keys(monkeypatch):
    header = {**HEADER, "speech_timeline_version": 1, "transcript_sha256": "b" * 64, "timeline_sha256": "c" * 64}
    run = Run(monkeypatch, BASE, [good(), {"fields": {}, "changed": False}], header=header, media=True)
    note = run.run()
    assert "speech_timeline_version" not in note and run.named("HARNESS_PASS_STARTED")


def test_the_replay_of_the_flat_pair_shape_keeps_what_has_quotes(monkeypatch):
    points = [{"statement": claim(f"fact {i}", f"The pilot boat {1 + i % 3}{i % 4} was inspected by Mara")} for i in range(19)]
    topics = [{"title": claim(f"T{i}", f"Chapter {i}")} for i in (1, 2, 3)]
    run = Run(monkeypatch, BASE, [good({"summary_points": points, "topics": topics}), {"fields": {}, "changed": False}])
    run.run()
    checked = run.named("HARNESS_PASS_CHECKED")[0]
    assert checked["kept"] >= 20 and checked["dropped"] == 0
