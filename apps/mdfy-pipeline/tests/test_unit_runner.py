"""Independent units of one pass run up to six at once, results kept in order; speech one at a time (SPEC-072, AC-3)."""

import json
import threading
import time
from types import SimpleNamespace

import pytest

from memory_os import section_map, section_models, text_synthesis
from memory_os.description import TYPE_SCHEMA
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_map import build_section_map
from memory_os.section_models import MAX_IN_FLIGHT, SectionModels, run_units
from memory_os.section_windows import SectionMapError, SectionSource
from memory_os.text_fragments import build_fragments
from memory_os.text_synthesis import synthesize_text
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA
from test_discovery_recovery import DIGEST, fragment
from test_text_route import TEXT_ROLE, TYPE_ANSWER, decoded_rows, describe, discovered, source_item, synthesized
from test_section_models import DESCRIPTION, _toc
from test_text_synthesis import _entry, _Model, _trace

PARAGRAPHS = 54
BODY = "# Tide Chronicle\n\n" + "".join(f"Tide {n:03d} " + "wave " * 8 + "\n\n" for n in range(PARAGRAPHS))
SPANS = [{"start_byte": 0, "end_byte": len(BODY.encode()), "eligible": True}]
PDF_SPANS = [{"start_byte": 0, "end_byte": len(BODY.encode()), "page": 1, "eligible": True}]
CAP = 300


@pytest.fixture(autouse=True)
def small_windows(monkeypatch):
    monkeypatch.setattr(SectionSource.windows, "__defaults__", (CAP,))


def one_at_a_time(monkeypatch):
    monkeypatch.setattr(SectionModels, "in_flight", property(lambda self: 1))


def window_starts(spans=SPANS, paginated=False):
    source = SectionSource(BODY, spans, paginated=paginated)
    return {BODY[w.start:w.start + 8]: number for number, w in enumerate(source.windows(), 1)}


class Gate:
    """A scripted role that counts the requests in flight. `answer(system, user, schema)` gives `(seconds, result)`;
    a result that is an exception is raised after the delay. The first `rendezvous` requests wait until that many
    are in flight together, so a test sees the peak without depending on timing."""

    def __init__(self, monkeypatch, answer, *, kind="text", rendezvous=0):
        self.answer, self.rendezvous = answer, rendezvous
        self.lock = threading.Condition()
        self.now = self.peak = 0
        self.reached = False
        self.requests = []
        self.events = []
        monkeypatch.setattr(Role, "ask", lambda role, *args, **_: self.ask(*args))
        if kind == "media":
            monkeypatch.setattr(ModelRoles, "authorized_text_role", lambda self, digest, **kw: self.text_role)
        self.models = SectionModels(ModelRoles(text_role=Role("fixture", "http://127.0.0.1", "")), DIGEST,
                                    lambda _, name, **facts: self.events.append((name, facts)),
                                    time.monotonic() + 60, kind=kind)

    def ask(self, system, user, schema, timeout, **_):
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
            self.requests.append(user)
            ordinal = len(self.requests)
            self.reached = self.reached or self.now >= self.rendezvous
            self.lock.notify_all()
            if ordinal <= self.rendezvous:
                self.lock.wait_for(lambda: self.reached, timeout=5)
        try:
            seconds, result = self.answer(system, user, schema)
            time.sleep(seconds)
        finally:
            with self.lock:
                self.now -= 1
        if isinstance(result, Exception):
            raise result
        return result

    def named(self, name):
        return [facts for event, facts in self.events if event == name]

    def trace(self, importance, event, /, **facts):
        self.events.append((event, facts))


def discovery(starts, failures=None, delay=0.05, rejects=None):
    """Answer a discovery window; `failures` maps a window number to `(seconds, error)` and `rejects` to the
    seconds after which every answer of that window is rejected (a blank summary)."""
    failures = failures or {}
    rejects = rejects or {}

    def answer(system, user, schema):
        rows = [json.loads(line) for line in user.split("\n")]
        number = starts[rows[0]["text"][:8]]
        if number in failures:
            seconds, error = failures[number]
            return seconds, error
        if number in rejects:
            if "fragments" in schema["properties"]:
                return rejects[number], {"fragments": [fragment(1, summary="  ")]}
            return rejects[number], {"sections": [{"start": 1, "title": "  ", "summary": "Summary",
                                                   "keywords": ["Tide"], "credits": [], "claims": []}]}
        if "fragments" in schema["properties"]:
            return delay, {"fragments": [fragment(1)]}
        return delay, {"sections": [{"start": 1, "title": "Tides", "summary": "Summary", "keywords": ["Tide"],
                                     "credits": [], "claims": []}]}

    return answer


def native(gate, source=None):
    return build_fragments(BODY, SPANS, gate.models, gate.trace, source=source)


def pdf(gate):
    return build_section_map(BODY, PDF_SPANS, gate.models.discover, gate.trace, recover=True, models=gate.models)


# --- the runner itself

def test_the_runner_keeps_results_in_unit_order_with_at_most_six_in_flight():
    now = peak = 0
    lock = threading.Lock()
    kept = []

    def work(unit, keep):
        nonlocal now, peak
        with lock:
            now += 1
            peak = max(peak, now)
        time.sleep(0.05 * (12 - unit) / 12)  # later units finish first
        with lock:
            now -= 1
        keep(unit)

    run_units(SimpleNamespace(in_flight=6), range(12), work, kept.append)
    assert kept == list(range(12)) and 2 <= peak <= 6


def test_the_first_failure_in_order_wins_and_no_unit_starts_after_a_failure_is_seen():
    started = []

    def work(unit, keep):
        started.append(unit)
        if unit == 1:
            time.sleep(0.1)
            raise ModelError("model_refused")
        if unit == 3:
            raise ModelError("model_budget")
        time.sleep(0.2)
        keep(unit)

    kept = []
    with pytest.raises(ModelError, match="model_refused"):
        run_units(SimpleNamespace(in_flight=6), range(20), work, kept.append)
    assert kept == [0] and sorted(started) == list(range(6))


def test_an_error_of_the_in_order_commit_beats_the_error_of_a_later_unit():
    def work(unit, keep):
        if unit == 4:
            raise ModelError("model_refused")
        time.sleep(0.05)
        keep(unit)

    def apply(unit):
        if unit == 2:
            raise SectionMapError("section_map_limit")

    with pytest.raises(SectionMapError, match="section_map_limit"):
        run_units(SimpleNamespace(in_flight=6), range(8), work, apply)


def test_a_runner_with_one_in_flight_reads_its_units_lazily_one_at_a_time():
    log = []

    def units():
        for unit in (1, 2):
            log.append(("read", unit))
            yield unit
        raise SectionMapError("section_map_limit")

    def work(unit, keep):
        log.append(("work", unit))
        keep(unit)

    with pytest.raises(SectionMapError, match="section_map_limit"):
        run_units(SimpleNamespace(in_flight=1), units(), work, lambda unit: log.append(("kept", unit)))
    assert log == [("read", 1), ("work", 1), ("kept", 1), ("read", 2), ("work", 2), ("kept", 2)]


def test_the_limits():
    assert MAX_IN_FLIGHT == 6
    for kind, expected in (("text", 6), ("pdf", 6), ("media", 1)):
        models = SectionModels(ModelRoles(), DIGEST, lambda *a, **k: None, time.monotonic() + 1, kind=kind)
        assert models.in_flight == expected


# --- discovery windows

def test_text_windows_run_six_at_once_and_the_fragments_equal_a_one_at_a_time_run(monkeypatch):
    starts = window_starts()
    assert len(starts) >= 9
    gate = Gate(monkeypatch, discovery(starts), rendezvous=6)
    fragments, credits = native(gate)
    assert gate.peak == 6 and len(gate.requests) == len(starts)
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == list(range(1, len(starts) + 1))
    requested = [r["window"] for r in gate.named("SECTION_MODEL_REQUEST")]
    assert sorted(requested[:6]) == [1, 2, 3, 4, 5, 6]  # six start before any ends
    assert sorted(r["call"] for r in gate.named("SECTION_MODEL_REQUEST")) == list(range(1, len(starts) + 1))
    one_at_a_time(monkeypatch)
    serial = Gate(monkeypatch, discovery(starts))
    assert native(serial) == (fragments, credits) and serial.peak == 1


def test_pdf_windows_run_six_at_once_and_the_map_equals_a_one_at_a_time_run(monkeypatch):
    starts = window_starts(PDF_SPANS, paginated=True)
    assert len(starts) >= 9
    gate = Gate(monkeypatch, discovery(starts), rendezvous=6)
    toc, marked = pdf(gate)
    assert gate.peak == 6
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == list(range(1, len(starts) + 1))
    one_at_a_time(monkeypatch)
    serial = Gate(monkeypatch, discovery(starts))
    assert pdf(serial) == (toc, marked) and serial.peak == 1


def test_a_pdf_lists_its_windows_before_the_first_request(monkeypatch):
    gate = Gate(monkeypatch, discovery({}))

    def uncut(self, cap=CAP):
        raise SectionMapError("section_map_limit")

    monkeypatch.setattr(SectionSource, "windows", uncut)
    with pytest.raises(SectionMapError, match="section_map_limit"):
        pdf(gate)
    assert gate.requests == []


def test_a_failed_window_ends_the_description_with_its_reason_and_starts_no_later_window(monkeypatch):
    starts = window_starts()
    failures = {3: (0, ModelError("model_refused")), 5: (0, ModelError("model_budget"))}
    gate = Gate(monkeypatch, discovery(starts, failures, delay=0.15), rendezvous=6)
    with pytest.raises(ModelError, match="model_refused"):
        native(gate)
    assert sorted(r["window"] for r in gate.named("SECTION_MODEL_REQUEST")) == [1, 2, 3, 4, 5, 6]
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == [1, 2]  # kept in order up to the failure
    assert gate.now == 0  # nothing is left in flight when the pass returns


def test_the_section_limit_is_checked_at_the_in_order_commit(monkeypatch):
    starts = window_starts(PDF_SPANS, paginated=True)
    monkeypatch.setattr(section_map, "MAX_PDF_SECTIONS", 3)
    gate = Gate(monkeypatch, discovery(starts, {6: (0, ModelError("model_refused"))}, delay=0.1), rendezvous=6)
    with pytest.raises(SectionMapError, match="section_map_limit"):  # window 4's commit, not window 6's error
        pdf(gate)
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == [1, 2, 3]


def test_a_description_with_unpublished_windows_still_counts_calls_per_description(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts))
    native(gate)
    assert gate.models.calls == len(starts) and gate.models.windows == 0  # windows are numbered by the caller


# --- speech: one at a time, today's order

class LazySpeechSource(SectionSource):
    """Windows read one by one; the third read fails as a transcript too dense to cut does."""

    def windows(self, cap=CAP):
        for number, window in enumerate(super().windows(cap), 1):
            if number == 3:
                raise SectionMapError("section_map_limit")
            yield window


def test_speech_runs_one_request_at_a_time_in_window_order(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts), kind="media")
    fragments, _ = native(gate)
    assert gate.peak == 1
    assert [r["window"] for r in gate.named("SECTION_MODEL_REQUEST")] == list(range(1, len(starts) + 1))
    ordered = [starts[json.loads(user.split("\n")[0])["text"][:8]] for user in gate.requests]
    assert ordered == sorted(ordered)
    assert len(fragments) == len(starts)


def test_a_speech_window_generator_that_fails_midway_ends_the_description_after_windows_one_and_two(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts), kind="media")
    with pytest.raises(SectionMapError, match="section_map_limit"):
        native(gate, source=LazySpeechSource(BODY, SPANS, paginated=False))
    assert [r["window"] for r in gate.named("SECTION_MODEL_REQUEST")] == [1, 2]
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == [1, 2] and gate.peak == 1


# --- reduction levels

def test_pdf_reduction_groups_run_six_at_once_and_the_result_equals_a_one_at_a_time_run(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 700)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 250)

    def answer(system, user, schema):
        return 0.03, DESCRIPTION

    gate = Gate(monkeypatch, answer, kind="pdf", rendezvous=6)
    result = gate.models.synthesize(_toc(19, "я" * 380))
    level_one = [r for r in gate.named("SECTION_MODEL_REQUEST") if r["level"] == 1]
    assert gate.peak == 6 and len(level_one) == 19
    one_at_a_time(monkeypatch)
    serial = Gate(monkeypatch, answer, kind="pdf")
    assert serial.models.synthesize(_toc(19, "я" * 380)) == result and serial.peak == 1
    assert sorted((r["level"], r["first"], r["last"]) for r in gate.named("SECTION_MODEL_REQUEST")) == sorted(
        (r["level"], r["first"], r["last"]) for r in serial.named("SECTION_MODEL_REQUEST"))


def test_a_section_limit_in_a_reduction_group_ends_the_description_and_starts_no_later_group(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 700)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 250)

    def answer(system, user, schema):
        if '"id-2"' in user:
            return 0, SectionMapError("section_map_limit")
        return 0.1, DESCRIPTION

    gate = Gate(monkeypatch, answer, kind="pdf", rendezvous=6)
    with pytest.raises(SectionMapError, match="section_map_limit"):
        gate.models.synthesize(_toc(19, "я" * 380))
    assert len(gate.requests) == 6 and gate.now == 0


def test_speech_reduction_groups_stay_one_at_a_time(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 700)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 250)
    gate = Gate(monkeypatch, lambda system, user, schema: (0.005, DESCRIPTION), kind="media")
    gate.models.synthesize(_toc(19, "я" * 380))
    assert gate.peak == 1
    level_one = [(r["first"], r["last"]) for r in gate.named("SECTION_MODEL_REQUEST") if r["level"] == 1]
    assert level_one == [(i, i) for i in range(1, 20)]


class ParallelModel(_Model):
    """The text-synthesis test model with the runner's attributes: six in flight and a peak count."""

    in_flight = 6

    def __init__(self):
        super().__init__()
        self.lock = threading.RLock()
        self.now = self.peak = 0

    def _ask(self, prompt, user, schema, **trace):
        with self.lock:
            self.now += 1
            self.peak = max(self.peak, self.now)
        try:
            time.sleep(0.03)
            return super()._ask(prompt, user, schema, **trace)
        finally:
            with self.lock:
                self.now -= 1


class SerialModel(ParallelModel):
    in_flight = 1


def test_text_synthesis_intermediate_groups_run_together_and_the_guide_equals_a_one_at_a_time_run(monkeypatch):
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 4001, {}))
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1999)
    fragments = {f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 52, "Background. " * 30)
                 for number in range(1, 51)}
    parallel, serial = ParallelModel(), SerialModel()
    result = synthesize_text(fragments, parallel, _trace)
    assert synthesize_text(fragments, serial, _trace) == result
    assert parallel.peak > 1 and serial.peak == 1
    level_one = [trace for _, trace in parallel.calls if trace.get("level") == 1]
    assert len(level_one) >= 7
    assert sorted((t["first"], t["last"]) for _, t in parallel.calls) == sorted(
        (t["first"], t["last"]) for _, t in serial.calls)


class RendezvousModel(ParallelModel):
    """The first six requests wait until all six are in flight together, so the peak is seen without timing."""

    def __init__(self):
        super().__init__()
        self.barrier = threading.Barrier(6, timeout=5)
        self.waited = 0

    def _ask(self, prompt, user, schema, **trace):
        with self.lock:
            self.waited += 1
            wait = self.waited <= 6
        if wait:
            self.barrier.wait()
        return super()._ask(prompt, user, schema, **trace)


def test_text_synthesis_level_one_peaks_at_exactly_six_in_flight(monkeypatch):
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 4001, {}))
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", 4000)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", 1999)
    fragments = {f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 52, "Background. " * 30)
                 for number in range(1, 51)}
    model = RendezvousModel()
    synthesize_text(fragments, model, _trace)
    assert model.peak == 6 and len([1 for _, t in model.calls if t.get("level") == 1]) >= 7


# --- a failure stops the units still in flight at once (SPEC-072, part 3, "A failure")

def per_window(gate, name="SECTION_MODEL_REQUEST"):
    counts = {}
    for facts in gate.named(name):
        counts[facts["window"]] = counts.get(facts["window"], 0) + 1
    return counts


def test_a_rejected_part_in_window_three_stops_windows_that_would_retry_split_or_ask_a_part(monkeypatch):
    starts = window_starts()
    rejects = {3: 0, 4: 0.3, 5: 0.3, 6: 0.3}  # window 3 ends the description at once; 4-6 would need a retry
    gate = Gate(monkeypatch, discovery(starts, rejects=rejects, delay=0.3), rendezvous=6)
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        native(gate)
    requests = per_window(gate)
    # window 3: the whole window, again, part 1, part 1 again
    assert requests[3] == 4 and  {w: requests[w] for w in (1, 2, 4, 5, 6)} == {1: 1, 2: 1, 4: 1, 5: 1, 6: 1}
    assert not set(requests) & set(range(7, len(starts) + 1))
    cancelled = gate.named("SECTION_UNIT_CANCELLED")
    assert sorted(c["window"] for c in cancelled) == [4, 5, 6]
    assert all(c == {"phase": "discovery", "window": c["window"], "reason": "earlier_unit_failed"} for c in cancelled)
    for name in ("SECTION_WINDOW_SPLIT", "SECTION_MODEL_RETRY", "SECTION_MODEL_FAILED"):
        assert not [e for e in gate.named(name) if e["window"] > 3], name
    assert [r["window"] for r in gate.named("SECTION_WINDOW_VALIDATED")] == [1, 2] and gate.now == 0


def test_windows_in_flight_that_would_ask_again_after_a_timeout_are_stopped_too(monkeypatch):
    starts = window_starts()
    failures = {3: (0, ModelError("model_refused")), **{n: (0.3, ModelError("model_timeout")) for n in (4, 5, 6)}}
    gate = Gate(monkeypatch, discovery(starts, failures, delay=0.3), rendezvous=6)
    gate.models.deadline = time.monotonic() + 600  # a timeout with more than the call limit left stays a timeout
    with pytest.raises(ModelError, match="model_refused"):
        native(gate)
    assert per_window(gate) == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1}
    assert sorted(c["window"] for c in gate.named("SECTION_UNIT_CANCELLED")) == [4, 5, 6]
    # The timed-out requests were sent before the failure and are logged as sent requests; their retry is not sent.
    assert sorted(f["window"] for f in gate.named("SECTION_MODEL_FAILED")) == [3, 4, 5, 6]
    assert not gate.named("SECTION_MODEL_RETRY") and gate.now == 0


def test_an_earlier_unit_still_runs_to_its_end_after_a_later_unit_fails(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts, {5: (0, ModelError("model_refused"))},
                                       rejects={2: 0.1}, delay=0.1), rendezvous=6)
    with pytest.raises(SectionMapError, match="section_map_invalid"):  # window 2 is earlier than window 5
        native(gate)
    assert per_window(gate)[2] == 4  # its retry, split and parts were all sent
    assert not gate.named("SECTION_UNIT_CANCELLED") or all(
        c["window"] > 5 for c in gate.named("SECTION_UNIT_CANCELLED"))


def test_a_window_whose_transport_drops_after_an_earlier_failure_logs_no_retry(monkeypatch):
    starts = window_starts()
    failures = {3: (0, ModelError("model_refused")), **{n: (0.3, ModelError("model_unreachable")) for n in (4, 5, 6)}}
    gate = Gate(monkeypatch, discovery(starts, failures, delay=0.3), rendezvous=6)
    with pytest.raises(ModelError, match="model_refused"):
        native(gate)
    assert not gate.named("SECTION_MODEL_RETRY")  # the second dispatch is not sent, so it is not logged
    assert per_window(gate) == {1: 1, 2: 1, 3: 1, 4: 1, 5: 1, 6: 1}
    assert sorted(c["window"] for c in gate.named("SECTION_UNIT_CANCELLED")) == [4, 5, 6] and gate.now == 0


def test_a_split_window_prepares_and_asks_no_second_part_after_an_earlier_failure(monkeypatch):
    starts = window_starts()
    base = discovery(starts, {3: (0.1, ModelError("model_refused"))}, delay=0.3)
    seen = {}
    lock = threading.Lock()

    def answer(system, user, schema):
        number = starts[json.loads(user.split("\n")[0])["text"][:8]]
        if number != 4:
            return base(system, user, schema)
        with lock:
            seen[4] = seen.get(4, 0) + 1
            request = seen[4]
        if request <= 2:  # the whole window and its retry are rejected at once: a split follows
            return 0, {"fragments": [fragment(1, summary="  ")]}
        return 0.2, {"fragments": [fragment(1)]}  # part 1 answers after window 3 has failed

    gate = Gate(monkeypatch, answer, rendezvous=6)
    with pytest.raises(ModelError, match="model_refused"):
        native(gate)
    assert per_window(gate)[4] == 3  # the whole window, its retry and part 1: no part 2
    assert [e.get("part") for e in gate.named("SECTION_WINDOW_PREPARED") if e["window"] == 4] == [None, 1]
    cancelled = [c for c in gate.named("SECTION_UNIT_CANCELLED") if c["window"] == 4]
    assert cancelled == [{"phase": "discovery", "window": 4, "part": 2, "reason": "earlier_unit_failed"}]


def test_the_request_lines_come_in_call_order_with_six_in_flight(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts, delay=0.01), rendezvous=6)
    native(gate)
    calls = [facts["call"] for facts in gate.named("SECTION_MODEL_REQUEST")]
    assert gate.peak == 6 and calls == sorted(set(calls)) == list(range(1, len(starts) + 1))
    starts = window_starts(PDF_SPANS, paginated=True)
    gate = Gate(monkeypatch, discovery(starts, delay=0.01), rendezvous=6)
    pdf(gate)
    calls = [facts["call"] for facts in gate.named("SECTION_MODEL_REQUEST")]
    assert gate.peak == 6 and all(a < b for a, b in zip(calls, calls[1:]))


def synthesis_fragments():
    return {f"fragment-{number}": _entry(number, f"Case {number}. " + "Detail. " * 52, "Background. " * 30)
            for number in range(1, 51)}


def small_synthesis(monkeypatch, limit=4000):
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * (limit + 1), {}))
    monkeypatch.setattr(section_models, "INPUT_LIMIT", limit)
    monkeypatch.setattr(text_synthesis, "INPUT_LIMIT", limit)
    monkeypatch.setattr(text_synthesis, "INTERMEDIATE_LIMIT", limit // 2 - 1)


def synthesis_answer(behaviour=None, delay=0.02):
    """The text-synthesis test model's answers behind a role; `behaviour(group_number)` may give `(seconds, result)`."""
    model = _Model()
    firsts = {}

    def answer(system, user, schema):
        rows = decoded_rows(user)
        first = next((int(row["fragment_id"].split("-")[1]) for row in rows if "fragment_id" in row), None)
        if first is not None:
            number = firsts.setdefault(first, len(firsts) + 1) if behaviour is None else behaviour.number(first)
            if behaviour is not None and (special := behaviour.special(number)):
                return special
        return delay, model._ask(None, user, schema, final_round=int(schema is FINAL_SCHEMA))

    return answer


class Groups:
    """Numbers the level-1 groups by their first fragment, in order, from a baseline run."""

    def __init__(self, firsts, special):
        self.order = sorted(firsts)
        self.table = special

    def number(self, first):
        return self.order.index(first) + 1 if first in self.order else 0

    def special(self, number):
        return self.table.get(number)


def baseline_firsts(monkeypatch):
    small_synthesis(monkeypatch)
    gate = Gate(monkeypatch, synthesis_answer())
    synthesize_text(synthesis_fragments(), gate.models, gate.trace)
    return sorted({int(r["first"]) for r in gate.named("SECTION_MODEL_REQUEST") if r["level"] == 1})


def test_a_section_limit_in_intermediate_group_two_stops_groups_that_would_subdivide_or_retry(monkeypatch):
    """The limit is raised by the role as a `ModelError`, a stand-in: production reaches `section_map_limit` after an
    answer (a one-record group whose contribution is too large), so its `SECTION_MODEL_FAILED` line here is one
    production never writes. A natural case cannot be timed here, since a group that would be subdivided is not a
    one-record group. What the test pins is the stop of the later groups, not the failing group's own lines."""
    firsts = baseline_firsts(monkeypatch)
    assert len(firsts) >= 7
    # Group 2 ends the description at once; 3-4 would be subdivided after a timeout, 5-6 asked again after an
    # answer that fails validation (SPEC-065); the section limit comes from the request layer like any model error.
    table = {2: (0, ModelError("section_map_limit")), 3: (0.3, ModelError("model_timeout")),
             4: (0.3, ModelError("model_timeout")), 5: (0.3, {}), 6: (0.3, {})}
    # The fragment ids of group k are those from `firsts[k-1]`; the gate numbers groups by first fragment.
    ids = {number: firsts[number - 1] for number in range(1, len(firsts) + 1)}
    groups = Groups(ids.values(), table)
    gate = Gate(monkeypatch, synthesis_answer(groups, delay=0.3), rendezvous=6)
    gate.models.deadline = time.monotonic() + 600
    with pytest.raises(ModelError, match="section_map_limit"):
        synthesize_text(synthesis_fragments(), gate.models, gate.trace)
    level_one = [r for r in gate.named("SECTION_MODEL_REQUEST") if r["level"] == 1]
    assert sorted(r["first"] for r in level_one) == sorted(firsts[:6]) and len(level_one) == 6  # no retry, no group 7
    assert not gate.named("TEXT_SYNTHESIS_SUBDIVIDED") and not gate.named("SECTION_MODEL_RETRY")
    cancelled = gate.named("SECTION_UNIT_CANCELLED")
    assert sorted(c["first"] for c in cancelled) == sorted(firsts[2:6])
    assert all(c["phase"] == "synthesis" and c["level"] == 1 and c["reason"] == "earlier_unit_failed"
               and {"first", "last"} <= set(c) for c in cancelled)
    assert gate.now == 0


def test_speech_text_synthesis_with_a_media_models_runs_one_group_at_a_time_in_order(monkeypatch):
    firsts = baseline_firsts(monkeypatch)
    assert len(firsts) >= 7
    gate = Gate(monkeypatch, synthesis_answer(delay=0.005), kind="media")
    synthesize_text(synthesis_fragments(), gate.models, gate.trace)
    assert gate.peak == 1
    level_one = [int(r["first"]) for r in gate.named("SECTION_MODEL_REQUEST") if r["level"] == 1]
    assert level_one == firsts  # today's order, one after another


# --- the note of six at once is the note of one at a time, with facts, credits and claims

def answers_with_evidence(starts, kind):
    """Per-window answers with a credit, a claim and facts quoting the window's first paragraph. The delay is
    longest for the first windows, so the last finish first."""
    def answer(system, user, schema):
        rows = [json.loads(line) for line in user.split("\n")]
        number = starts[rows[0]["text"][:8]]
        quote = rows[0]["text"][:8]
        value = quote.split()[1]
        title = "# Tide Chronicle"
        facts = {"identity": [{"field": "title", "value": "Tide Chronicle", "role": "", "quote": title}]
                 if number == 1 else [],
                 "requirement": [], "event": [], "target": [],
                 "quantity": [{"statement": f"Tide {value}", "quote": quote, "amount": value}]}
        claim = {"subject": "tide", "relation": "rises", "object": f"wave {value}", "attribution": "observation",
                 "quote": quote}
        credit = {"role": "title", "value": "Tide Chronicle", "quote": title}
        wait = 0.03 * max(0, 10 - number)
        if kind == "fragments":
            entry = {**fragment(1, summary=f"Window {number} summary."), "claims": [claim],
                     "credits": [credit] if number == 1 else []}
            return wait, {"fragments": [entry], "facts": facts}
        return wait, {"sections": [{"start": 1, "title": f"Tide {number}", "summary": f"Window {number}.",
                                    "keywords": ["Tide"], "credits": [credit] if number == 1 else [],
                                    "claims": [claim]}], "facts": facts}

    return answer


def test_fragments_with_facts_credits_and_claims_equal_a_one_at_a_time_run(monkeypatch):
    starts = window_starts()
    gate = Gate(monkeypatch, answers_with_evidence(starts, "fragments"), rendezvous=6)
    result = native(gate)
    fragments, credits = result
    assert gate.peak == 6 and credits.get("title")
    assert any(entry.get("facts") for entry in fragments.values())
    assert any(entry["annotations"]["claims"] if "annotations" in entry else entry.get("claims")
               for entry in fragments.values())
    one_at_a_time(monkeypatch)
    serial = Gate(monkeypatch, answers_with_evidence(starts, "fragments"))
    assert native(serial) == result and serial.peak == 1


def test_the_pdf_map_with_facts_credits_and_claims_equals_a_one_at_a_time_run(monkeypatch):
    starts = window_starts(PDF_SPANS, paginated=True)
    gate = Gate(monkeypatch, answers_with_evidence(starts, "sections"), rendezvous=6)
    result = pdf(gate)
    toc, _ = result
    assert gate.peak == 6 and any(entry.get("facts") for entry in toc.values())
    assert any(entry["claims"] for entry in toc.values()) and any(entry["credits"] for entry in toc.values())
    one_at_a_time(monkeypatch)
    serial = Gate(monkeypatch, answers_with_evidence(starts, "sections"))
    assert pdf(serial) == result and serial.peak == 1


def test_the_published_note_of_six_windows_at_once_is_byte_identical_to_a_one_at_a_time_run(tmp_path, monkeypatch):
    """The whole description through `door_steps.describe`: discovery of 9 or more windows, then 7 or more
    intermediate groups at level 1, then the final guide, source review and publication."""
    small_synthesis(monkeypatch, 900)
    starts = window_starts()
    lock = threading.Condition()
    seen = {"now": 0, "peak": 0, "discovery": 0, "reached": False}
    model = _Model()
    level_one = []

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        rows = decoded_rows(user)
        if schema == FRAGMENT_SCHEMA:
            with lock:
                seen["now"] += 1
                seen["peak"] = max(seen["peak"], seen["now"])
                seen["discovery"] += 1
                seen["reached"] = seen["reached"] or seen["now"] >= 6
                lock.notify_all()
                if seen["discovery"] <= 6:
                    lock.wait_for(lambda: seen["reached"] or serial_run, timeout=5)
            try:
                seconds, answer = answers_with_evidence(starts, "fragments")(system, user, schema)
                time.sleep(seconds if not serial_run else 0)
                return {**answer, "fragments": [{**entry, "summary": entry["summary"] + " Padding. " * 22}
                                                for entry in answer["fragments"]]}
            finally:
                with lock:
                    seen["now"] -= 1
        if "fragment_id" in rows[0] and schema is not FINAL_SCHEMA:
            level_one.append(rows[0]["fragment_id"])
        return model._ask(None, user, schema, final_round=int(schema is FINAL_SCHEMA))

    monkeypatch.setattr(Role, "ask", ask)
    serial_run = False
    first_dir = tmp_path / "parallel"
    first_dir.mkdir()
    item, _ = source_item(first_dir, BODY.encode())
    parallel = describe(item, TEXT_ROLE)
    assert parallel.outcome == "done" and seen["peak"] == 6
    assert len(set(level_one)) >= 7  # the level-1 groups of the synthesis

    one_at_a_time(monkeypatch)
    serial_run = True
    seen.update(now=0, peak=0, discovery=0)
    second_dir = tmp_path / "serial"
    second_dir.mkdir()
    item, _ = source_item(second_dir, BODY.encode())
    serial = describe(item, TEXT_ROLE)
    assert serial.outcome == "done" and seen["peak"] == 1
    assert parallel.note["markdown"] == serial.note["markdown"]


# --- a service that is stopping (SPEC-072 review, N2)

def test_a_stop_during_a_parallel_pass_returns_at_once_and_sends_nothing_more(monkeypatch):
    stop = threading.Event()
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts, delay=3), rendezvous=6)  # every answer takes 3 s
    gate.models.cancelled = stop.is_set
    threading.Timer(0.3, stop.set).start()
    began = time.monotonic()
    with pytest.raises(section_models.UnitCancelled):
        native(gate)
    assert time.monotonic() - began < 2  # not the 3 s of the requests in flight
    sent = len(gate.requests)
    time.sleep(3.2)
    assert len(gate.requests) == sent == 6  # the units in flight finished; none started or retried


def test_a_transport_child_ended_by_the_shutdown_is_not_retried(monkeypatch):
    stop = threading.Event()

    def killed(system, user, schema):
        stop.set()  # the service's shutdown ends the child, which the parent reads as an unreachable endpoint
        error = ModelError("model_unreachable")
        error.child_end, error.transport_error = "signal_other", None
        return 0, error

    gate = Gate(monkeypatch, killed, kind="text")
    gate.models.cancelled = stop.is_set
    with pytest.raises(section_models.UnitCancelled):
        gate.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)
    assert len(gate.requests) == 1 and not gate.named("SECTION_MODEL_RETRY")


def test_a_stopped_one_at_a_time_pass_starts_no_further_unit(monkeypatch):
    stop = threading.Event()
    starts = window_starts()
    gate = Gate(monkeypatch, discovery(starts), kind="media")
    gate.models.cancelled = stop.is_set
    real = gate.ask

    def ask(*args, **kwargs):
        stop.set()
        return real(*args, **kwargs)

    monkeypatch.setattr(Role, "ask", lambda role, *args, **kwargs: ask(*args))
    with pytest.raises(section_models.UnitCancelled):
        native(gate)
    assert len(gate.requests) == 1


def test_a_failed_description_logs_description_failed_once_and_after_every_request_line(tmp_path, monkeypatch):
    from memory_os import door_steps
    from memory_os.section_windows import SectionSource

    monkeypatch.setattr(SectionSource.windows, "__defaults__", (CAP,))
    item, _ = source_item(tmp_path, BODY.encode())

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        rows = decoded_rows(user)
        quote = rows[0]["text"].strip()
        if "Tide 020" in quote:
            raise ModelError("model_refused")  # one window fails while others are in flight
        time.sleep(0.2)
        return discovered("T", "S", quote)

    monkeypatch.setattr(Role, "ask", ask)
    events = []
    result = door_steps.describe(item, TEXT_ROLE, lambda importance, name, **facts: events.append(name),
                                 time.monotonic() + 30)
    assert (result.outcome, result.reason) == ("failed", "model_refused")
    assert events.count("DESCRIPTION_FAILED") == 1 and events[-1] == "DESCRIPTION_FAILED"
    assert max(i for i, name in enumerate(events) if name.startswith("SECTION_MODEL_")) < len(events) - 1


# --- the shutdown's real order, a unit that dies on a BaseException, the Door's own stop (SPEC-072 review, round 2)

def test_a_child_killed_by_the_shutdown_before_the_stop_is_set_is_not_retried(monkeypatch):
    stop = threading.Event()

    def killed(system, user, schema):
        threading.Timer(0.1, stop.set).start()  # the real order: the child dies first, the flag follows
        error = ModelError("model_unreachable")
        error.child_end = "signal_stop"
        return 0, error

    gate = Gate(monkeypatch, killed, kind="text")
    gate.models.cancelled = stop.is_set
    began = time.monotonic()
    with pytest.raises(section_models.UnitCancelled):
        gate.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1)
    assert time.monotonic() - began < 1 and len(gate.requests) == 1 and not gate.named("SECTION_MODEL_RETRY")


def test_a_child_ended_by_a_signal_while_the_service_keeps_running_is_retried_after_the_wait(monkeypatch):
    monkeypatch.setattr(section_models, "STOP_WAIT_SECONDS", 0.1)
    answers = [ModelError("model_unreachable"), {}]
    answers[0].child_end = "signal_stop"
    gate = Gate(monkeypatch, lambda system, user, schema: (0, answers.pop(0)), kind="text")
    gate.models.cancelled = lambda: False
    assert gate.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1) == {}
    assert len(gate.requests) == 2 and len(gate.named("SECTION_MODEL_RETRY")) == 1


def test_a_unit_that_dies_on_a_base_exception_fails_the_pass_instead_of_hanging_it(monkeypatch):
    starts = window_starts()

    def answer(system, user, schema):
        number = starts[json.loads(user.split("\n")[0])["text"][:8]]
        if number == 2:
            raise SystemExit(3)  # not an `Exception`: Gate only re-raises those
        return 0.05, {"fragments": [fragment(1)]}

    gate = Gate(monkeypatch, answer, rendezvous=3)
    result = []
    worker = threading.Thread(target=lambda: result.append(_catch(lambda: native(gate))), daemon=True)
    worker.start()
    worker.join(5)
    assert not worker.is_alive() and isinstance(result[0], SystemExit)


def _catch(call):
    try:
        call()
    except BaseException as error:
        return error


def test_the_door_passes_its_stop_to_the_step_and_drops_a_cancelled_result(tmp_path, monkeypatch, caplog):
    from test_direct_summary import make_source, submit
    from test_door_models import running
    from memory_os import door_steps

    started, release = threading.Event(), threading.Event()
    passed = []
    real = door_steps.describe

    def describe(*args):
        passed.append(args[4])
        return real(*args)

    def ask(role, system, user, schema, timeout, **_):
        if schema == TYPE_SCHEMA:
            return TYPE_ANSWER
        started.set()
        release.wait(5)
        if "concepts" in schema["properties"] and "overview" in schema["properties"]:
            return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
        if schema == FINAL_SCHEMA:
            return synthesized(decoded_rows(user))
        return discovered("T", "S", "Карта острова открыта.")

    monkeypatch.setattr(door_steps, "describe", describe)
    monkeypatch.setattr(Role, "ask", ask)
    instance, path, digest = make_source(tmp_path, "Карта острова открыта.\n\nВторой абзац.\n".encode())
    caplog.set_level("INFO")
    with running(instance, TEXT_ROLE) as door:
        threading.Thread(target=lambda: submit(door, path, digest), daemon=True).start()
        assert started.wait(5)
        door.request_stop()
        release.set()
        door.worker.join(5)
        assert not door.worker.is_alive() and passed and passed[0] == door.stopping.is_set
    text = "\n".join(caplog.messages)
    assert "[RESULT_COMMITTED]" not in text.split("[STOPPING]")[-1] and "[UNIT_FAILED]" not in text
    # The store: the describe unit's attempt is released, the unit never finished, and nothing is recorded failed.
    import sqlite3

    with sqlite3.connect(instance / "door.sqlite3") as db:
        released = [row[0] for row in db.execute("SELECT released FROM attempts WHERE step = 'describe'")]
        changes = [row[0] for row in db.execute("SELECT change FROM events ORDER BY seq")]
    assert released == [1] and changes[-1] == "step_started"
    assert changes.count("step_started") == changes.count("step_finished") + 1
    # After a restart on the same instance the unit runs again and ends described.
    release.set()
    with running(instance, TEXT_ROLE) as again:
        result = submit(again, path, digest)
    assert result["stages"]["describe"]["state"] == "done"


def test_the_wait_for_the_stop_is_reached_only_by_a_child_ended_by_a_signal(monkeypatch):
    monkeypatch.setattr(section_models, "STOP_WAIT_SECONDS", 5)  # a wait would show at once
    answers = [ModelError("model_unreachable"), {}]
    answers[0].child_end = "exit_ok"

    gate = Gate(monkeypatch, lambda system, user, schema: (0, answers.pop(0)), kind="text")
    gate.models.cancelled = lambda: False
    began = time.monotonic()
    assert gate.models._ask("system", "{}", {"properties": {}}, phase="synthesis", level=1) == {}
    assert time.monotonic() - began < 1 and len(gate.requests) == 2
