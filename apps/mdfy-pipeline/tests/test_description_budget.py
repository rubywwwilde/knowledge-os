"""A description's budget grows with its windows, and a stall or an answer past the limit is asked again in the
later phases (SPEC-072, parts 2 and 4, AC-6)."""

import json
from time import monotonic

import pytest

from memory_os import door_steps, section_map, section_models, text_synthesis
from memory_os.door_steps import BUDGET_CEILING_SECONDS, DESCRIBE_SECONDS, description_budget
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_map import build_section_map
from memory_os.section_models import SectionModels
from memory_os.section_windows import SectionSource
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA, synthesize_text
from memory_os.description import TYPE_SCHEMA
from test_direct_summary import answer_transport, configured, row
from test_discovery_recovery import speech
from test_section_models import DESCRIPTION, _toc
from test_synthesis_retry import Log, _bad, _fragments, _good, _real, _Role, _small
from test_text_route import TEXT_ROLE, TYPE_ANSWER, decoded_rows, discovered, source_item, synthesized
from test_unit_runner import Gate


def stall(ended="first_content_stall"):
    error = ModelError("model_timeout")
    error.child_end = ended
    return error


def over_the_limit():
    error = ModelError("model_answer_truncated")
    error.child_end = "answer_limit"
    return error


# --- the budget function (AC-6, module values)

@pytest.mark.parametrize(("windows", "seconds", "calls"), [
    (20, 1200, 144), (42, 1200, 232), (43, 1218, 236), (61, 1686, 308)])
def test_a_pdf_gets_its_budget_from_its_windows(windows, seconds, calls):
    assert description_budget("pdf", windows) == (seconds, calls)


@pytest.mark.parametrize(("windows", "seconds", "calls"), [
    (4, 1200, 128), (5, 1400, 128), (22, 5310, 240), (45, 10600, 424)])
def test_other_kinds_get_their_budget_from_their_windows(windows, seconds, calls):
    assert description_budget("fragments", windows) == (seconds, calls)


def test_the_budget_is_cut_at_four_hours():
    assert description_budget("fragments", 61)[0] == 14_280
    assert description_budget("fragments", 62) == (BUDGET_CEILING_SECONDS, 560)  # the rule would give 14,510 s
    assert 100 + 26 * 551 == 14_426 and description_budget("pdf", 551)[0] == BUDGET_CEILING_SECONDS


def test_lowering_a_floor_and_the_terms_makes_the_floor_the_budget(monkeypatch):
    monkeypatch.setattr(door_steps, "DESCRIBE_SECONDS", 1)
    monkeypatch.setattr(section_models, "TEXT_CALLS", 3)
    monkeypatch.setattr(door_steps, "BUDGET_TERMS", {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS})
    assert description_budget("pdf", 61) == (1, 3) and description_budget("fragments", 61) == (1, 3)


# --- the describe step: the line, the deadline, the routes with no budget line

TEXT = "Карта острова открыта.\n\nВторой абзац о порте.\n"


def text_ask(role, system, user, schema, timeout, **_):
    if schema == TYPE_SCHEMA:
        return TYPE_ANSWER
    if "concepts" in schema["properties"] and "overview" in schema["properties"]:
        return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}
    if schema == FINAL_SCHEMA:
        return synthesized(decoded_rows(user))
    assert schema == FRAGMENT_SCHEMA
    return discovered("Карты", "Описание карт.", "Карта острова открыта.")


def step(tmp_path, monkeypatch, roles=TEXT_ROLE, deadline_in=30):
    item, _ = source_item(tmp_path, TEXT.encode())
    events = []
    result = door_steps.describe(item, roles, lambda importance, name, **facts: events.append((name, facts)),
                                 monotonic() + deadline_in)
    return result, events


def test_a_small_text_logs_its_budget_once_before_its_first_request_and_keeps_the_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(Role, "ask", text_ask)
    result, events = step(tmp_path, monkeypatch)
    names = [name for name, _ in events]
    assert result.outcome == "done" and names.count("DESCRIPTION_BUDGET") == 1
    assert names.index("DESCRIPTION_BUDGET") < names.index("SECTION_MODEL_REQUEST")
    assert dict(events)["DESCRIPTION_BUDGET"] == {"windows": 1, "budget": 1200, "limit": 128}
    assert result.deadline is None  # empty when the budget is the floor


def test_a_grown_budget_is_logged_and_its_deadline_returned(tmp_path, monkeypatch):
    monkeypatch.setattr(Role, "ask", text_ask)
    monkeypatch.setattr(door_steps, "BUDGET_TERMS", {**door_steps.BUDGET_TERMS, "fragments": (2000, 0, 300, 0)})
    before = monotonic()
    result, events = step(tmp_path, monkeypatch, deadline_in=DESCRIBE_SECONDS)  # the unit started about now
    assert dict(events)["DESCRIPTION_BUDGET"] == {"windows": 1, "budget": 2000, "limit": 300}
    assert before + 2000 <= result.deadline <= monotonic() + 2000


def test_the_ceiling_is_what_the_budget_line_logs(tmp_path, monkeypatch):
    monkeypatch.setattr(Role, "ask", text_ask)
    monkeypatch.setattr(door_steps, "BUDGET_TERMS", {**door_steps.BUDGET_TERMS, "fragments": (20_000, 0, 64, 0)})
    result, events = step(tmp_path, monkeypatch, deadline_in=DESCRIBE_SECONDS)
    assert dict(events)["DESCRIPTION_BUDGET"]["budget"] == 14_400
    assert 14_300 < result.deadline - monotonic() <= 14_400


def test_with_the_floors_lowered_the_call_limit_still_ends_the_description(tmp_path, monkeypatch):
    monkeypatch.setattr(Role, "ask", text_ask)
    monkeypatch.setattr(section_models, "TEXT_CALLS", 1)
    monkeypatch.setattr(door_steps, "BUDGET_TERMS", {route: (0, 0, 0, 0) for route in door_steps.BUDGET_TERMS})
    result, events = step(tmp_path, monkeypatch)
    assert (result.outcome, result.reason) == ("failed", "model_budget")
    assert dict(events)["DESCRIPTION_BUDGET"]["limit"] == 1


def test_the_direct_summary_logs_no_budget_line(tmp_path, monkeypatch):
    source = "Visible."
    answer_transport(monkeypatch, row("Опора сохранена.", source))
    item, _ = source_item(tmp_path, source.encode())
    events = []
    result = door_steps.describe(item, configured(), lambda importance, name, **facts: events.append((name, facts)),
                                 monotonic() + 30)
    assert result.outcome == "done" and result.deadline is None
    assert "DESCRIPTION_BUDGET" not in [name for name, _ in events]


def test_a_speech_description_logs_no_budget_line_and_keeps_the_floors(monkeypatch):
    _, events, state = speech(monkeypatch, [])
    assert state["result"][:2] == ("done", "described")
    assert "DESCRIPTION_BUDGET" not in [name for name, _ in events]
    models = SectionModels(ModelRoles(), "d" * 64, lambda *args, **facts: None, monotonic() + 1, kind="media")
    assert models.call_limit == section_models.TEXT_CALLS and models.in_flight == 1


def test_the_grown_deadline_is_the_one_the_models_obey(tmp_path, monkeypatch):
    monkeypatch.setattr(Role, "ask", text_ask)
    monkeypatch.setattr(door_steps, "BUDGET_TERMS", {**door_steps.BUDGET_TERMS, "fragments": (5000, 0, 300, 0)})
    seen = []
    real = door_steps.SectionModels.__init__

    def keep(self, *args, **kwargs):
        real(self, *args, **kwargs)
        seen.append(self)

    monkeypatch.setattr(door_steps.SectionModels, "__init__", keep)
    result, _ = step(tmp_path, monkeypatch, deadline_in=DESCRIBE_SECONDS)
    models, = seen
    assert models.call_limit == 300 and models.deadline == result.deadline


# --- the PDF route: its own section total

BLOCKS = 37  # candidates in a window below


def tide_body(paragraphs):
    return "".join(f"Tide {n:04d} wave wave\n\n" for n in range(paragraphs))


def sections_of(gate_user):
    rows = [json.loads(line) for line in gate_user.split("\n")]
    return {"sections": [{"start": index, "title": "Tides", "summary": "Summary", "keywords": ["Tide"],
                          "credits": [], "claims": []} for index in range(1, min(30, len(rows)) + 1)]}


def test_a_pdf_of_70_windows_passes_2048_sections_and_the_budget_is_set_before_the_first_request(monkeypatch):
    monkeypatch.setattr(SectionSource.windows, "__defaults__", (1000,))
    paragraphs = 1
    while True:
        body = tide_body(paragraphs)
        spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
        count = len(list(SectionSource(body, spans, paginated=True).windows()))
        if count >= 70:
            break
        paragraphs += 40
    gate = Gate(monkeypatch, lambda system, user, schema: (0, sections_of(user)))
    counted = []
    toc, _ = build_section_map(body, spans, gate.models.discover, gate.trace, recover=True, models=gate.models,
                               budget=lambda windows: counted.append((windows, len(gate.requests))))
    assert counted == [(count, 0)]  # once, before any request
    assert len(toc) > 2048 and section_map.MAX_PDF_SECTIONS == 8192


def test_the_pdf_total_is_its_own_constant(monkeypatch):
    monkeypatch.setattr(SectionSource.windows, "__defaults__", (1000,))
    body = tide_body(200)
    spans = [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}]
    monkeypatch.setattr(section_map, "MAX_PDF_SECTIONS", 3)
    gate = Gate(monkeypatch, lambda system, user, schema: (0, sections_of(user)))
    with pytest.raises(Exception, match="section_map_limit"):
        build_section_map(body, spans, gate.models.discover, gate.trace, recover=True, models=gate.models)


# --- later phases: a stall or an answer past the limit is asked again, once

def good(system, user, schema):
    return _good()(system, user, schema) if "topic" in schema["properties"] else _good(0)(system, user, schema)


def run_final(monkeypatch, answers, **options):
    monkeypatch.setattr(section_models, "MAX_IN_FLIGHT", 1)
    role, log = _Role(answers), Log()
    models, trace = _real(role, log, monkeypatch=monkeypatch, **options)
    return role, log, models, trace


def test_a_stalled_final_request_is_asked_again_and_answered(monkeypatch):
    role, log, models, trace = run_final(monkeypatch, [stall(), _good()])
    synthesize_text(_fragments(3), models, trace)
    retry, = log.of("SECTION_MODEL_RETRY")
    assert retry[1]["reason"] == "model_timeout" and retry[1]["attempt"] == 1 and "child_end" not in retry[1]
    assert len(role.systems) == 2 and role.systems[0] == role.systems[1]  # the same request, at the same size


def test_a_final_request_that_stalls_twice_ends_the_description_model_timeout(monkeypatch):
    role, log, models, trace = run_final(monkeypatch, [stall("silence_stall"), stall()])
    with pytest.raises(ModelError, match="^model_timeout$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 2 and len(log.of("SECTION_MODEL_RETRY")) == 1


def test_an_answer_past_the_limit_is_asked_again_once_and_logged_with_its_child_end(monkeypatch):
    role, log, models, trace = run_final(monkeypatch, [over_the_limit(), _good()])
    synthesize_text(_fragments(3), models, trace)
    retry, = log.of("SECTION_MODEL_RETRY")
    assert (retry[1]["reason"], retry[1]["child_end"]) == ("model_answer_truncated", "answer_limit")
    assert len(role.systems) == 2


def test_a_second_answer_past_the_limit_ends_the_description_model_answer_truncated(monkeypatch):
    role, _, models, trace = run_final(monkeypatch, [over_the_limit(), over_the_limit()])
    with pytest.raises(ModelError, match="^model_answer_truncated$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 2


def test_an_answer_the_provider_cut_at_its_output_limit_is_not_asked_again(monkeypatch):
    role, log, models, trace = run_final(monkeypatch, [ModelError("model_answer_truncated"), _good()])
    with pytest.raises(ModelError, match="^model_answer_truncated$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 1 and not log.of("SECTION_MODEL_RETRY")


def test_a_stall_and_an_answer_past_the_limit_share_one_retry(monkeypatch):
    role, _, models, trace = run_final(monkeypatch, [stall(), over_the_limit(), _good()])
    with pytest.raises(ModelError, match="^model_answer_truncated$"):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 2


def test_an_intermediate_group_that_stalls_once_is_asked_again_and_answered(monkeypatch):
    _small(monkeypatch)
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 9001, {}))
    role, log, models, trace = run_final(monkeypatch, [stall()] + [good] * 60)
    synthesize_text(_fragments(30), models, trace)
    retries = log.of("SECTION_MODEL_RETRY")
    assert len(retries) == 1 and retries[0][1]["reason"] == "model_timeout" and retries[0][1]["level"] == 1
    assert not log.of("TEXT_SYNTHESIS_SUBDIVIDED")


def test_an_intermediate_group_that_stalls_twice_is_subdivided_as_before(monkeypatch):
    _small(monkeypatch)
    monkeypatch.setattr(text_synthesis.text_editorial, "build_plan", lambda records, **kwargs: (" " * 9001, {}))
    role, log, models, trace = run_final(monkeypatch, [stall(), stall()] + [good] * 80)
    synthesize_text(_fragments(30), models, trace)
    split, = log.of("TEXT_SYNTHESIS_SUBDIVIDED")[:1]
    assert split[1]["reason"] == "model_timeout"


def test_a_rejected_then_stalled_request_sends_at_most_six_requests(monkeypatch):
    unreachable = ModelError("model_unreachable")
    unreachable.child_end, unreachable.transport_error = "exit_ok", "reset"
    role, log, models, trace = run_final(
        monkeypatch, [unreachable, stall(), _bad, unreachable, stall(), _good()])
    synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 6 and len(log.of("SECTION_MODEL_RETRY")) == 4  # two kinds of retry, twice


def test_a_halted_unit_sends_no_retry_after_a_stall(monkeypatch):
    state = {"halted": False}

    def stalls(system, user, schema):
        state["halted"] = True  # an earlier unit fails while this request is in flight
        raise stall()

    role, log, models, trace = run_final(monkeypatch, [stalls, _good()])
    monkeypatch.setattr(section_models, "halted", lambda: state["halted"])
    with pytest.raises(section_models.UnitCancelled):
        synthesize_text(_fragments(3), models, trace)
    assert len(role.systems) == 1 and not log.of("SECTION_MODEL_RETRY")
    cancelled, = log.of("SECTION_UNIT_CANCELLED")
    assert cancelled[1]["reason"] == "earlier_unit_failed"


def test_a_stalled_pdf_reduction_request_is_asked_again_and_answered(monkeypatch):
    monkeypatch.setattr(section_models, "INPUT_LIMIT", 700)
    monkeypatch.setattr(section_models, "INTERMEDIATE_LIMIT", 250)
    stalled = []

    def answer(system, user, schema):
        if '"id-2"' in user and not stalled:
            stalled.append(1)
            return 0, stall()
        return 0, DESCRIPTION

    gate = Gate(monkeypatch, answer, kind="pdf")
    gate.models.synthesize(_toc(19, "я" * 380))
    retries = gate.named("SECTION_MODEL_RETRY")
    assert [facts["reason"] for facts in retries] == ["model_timeout"]


def test_a_discovery_request_is_not_retried_in_ask_but_by_its_unit(monkeypatch):
    gate = Gate(monkeypatch, lambda system, user, schema: (0, stall()))
    with pytest.raises(ModelError, match="^model_timeout$"):
        gate.models._ask("system", "{}", {"properties": {}}, phase="discovery", window=1)
    assert len(gate.requests) == 1 and not gate.named("SECTION_MODEL_RETRY")


# --- the Door's publication check against the grown deadline (SPEC-072, AC-6)

def door_unit(tmp_path, monkeypatch, caplog, change):
    """One text description through a real Door with the floor lowered to 1 s: `change(result)` is applied to the
    describe step's result after it has run past the floor, so the check is the Door's own."""
    import dataclasses
    import time

    from test_direct_summary import make_source, submit
    from test_door_models import running

    monkeypatch.setattr(Role, "ask", text_ask)
    monkeypatch.setattr(door_steps, "DESCRIBE_SECONDS", 1)  # the floor; the text route's budget (480 s) is above it
    real = door_steps.describe

    def slow(*args):
        result = real(*args)
        time.sleep(1.2)  # now past `started + 1`
        return dataclasses.replace(result, deadline=change(result.deadline))

    monkeypatch.setattr(door_steps, "describe", slow)
    instance, path, digest = make_source(tmp_path, TEXT.encode())
    caplog.set_level("INFO")
    with running(instance, TEXT_ROLE) as door:
        return submit(door, path, digest)


def test_a_description_done_past_the_floor_but_before_its_grown_deadline_is_published(tmp_path, monkeypatch, caplog):
    result = door_unit(tmp_path, monkeypatch, caplog, lambda grown: grown)
    assert result["stages"]["describe"]["state"] == "done" and result["note"]["header"]["enriched_by"]
    assert not [line for line in caplog.messages if "[PUBLICATION_REFUSED]" in line]


def test_a_description_done_past_its_grown_deadline_is_refused_model_budget(tmp_path, monkeypatch, caplog):
    result = door_unit(tmp_path, monkeypatch, caplog, lambda grown: monotonic() - 1)
    assert (result["stages"]["describe"]["state"], result["stages"]["describe"]["reason"]) == (
        "failed", "model_budget")
    assert [line for line in caplog.messages if "[PUBLICATION_REFUSED]" in line and "reason=model_budget" in line]


def test_a_description_with_no_grown_deadline_is_still_refused_past_the_floor(tmp_path, monkeypatch, caplog):
    result = door_unit(tmp_path, monkeypatch, caplog, lambda grown: None)
    assert result["stages"]["describe"]["reason"] == "model_budget"
