"""The shared sample of this slice's trace lines names exactly the keys the code emits."""

import json
import logging
import random
import re
from types import SimpleNamespace

import pytest

from memory_os import door
from memory_os.door import DoorError, DoorHooks
from memory_os.model_roles import ModelRoles
from memory_os.section_map import build_section_map
from memory_os.section_windows import SectionMapError
from memory_os.text_fragments import build_fragments
from memory_os.speech import guide
import line_text_fixtures
from speech_golden_cases import CASES, DURATION, V2
from speech_guide_harness import EMPTY_REVIEW, run, script_discovery
from test_line_cuts import Scripted
from test_door import Hold, Model, describing as running_door, seed, settle
from test_speech_recognizer_reply import convert

SAMPLE = V2 / "trace_events.txt"
# The envelope the host's `decodePipelineTrace` accepts (apps/server/src/PipelineProcess.ts).
ENVELOPE = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) \[IMP:(\d{1,2})\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32})\] (.+?) *$")
# One line per event, as (function, block): the block alone is not unique (`QUEUED` is also a submit block).
EVENTS = (
    ("describe", "SPEECH_REFERENCES_SELECTED"), ("describe", "SPEECH_GUIDE_VALIDATED"),
    ("convert", "SPEECH_RECOGNITION_COMPLETED"), ("take", "SPEECH_BASE_REUSED"),
    ("again", "QUEUED"), ("again", "JOINED"), ("again", "REFUSED"), ("again", "DROPPED"),
    ("describe", "SECTION_RECORD_REJECTED"), ("describe", "SECTION_MODEL_RETRY"), ("describe", "SECTION_WINDOW_SPLIT"),
    ("describe", "SECTION_PARAGRAPH_LINES"), ("describe", "SECTION_WINDOW_UNCUT"),
    ("describe", "SECTION_WINDOW_PREPARED"), ("describe", "SECTION_MODEL_REQUEST"), ("describe", "SECTION_MODEL_RETURNED"),
    ("describe", "SECTION_MODEL_FAILED"), ("describe", "SECTION_WINDOW_VALIDATED"),
    ("describe", "SECTION_EVIDENCE_REJECTED"), ("describe", "FRAGMENT_EVIDENCE_OMITTED"),
    ("describe", "TEXT_SOURCE_REVIEW_WITHHELD"), ("describe", "TEXT_SOURCE_REVIEW_REJECTED"),
    ("describe", "TEXT_SYNTHESIS_REJECTED"), ("describe", "TEXT_SOURCE_REVIEW_COMPLETE"),
    ("describe", "HEADER_FACTS_PUBLISHED"), ("describe", "TEXT_SYNTHESIS_VALIDATED"),
    ("describe", "TEXT_GUIDE_VERIFIED"),
)
# Keys an emission of the event may lack: they belong to a recovery request (`part`, `attempt`) or to the
# answer retry (`check`). The sample line carries every key; a run without recovery logs the keys it logged before.
OPTIONAL = {
    ("describe", "SECTION_RECORD_REJECTED"): {"part", "attempt"},
    ("describe", "SECTION_MODEL_RETRY"): {"check", "part", "attempt"},
    ("describe", "SECTION_WINDOW_PREPARED"): {"part", "line_candidates"},
    ("describe", "SECTION_WINDOW_UNCUT"): {"longest_line"},
    ("describe", "SECTION_MODEL_REQUEST"): {"part", "attempt"},
    ("describe", "SECTION_MODEL_RETURNED"): {"part", "attempt"},
    ("describe", "SECTION_MODEL_FAILED"): {"transport_error", "part", "attempt"},
    ("describe", "SECTION_WINDOW_VALIDATED"): {"concepts", "mentions", "time_cues", "passages", "signals", "part", "attempt"},
    ("describe", "SECTION_EVIDENCE_REJECTED"): {"part", "attempt"},
    ("describe", "FRAGMENT_EVIDENCE_OMITTED"): {"part", "attempt"},
    # One line per event names every key of every form of it; the forms are told apart by their keys.
    ("describe", "TEXT_SOURCE_REVIEW_REJECTED"): {"window", "attempt", "passage", "unreviewed_passages",
                                                  "reviewed_bytes", "eligible_bytes"},
    ("describe", "TEXT_SYNTHESIS_REJECTED"): {"level", "first", "last", "final_round", "editorial",
                                              "attempt", "characters", "limit", "records"},
    ("describe", "TEXT_SOURCE_REVIEW_COMPLETE"): {"unreviewed_passages", "unreviewed_bytes", "withheld_chapters",
                                                  "withheld_overview", "withheld_outcomes", "withheld_fields"},
    # The editorial form adds its candidate counts; every level asks with `facts_offered`.
    ("describe", "TEXT_SYNTHESIS_VALIDATED"): {"editorial", "chapters_candidates", "overview_candidates",
                                               "outcomes_candidates", "reviewed_outcomes_candidates",
                                               "concept_support_candidates"},
}
# Keys that depend on the content of the window: an emission may lack them, and the full-set emission need not carry them.
CONTENT = {
    ("describe", "SECTION_WINDOW_VALIDATED"): {"mentions", "time_cues", "passages", "signals"},
    ("describe", "TEXT_SOURCE_REVIEW_REJECTED"): {"passage", "unreviewed_passages", "reviewed_bytes", "eligible_bytes"},
    ("describe", "TEXT_SYNTHESIS_REJECTED"): {"editorial", "characters", "limit", "records"},
    ("describe", "TEXT_SYNTHESIS_VALIDATED"): {"editorial", "chapters_candidates", "overview_candidates",
                                               "outcomes_candidates", "reviewed_outcomes_candidates",
                                               "concept_support_candidates"},
}
# Events that are also logged at another importance: a rejected synthesis answer asked again (`attempt=1`).
RETRIED = {("describe", "TEXT_SYNTHESIS_REJECTED"): (8,)}
IDENTIFIERS = {"item_id": "i" * 8, "sha256": "b" * 64, "epoch": 1, "unit": "u" * 8}
# The value forms the host's decoder admits, by key (identifiers, digests, codes; the rest are counters).
OPERATION = r"[a-f0-9]{32}|[a-f0-9]{8}(-[a-f0-9]{4}){3}-[a-f0-9]{12}"
FORMS = {
    **dict.fromkeys(("operation", "item_id", "unit", "queued_operation"), OPERATION),
    **dict.fromkeys(("sha256", "note_sha256", "base_note_sha256", "unmarked_body_sha256"), r"[a-f0-9]{64}"),
    **dict.fromkeys(("step", "reason", "phase", "check", "field", "rule", "child_end", "transport_error", "cause", "block_type", "route"), r"[A-Za-z][A-Za-z0-9_]{0,29}"),
}


def keys_of(details):
    return [key for key, _ in re.findall(r"(\w+)=(\S*)", details)]


def parse(line):
    match = ENVELOPE.fullmatch(line)
    assert match, line
    return (match[3], match[4]), (int(match[2]), keys_of(match[5]))


def sample_lines():
    return dict(parse(line) for line in SAMPLE.read_text(encoding="utf-8").splitlines())


def test_the_sample_has_one_line_per_event_in_the_host_envelope_with_invented_values():
    lines = SAMPLE.read_text(encoding="utf-8").splitlines()
    assert [parse(line)[0] for line in lines] == list(EVENTS)
    assert "guide_version=3" in lines[1]
    assert all(f"{key}=" in lines[2] for key in ("clipped_ends", "dropped_after_end", "alignments_dropped"))
    assert all("step=describe" in lines[n] for n in (4, 6, 7)) and "step=full" in lines[5]
    for line in lines:
        for key, value in re.findall(r"(\w+)=(\S*)", ENVELOPE.fullmatch(line)[5]):
            assert re.fullmatch(FORMS.get(key, r"\d{1,15}"), value), (key, value)


def keys_emitted(caplog):
    emitted = {}
    for record in caplog.records:
        match = ENVELOPE.fullmatch("2026-01-01 00:00:00,000 " + record.getMessage())
        # The request lines of the other phases (synthesis, review) carry their own keys; the sample is the discovery one.
        discovery_only = match and match[4] in {
            "SECTION_MODEL_REQUEST", "SECTION_MODEL_RETURNED", "SECTION_MODEL_RETRY", "SECTION_MODEL_FAILED"}
        # `SECTION_WINDOW_VALIDATED` has one form for fragments and another for a PDF's sections.
        fragments_only = match and match[4] == "SECTION_WINDOW_VALIDATED"
        if (match and (match[3], match[4]) in EVENTS and (not discovery_only or "phase=discovery" in match[5])
                and (not fragments_only or "total_fragments=" in match[5])):
            if (match[3], match[4]) in RETRIED and int(match[2]) in RETRIED[(match[3], match[4])]:
                # Importance 8 is for the first rejected answer of a synthesis request only (SPEC-065); the
                # `section_map_limit` forms stay at importance 4.
                assert "attempt=1 " in match[5] + " " and "reason=section_map_invalid" in match[5], match[5]
            emitted.setdefault((match[3], match[4]), []).append((int(match[2]), set(keys_of(match[5]))))
    return emitted


def test_the_keys_the_code_emits_are_exactly_the_keys_of_the_sample(monkeypatch, caplog, tmp_path):
    segments, plan, final = CASES["brief_typed"]

    def emit(importance, block, **facts):  # the Door's own trace call for a description unit
        door._trace(importance, "describe", block, "0" * 32, **IDENTIFIERS, **facts)

    def emit_convert(importance, block, **facts):  # and for a conversion unit
        door._trace(importance, "convert", block, "0" * 32, **IDENTIFIERS, **facts)

    fake = Model("brief_typed")
    monkeypatch.setattr(guide._Dispatch, "ask", lambda self, system, user, schema, timeout, **_:
                        fake.ask(system, user, schema, timeout))
    with caplog.at_level(logging.INFO, logger=door.logger.name):
        state, reason, _, _, _ = run(monkeypatch, segments, plan, final, duration_ms=DURATION, emit=emit)
        converted = convert(monkeypatch, 20, lambda call, seconds: [[100, 300, " Hello", []]], emit=emit_convert)
        # A describe-only reprocess through the real door: accepted (QUEUED), refused, and its reuse event.
        instance, digest, _ = seed(tmp_path / "one")
        with running_door(instance, digest) as service:
            settle(service, digest)
            service.again(digest, 30, "again", step="describe")
            service.roles = ModelRoles()
            with pytest.raises(DoorError):
                service.again(digest, 0, "refused", step="describe")
        # A description whose window is rejected twice, then split: a part answered at its second attempt,
        # and a part whose second answer is rejected again (the description fails there).
        # The first also loses one dispatch to the transport and omits one ungrounded concept.
        for script, expected in ((["bad", "bad", "bad", "drop", "weak", "ok"], ("done", "described")),
                                 (["bad", "bad", "ok", "bad", "bad"], ("failed", "section_map_invalid"))):
            with monkeypatch.context() as patch:
                script_discovery(patch, script)
                recovered = run(patch, segments, [(0, [0, 1, 2]), (3, [3, 4, 5])], final,
                                duration_ms=DURATION, emit=emit)[:2]
            assert recovered == expected
        # The same recovery over a PDF's sections: an ungrounded claim is omitted from a part's second answer.
        replies = iter(["bad", "bad", "bad", "claim", "ok"])

        def discover(candidates, number=None, note="", **tags):
            step = next(replies)
            claim = {"subject": "a", "relation": "b", "object": "c", "attribution": "d", "quote": "Not in the source."}
            return [{"start": 1, "title": "" if step == "bad" else "Title", "summary": "Summary",
                     "keywords": [candidates[0][1].split()[0].strip(".")], "credits": [],
                     "claims": [claim] if step == "claim" else []}]

        body = "Alpha one.\n\nBeta two.\n\nGamma three.\n\nDelta four.\n"
        build_section_map(body, [{"start_byte": 0, "end_byte": len(body.encode()), "page": 1, "eligible": True}],
                          discover, emit, recover=True, models=SimpleNamespace(calls=0))
        # A description of an invented long chat, a window of it split at a line candidate, and a text with an
        # over-long line, which cannot be cut. `block` is a key of these events, so the stand-in emits them whole.
        def emit_whole(importance, block, /, **facts):
            facts = {**IDENTIFIERS, **facts}
            door.logger.info("[IMP:%d][describe][%s] operation=%s %s", importance, block, "0" * 32,
                             " ".join(f"{key}={value}" for key, value in facts.items()))

        chat = line_text_fixtures.chat(random.Random(7))
        span = lambda text: [{"start_byte": 0, "end_byte": len(text.encode()), "eligible": True}]  # noqa: E731
        build_fragments(chat, span(chat), Scripted(bad=(3, 4)), emit_whole)
        blob = line_text_fixtures.long_line(random.Random(7))
        with pytest.raises(SectionMapError):
            build_fragments(blob, span(blob), Scripted(), emit_whole)
        # The text writer's two publication events, from a tiny invented text.
        from test_text_guide import _fixture, _simple
        from memory_os.text_guide import publish_text
        text = "A short invented note."
        spans, fragments, evidence = _fixture(text)
        publish_text(text, spans, fragments, {}, _simple(evidence(text)), emit_whole)
        # A review batch with one new passage that is rejected twice: the passage stays unreviewed.
        def refuse_second_row(user):
            rows = [json.loads(line) for line in user.splitlines()]
            return {"chapters": "x"} if "r2" in {row["id"] for row in rows[1:-1]} else EMPTY_REVIEW

        with monkeypatch.context() as patch:
            reviewed = run(patch, segments, plan, final, refuse_second_row, duration_ms=DURATION, emit=emit)[:2]
        assert reviewed == ("done", "described")
        # A final synthesis answer of the wrong shape ends the description, and names its check.
        with monkeypatch.context() as patch:
            assert run(patch, segments, plan, lambda rows: {"chapters": "x"}, duration_ms=DURATION,
                       emit=emit)[:2] == ("failed", "section_map_invalid")
        # A describe request that joins a pending restart.
        instance, digest, _ = seed(tmp_path / "two")
        hold = Hold()
        with running_door(instance, digest, DoorHooks(pre_take=hold)) as service:
            settle(service, digest)
            service.again(digest, 0, "first")
            assert hold.entered.wait(5)
            service.again(digest, 0, "joined", step="describe")
            hold.released.set()
            settle(service, digest)
        # A describe-only restart that finds no base when the worker takes it.
        instance, digest, _ = seed(tmp_path / "three")
        hold = Hold()
        with running_door(instance, digest, DoorHooks(pre_take=hold)) as service:
            settle(service, digest)
            service.again(digest, 0, "dropped", step="describe")
            assert hold.entered.wait(5)
            service.store.db.execute("UPDATE items SET provenance = NULL")
            service.store.db.commit()
            hold.released.set()
            settle(service, digest)
    assert (state, reason) == ("done", "described") and isinstance(converted[0], tuple)
    emitted = keys_emitted(caplog)
    assert set(emitted) == set(EVENTS)
    expected = sample_lines()
    for event in EVENTS:
        importance, keys = expected[event]
        # Every time the event was emitted it carried exactly the sample's keys. A full request that is
        # queued carries no `step`, as before this slice: `QUEUED` is the one block that may lack it.
        allowed = [(importance, set(keys))] + ([(importance, set(keys) - {"step"})] if event[1] == "QUEUED" else [])
        optional = OPTIONAL.get(event, set())
        # A synthesis rejection that is asked again (`attempt=1`) is logged at importance 8 (SPEC-065).
        levels = {importance, *RETRIED.get(event, ())}
        assert all(seen in allowed or (seen[0] in levels and set(keys) - optional <= seen[1] <= set(keys))
                   for seen in emitted[event]), event
        # The emission that carries every key: all but the keys that depend on the window's content.
        exempt = CONTENT.get(event, set())
        assert any(seen[0] == importance and set(keys) - exempt <= seen[1] <= set(keys) for seen in emitted[event]), event
