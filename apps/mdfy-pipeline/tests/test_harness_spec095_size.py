"""SPEC-095, amendment of 2026-12-09 (a file of any size goes whole): AC-15 to AC-21 and AC-24 (cases 1 to 8).

Offline: a scripted `generate`, invented sources, no container and no model. AC-22 and AC-23 are live and AC-24's case 9 is a
real-browser check; neither is here (the web test of the words is `apps/web/src/processingWords.test.ts`)."""

import io
import json
import re
import subprocess
import time
from pathlib import Path

import pytest

from memory_os import harness_broker, harness_enrich, harness_passes as hp, harness_validation as hv, harness_worker
from memory_os.harness_broker import OPENROUTER_RECIPIENT
from memory_os.harness_enrich import HarnessFailure
from test_harness_spec095 import BASE, FORBIDDEN, KEYS, LINE, Run, claim, clean, good  # noqa: F401
from harness_support import HEADER


CLASS_CONTRACT_SHA256_TODAY = "62955b9bd380bd8c2180af4bda313926a18d356e6327443e8cebe074e08340a7"


def body_of(size, shape="headings"):
    """An invented base of at least `size` bytes."""
    out, n = [], 0
    while sum(len(x) for x in out) < size:
        n += 1
        if shape == "headings" and n % 40 == 1:
            out.append(f"# Chapter {n // 40 + 1}\n")
        out.append(f"{LINE.format(n=n)}\n")
    return "\n".join(out)


def ended(run):
    return [(f["outcome"], f["reason"]) for f in run.named("HARNESS_PASS_ENDED")]


# --- AC-15 -------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("size", [85_000, 200_000, 1 << 20])
def test_a_body_of_any_size_reaches_pass_1_whole_under_passes(monkeypatch, size):
    body = body_of(size)
    run = Run(monkeypatch, body, [good(), {"fields": {}, "changed": False}])
    run.run()
    first = run.calls[0]
    assert first["view"] == body.encode() and first["passes_runtime"] is True and first["boundaries"] is None
    assert not [n for n, _ in run.events if n.startswith("STRUCTURE")]
    assert run.named("HARNESS_HANDOFF_VERIFIED")[0]["map"] == "size"
    assert run.named("HARNESS_HANDOFF_VERIFIED")[0]["source_bytes"] == len(body.encode())
    text = json.dumps(run.events)
    for word in ("pilot_source_limit", "harness_review_window_limit", "harness_input_limit", "section_map_limit"):
        assert word not in text




def test_the_passes_archive_and_export_hold_a_view_up_to_16_mib_minus_1_kib():
    for size in (1 << 20, (16 << 20) - 1024):
        archive, sizes = harness_worker._archive(b"x" * size, None, None, False, {}, False, True)
        assert sizes["SOURCE"] == size and archive
    assert re.search(r"view_limit\s*=\s*16\s*\*\s*1024\s*\*\s*1024|view_limit\s*=\s*16777216|16 \* 1024 \* 1024", harness_worker.PASSES_EXPORT)
    assert harness_worker.PASSES_VIEW_MAX_BYTES == 16 << 20
    with pytest.raises(RuntimeError, match="harness_input_limit"):
        harness_worker._archive(b"x" * (harness_worker.PASSES_ARCHIVE_MAX_BYTES + 1), None, None, False, {}, False, True)
    with pytest.raises(RuntimeError, match="harness_input_limit"):
        harness_worker._archive(b"x" * ((1 << 20)), None, None, False, {}, False, False)   # the checked bound


# --- AC-16 -------------------------------------------------------------------------------------------------------------------

WORDS = re.compile(r"\b(?:read|reading|reads|byte|bytes|offset|offsets|chunk|chunks|block|blocks|window|windows)\b", re.I)


@pytest.mark.parametrize("omit", [(), ("title", "date")])
def test_the_text_prompts_hold_no_word_on_how_to_read_and_carry_the_sections_line(omit):
    for prompt in (hp.draft_prompt(b"abc def", omit, True), hp.review_prompt(b"abc def", omit, True)):
        body = prompt.replace(hp.CLASS_CONTRACT, "")
        assert not WORDS.search(body), WORDS.search(body)
        assert not FORBIDDEN.search(prompt) and hp.ATTRIBUTION in prompt
        assert '"sections"' in prompt and "level" in prompt
        assert "<<" not in prompt and "{CREDITS}" not in prompt and "{SHAPE}" not in prompt


def test_the_media_prompts_hold_no_sections_line_and_the_contract_hash_is_unchanged():
    for prompt in (hp.draft_prompt(b"abc def", (), False), hp.review_prompt(b"abc def", (), False)):
        assert '"sections"' not in prompt and "<<" not in prompt
        assert not WORDS.search(prompt.replace(hp.CLASS_CONTRACT, ""))
    assert hp.CLASS_CONTRACT_SHA256 == CLASS_CONTRACT_SHA256_TODAY


# --- AC-24 -------------------------------------------------------------------------------------------------------------------

def spend(monkeypatch, amount, answer=None, permanent=False, code=None):
    def go(kw):
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", harness_worker.PILOT_CHARGED + amount)
        kw["report"].update(booked=amount, budget_permanent=permanent)
        if code:
            raise RuntimeError(code)
        return answer
    return go


def decided(run):
    return run.named("HARNESS_PASSES_DECIDED")[0]


def starts(run):
    return run.named("HARNESS_PASS_STARTED")


def test_case_1_pass_2_stopped_by_a_permanent_refusal_publishes_pass_1(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .20, good()), spend(monkeypatch, .05, code="harness_attempt_budget", permanent=True)])
    markdown = run.run()
    assert [c["limit"] for c in run.calls] == [pytest.approx(.50), pytest.approx(.30)]
    assert [f["cap_left_usd"] for f in starts(run)] == ["0.500000", "0.300000"] or [float(f["cap_left_usd"]) for f in starts(run)] == [.5, .3]
    assert ended(run)[1] == ("no_output", "harness_description_cap")
    assert run.named("HARNESS_PASS_ENDED")[1]["budget_permanent"] == 1 and len(run.calls) == 2
    assert (decided(run)["reason"], decided(run)["harness_attempt"]) == ("description_cap", 1)
    assert markdown.reason == "described_capped"


def test_case_2_a_pass_that_leaves_under_10_cents_ends_the_description_without_a_second_pass(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .42, good())])
    markdown = run.run()
    assert len(run.calls) == 1 and markdown.reason == "described_capped"
    assert (decided(run)["reason"], decided(run)["harness_attempt"]) == ("description_cap", 1)


def test_case_3_a_permanent_refusal_in_pass_1_fails_the_item_description_cap(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, 0., code="harness_attempt_budget", permanent=True)])
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert (stopped.value.reason, stopped.value.detail) == ("description_cap", "harness_description_cap")
    assert (decided(run)["reason"], decided(run)["harness_attempt"]) == ("description_cap", 0)


def test_case_4_an_uncertain_drain_books_the_cap_and_pass_2_does_not_start(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .50, good())])
    markdown = run.run()
    assert len(run.calls) == 1 and markdown.reason == "described_capped"


def test_case_5_the_ceiling_is_the_smaller_and_stays_part_8s_harness_budget(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 1.60)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .20, good()), spend(monkeypatch, .19, code="harness_attempt_budget", permanent=True)])
    markdown = run.run()
    assert [c["limit"] for c in run.calls] == [pytest.approx(.39), pytest.approx(.19)]
    assert ended(run)[1] == ("no_output", "harness_budget")
    assert decided(run)["reason"] != "description_cap" and markdown.reason == "described"
    assert "harness_description_cap" not in json.dumps(run.events)


def test_case_6_a_temporary_refusal_followed_by_another_cause_is_not_the_cap(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, 0., code="harness_attempt_budget", permanent=False), spend(monkeypatch, .1, good()),
                                  spend(monkeypatch, 0., {"fields": {}, "changed": False})])
    markdown = run.run()
    assert run.named("HARNESS_PASS_ENDED")[0]["budget_permanent"] == 0 and len(run.calls) >= 2
    assert decided(run)["reason"] != "description_cap" and markdown.reason == "described"


def test_case_7_a_permanent_refusal_after_10_cents_fails_the_item_with_the_run_settled_logged(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .10, code="harness_attempt_budget", permanent=True)])
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert stopped.value.reason == "description_cap" and ended(run) == [("no_output", "harness_description_cap")]
    assert float(decided(run)["settled_usd"]) == pytest.approx(.10)


def test_a_cap_stop_needs_the_cap_to_be_the_smaller_limit(monkeypatch):
    """C1's tie: with the cap equal to the ceiling left, the ceiling wins and the stop is part 8's."""
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "0.51")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    run = Run(monkeypatch, BASE, [spend(monkeypatch, .50, code="harness_attempt_budget", permanent=True)])
    with pytest.raises(HarnessFailure) as stopped:
        run.run()
    assert stopped.value.detail == "harness_budget" and decided(run)["reason"] == "ceiling_low"


# --- AC-17 / AC-18 -------------------------------------------------------------------------------------------------------------

from memory_os import harness_note_reader  # noqa: E402

LARGE = body_of(85_000)


def sections(*rows):
    return {"sections": [{"level": level, "title": title, "start": start} for level, title, start in rows]}


def chapter(k, level=1, title=None):
    return (level, title or f"Chapter {k}", f"# Chapter {k}")


def published(run):
    markdown = run.run()
    return markdown, harness_note_reader.read_note(markdown.encode() if isinstance(markdown, str) else markdown)["header"]


def rows_of_remarks(run):
    return run.named("HARNESS_CLAIM_REMARK")


def test_a_good_map_of_8_sections_is_published_as_the_model_map(monkeypatch):
    rows = [chapter(1), chapter(2, 2), chapter(3, 2), chapter(4), chapter(5, 2), chapter(6), chapter(7), chapter(8, 2)]
    run = Run(monkeypatch, LARGE, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    assert header["section_map"] == "model" and len(header["sections"]) == 8
    assert {s["title_from"] for s in header["sections"]} == {"model"} and header["sections"][0]["level"] == 1
    checked = run.named("HARNESS_SECTIONS_CHECKED")[0]
    assert (checked["proposed"], checked["kept"], checked["map"]) == (8, 8, "model") and checked["fragments"] >= 8
    pass_checked = run.named("HARNESS_PASS_CHECKED")[0]
    assert pass_checked["proposed"] == pass_checked["kept"] + pass_checked["dropped"] and pass_checked["proposed"] <= 10   # no section counted
    assert not rows_of_remarks(run)
    assert markdown.reason == "described"


def test_a_repeated_start_resolves_to_its_occurrence_after_the_previous_section():
    """S14: the quote is searched from the previous kept section's found position, so a phrase that occurs before and after it
    resolves to the later occurrence. `REPEATED` is in two places of the body, with the previous section's start between them."""
    body = "# One\n\nREPEATED words here.\n\n" + "filler line. " * 20 + "\n\n# Two\n\nmiddle words.\n\nREPEATED words here.\n\nend.\n"
    plan = run_plan(body)
    raw = body.encode()
    later, earlier = raw.rindex(b"REPEATED words"), raw.index(b"REPEATED words")
    rows = sections((1, "One", "# One"), (1, "Two", "# Two"), (2, "Again", "REPEATED words here"))
    placed = hp.place_sections(plan, rows, None)
    assert [r["title"] for r in placed.rows] == ["One", "Two", "Again"] and not placed.remarks
    unit = max(u for u in hp.unit_starts(plan, None) if u <= later)
    assert placed.rows[2]["start_byte"] == unit and placed.rows[2]["start_byte"] > raw.index(b"# Two") and unit != earlier
    # A first section's start that lies in a later unit still starts the map at byte 0 (S15, S16).
    first = hp.place_sections(plan, sections((2, "Late", "middle words")), None)
    assert first.rows[0]["start_byte"] == 0 and first.rows[0]["level"] == 1
    assert [(r["reason"], r["kept"]) for r in first.remarks] == [("section_level", True)]
    # Two different quotes that lie in one unit: the second is dropped (S15).
    same = hp.place_sections(plan, sections((1, "A", "filler line."), (1, "B", "filler line. filler line. filler")), None)
    assert len(same.rows) == 1 and [r["reason"] for r in same.remarks] == ["section_same_start"]


def run_plan(body):
    raw = body.encode()
    return hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False)


@pytest.mark.parametrize("fault,rows,reason,kept", [
    ("not found", [chapter(1), (1, "X", "no such words in this file")], "quote_not_found", 1),
    ("same unit", [chapter(1), (1, "Y", "# Chapter 1"), ], "section_same_start", 1),
    ("extra key", [chapter(1), ], "claim_shape", 0),
])
def test_each_fault_drops_one_row_with_a_remark_the_next_review_gets(monkeypatch, fault, rows, reason, kept):
    answer = sections(*rows)
    if fault == "extra key":
        answer["sections"].append({"level": 1, "title": "t", "start": "# Chapter 2", "extra": 1})
    run = Run(monkeypatch, LARGE, [good(answer), {"fields": {}, "changed": False}])
    published(run)
    assert [r["reason"] for r in rows_of_remarks(run)] == [reason]
    assert run.named("HARNESS_SECTIONS_CHECKED")[0]["kept"] == 1
    previous = json.loads(run.calls[1]["extra"]["REMARKS.json"])
    assert [r["reason"] for r in previous] == [reason] and previous[0]["kept"] is False


def test_the_first_section_is_level_1_and_a_bad_title_becomes_a_numbered_title(monkeypatch):
    long_title = "T" * 130
    rows = [chapter(1, 2), (1, "line\nbreak", "# Chapter 2"), (1, "x --> y", "# Chapter 3"), (1, long_title, "# Chapter 4")]
    run = Run(monkeypatch, LARGE, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    remarks = {(r["field"], r["reason"]): r for r in rows_of_remarks(run)}
    assert [r["reason"] for r in rows_of_remarks(run)] == ["section_level", "title_replaced", "title_replaced", "title_replaced"]
    assert all(r["kept"] == 1 for r in rows_of_remarks(run))
    previous = json.loads(run.calls[1]["extra"]["REMARKS.json"])
    assert "published" not in previous[0] or previous[0]["published"] is None
    assert [p["published"] for p in previous[1:]] == ["§2", "§3", "§4"]
    assert [s["title_from"] for s in header["sections"]] == ["model", "none", "none", "none"]
    assert [s["title"] for s in header["sections"]][1:] == ["§2", "§3", "§4"] and header["sections"][0]["level"] == 1


def test_66_sections_give_two_over_limit_remarks(monkeypatch):
    body = body_of(200_000)
    rows = [chapter(k) for k in range(1, 67)]
    run = Run(monkeypatch, body, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    over = [r for r in rows_of_remarks(run) if r["reason"] == "over_limit"]
    assert len(over) == 2 and len(header["sections"]) == 64 and run.named("HARNESS_SECTIONS_CHECKED")[0]["proposed"] == 66


def test_sections_that_are_not_a_list_end_the_map_by_code(monkeypatch):
    run = Run(monkeypatch, LARGE, [good({"sections": "Chapter 1"}), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    assert [r["reason"] for r in rows_of_remarks(run)] == ["claim_shape"] and header["section_map"] == "headings"


def test_without_kept_sections_the_map_falls_back_to_headings_then_size(monkeypatch):
    for answer in (good(), good({"sections": []}), good(sections((1, "Nope", "not in the file at all")))):
        run = Run(monkeypatch, LARGE, [answer, {"fields": {}, "changed": False}])
        markdown, header = published(run)
        assert header["section_map"] == "headings" and run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "headings"
    plain = body_of(85_000, "plain")
    run = Run(monkeypatch, plain, [good(), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    assert "sections" not in header and run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "size"


def transcript(turns=480, blank=True):
    out = ["# Meeting\n"]
    for n in range(turns):
        out.append(f"**[{n // 60:02d}:{n % 60:02d}]** Mara: The pilot boat {n} was inspected by Mara on day {n}, " + "and the crew agreed. " * 6)
    return ("\n\n" if blank else "\n").join(out) + "\n"


@pytest.mark.parametrize("blank", [True, False])
def test_a_long_block_is_cut_at_its_line_starts_and_no_fragment_passes_10000_characters(monkeypatch, blank):
    body = transcript(blank=blank)
    assert len(body.encode()) > 80_000
    run = Run(monkeypatch, body, [good(), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    read = harness_note_reader.read_note(markdown.encode())
    source = read["source"]
    assert len(read["fragments"]) >= 8
    for fragment in read["fragments"]:
        start, end = fragment["source_start_byte"], fragment["source_end_byte"]
        assert len(source[start:end].decode()) <= 10_000
        assert start == 0 or source[start - 1:start] == b"\n", "a fragment begins at a line start"
        assert source[start:start + 1] in (b"#", b"*")


def test_the_checked_route_keeps_todays_allowed_starts_and_no_line_starts():
    body = transcript(blank=False)
    raw = body.encode()
    plain = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False)
    lined = hv.prepare(raw, raw, [(0, len(raw))], dict(HEADER), None, size_bound=False, line_starts=True)
    assert len(lined.allowed_starts) > len(plain.allowed_starts)


# --- AC-19 -------------------------------------------------------------------------------------------------------------------

import http.client  # noqa: E402
import os  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from types import SimpleNamespace  # noqa: E402


def meter_rows(numbers, size=100):
    out = []
    for n in numbers:
        out.append({"event": "request", "request": n, "charged_upper_usd": 0.01, "request_bytes": size, "max_tokens": 100})
        out.append({"event": "outcome", "request": n, "charged_upper_usd": 0.004, "status": 200})
    return out


def feed(budget, rows):
    seen = []
    for row in rows:
        budget.receive(row, lambda name, **facts: seen.append((name, facts)), "generation")
    return seen


def test_the_meter_takes_the_passes_bounds_and_keeps_the_checked_route_as_it_was():
    passes = harness_worker._PilotBudget(.50, .04, max_requests=harness_broker.PASSES_MAX_REQUESTS,
                                         max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES)
    seen = feed(passes, meter_rows([81, 1000]) + meter_rows([2], size=1 << 20))
    names = [n for n, _ in seen]
    assert names.count("harness_model_request") == 3 and names.count("harness_model_outcome") == 3
    assert {f["request"] for n, f in seen if n == "harness_model_request"} == {81, 1000, 2}
    assert passes.largest == 1_048_576 and passes.charge() == pytest.approx(.012) and passes.settled() == pytest.approx(.012)
    checked = harness_worker._PilotBudget(.10)
    seen = feed(checked, meter_rows([81]) + meter_rows([3], size=(1 << 20)))
    assert not seen or all(f.get("request") != 81 for _, f in seen)
    assert checked.largest == 0 and checked.max_requests == harness_broker.MAX_GENERATION_REQUESTS
    assert harness_broker.MAX_BYTES == 384 * 1024


def test_the_meter_sets_budget_permanent_for_a_permanent_budget_row_only():
    for row, expected in (({"event": "denied", "reason": "budget", "permanent": True}, True),
                          ({"event": "denied", "reason": "budget", "permanent": False}, False),
                          ({"event": "denied", "reason": "requests", "permanent": True}, False),
                          ({"event": "denied", "reason": "context_length_exceeded", "permanent": True}, False)):
        meter = harness_worker._PilotBudget(.5)
        feed(meter, [row])
        assert meter.budget_permanent is expected, row


def test_budget_permanent_is_the_refusal_that_ended_the_pass_not_any_refusal_in_it():
    permanent = {"event": "denied", "reason": "budget", "permanent": True}
    temporary = {"event": "denied", "reason": "budget", "permanent": False}
    for rows, expected in (([permanent, temporary], False), ([temporary, permanent], True),
                           ([permanent, {"event": "denied", "reason": "size", "permanent": True}], False), ([permanent], True)):
        meter = harness_worker._PilotBudget(.5)
        feed(meter, rows)
        assert meter.budget_permanent is expected, rows


def child_row(parent, n):
    return {"carrier_child": {"id": f"c{n % 7}", "parent": parent, "phase": "turn/start" if n < 7 else "step/start"}}


def test_the_progress_limit_is_1000_on_the_checked_route_and_40000_on_the_passes_route():
    for limit, ok_at, fails_at in ((None, 1000, 1001), (harness_worker.PASSES_MAX_STEPS, 40_000, 40_001)):
        progress = harness_worker._Progress(lambda *a, **k: None) if limit is None else harness_worker._Progress(lambda *a, **k: None, limit)
        parent, child = "aaaaaaaa-2222-3333-4444-555555555555", "bbbbbbbb-2222-3333-4444-555555555555"
        progress.session, progress.children = parent, {child}
        row = {"carrier_child": {"id": child, "parent": parent, "phase": "step/start"}}
        for _ in range(ok_at):
            progress.receive(row)
        with pytest.raises(RuntimeError, match="harness_progress_limit"):
            progress.receive(row)
    assert harness_worker.PASSES_MAX_STEPS == 40_000 and harness_worker.MAX_PILOT_STEPS == 1000


class Upstream:
    def __init__(self, status=200, body=b""):
        self.status, self.body, self.bodies = status, body, []
        self.lines = [b'data: {"type":"message_start","message":{"usage":{"input_tokens":5}}}\n', b"\n",
                      b'data: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":1,"cost":0.001}}\n',
                      b"\n", b'data: {"type":"message_stop"}\n']

    def __call__(self, key, raw, deadline, recipient=None, session=None):
        self.bodies.append(raw)
        lines = list(self.lines)
        data = self.body
        response = SimpleNamespace(status=self.status, readline=lambda n=0: lines.pop(0) if lines else b"",
                                   read=lambda n=-1: data[:n] if n >= 0 else data, __enter__=None)
        return SimpleNamespace(close=lambda: None), _Ctx(response)


class _Ctx:
    def __init__(self, inner):
        self.status, self.readline, self.read = inner.status, inner.readline, inner.read

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Unix(http.client.HTTPConnection):
    def __init__(self, path):
        super().__init__("localhost")
        self.path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(self.path)


@pytest.fixture
def real_broker(monkeypatch):
    made = []

    def start(upstream, **kw):
        directory = tempfile.mkdtemp(prefix="hb")
        path = os.path.join(directory, "g.sock")
        monkeypatch.setattr(harness_broker, "SOCKET", path)
        monkeypatch.setattr(harness_broker, "_request", upstream)
        kw.setdefault("limit", 5.)
        server = harness_broker.UnixServer("k" * 8, time.monotonic() + 60, "11111111-2222-3333-4444-555555555555", **kw)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        made.append((server, directory))
        return path
    yield start
    for server, directory in made:
        server.shutdown()
        server.server_close()
        shutil.rmtree(directory, ignore_errors=True)


def post(path, content="hi", length=None):
    body = json.dumps({"model": harness_broker.MODEL, "max_tokens": 50, "messages": [{"role": "user", "content": content}]})
    connection = Unix(path)
    connection.request("POST", "/v1/messages", body, {"Content-Type": "application/json"})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data


def test_the_broker_forwards_1_mib_under_the_passes_bound_and_refuses_it_by_default(real_broker):
    upstream = Upstream()
    path = real_broker(upstream, request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES, max_requests=harness_broker.PASSES_MAX_REQUESTS)
    status, body = post(path, "x" * (1 << 20))
    assert status == 200, body
    assert len(upstream.bodies[0]) > 1 << 20
    default = real_broker(Upstream(), limit=.10)
    assert refusal_of(default, 400 * 1024) == "size"


def refusal_of(path, length):
    """The reply to a request that only announces `length` bytes: the broker answers from the header, before reading a body."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(5)
        sock.connect(path)
        sock.sendall(f"POST /v1/messages HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: {length}\r\n\r\n".encode())
        # The status, headers and JSON body can arrive in separate reads.
        with http.client.HTTPResponse(sock) as response:
            response.begin()
            body = json.loads(response.read())
            assert response.status == 400
            assert body["type"] == "error"
            return body["error"]["message"]


def test_the_broker_refuses_a_request_over_16_mib_with_size(real_broker):
    path = real_broker(Upstream(), request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES, max_requests=harness_broker.PASSES_MAX_REQUESTS)
    assert refusal_of(path, (16 << 20) + 1) == "size"


def test_requests_81_and_1000_are_forwarded_under_max_requests_4000_and_the_4001st_is_refused():
    for bound, forwarded, refused in ((harness_broker.PASSES_MAX_REQUESTS, (81, 1000, 4000), 4001), (80, (80,), 81)):
        budget = harness_broker.Budget(10_000., bound)
        for n in range(1, refused):
            budget.reserve(100, 10)
            if n in forwarded:
                assert budget.requests == n
        with pytest.raises(harness_broker.Refused) as stopped:
            budget.reserve(100, 10)
        assert str(stopped.value) == "requests" and stopped.value.permanent


def test_a_context_length_400_from_the_provider_reaches_the_worker_as_a_400_context_length_exceeded(real_broker):
    refusal = json.dumps({"error": {"type": "invalid_request_error", "message": "This model's maximum context length is 100 tokens"}}).encode()
    path = real_broker(Upstream(400, refusal), request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES,
                       max_requests=harness_broker.PASSES_MAX_REQUESTS)
    status, body = post(path)
    assert status == 400 and b"context_length_exceeded" in body
    # Without the passes fields the same answer is today's bare `upstream` (HTTP 502).
    status, body = post(real_broker(Upstream(400, refusal)))
    assert status == 502 and b"upstream" in body
    other = real_broker(Upstream(400, b'{"error": {"message": "bad"}}'), request_max_bytes=1 << 20, max_requests=10)
    assert post(other)[0] == 502


@pytest.mark.parametrize("fields,ok", [({"request_max_bytes": 16 << 20, "max_requests": 4000, "max_messages": 8002}, True), ({}, True),
                                        ({"max_messages": 8003}, False), ({"max_messages": 0}, False),
                                        ({"request_max_bytes": (16 << 20) + 1}, False), ({"max_requests": 4001}, False),
                                        ({"max_requests": 0}, False), ({"request_max_bytes": "1"}, False)])
def test_the_broker_control_takes_the_new_fields_up_to_their_constants(monkeypatch, fields, ok):
    from test_harness_spec095 import broker_limit
    seen, Stop = broker_limit(monkeypatch, 0.5)
    control = json.dumps({"key": "k" * 8, "seconds": 5, "limit": 0.5, "recipient": harness_broker.OPENROUTER_RECIPIENT, **fields})
    from harness_support import HeldStdin
    monkeypatch.setattr(sys_stdin(), "buffer", HeldStdin(control.encode() + b"\n"))
    if ok:
        with pytest.raises(Stop):
            harness_broker._bootstrap(["generation"])
        assert seen.get("request_max_bytes") == fields.get("request_max_bytes") and seen.get("max_requests") == fields.get("max_requests")
        assert seen.get("max_messages") == fields.get("max_messages")
    else:
        with pytest.raises(RuntimeError, match="^input$"):
            harness_broker._bootstrap(["generation"])


def sys_stdin():
    import sys
    return sys.stdin


PRE_CHANGE_SHA256 = {          # of the checked route's runtime files as they were before the amendment (from `scratch-old`)
    "OVERLAY": "00427cbe64ae6a9b6a18964b85045ab5d2ecfe86aea2a5bc115c1bbe7b6123a4",
    "LONG_OVERLAY": "19a4dd9a767fba45a597a82c88c1374730ffa8a1005e01e0d9c4df8962190eaf",
    "EXPORT": "507d49884d5f9d8bc530da1cde049b505b41077cc06799624fbd80166a952dc8",
    "WORKER": "99d596ea0eaddf5735e83d3f55784a40d7686d548a4db9a5168d121f859d18ad",
    "OBSERVER": "459f0162078efb6a1f882a9db403c47a8cd68d47c3cb1fd796b9cd2e6c9241d6",
    "BRIDGE": "4d0d238317ae3d87c0c8361fdbe047722cdd0fcda133ec488d47c1b04d15dc15"}




# --- AC-19, through the real `generate` (frozen flags, control line, budget_permanent) ----------------------------------------------

from test_harness_amendment11 import VERIFIED, normal  # noqa: E402
from harness_support import FakePipe, fake_generate, good_worker_rows  # noqa: E402

ROWS = [{"event": "request", "request": 1, "charged_upper_usd": 0.01, "request_bytes": 9},
        {"event": "outcome", "request": 1, "charged_upper_usd": 0.001, "status": 200}]


def passes_call(monkeypatch, broker_rows=ROWS, returncode=0, worker=None, view=b"VIEW", **kw):
    fake_generate(monkeypatch, worker or good_worker_rows(view), broker_rows, returncode)
    report = {}
    events = []
    try:
        result = harness_worker.generate(view=view, prompt="p", boundaries=None, key="k", recipient=OPENROUTER_RECIPIENT,
                                         deadline=time.monotonic() + 100, cancelled=None,
                                         event=lambda name, **facts: events.append((name, facts)), limit=.5,
                                         passes_runtime=True, request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES,
                                         max_requests=harness_broker.PASSES_MAX_REQUESTS,
                                         max_steps=harness_worker.PASSES_MAX_STEPS,
                                         max_messages=harness_broker.PASSES_MAX_MESSAGES, report=report, **kw)
    except RuntimeError as error:
        return error, report, events
    return result, report, events


def test_under_passes_the_container_flags_equal_the_verified_list_and_the_control_carries_the_new_bounds(monkeypatch):
    result, report, events = passes_call(monkeypatch)
    assert result == {"a": 1}
    broker = next(p for p in FakePipe.made if p.broker)
    worker = next(p for p in FakePipe.made if not p.broker)
    assert normal(broker.args) == VERIFIED["broker"] and normal(worker.args) == VERIFIED["worker"]
    control = json.loads(broker.payload)
    assert control["request_max_bytes"] == 16 << 20 and control["max_requests"] == 4000 and control["limit"] == .5
    assert control["max_messages"] == 8002
    assert report["booked"] == pytest.approx(.001) and report["budget_permanent"] is False


def test_the_checked_routes_control_line_carries_neither_new_field(monkeypatch):
    fake_generate(monkeypatch, good_worker_rows(), ROWS)
    harness_worker.generate(view=b"VIEW", prompt="p", boundaries={}, key="k", recipient=OPENROUTER_RECIPIENT, deadline=time.monotonic() + 100,
                            cancelled=None, event=lambda *a, **k: None)
    control = json.loads(next(p for p in FakePipe.made if p.broker).payload)
    assert not {"request_max_bytes", "max_requests", "max_messages"} & set(control)


def test_a_permanent_budget_refusal_reaches_the_report_through_generate(monkeypatch):
    refusal = [{"event": "denied", "role": "generation", "reason": "budget", "status": 400, "permanent": True}]
    error, report, _ = passes_call(monkeypatch, refusal, returncode=1, worker=[{"type": "session", "sessionId": "x" * 8}])
    assert isinstance(error, RuntimeError) and str(error) == "harness_attempt_budget" and report["budget_permanent"] is True
    transient = [{"event": "denied", "role": "generation", "reason": "budget", "status": 429}]
    error, report, _ = passes_call(monkeypatch, transient, returncode=1, worker=[{"type": "session", "sessionId": "x" * 8}])
    assert str(error) == "harness_attempt_budget" and report["budget_permanent"] is False


# --- AC-20 -------------------------------------------------------------------------------------------------------------------

def timed(monkeypatch, body, durations, media=False, deadline=4000):
    run = Run(monkeypatch, body, [], media=media, deadline=deadline)
    clock = [0.]
    monkeypatch.setattr(hp, "monotonic", lambda: clock[0])
    monkeypatch.setattr(harness_enrich, "monotonic", lambda: clock[0])
    seen = []

    def make(duration, answer):
        def go(kw):
            seen.append(kw["seconds"])
            clock[0] += duration
            if isinstance(answer, str):
                raise RuntimeError(answer)
            return answer
        return go
    run.answers = [make(d, a) for d, a in durations]
    return run, seen


def test_a_non_media_pass_of_590_seconds_ends_described_and_a_pass_has_up_to_600(monkeypatch):
    run, seen = timed(monkeypatch, BASE, [(590, good()), (10, {"fields": {}, "changed": False})])
    run.run()
    assert seen[0] == 600 and hp.MAX_PASS_SECONDS_TEXT == 600 and hp.MAX_PASS_SECONDS == 480
    assert ended(run)[0] == ("described", "-")


def test_two_passes_of_600_seconds_leave_pass_3_the_rest_of_the_1770_horizon(monkeypatch):
    run, seen = timed(monkeypatch, BASE, [(600, good()), (600, good({"title": claim("T", "The pilot boat 12 was inspected")})),
                                          (570, "harness_timeout")], deadline=1800)   # stopped at the horizon, 1,770 s
    run.run()
    assert seen[:2] == [600, 600] and seen[2] == pytest.approx(570)
    assert ended(run)[2] == ("no_output", "harness_timeout") and run.named("HARNESS_PASSES_DECIDED")[0]["passes"] == 3


def test_media_keeps_480_seconds_per_pass(monkeypatch):
    run, seen = timed(monkeypatch, BASE, [(100, good()), (100, {"fields": {}, "changed": False})], media=True, deadline=1200)
    run.run()
    assert seen == [480, 480] and not [c for c in run.calls if '"sections"' in c["prompt"]]


# --- AC-21 -------------------------------------------------------------------------------------------------------------------

def test_every_new_line_of_the_size_amendment_fits_the_vocabulary_and_holds_no_text(monkeypatch):
    from host_vocabulary import check_line, load
    data, forms = load()
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", .30)
    rows = [chapter(1, 2), (1, "line\nbreak", "# Chapter 2"), (1, "Z", "no such words"), chapter(3)]
    run = Run(monkeypatch, LARGE, [spend(monkeypatch, .20, good(sections(*rows))),
                                   spend(monkeypatch, .02, code="harness_attempt_budget", permanent=True)])
    run.run()
    names = set()
    for name, facts in run.events:
        if name.startswith(("HARNESS_P", "HARNESS_CLAIM", "HARNESS_SECTIONS")):
            names.add(name)
            line = f"[IMP:8][harness][{name}] " + " ".join(f"{k}={v}" for k, v in facts.items())
            assert check_line(line, data["keys"], forms) == [], line
            assert "Chapter" not in line and "break" not in line and "no such words" not in line
    assert {"HARNESS_SECTIONS_CHECKED", "HARNESS_CLAIM_REMARK", "HARNESS_PASS_STARTED", "HARNESS_PASS_ENDED"} <= names
    for key, form in (("cap_left_usd", "usd"), ("budget_permanent", "counter")):
        assert data["keys"][key] == form
    assert "description_cap" in data["reasons"]                 # a failure reason the host accepts (`PipelineResult.ts`)
    for reason in ("described_capped", "section_same_start", "section_level", "title_replaced", "harness_description_cap"):
        assert reason in data["trace_only_reasons"]


def post_messages(path, count):
    body = json.dumps({"model": harness_broker.MODEL, "max_tokens": 50,
                       "messages": [{"role": "user" if n % 2 == 0 else "assistant", "content": "hi"} for n in range(count)]})
    connection = Unix(path)
    connection.request("POST", "/v1/messages", body, {"Content-Type": "application/json"})
    response = connection.getresponse()
    data = response.read()
    connection.close()
    return response.status, data


def test_a_257_message_request_is_forwarded_on_passes_and_refused_on_the_checked_route(real_broker):
    """DEC-373: only money, time and the answer check stop the agent, so the passes route's message bound is a guard of 2 x 4,000 + 2."""
    assert harness_broker.PASSES_MAX_MESSAGES == 8002 and harness_broker.MAX_MESSAGES == 256
    passes = real_broker(Upstream(), request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES, max_requests=harness_broker.PASSES_MAX_REQUESTS,
                         max_messages=harness_broker.PASSES_MAX_MESSAGES)
    assert post_messages(passes, 257)[0] == 200
    assert post_messages(passes, harness_broker.PASSES_MAX_MESSAGES + 1)[0] == 403
    # R-9: the bound is its own setting; the other passes bounds alone do not raise it.
    assert post_messages(real_broker(Upstream(), request_max_bytes=1 << 20, max_requests=10), 257)[0] == 403
    checked = real_broker(Upstream())
    status, body = post_messages(checked, 257)
    assert status == 403 and b"messages" in body
    assert post_messages(checked, 256)[0] == 200


# --- R-1 / S-1: the description's reason reaches the store, the feed and the page words -------------------------------------------

import hashlib  # noqa: E402

from memory_os import door_steps  # noqa: E402
from memory_os.door import Door  # noqa: E402
from test_harness_amendment10 import harness_roles  # noqa: E402,F401


def run_through_the_door(monkeypatch, tmp_path, harness_roles, answers, charged):
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", charged)
    monkeypatch.setattr(harness_enrich, "generate", lambda **kw: answers.pop(0)(kw))
    instance = tmp_path / "instance"
    instance.mkdir()
    monkeypatch.setattr(door_steps, "describe", lambda item, roles, trace, deadline, cancelled=None, instance_=None, **k:
                        door_steps._describe_harness(item, harness_roles, trace, deadline, cancelled, "synthetic", str(instance)))
    source = tmp_path / "fictional.txt"
    data = BASE.encode()
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    door = Door(instance)
    door.start()
    try:
        door.submit(str(source), 0, "submit", format="text", expected_sha256=digest)
        final = door.get(digest, 30, "complete")
        events = door.changes(0, 200, digest, "feed")["items"]
    finally:
        door.close()
    return final, events, instance


def test_a_capped_description_is_stored_and_fed_as_described_capped(monkeypatch, tmp_path, harness_roles):
    final, events, instance = run_through_the_door(
        monkeypatch, tmp_path, harness_roles, [spend(monkeypatch, .42, good())], .30)
    assert final["final"] and final["reason"] == "described_capped" and final["stages"]["describe"]["reason"] == "described_capped"
    [described] = [e for e in events if e["change"] == "described"]
    assert described["reason"] == "described_capped"
    [finished] = [e for e in events if e["change"] == "step_finished" and e.get("step") == "describe"]
    assert finished["reason"] == "described_capped" and finished["outcome"] == "done"
    import sqlite3
    with sqlite3.connect(instance / "door.sqlite3") as db:
        assert db.execute("SELECT describe_reason FROM items").fetchone()[0] == "described_capped"


def test_an_uncapped_description_is_still_described(monkeypatch, tmp_path, harness_roles):
    final, events, _ = run_through_the_door(
        monkeypatch, tmp_path, harness_roles,
        [spend(monkeypatch, .05, good()), spend(monkeypatch, .01, {"fields": {}, "changed": False})], 0.)
    assert final["reason"] == "described" and [e["reason"] for e in events if e["change"] == "described"] == ["described"]


def test_the_store_takes_only_a_described_reason_for_an_accepted_harness_note():
    import inspect
    from memory_os.door_store import DoorStore
    assert inspect.signature(DoorStore.finish_accepted_harness_description).parameters["reason"].default == "described"
    with pytest.raises(ValueError, match="described reason"):
        DoorStore.finish_accepted_harness_description(None, {"sha256": "x"}, "u", b"", "model-x", 0, read_note=None, reason="failed")


# --- R-2 / S-3: the host's own work is linear in the body -------------------------------------------------------------------------

def reference_boundaries(source, line_starts=False):
    """The earlier, quadratic algorithm (before SPEC-095's amendment of 2026-12-09 was reviewed), kept to show the output is the same."""
    lines = source.split(b"\n")
    positions = [0]
    for line in lines[:-1]:
        positions.append(positions[-1] + len(line) + 1)
    if b"\r" in source.replace(b"\r\n", b""):
        return {0, len(source)}
    protected = [token.map for token in hv.MARKDOWN.parse(source.decode()) if token.map and token.type in hv.PROTECTED_TYPES]
    if lines[0].strip() == b"---":
        closing = next((i for i in range(1, len(lines)) if lines[i].strip() in {b"---", b"..."}), None)
        protected.append((0, len(lines) if closing is None else closing + 1))
    first = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    found = {0, len(source)} | {positions[i] for i in range(first + 1, len(lines))
                               if not lines[i - 1].strip() and lines[i].strip()
                               and not any(start < i < end for start, end in protected)}
    if not line_starts:
        return found
    inside = {i for start, end in protected for i in range(max(start + 1, 0), min(end, len(lines)))}
    index = {position: i for i, position in enumerate(positions)}
    edges, extra = sorted(found), set()
    for left, right in zip(edges, edges[1:]):
        if len(source[left:right].decode()) <= hv.WINDOW_MAX_CHARS or left not in index:
            continue
        i = index[left] + 1
        while i < len(lines) and positions[i] < right:
            if lines[i].strip() and i not in inside:
                extra.add(positions[i])
            i += 1
    return found | extra


def test_the_linear_boundaries_equal_the_earlier_quadratic_ones_on_varied_markdown():
    import random
    rng = random.Random(11)
    pieces = ["para text here\n", "\n", "- item a\n", "- item b\n", "| a | b |\n|---|---|\n| 1 | 2 |\n", "```\ncode\n\nmore\n```\n",
              "> quote\n", "---\n", "# Head\n", "  \n", "x" * 60 + "\n", "1. one\n", "<div>\n\nhtml\n</div>\n", "\n\n"]
    for n in range(150):
        body = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 60 if n % 10 else 900)))
        if n % 5 == 0:
            body = "---\ntitle: t\n---\n" + body
        if n % 11 == 0:
            body = body.replace("\n", "\r\n")
        if n % 13 == 0:
            body += "no final newline"
        raw = body.encode()
        for lined in (False, True):
            assert hv._boundaries(raw, lined) == reference_boundaries(raw, lined), (n, lined)


def test_a_second_prepare_of_the_same_body_reuses_the_parse(monkeypatch):
    body = BASE.encode()
    hv._block_tokens(body)
    calls = []
    original = hv.MARKDOWN.parse
    monkeypatch.setattr(hv.MARKDOWN, "parse", lambda *a, **k: calls.append(1) or original(*a, **k))
    hv._block_tokens(body)
    hv.heading_starts(body, {0})
    assert not calls
    hv._block_tokens(body + b"\nmore\n")
    assert calls


# --- R-5: the clauses the first build left out -----------------------------------------------------------------------------------

def line_start_of(source, needle):
    at = source.index(needle)
    return source.rfind(b"\n", 0, at) + 1


def six_sections_on(body):
    quotes = [f"The pilot boat {n} was inspected by Mara on day {n}" for n in (7, 90, 150, 240, 330, 430)]
    return [(1 if k == 0 else 2, f"Part {k + 1}", quote) for k, quote in enumerate(quotes)], quotes


def test_with_6_sections_on_a_transcript_with_no_blank_lines_each_section_starts_at_its_quotes_line_start(monkeypatch):
    body = transcript(480, blank=False)
    rows, quotes = six_sections_on(body)
    run = Run(monkeypatch, body, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    read = harness_note_reader.read_note(markdown.encode())
    source = read["source"]
    assert header["section_map"] == "model" and [s["title"] for s in header["sections"]] == [f"Part {k}" for k in range(1, 7)]
    starts = {f["source_start_byte"] for f in read["fragments"]}
    for k, quote in enumerate(quotes[1:], 1):
        assert line_start_of(source, quote.encode()) in starts, quote
    assert all(len(source[f["source_start_byte"]:f["source_end_byte"]].decode()) <= 10_000 for f in read["fragments"])


def test_case_4_the_uncertain_drain_books_the_reservations_plus_the_margin_capped_at_the_limit():
    """AC-24 (4), through the real meter: requests reserved 0.44 in all, 0.04 settled, an uncertain drain, limit 0.50, margin 0.10."""
    meter = harness_worker._PilotBudget(.50, harness_worker.UNCERTAIN_MARGIN)
    rows = [{"event": "request", "request": 1, "charged_upper_usd": .20, "request_bytes": 9},
            {"event": "request", "request": 2, "charged_upper_usd": .24, "request_bytes": 9},
            {"event": "outcome", "request": 1, "charged_upper_usd": .04, "status": 200}]
    feed(meter, rows)
    meter.uncertain = True
    assert harness_worker.UNCERTAIN_MARGIN == pytest.approx(.10)
    assert meter.charge() == pytest.approx(.50)           # max(0.28 charged, min(0.50, 0.44 + 0.10))
    assert meter.settled() == pytest.approx(.04)


def test_case_8_the_real_broker_refuses_a_request_whose_reservation_would_pass_the_limit_with_a_permanent_budget(real_broker, capsys):
    path = real_broker(Upstream(), request_max_bytes=harness_broker.PASSES_REQUEST_MAX_BYTES,
                       max_requests=harness_broker.PASSES_MAX_REQUESTS, limit=.05)
    body = json.dumps({"model": harness_broker.MODEL, "max_tokens": 16000, "messages": [{"role": "user", "content": "x" * 400_000}]})
    connection = Unix(path)
    connection.request("POST", "/v1/messages", body, {"Content-Type": "application/json"})
    response = connection.getresponse()
    answer = response.read()
    connection.close()
    assert response.status == 400 and b"budget" in answer
    time.sleep(.1)
    rows = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    denied = [r for r in rows if r["event"] == "denied"]
    assert [(r["reason"], r["permanent"]) for r in denied] == [("budget", True)]
    assert post(path)[0] == 200                       # a small request still fits under the limit
    reserved = harness_broker.ceiling_reservation(200, 50)
    assert reserved <= .05


def test_the_lead_input_line_shows_the_full_size_of_a_body_over_the_checked_bound(monkeypatch):
    view = b"x" * (1 << 20)
    result, report, events = passes_call(monkeypatch, view=view)
    [files] = [facts["files"] for name, facts in events if name == "harness_lead_input"]
    assert f"SOURCE:{len(view)}" in files or str(len(view)) in files, files


GRAPH_AND_SEARCH = "the graph's `_harness_note` and search's `cut_semantic`"


def test_the_graph_reader_and_search_read_a_note_the_passes_route_renders(monkeypatch, tmp_path):
    """A read-only use of their code on a note with section_map: model and part E's line-start fragments (AC-17's readers)."""
    from test_harness_amendment10_kinds import SCENARIOS, graph_note_module
    body = transcript(480, blank=False)
    rows, quotes = six_sections_on(body)
    run = Run(monkeypatch, body, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    raw = markdown.encode()
    note = graph_note_module()
    if note is None:
        pytest.skip("the graph app is not beside this module")
    monkeypatch.setattr(note, "readers_dir", lambda: SCENARIOS)
    note._MODULE.clear()
    try:
        read = note.read_note_bytes(raw)
        assert read.source == body.encode() and read.eligible
    finally:
        note._MODULE.clear()
    search = Path(__file__).resolve().parents[2] / "search"
    python = search / ".venv" / "bin" / "python"
    if not (search / "src" / "kos_search" / "cut.py").is_file() or not python.is_file():
        pytest.skip("the search app and its own interpreter are not beside this module")
    note_file = tmp_path / "note.md"
    note_file.write_bytes(raw)
    script = ("import sys, json; sys.path.insert(0, sys.argv[1]); from kos_search import readers, cut; "
              "from pathlib import Path; readers.readers_dir = lambda: Path(sys.argv[3]); "
              "c = cut.cut_note(Path(sys.argv[2]).read_bytes()); "
              "print(json.dumps({'reader': c.reader, 'refusal': c.refusal, 'units': len(c.units), 'cards': len(c.cards)}))")
    done = subprocess.run([str(python), "-I", "-B", "-c", script, str(search / "src"), str(note_file), str(SCENARIOS)],
                          capture_output=True, text=True, timeout=120, cwd=str(tmp_path))
    assert done.returncode == 0, done.stderr[-400:]
    cut = json.loads(done.stdout.strip().splitlines()[-1])
    assert cut["refusal"] is None and cut["reader"] != "fallback" and cut["units"] >= 6, cut


def test_a_map_the_note_format_refuses_is_logged_as_map_refused_and_falls_back_by_code(monkeypatch):
    original = hv.prepare

    def refuse_the_model_map(*args, **kw):
        if kw.get("section_map") == "model":
            raise hv.ValidationError("harness_section_map")
        return original(*args, **kw)

    monkeypatch.setattr(hv, "prepare", refuse_the_model_map)
    rows = [chapter(1), chapter(5), chapter(9)]
    run = Run(monkeypatch, LARGE, [good(sections(*rows)), {"fields": {}, "changed": False}])
    markdown, header = published(run)
    checked = run.named("HARNESS_SECTIONS_CHECKED")[0]
    assert (checked["proposed"], checked["map"], checked["map_refused"]) == (3, "headings", 1)
    good_run = Run(monkeypatch, LARGE, [good(sections(*rows)), {"fields": {}, "changed": False}])
    monkeypatch.setattr(hv, "prepare", original)
    published(good_run)
    assert good_run.named("HARNESS_SECTIONS_CHECKED")[0]["map_refused"] == 0 and good_run.named("HARNESS_SECTIONS_CHECKED")[0]["map"] == "model"
