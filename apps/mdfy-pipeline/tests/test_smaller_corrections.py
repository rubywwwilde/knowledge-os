"""The smaller corrections of SPEC-021, G: each ends in a stated outcome, not an exception.

A line or paragraph separator in a quote is the source's own text; a fact without an owner is counted; a PDF that
changes before publication fails its description; a request the transport cannot send is not a model answer;
the service says where the key goes."""

import hashlib
import json
import subprocess
import sys

import pytest

from header_fact_cases import fact, facts_object
from memory_os import door_steps, model_roles, model_transport, text_fragments
from memory_os.door import Door
from memory_os.model_roles import ModelError, ModelRoles, Role
from memory_os.section_evidence import _find_quote, text_fault
from memory_os.section_windows import SectionMapError
from memory_os.text_fragments import build_fragments
from test_door import Hold, make_source, running
from test_reader import SENTENCE, pdf
from test_text_fragments import Discovery, fragment


LS, PS = " ", " "


class FactDiscovery(Discovery):
    """A scripted window answer that also carries facts."""

    def __init__(self, fragments, facts):
        super().__init__(fragments)
        self.facts = facts

    def _ask(self, prompt, user, schema, **coverage):
        # Not `splitlines`: that would cut a request line at a separator inside the text.
        self.requests.append(([json.loads(line) for line in user.split("\n") if line], coverage))
        return {"fragments": self.fragments, "facts": facts_object(self.facts)}


def answer_with(quote):
    return fragment(
        1,
        claims=[{"subject": "Tide", "relation": "rises", "object": "daily", "attribution": "Observation",
                 "quote": quote}],
        concepts=[{"label": "Tides", "quote": quote}],
        mentions=[{"quote": quote}],
        passages=[{"quote": quote}],
        signals=[{"kind": "action", "statement": "Someone will check the tide.", "modality": "commitment",
                  "certainty": "explicit", "quotes": [quote], "attribution": [], "actor": [], "due": []}],
    )


def test_text_fault_accepts_separators_only_in_a_quote():
    assert text_fault(f"a{LS}b{PS}c", 20, quote=True) is None
    assert text_fault(f"a{LS}b", 20) == "control"
    assert text_fault(f"a{PS}b", 20) == "control"
    assert text_fault("a\u0007b", 20, quote=True) == "control"
    assert text_fault("a\x00b", 20, quote=True) == "control"


@pytest.mark.parametrize("source", [f"The tide a{LS}b rises.", "The tide a b rises.", f"The tide a{PS}b rises."])
def test_separator_quote_is_grounded_to_the_sources_own_text(source):
    quote = f"tide a{LS}b rises"
    runs = [(0, 0, None, source)]
    found = _find_quote(quote, runs)
    assert found is not None
    evidence = found[1]
    assert source.encode()[evidence["start_byte"]:evidence["end_byte"]].decode() == source[4:-1]


def test_separator_quote_is_not_found_in_a_source_without_its_words():
    assert _find_quote(f"tide a{LS}b rises", [(0, 0, None, "The tide c d rises.")]) is None


@pytest.mark.parametrize("native, kind", [
    (f"Intro.\n\nThe tide a{LS}b rises 5 m.\n", "same"),
    ("Intro.\n\nThe tide a b rises 5 m.\n", "whitespace"),
    ("Intro.\n\nThe tide c d rises 5 m.\n", "none"),
])
def test_window_answer_with_separators_is_accepted_at_the_first_attempt(native, kind):
    quote = f"tide a{LS}b rises"
    fact_quote = f"tide a{LS}b rises 5 m"
    model = FactDiscovery([answer_with(quote)], [fact("quantity", "The tide height", [fact_quote], amount="5 m")])
    fragments, _ = build_fragments(native, [{"start_byte": 0, "end_byte": len(native.encode()), "eligible": True}],
                                   model)
    # No retry and no split: the separator is not a fault of the answer, in any of the three sources.
    assert len(model.requests) == 1
    (_, body), = fragments.items()
    start = native.index("tide")
    own = lambda link, end: native.encode()[link["start_byte"]:link["end_byte"]].decode() == native[start:end]
    end_of_quote = native.index(" rises") + len(" rises")
    if kind == "none":
        # Claims, credits and facts: dropped and counted when their words are not in the source.
        assert not body.get("claims") and not body.get("facts")
    else:
        # Claims, credits and facts (`_find_quote`): a separator is whitespace; grounded to the source's own text.
        assert own(body["claims"][0]["evidence"], end_of_quote)
        (grounded,) = body["facts"]
        assert own(grounded["evidence"][0], native.index(" 5 m") + len(" 5 m"))
    # Mentions, concepts, passages and signals (`_exact_link`) need the same text, with the separator in place.
    kept = (len(body.get("mentions", ())), len(body.get("concepts", ())), len(body.get("passages", ())),
            len(body.get("signals", ())))
    assert kept == ((1, 1, 1, 1) if kind == "same" else (0, 0, 0, 0))
    if kind == "same":
        assert own(body["mentions"][0], end_of_quote)
        assert own(body["signals"][0]["evidence"][0], end_of_quote)


def test_a_quote_whose_words_are_not_in_the_source_is_dropped_and_the_rest_kept():
    native = "Intro.\n\nThe tide c d rises.\n"
    other = "The tide c d rises"
    quote = f"tide a{LS}b rises"
    model = FactDiscovery([fragment(1, passages=[{"quote": quote}, {"quote": other}])], [])
    fragments, _ = build_fragments(native, [{"start_byte": 0, "end_byte": len(native.encode()), "eligible": True}],
                                   model)
    assert len(model.requests) == 1
    (_, body), = fragments.items()
    assert len(body["passages"]) == 1


def test_another_control_character_still_rejects_the_answer():
    native = "Intro.\n\nThe tide a b rises.\n"
    model = Discovery([fragment(1, passages=[{"quote": "tide a\u0007b"}])])
    with pytest.raises(SectionMapError):
        build_fragments(native, [{"start_byte": 0, "end_byte": len(native.encode()), "eligible": True}], model)
    assert len(model.requests) > 1


def test_a_fact_whose_evidence_starts_before_the_first_owner_is_counted_not_raised(monkeypatch):
    native = "Intro line.\n\nThe tide rises 5 m.\n"
    monkeypatch.setattr(text_fragments, "_find_quote", lambda quote, runs: (
        None, {"quote": quote, "start_byte": -1, "end_byte": 3, "source": "native"}))
    model = FactDiscovery([fragment(1)], [fact("quantity", "The tide height", ["The tide rises 5 m"], amount="5 m")])
    events = []
    fragments, _ = text_fragments.build_fragments(
        native, [{"start_byte": 0, "end_byte": len(native.encode()), "eligible": True}], model,
        lambda importance, block, /, **facts: events.append((block, facts)))
    assert all("facts" not in body for body in fragments.values())
    omitted = [facts for block, facts in events if block == "FRAGMENT_EVIDENCE_OMITTED"]
    assert [(row["check"], row["count"]) for row in omitted] == [("fact_without_evidence", 1)]


def test_a_describe_only_restart_of_an_item_removed_meanwhile_is_dropped_base_unavailable(tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance)
    service.start()
    try:
        entry = door_restart(service, "00000000-0000-7000-8000-000000000000")
        with service.changed:
            service.restarts[entry.item_id] = entry
            service.queue.append(entry)
            service.changed.notify_all()
        deadline = 50
        while service.queue and deadline:
            service.stopping.wait(0.1)
            deadline -= 1
        assert not service.queue and entry.item_id not in service.restarts and not service.aborted
    finally:
        service.close()
    assert "[DROPPED]" in caplog.text and "reason=base_unavailable" in caplog.text


def door_restart(service, item_id):
    from memory_os.door import Restart
    return Restart(item_id, 0, "restart-operation", step="describe")


def test_a_pdf_changed_after_its_last_model_call_fails_its_description_and_keeps_the_base_note(
        monkeypatch, tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)

    class Text:
        page = None
        text = "fictional.text"

        def authorized_text_role(self, _digest):
            return self

        def ask(self, _system, user, schema, _timeout, **_):
            rows = [json.loads(line) for line in user.splitlines()]
            if "sections" in schema["properties"]:
                words = "".join(row["text"] for row in rows)
                return {"sections": [{"start": 1, "title": "Fictional", "summary": "A fictional item.",
                                      "keywords": [words.split()[0]], "credits": [], "claims": []}]}
            return {"doc_type": "note", "topic": "Fictional classifier---", "summary": "A fictional item.",
                    "tags": ["example"], "people": [], "organizations": [], "places": []}

    real = door_steps.enrich_note

    def enrich_then_change(*args, **kwargs):
        result = real(*args, **kwargs)
        source.write_bytes(pdf("Another fictional sentence."))
        return result

    monkeypatch.setattr(door_steps, "enrich_note", enrich_then_change)
    service = Door(instance, roles=Text())
    service.start()
    try:
        service.submit(str(source), 0, "submit")
        reply = service.get(digest, 10, "final")
        assert reply["final"]
        assert reply["stages"]["describe"]["state"] == "failed" and reply["stages"]["describe"]["reason"] == "source_changed"
        assert reply["note"] is not None and reply["stages"]["convert"]["state"] == "done"
        assert "enriched_by" not in reply["note"]["header"]
    finally:
        service.close()
    assert "[describe][SOURCE_CONFIRMED]" not in caplog.text
    assert "[DESCRIPTION_FAILED]" in caplog.text and "reason=source_changed" in caplog.text


def test_an_unchanged_pdf_confirms_its_source_before_publication(monkeypatch, tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    from test_door_models import TextRole
    service = Door(instance, roles=TextRole())
    service.start()
    try:
        service.submit(str(source), 0, "submit")
        reply = service.get(digest, 10, "final")
        assert reply["stages"]["describe"]["state"] == "done"
    finally:
        service.close()
    assert "[describe][SOURCE_CONFIRMED]" in caplog.text and "phase=final_identity" in caplog.text


# --- the transport -----------------------------------------------------------------------------

def run_transport(stdin):
    child = subprocess.run([sys.executable, "-I", "-S", model_transport.__file__], input=stdin.encode(),
                           capture_output=True, env={}, check=False, timeout=20)
    assert child.returncode == 0
    return json.loads(child.stdout)


@pytest.mark.parametrize("stdin", [
    "not json",
    json.dumps([1, 2]),
    json.dumps({"endpoint": "ftp://example.test/v1", "key": "", "timeout": 5, "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://", "key": "", "timeout": 5, "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "payload": {"model": "m"}}),
    json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "timeout": 5, "payload": {}}),
    json.dumps({"endpoint": "https://example.test/v1", "key": 5, "timeout": 5, "payload": {"model": "m"}}),
])
def test_a_request_the_transport_cannot_send_is_not_a_model_answer(stdin):
    assert run_transport(stdin) == {"error": "model_request_invalid"}


def test_a_refused_connection_is_still_an_unreachable_model_not_an_invalid_request():
    reply = run_transport(json.dumps({"endpoint": "http://127.0.0.1:1/v1", "key": "", "timeout": 5,
                                      "payload": {"model": "m", "messages": []}}))
    assert reply["error"] == "model_unreachable"


def test_a_description_with_an_unusable_endpoint_fails_after_exactly_one_call(monkeypatch, tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    calls = []
    real = model_roles.subprocess.run

    def counting(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(model_roles.subprocess, "run", counting)
    roles = ModelRoles(text_role=Role("fictional.text", "http://", ""))
    service = Door(instance, roles=roles)
    service.start()
    try:
        service.submit(str(source), 0, "submit")
        reply = service.get(digest, 10, "final")
        assert reply["final"] and reply["stages"]["describe"]["reason"] == "model_request_invalid"
        assert reply["note"] is not None
    finally:
        service.close()
    assert len(calls) == 1


# --- where the key goes ------------------------------------------------------------------------

@pytest.mark.parametrize("endpoint, recipient, key_sent", [
    ("https://api.openai.com/v1", "openai", True),
    ("http://127.0.0.1:9/v1", "loopback", False),
    ("https://models.example.test/v1", "other", True),
])
def test_each_configured_role_says_where_its_requests_go(tmp_path, caplog, endpoint, recipient, key_sent):
    caplog.set_level("INFO")
    secret = "sk-fictional-secret-key"
    roles = ModelRoles.from_env({"OPENAI_API_KEY": secret, "MEMORY_OS_TEXT_MODEL": "fictional.text",
                                 "MEMORY_OS_TEXT_ENDPOINT": endpoint, "MEMORY_OS_RESTRICT_MODEL_ACCESS": "0"})
    assert list(roles.configured()) == [("text", recipient, key_sent)]
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance, roles=roles)
    service.start()
    service.close()
    configured = [r.getMessage() for r in caplog.records if "[MODEL_ROLE_CONFIGURED]" in r.getMessage()]
    assert len(configured) == 1
    assert f"role=text recipient={recipient} key_sent={key_sent}" in configured[0]
    assert secret not in caplog.text and "example.test" not in configured[0] and "127.0.0.1" not in configured[0]


def test_no_role_no_event(tmp_path, caplog):
    caplog.set_level("INFO")
    instance = tmp_path / "instance"
    instance.mkdir()
    service = Door(instance)
    service.start()
    service.close()
    assert "MODEL_ROLE_CONFIGURED" not in caplog.text
