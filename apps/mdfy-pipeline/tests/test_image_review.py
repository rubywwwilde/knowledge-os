"""The review before integration (SPEC-014, AC-22 to AC-29): line ends in a description, the legend merge, the
reader's contract and one emitter, unexpected errors on one unit, one line for many refused readings, the
child's memory limit, and the flowchart rules."""

import copy
import hashlib
import inspect
import random
import re
import subprocess
import sys
from pathlib import Path
from time import monotonic

import pytest

import trace_support
from conftest import described, reading
from memory_os import visual_input
from memory_os.converters.image import convert_picture, reverify_note
from memory_os.image_reader import read_host_image, reverify_image
from memory_os.model_roles import ModelRoles, Role
from memory_os.visual_evidence import DESCRIBE_SCHEMA
from memory_os.visual_input import (NormalizedPicture, PictureRefusal, normalize_picture, open_visual_session,
                                    read_visual)
from memory_os.visual_render import render_block, render_flowchart, validate_flowchart
from memory_os.visual_structure import (build_form, check_structure, find_legend_block, match_text,
                                        merge_legend, _FILLER, _boundary)

SOURCE = Path(__file__).resolve().parents[1] / "src" / "memory_os"
EMPTY_CHART = {"unit": "", "categories": [], "series": []}


def answer(kind="scene", **fields):
    base = {"kind": kind, "summary": "", "prose": "", "nodes": [], "edges": [], "callouts": [],
            "chart": dict(EMPTY_CHART)}
    base.update(fields)
    return base


def scan(text, claims=()):
    return {"text": text, "claims": list(claims), "credits": []}


def data(pictures, name):
    return (pictures[0] / name).read_bytes()


class Provider:
    """Replaces `Role.ask`: answers each call from `answer(call_number, schema)` and counts the dispatches."""

    def __init__(self, monkeypatch, answer):
        self.calls = self.dispatched = 0
        self.users = []

        def ask(role, system, user, schema, timeout, **_):
            self.calls += 1
            self.users.append(user)
            value = answer(self.calls, schema)
            if isinstance(value, Exception):
                raise value
            self.dispatched += 1
            return value
        monkeypatch.setattr(Role, "ask", ask)


def roles(**keywords):
    return ModelRoles(page_role=Role("fixture", "http://127.0.0.1:9/v1", ""), **keywords)


def convert(raw, roles_, describe_mode=None):
    lines = []
    converted = convert_picture(raw, hashlib.sha256(raw).hexdigest(), roles_,
                                lambda importance, block, **facts: lines.append((block, facts)),
                                describe_mode=describe_mode)
    trace_support.check([trace_support.as_line(block, facts) for block, facts in lines], trace_support.SEEN)
    return converted, lines


def by_schema(scan_answer, describe_answer):
    return lambda call, schema: describe_answer if schema is DESCRIBE_SCHEMA else scan_answer


# ---- AC-22: a CR in a description -------------------------------------------------------------------

def test_a_description_with_cr_line_breaks_is_stored_lf_only_and_keeps_its_note(pictures, stub):
    claim = {"subject": "Note", "relation": "has", "object": "line two", "attribution": "Observation of the page",
             "quote": "line two"}
    server = stub(lambda body: described("first\r\nsecond\rthird")
                  if body["messages"][1]["content"][0]["text"].startswith("Classify")
                  else reading("Intro\r\nline two", [claim]))
    raw = data(pictures, "still.png")
    result = read_host_image(pictures[0] / "still.png", hashlib.sha256(raw).hexdigest(), roles=server.roles())
    assert result.reason is None
    assert result.pictures["readings"][0]["transcription"] == result.pictures["readings"][0]["description"] == "accepted"
    assert "\r" not in result.markdown and "first\nsecond\nthird" in result.markdown
    assert result.provenance["readings"]["1"]["structure"]["prose"] == "first\nsecond\nthird"
    assert "evidence_version: 1" in result.markdown and "quote: line two" in result.markdown
    saved = (result.markdown, result.provenance)
    again = reverify_image(pictures[0] / "still.png", hashlib.sha256(raw).hexdigest(), *saved)
    assert again.outcome == "verified" and again.markdown == result.markdown
    forged = copy.deepcopy(result.provenance)
    forged["readings"]["1"]["structure"]["prose"] = "first\r\nsecond\rthird"
    failed = reverify_image(pictures[0] / "still.png", hashlib.sha256(raw).hexdigest(), result.markdown, forged)
    assert failed.reason == "image_reading_invalid"


def test_a_stored_structure_with_a_cr_in_any_string_fails_the_shape_check():
    from memory_os.visual_structure import validate_structure_shape
    for fields in ({"prose": "a\rb"}, {"summary": "a\rb"}, {"nodes": [{"id": "a", "label": "x\r", "group": ""}]},
                   {"chart": {"unit": "", "categories": ["a\r"], "series": []}}):
        with pytest.raises(ValueError, match="invalid_structure"):
            validate_structure_shape(answer(**fields))
    validate_structure_shape(answer(prose="a\nb\tc"))


# ---- AC-24: the legend merge trims its text and runs in linear time ------------------------------------

@pytest.mark.parametrize("text, kept, claim_quote", [
    ("1 Вал\n2 Ось\n  tail note", "tail note", "tail note"),
    ("intro note  \n1 Вал\n2 Ось", "intro note", "intro note"),
])
def test_a_merged_transcription_is_trimmed_keeps_its_claim_and_reverifies(pictures, monkeypatch, text, kept,
                                                                         claim_quote):
    claim = {"subject": "Note", "relation": "says", "object": claim_quote, "attribution": "Observation of the page",
             "quote": claim_quote}
    callouts = answer("callouts", summary="Parts.", callouts=[
        {"number": "1", "name": "Вал", "drawn": True}, {"number": "2", "name": "Ось", "drawn": True}])
    Provider(monkeypatch, by_schema(scan(text, [claim]), callouts))
    raw = data(pictures, "still.png")
    result, lines = convert(raw, roles())
    assert result.provenance["readings"]["1"]["transcription"] == text
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert body.startswith(kept + "\n") and "Вал" in body
    validated = dict(lines)["PICTURE_STRUCTURE_VALIDATED"]
    assert validated["merge_dropped_claims"] == 0 and validated["legend_lines_merged"] == 2
    assert reverify_note(raw, hashlib.sha256(raw).hexdigest(), result.markdown, result.provenance).markdown \
        == result.markdown


def legend_rows(count=200):
    return [(str(number), "a") for number in range(1, count + 1)]


@pytest.mark.parametrize("unit", ["".join(f"{k} a " for k in range(1, 201)), "1 a ", "a "])
def test_merging_32000_characters_against_200_rows_is_fast(unit):
    text = (unit * (32_000 // len(unit) + 1))[:32_000]
    started = monotonic()
    merged = merge_legend(text, legend_rows())
    assert monotonic() - started < 0.25
    assert merged.text == merged.text.strip()


def quadratic_block(text, rows):
    """The search as first built, written as the specification states it."""
    matches = []
    for order, (number, name) in enumerate(rows):
        pattern = re.escape(match_text(number)) + r" ?[.):|-]? ?" + re.escape(match_text(name))
        for found in re.finditer(pattern, text):
            start, end = found.span()
            if (start == 0 or _boundary(text[start - 1])) and (end == len(text) or _boundary(text[end])):
                matches.append((start, end, order))
    matches.sort()
    best = {}
    for j, (start, end, order) in enumerate(matches):
        candidate = (1, start, [j])
        for i in range(j):
            s2, e2, o2 = matches[i]
            if o2 < order and e2 <= start and set(text[e2:start]) <= _FILLER:
                count, first, chain = best[i]
                if (count + 1, first) > candidate[:2]:
                    candidate = (count + 1, first, chain + [j])
        best[j] = candidate
    pick = None
    for j, (count, first, chain) in best.items():
        if count < 2:
            continue
        key = (-count, matches[chain[-1]][1] - first, first)
        if pick is None or key < pick[0]:
            pick = (key, chain)
    if pick is None:
        return None
    chain = pick[1]
    return matches[chain[0]][0], matches[chain[-1]][1], len(chain)


def test_the_linear_search_finds_the_block_of_the_quadratic_one_on_random_cases():
    generator = random.Random(20261124)
    pieces = ["1", "2", "3", "4", "5", "6", " ", "a", "b", ".", "-", ";", "x", "|"]
    for _ in range(4000):
        rows = [(str(number), generator.choice(["a", "b", "ab", "b a"])) for number in range(1, generator.randint(2, 7))]
        text = build_form("".join(generator.choice(pieces) for _ in range(generator.randint(0, 60))), join=True).text
        assert find_legend_block(text, rows) == quadratic_block(text, rows), (text, rows)


# ---- AC-25: the reader's contract and one emitter ----------------------------------------------------

def test_a_two_page_scan_goes_through_the_contract_reader_once_in_string_modes(pictures, monkeypatch):
    made, modes = [], []
    real = ModelRoles.page_reader

    def spy(self, digest, **keywords):
        made.append(keywords)
        read = real(self, digest, **keywords)

        def traced(ordinal, png, mode, **kw):
            modes.append(mode)
            return read(ordinal, png, mode, **kw)
        traced.default_language, traced.transcription_digest = read.default_language, read.transcription_digest
        return traced
    monkeypatch.setattr(ModelRoles, "page_reader", spy)
    provider = Provider(monkeypatch, by_schema(scan("Words on a page"), answer("scene", prose="A page.")))
    result, lines = convert(data(pictures, "scan.tif"), roles())
    assert made == [{"unit": "picture"}]
    assert modes == ["scan", "scan", "describe", "describe"] and all(type(mode) is str for mode in modes)
    assert all(r["transcription"] == r["description"] == "accepted" for r in result.pictures["readings"])
    assert result.pictures["requests"] == provider.dispatched == 4
    events = [(block, facts) for block, facts in lines if block.startswith("PAGE_MODEL")]
    assert all(facts["function"] == "read_picture" for _, facts in events)
    for index in range(0, len(events), 2):     # one start, then one outcome, for the same picture and mode
        (first, start), (second, end) = events[index], events[index + 1]
        assert first == "PAGE_MODEL_STARTED" and second in ("PAGE_MODEL_ACCEPTED", "PAGE_MODEL_REFUSED")
        assert (start["picture"], start["mode"]) == (end["picture"], end["mode"])
    assert all(facts["transcription"] == "attached" for block, facts in events
               if block == "PAGE_MODEL_STARTED" and facts["mode"] == "describe")
    assert provider.users[2][2]["text"] == "Words on a page"        # the describe request holds the data part


def test_the_readers_own_check_refuses_an_unlisted_ordinal_by_unit():
    restricted = roles(allowed_digest="x", allowed_pages=frozenset({1}), allowed_model="fixture")
    read = restricted.page_reader("x", unit="picture")
    with pytest.raises(Exception, match="^visual_unit_not_authorized$"):
        read(2, b"png", "scan")


def test_picture_block_names_occur_only_in_the_emitter_and_pdf_and_inspect_is_gone():
    names = ("PAGE_MODEL_STARTED", "PAGE_MODEL_ACCEPTED", "PAGE_MODEL_REFUSED")
    holders = {path.relative_to(SOURCE).as_posix() for path in SOURCE.rglob("*.py")
               if any(name in path.read_text() for name in names)}
    assert holders == {"visual_evidence.py", "converters/pdf_text.py"}
    source = (SOURCE / "visual_input.py").read_text()
    assert "model_describe_unavailable" not in source and "inspect.signature" not in source
    assert "import inspect" not in source and not hasattr(visual_input.VisualSession, "can_describe")


def test_the_scenario_driver_still_reads_describe_without_accept():
    text = (Path(__file__).resolve().parents[1] / "scenarios" / "check_describe_request.py").read_text()
    assert "read_describe(read," in text and "accept=" not in text and "picture.txt" not in text


# ---- AC-27: an unexpected error on one unit ----------------------------------------------------------

def test_a_provider_error_inside_the_reader_refuses_only_that_reading(pictures, monkeypatch):
    provider = Provider(monkeypatch, lambda call, schema: KeyError("boom") if call == 2
                        else by_schema(scan("Words"), answer("scene", prose="A page."))(call, schema))
    result, lines = convert(data(pictures, "scan.tif"), roles())
    readings = result.pictures["readings"]
    assert readings[0]["transcription"] == readings[0]["description"] == "accepted"
    assert readings[1]["transcription"] == "unexpected_error" and readings[1]["description"] == "accepted"
    refused = [facts for block, facts in lines if block == "PAGE_MODEL_REFUSED"]
    assert [(f["picture"], f["mode"], f["reason"], f["error_class"]) for f in refused] == [
        (2, "scan", "unexpected_error", "KeyError")]
    assert "FAILED" not in [block for block, _ in lines]
    assert result.pictures["requests"] == 4 and provider.dispatched == 3
    assert "### Visual content (picture 2)" in result.markdown      # the unit still has its description


def test_a_check_that_raises_refuses_only_the_description_it_belongs_to(pictures, monkeypatch):
    Provider(monkeypatch, by_schema(scan("Words"), answer("scene", prose="A page.")))
    real = visual_input.check_structure
    calls = []

    def flaky(answer_, transcription):
        calls.append(1)
        if len(calls) == 1:
            raise TypeError("boom")
        return real(answer_, transcription)
    monkeypatch.setattr(visual_input, "check_structure", flaky)
    result, lines = convert(data(pictures, "scan.tif"), roles())
    readings = result.pictures["readings"]
    assert readings[0]["transcription"] == "accepted" and readings[0]["description"] == "unexpected_error"
    assert readings[1]["transcription"] == readings[1]["description"] == "accepted"
    refused = [facts for block, facts in lines if block == "PAGE_MODEL_REFUSED"]
    assert [(f["picture"], f["mode"], f["reason"], f["error_class"]) for f in refused] == [
        (1, "describe", "unexpected_error", "TypeError")]


def test_a_child_answer_without_a_key_the_parent_reads_is_a_named_unread_unit(pictures, monkeypatch):
    Provider(monkeypatch, by_schema(scan("Words"), answer("scene", prose="A page.")))
    real = visual_input._run_child

    def double(arguments, payload, timeout):
        if arguments[:2] == ["normalize", "1"]:
            header = {"ok": True, "source_format": "TIFF", "steps": 0, "mode": "L", "warnings": {},
                      "memory_guard": "rlimit", "_stderr": 0, "_ms": 1}          # no `width`
            return header, b"png", 0
        return real(arguments, payload, timeout)
    monkeypatch.setattr(visual_input, "_run_child", double)
    result, lines = convert(data(pictures, "scan.tif"), roles())
    assert result.pictures["readings"][0]["transcription"] == "picture_malformed"
    assert result.pictures["readings"][1]["transcription"] == "accepted"
    refused = [facts for block, facts in lines if block == "PICTURE_REFUSED"]
    assert [(f["picture"], f["reason"], f["error_class"]) for f in refused] == [(1, "picture_malformed", "ChildFailed")]


# ---- AC-28: readings refused before any request are logged once per reason -------------------------------

def test_a_session_with_its_decodes_spent_refuses_only_the_unit_it_holds_nothing_for(pictures, monkeypatch):
    session = open_visual_session(roles(), "0" * 64)
    session.decodes = visual_input.MAX_DECODES
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("a child started"))
    assert session.admit("picture", 1, "scan", decoded=True) is None
    refusal = session.admit("picture", 17, "scan")
    assert refusal.reason == "model_budget"
    lines = []
    session.summarize(lambda importance, block, **facts: lines.append((block, facts)))
    assert lines == [("PICTURE_READINGS_REFUSED", {"reason": "model_budget", "readings": 1, "units": 1,
                                                    "first_picture": 17})]


def test_summarize_writes_one_line_per_reason_in_order_of_first_refusal():
    session = open_visual_session(None, "0" * 64)
    for ordinal in (3, 1, 2):
        session.admit("picture", ordinal, "scan")
    session.record("model_budget", 5, "describe")
    session.record("model_budget", 5, "scan")
    lines = []
    session.summarize(lambda importance, block, **facts: lines.append(facts))
    assert lines == [{"reason": "model_not_configured", "readings": 3, "units": 3, "first_picture": 1},
                     {"reason": "model_budget", "readings": 2, "units": 1, "first_picture": 5}]
    quiet = []
    open_visual_session(roles(), "0" * 64).summarize(lambda *a, **k: quiet.append(1))
    assert quiet == []


# ---- AC-29: a decoder child that grows past its memory limit ------------------------------------------

GUARD = "watchdog" if sys.platform == "darwin" else "rlimit"


def test_a_child_that_grows_past_its_limit_is_stopped_and_named(pictures):
    raw = data(pictures, "still.png")
    started = monotonic()
    grown = normalize_picture(raw, None, _child_options=("--memory-limit-mb=512", "--allocate-mb=2048"))
    assert isinstance(grown, PictureRefusal) and (grown.reason, grown.limit) == ("picture_limit", "memory")
    assert grown.error_class in ("MemoryLimit", "MemoryError") and monotonic() - started < 10
    fine = normalize_picture(raw, None, _child_options=("--memory-limit-mb=512",))
    assert isinstance(fine, NormalizedPicture) and fine.memory_guard == GUARD


def test_the_converter_writes_the_guard_on_its_inspection_and_normalization_lines(pictures, monkeypatch):
    Provider(monkeypatch, by_schema(scan("Words"), answer("scene", prose="A page.")))
    _, lines = convert(data(pictures, "still.png"), roles())
    guards = [facts["memory_guard"] for block, facts in lines if block in ("PICTURE_INSPECTED", "PICTURE_NORMALIZED")]
    assert guards == [GUARD, GUARD]


# ---- the flowchart rules (AC-21, amended) --------------------------------------------------------------

def test_a_label_holding_a_percent_or_a_dollar_is_encoded_and_a_raw_one_is_rejected():
    block = render_flowchart([{"id": "a", "label": "50% $$x$$", "group": ""},
                              {"id": "b", "label": "Б", "group": ""}],
                             [{"from": "a", "to": "b", "label": "10% $", "direction": "forward"}])
    validate_flowchart(block)
    assert "#37;" in block and "#36;" in block and "%" not in block.replace("#37;", "") and "$" not in block
    for label in ("50%", "$$x$$"):
        with pytest.raises(ValueError):
            validate_flowchart(block.replace("50% $$x$$", label).replace("#37;", "%").replace("#36;", "$"))
    with pytest.raises(ValueError):
        validate_flowchart(block.replace('|"10#37; #36;"|', '|"10% $"|'))


def test_a_renderer_that_writes_a_raw_percent_makes_the_structure_fall_back_to_prose(monkeypatch):
    from memory_os import visual_render
    monkeypatch.setattr(visual_render, "render_flowchart",
                        lambda nodes, edges: '```mermaid\nflowchart TD\n  n1["50%"]\n  n2["B"]\n  n1 --> n2\n```')
    found = check_structure(answer(
        "diagram", prose="Two boxes.", nodes=[{"id": "a", "label": "Alpha", "group": ""},
                                              {"id": "b", "label": "Beta", "group": ""}],
        edges=[{"from": "a", "to": "b", "label": "", "direction": "forward"}]), "Alpha Beta")
    assert found.fallback == "structure_invalid" and found.view == "prose" and render_block(found) == "Two boxes."
