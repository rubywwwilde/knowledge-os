"""The caller-selected `describe` request of the shared picture reading (SPEC-013, AC-9)."""

import json
import re
from hashlib import sha256
from pathlib import Path

import pytest

from memory_os import model_roles
from memory_os.model_roles import DESCRIBE_PROMPT, ModelError, ModelRoles, Role
from memory_os.visual_evidence import DESCRIBE_SCHEMA, read_describe, validate_describe_shape

DESCRIBE_SCHEMA_SHA = "affe447a5b9c11011bee138f3ae68ac1c295570869e21c8d0cb90fa76472c2f7"
DESCRIBE_PROMPT_SHA = json.loads((Path(__file__).parent / "fixtures" / "picture_pins.json").read_text())["describe"]
SENTENCE = (" Write descriptions, claims and summaries in Russian. "
            "Transcribe legible text exactly as written, in its own language.")
SCAN = {"text": "  Box A\r\nBox B \r", "claims": [], "credits": []}
GOOD = {"kind": "diagram", "summary": "Two boxes.", "prose": "", "nodes": [
    {"id": "a", "label": "Box A", "group": ""}, {"id": "b", "label": "Box B", "group": ""}],
    "edges": [{"from": "a", "to": "b", "label": "", "direction": "forward"}], "callouts": [],
    "chart": {"unit": "", "categories": [], "series": []}}


def digest(value):
    return sha256(value.encode()).hexdigest()


class Stub:
    """A page role that records each request and answers from a script."""

    def __init__(self, monkeypatch, *answers):
        self.requests, self.answers = [], list(answers)
        monkeypatch.setattr(Role, "ask", lambda role, system, user, schema, timeout:
                            self.requests.append((system, user, schema)) or self.answers.pop(0))


def roles(**keywords):
    return ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""), **keywords)


def test_describe_prompt_and_schema_are_pinned():
    schema = json.dumps(DESCRIBE_SCHEMA, sort_keys=True, separators=(",", ":"))
    assert (digest(DESCRIBE_PROMPT), digest(schema)) == (DESCRIBE_PROMPT_SHA, DESCRIBE_SCHEMA_SHA)


def test_describe_attaches_the_readers_own_normalized_scan_text(monkeypatch):
    stub = Stub(monkeypatch, SCAN, GOOD)
    read = roles().page_reader("x")
    read(1, b"png", "scan")
    assert read(1, b"png", "describe") == GOOD
    system, user, schema = stub.requests[1]
    assert system == stub.requests[0][0] and schema is DESCRIBE_SCHEMA
    assert [part["type"] for part in user] == ["text", "image_url", "text"]
    assert user[0]["text"] == DESCRIBE_PROMPT
    assert user[2]["text"] == "Box A\nBox B" and read.transcription_digest(1) == digest("Box A\nBox B")


def test_withheld_absent_other_ordinal_and_mixed_give_no_data_part(monkeypatch):
    stub = Stub(monkeypatch, SCAN, GOOD, GOOD, GOOD, {"text": "mixed text", "claims": [], "credits": []}, GOOD)
    read = roles().page_reader("x")
    read(1, b"png", "scan")
    read(1, b"png", "describe", use_transcription=False)
    read(2, b"png", "describe")            # no earlier scan for ordinal 2
    read(1, b"png", "describe", use_transcription="yes")  # only True attaches
    read(3, b"png", "mixed")
    read(3, b"png", "describe")            # a mixed answer is never a transcription
    assert [len(request[1]) for request in stub.requests[1:4]] == [2, 2, 2] and len(stub.requests[5][1]) == 2
    assert read.transcription_digest(1, False) == read.transcription_digest(2) == read.transcription_digest(3) == ""


def test_an_invalid_later_scan_keeps_the_earlier_accepted_text(monkeypatch):
    Stub(monkeypatch, SCAN, {"text": "x"}, GOOD)
    read = roles().page_reader("x")
    read(1, b"png", "scan")
    with pytest.raises(ModelError, match="model_answer_invalid"):
        read(1, b"png", "scan")
    assert read.transcription_digest(1) == digest("Box A\nBox B")


def test_two_readers_do_not_share_a_transcription(monkeypatch):
    Stub(monkeypatch, SCAN)
    first = roles().page_reader("x")
    first(1, b"png", "scan")
    assert roles().page_reader("x").transcription_digest(1) == ""


def test_language_sentence_ends_the_prompt_part_and_data_part_is_untouched(monkeypatch):
    stub = Stub(monkeypatch, SCAN, GOOD)
    read = roles().page_reader("x")
    read(1, b"png", "scan")
    read(1, b"png", "describe", language="ru")
    user = stub.requests[1][1]
    assert user[0]["text"] == DESCRIBE_PROMPT + SENTENCE and user[2]["text"] == "Box A\nBox B"


@pytest.mark.parametrize("answer", [
    {k: v for k, v in GOOD.items() if k != "chart"},                               # a key missing
    {**GOOD, "summary": "tab\x00bell"},                                            # a control character
    {**GOOD, "kind": "photo"},                                                     # outside the closed list
    {**GOOD, "extra": 1},
    {**GOOD, "nodes": [{"id": "a", "label": "x\u2028y", "group": ""}]},  # a Zl character, written as an escape
    {**GOOD, "edges": [{"from": "a", "to": "b", "label": "", "direction": "up"}]},
    {**GOOD, "callouts": [{"number": "1", "name": "n", "drawn": "yes"}]},
    {**GOOD, "chart": {"unit": "", "categories": [], "series": [{"name": "s"}]}},
    {**GOOD, "summary": "x" * 301},
    {**GOOD, "nodes": [{"id": "a", "label": "x", "group": ""}] * 65},
])
def test_a_shape_invalid_answer_is_refused_without_a_fallback(monkeypatch, answer):
    stub = Stub(monkeypatch, answer)
    with pytest.raises(ModelError, match="model_answer_invalid"):
        roles().page_reader("x")(1, b"png", "describe")
    assert len(stub.requests) == 1


def test_every_schema_limit_holds_at_its_boundary():
    """The validator reads its limits from DESCRIBE_SCHEMA; probe the ones a model could exceed."""
    def with_(**changes):
        return {**GOOD, **changes}
    ok = [with_(summary="x" * 300), with_(prose="x" * 4000),
          with_(nodes=[{"id": "x" * 32, "label": "x" * 200, "group": "x" * 200}] * 64),
          with_(edges=[{"from": "x" * 32, "to": "x" * 32, "label": "x" * 120, "direction": "both"}] * 128),
          with_(callouts=[{"number": "x" * 8, "name": "x" * 200, "drawn": False}] * 200),
          with_(chart={"unit": "x" * 40, "categories": ["x" * 120] * 64,
                       "series": [{"name": "x" * 120, "values": ["x" * 40] * 64}] * 8})]
    for answer in ok:
        validate_describe_shape(answer)
    bad = [with_(summary="x" * 301), with_(prose="x" * 4001),
           with_(nodes=[{"id": "x" * 33, "label": "", "group": ""}]),
           with_(edges=[{"from": "", "to": "", "label": "x" * 121, "direction": "none"}]),
           with_(callouts=[{"number": "x" * 9, "name": "", "drawn": True}] ),
           with_(callouts=[{"number": "1", "name": "", "drawn": True}] * 201),
           with_(chart={"unit": "x" * 41, "categories": [], "series": []}),
           with_(chart={"unit": "", "categories": ["x" * 121], "series": []}),
           with_(chart={"unit": "", "categories": [], "series": [{"name": "", "values": ["x" * 41]}]}),
           with_(chart={"unit": "", "categories": [], "series": [{"name": "", "values": []}] * 9})]
    for answer in bad:
        with pytest.raises(ValueError):
            validate_describe_shape(answer)


def test_prose_may_hold_line_breaks_and_empty_content_is_valid():
    validate_describe_shape({**GOOD, "prose": "one\ntwo\tthree", "nodes": [], "edges": []})
    with pytest.raises(ValueError):
        validate_describe_shape({**GOOD, "summary": "one\ntwo"})


def test_an_unlisted_ordinal_is_refused_by_unit_before_any_request(monkeypatch):
    stub = Stub(monkeypatch)
    restricted = roles(allowed_digest="x", allowed_pages=frozenset({1}), allowed_model="fixture")
    picture, page = restricted.page_reader("x", unit="picture"), restricted.page_reader("x")
    for mode in ("scan", "mixed", "describe"):
        with pytest.raises(ModelError, match="^visual_unit_not_authorized$"):
            picture(2, b"png", mode)
        with pytest.raises(ModelError, match="^page_not_authorized$"):
            page(2, b"png", mode)
    assert stub.requests == []


def test_describe_calls_count_against_the_same_budget(monkeypatch):
    monkeypatch.setattr(model_roles, "PAGE_CALLS", 2)
    stub = Stub(monkeypatch, SCAN, GOOD)
    read = roles().page_reader("x")
    read(1, b"png", "scan")
    read(1, b"png", "describe")
    with pytest.raises(ModelError, match="model_budget"):
        read(1, b"png", "describe")
    assert len(stub.requests) == 2


def test_a_boolean_or_unknown_mode_is_refused_before_any_request(monkeypatch):
    stub = Stub(monkeypatch)
    read = roles().page_reader("x")
    for mode in (True, False, "Scan", "describe ", None):
        with pytest.raises(ModelError, match="invalid_mode"):
            read(1, b"png", mode)
    assert stub.requests == []


def test_read_describe_traces_start_and_accept_with_codes_only(monkeypatch):
    Stub(monkeypatch, GOOD, SCAN, GOOD, GOOD)
    events = []
    read = roles().page_reader("x")
    note = lambda importance, block, **details: events.append((importance, block, details))
    read_describe(read, 4, b"png", note, language="en")                      # no scan yet: absent
    read(4, b"png", "scan")
    read_describe(read, 4, b"png", note)                                     # attached
    read_describe(read, 4, b"png", note, use_transcription=False)           # withheld
    assert [e[2]["transcription"] for e in events if e[1] == "PAGE_MODEL_STARTED"] == ["absent", "attached", "withheld"]
    assert events[0] == (8, "PAGE_MODEL_STARTED", {"function": "read_describe", "picture": 4, "mode": "describe",
                                                   "transcription": "absent", "language": "en"})
    assert events[1] == (9, "PAGE_MODEL_ACCEPTED", {"function": "read_describe", "picture": 4, "mode": "describe",
                                                    "kind": "diagram"})


def test_read_describe_logs_a_refusal_once_and_raises(monkeypatch):
    Stub(monkeypatch, {"kind": "x"})
    events = []
    with pytest.raises(ModelError):
        read_describe(roles().page_reader("x"), 1, b"png", lambda i, b, **d: events.append((i, b, d)))
    assert [e[1] for e in events] == ["PAGE_MODEL_STARTED", "PAGE_MODEL_REFUSED"]
    assert events[1][2]["reason"] == "model_answer_invalid" and events[1][2]["error_class"] == "ModelError"
    assert "child_end" not in events[1][2]


def test_read_describe_logs_transport_codes_and_a_fixed_code_for_a_malformed_reason():
    def read(*args, **keywords):
        error = ModelError("Bad Reason: with text")
        error.child_end, error.transport_error = "exit_ok", "refused"
        raise error
    read.default_language, read.transcription_digest = None, lambda ordinal: ""
    events = []
    with pytest.raises(ModelError):
        read_describe(read, 1, b"p", lambda i, b, **d: events.append((b, d)))
    assert events[1][1] == {"function": "read_describe", "picture": 1, "mode": "describe", "reason": "model_error",
                            "error_class": "ModelError", "child_end": "exit_ok", "transport_error": "refused"}


def test_read_describe_names_the_class_of_an_unexpected_exception_and_reraises():
    def read(*args, **keywords):
        raise KeyError("boom")
    read.default_language, read.transcription_digest = None, lambda ordinal: ""
    events = []
    with pytest.raises(KeyError):
        read_describe(read, 1, b"p", lambda i, b, **d: events.append((b, d)))
    assert events[1][1]["reason"] == "model_error" and events[1][1]["error_class"] == "KeyError"
    events = [e[0] for e in events]
    assert events == ["PAGE_MODEL_STARTED", "PAGE_MODEL_REFUSED"]


def test_trace_keys_equal_every_line_of_the_picture_sample(monkeypatch):
    """The caller's wrapper adds operation_id, sha256 and reader. `language`, `child_end` and `transport_error`
    are optional in the sample."""
    from pathlib import Path
    sample = (Path(__file__).parent / "fixtures" / "trace_samples" / "picture.txt").read_text().splitlines()
    wanted = {line.split("][")[2].split("]")[0]: set(re.findall(r"(\w+)=\S*", line.split("] ", 1)[1]))
              for line in sample}
    assert list(wanted) == ["PAGE_MODEL_STARTED", "PAGE_MODEL_ACCEPTED", "PAGE_MODEL_REFUSED"]
    envelope = {"operation_id", "sha256", "reader"}
    seen = {}

    def note(importance, block, **details):
        seen.setdefault(block, []).append(set(details) - {"function"} | envelope)
    for language in ("ru", None):
        Stub(monkeypatch, GOOD)
        read_describe(roles().page_reader("x"), 2, b"p", note, language=language)
        assert seen["PAGE_MODEL_STARTED"][-1] == wanted["PAGE_MODEL_STARTED"] - ({"language"} if language is None else set())
    assert seen["PAGE_MODEL_ACCEPTED"][-1] == wanted["PAGE_MODEL_ACCEPTED"]

    def failing(*args, **keywords):
        error = ModelError("model_unreachable")
        error.child_end, error.transport_error = "exit_ok", "refused"
        raise error
    failing.default_language, failing.transcription_digest = None, lambda ordinal: ""
    with pytest.raises(ModelError):
        read_describe(failing, 2, b"p", note)
    assert seen["PAGE_MODEL_REFUSED"][-1] == wanted["PAGE_MODEL_REFUSED"]
    Stub(monkeypatch, {"kind": "x"})
    with pytest.raises(ModelError):
        read_describe(roles().page_reader("x"), 2, b"p", note)
    assert seen["PAGE_MODEL_REFUSED"][-1] == wanted["PAGE_MODEL_REFUSED"] - {"child_end", "transport_error"}


def test_an_unsupported_schema_type_is_refused_not_read_as_an_object():
    from memory_os.visual_evidence import _conforms
    for kind in ("integer", "number", "null", "anyOf"):
        with pytest.raises(ValueError, match="unsupported_schema_type"):
            _conforms({}, {"type": kind})
