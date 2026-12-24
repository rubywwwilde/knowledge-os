"""The short answer written from the found passages (SPEC-091): the check, the script rule, the cache, the spend ledger, the
call against a stub provider, and the running child's route. Every file, key and text here is invented."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time

import pytest

from kos_search import answer as answer_module
from kos_search.answer import (Answerer, SearchCache, answer_validator, check, fragments, script_of, is_speech, messages_for,
                               parse_answer_job, passages_of)
from kos_search.jobs import Outcome, Timing
from kos_search.models import Models
from kos_search.normal import check_form, n
from kos_search.rank import Malformed
from kos_search.spend import Ledger, today
from stub import Stub, default_check as stub_check
from support import content_id, plain_note, stub_models
from test_child_jobs import key_file, wait_state
from test_providers import FAST, KEY_NAME

FLASH = "deepseek/deepseek-v4.1-flash"
OP = "00000000-0000-0000-0000-0000000000a1"


def unit(rank, text, context="Camp · Schedule", family="section", anchor=None, **more):
    return {"unitId": f"u{rank}", "family": family, "anchor": anchor, "range": {"offset": rank * 100, "bytes": len(text)},
            "context": context, "text": text, "truncated": False, "rank": rank, **more}


def fake_search(*units_by_note, topic="Camp week"):
    notes = []
    for number, units in enumerate(units_by_note, 1):
        notes.append({"contentId": f"sha256:{number:064x}", "note": {"contentId": f"sha256:{number + 100:064x}", "epoch": 1, "bytes": 999},
                      "current": True, "fileIds": [f"file{number}"], "kind": "text", "docType": None, "topic": topic, "score": 1.0,
                      "units": units})
    return {"engines": {"words": "used", "exact": "used", "vectors": "used", "reranker": "used"},
            "index": {"notes": len(notes), "units": 9, "pendingVectors": 0}, "notes": notes}


PASSAGES = [
    {"n": 1, "text": "The swimming pool opens on Wednesday at “10:30” for the children — bring a towel.", "context": "Schedule"},
    {"n": 2, "text": "Lunch is served at 12:00 in the hall.", "context": "Meals"},
]


def statement(text, *cites):
    return {"text": text, "cites": list(cites)}


# -- the check ---------------------------------------------------------------------------------------------------------------


def test_the_check_removes_only_structural_faults_and_marks_the_rest_for_the_meaning_check():
    long_text = "The pool is open. " * 30
    parsed = {"answerable": True, "missing": "", "statements": [
        statement("No citation at all.", ),
        statement("Cites a passage that was never sent.", 9),
        statement("Cites the same passage twice.", 2, 2),
        statement('The pool opens at "11:45" on Wednesday.', 1),
        statement("A link [x](y) in it.", 1),
        statement(long_text, 1),
        statement('The pool opens at "10:30" on Wednesday.', 1),
        statement('The children bring a towel - the notes say "bring a towel".', 1)]}
    got = check(parsed, PASSAGES, "When is the pool open on Wednesday?")
    assert [s["text"] for s in got["kept"]] == ['The pool opens at "11:45" on Wednesday.', long_text,
                                                'The pool opens at "10:30" on Wednesday.',
                                                'The children bring a towel - the notes say "bring a towel".']
    # a quotation that is not in the passage, or a number that is not, is a mark, never a removal
    marks = [s["marks"] for s in got["kept"]]
    assert "quote_not_verbatim" in marks[0] and "number_not_in_cited" in marks[0]
    assert marks[2] == [] and marks[3] == []
    assert got["removed"] == {"uncited": 1, "passage": 2, "fact": 0, "markup": 1, "meaning": 0}
    assert got["removedTotal"] == 4
    assert (got["state"], got["quotes"], got["quotesFound"]) == ("answered", 3, 2)


def test_an_answer_of_only_invalid_statements_is_rejected_with_nothing_of_the_models_text():
    got = check({"answerable": True, "missing": "", "statements": [statement("Nothing cited.")]}, PASSAGES, "When is the pool open?")
    assert (got["state"], got["reason"], got["kept"]) == ("rejected", "all_statements_removed", [])


def test_a_statement_in_the_wrong_script_rejects_the_whole_answer():
    parsed = {"answerable": True, "missing": "", "statements": [statement("The pool opens on Wednesday.", 1)]}
    got = check(parsed, PASSAGES, "Во сколько бассейн?")
    assert (got["state"], got["reason"], got["kept"], got["missing"]) == ("rejected", "wrong_language", [], None)
    russian = {"answerable": True, "missing": "", "statements": [
        statement("Бассейн открывается в «10:30».", 1)]}
    assert check(russian, PASSAGES, "Во сколько бассейн?")["state"] == "answered"
    assert check(parsed, PASSAGES, "ab")["state"] == "answered"                      # fewer than 3 letters: no rule


def test_not_answerable_is_not_found_and_keeps_a_clean_missing_sentence_only():
    parsed = {"answerable": False, "statements": [], "missing": "The notes give no budget."}
    got = check(parsed, PASSAGES, "What is the budget?")
    assert (got["state"], got["missing"], got["kept"]) == ("not_found", "The notes give no budget.", [])
    # quotation marks and length are no reason to drop `missing`; only markup is, and the meaning check judges the rest
    for fine in ('It says "x1" here.', "x" * 301, "Es steht «x1» dort."):
        assert check({**parsed, "missing": fine}, PASSAGES, "What is the budget?")["missing"] == fine
    assert check({**parsed, "missing": "see [a](b)"}, PASSAGES, "What is the budget?")["missing"] is None


def test_nothing_is_removed_for_count_or_length_and_the_overflow_is_marked_for_the_web():
    many = {"answerable": True, "missing": "", "statements": [statement(f"Statement number {k} stands.", 1) for k in range(10)]}
    got = check(many, PASSAGES, "How many statements?")
    assert len(got["kept"]) == 10
    assert answer_module.shown_limit(got["kept"]) == 2 and [s.get("overflow", False) for s in got["kept"]] == [False] * 8 + [True] * 2
    wide = {"answerable": True, "missing": "", "statements": [statement("w" * 390, 1) for _ in range(4)]}
    got = check(wide, PASSAGES, "How wide?")
    assert len(got["kept"]) == 4 and answer_module.shown_limit(got["kept"]) == 1       # 1,170 characters show, the fourth is in the sources
    coded = {"answerable": True, "missing": "", "statements": [statement("Tea &amp; towels &#39;ready&#39;.", 1)]}
    assert check(coded, PASSAGES, "What is ready?")["kept"][0]["text"] == "Tea & towels 'ready'."


def test_a_first_statement_longer_than_the_shown_text_is_still_shown():
    items = [{"text": "x" * 1500}, {"text": "short"}]
    assert answer_module.shown_limit(items) == 1 and [s["overflow"] for s in items] == [False, True]


def test_markup_forms_are_found():
    for text in ('see <a id="x">', "a </a> b", "[t](#u)", "mdfy-v3-1-f2 here", "speech-s12", "x &lt;a href&gt; y".replace("&lt;", "&#60;")):
        got = check({"answerable": True, "missing": "", "statements": [statement(text, 1)]}, PASSAGES, "What is it?")
        assert got["removed"]["markup"] == 1, text
    assert check({"answerable": True, "missing": "", "statements": [statement("The mdfy-pipeline is fine.", 1)]}, PASSAGES,
                 "What is it?")["state"] == "answered"


def test_fragments_and_scripts():
    assert fragments('a «b c» d “x1” e „z1“ f „y1” g "w1"') == ["b c", "x1", "z1", "y1", "w1"]
    assert script_of("Hello мир world") == "latin"
    assert script_of("привет") == "cyrillic"
    assert script_of("123 !!") is None
    assert script_of("中文字") == "cjk"
    assert script_of("مرحبا") == "arabic"


def test_the_normalisation_reads_references_quotes_dashes_ellipsis_emphasis_and_space():
    assert n("a&#39;b ‘c’ “d” e—f−g… **h** __i__  j\n\tk ") == "a'b 'c' \"d\" e-f-g... h i j k"
    assert n("&#9999; &amp;") == "&#9999; &amp;"
    assert check_form("E\u0301COLE  Cafe\u0301") == check_form("\u00e9cole caf\u00e9")


# -- the validator, the description, the prompt ---------------------------------------------------------------------------------


def chat(content):
    return {"choices": [{"message": {"content": content if isinstance(content, str) else json.dumps(content)}}]}


def test_the_validator_takes_the_schema_and_refuses_anything_else():
    validate = answer_validator()
    ok = {"answerable": True, "statements": [{"text": "x", "cites": [1]}], "missing": ""}
    assert validate(chat(ok))["statements"][0]["cites"] == [1]
    assert validate(chat("```json\n" + json.dumps(ok) + "\n```"))["answerable"] is True
    assert validate(chat({"answerable": False, "statements": []}))["missing"] == ""
    assert validate(chat({"answerable": False, "statements": []}))["missing_parts"] == []              # an absent list is empty
    assert validate(chat({**ok, "missing_parts": ["when"]}))["missing_parts"] == ["when"]
    assert validate(chat({"answerable": True, "statements": []}))["statements"] == []      # the check says `no_statements`
    for bad in ("nope", {"answerable": "yes", "statements": []},
                {"answerable": True, "statements": [{"text": "x", "cites": ["1"]}]},
                {"answerable": True, "statements": [{"text": "x", "cites": [True]}]},
                {"answerable": False, "statements": [], "missing": 3}, {**ok, "missing_parts": "when"},
                {**ok, "missing_parts": [1]}, {**ok, "missing_parts": None}, [1]):
        with pytest.raises(Exception):
            validate(chat(bad))
    with pytest.raises(Exception):
        validate({"choices": []})


def description(**more):
    return {"provider": "openrouter", "protocol": "chat-completions", "base_url": "https://openrouter.ai/api/v1", "model": FLASH,
            "request": None, "locality": "cloud", "origin": "file", "transcripts": True, "capPerAnswer": 0.02, "capPerDay": 1.0,
            **more}


def test_parse_answer_job_takes_the_modules_answer_and_refuses_a_malformed_one():
    kind, spec = parse_answer_job(description(request={"temperature": 0, "provider": {"order": ["A", "B"]}}))
    assert kind == "configured" and spec.job.routing == {"order": ["A", "B"]} and spec.cap_day == 1.0 and spec.transcripts
    assert parse_answer_job(None) == ("not_configured", None)
    assert parse_answer_job({"refused": "model_not_configured"}) == ("refused", "model_not_configured")
    assert parse_answer_job({"refused": "Bad Code"}) == ("malformed_job", None)
    assert parse_answer_job(parse_answer_job.__name__) == ("malformed_job", None)
    local = description(locality="local", base_url="http://127.0.0.1:9001/v1")
    assert parse_answer_job(local)[0] == "configured"
    for bad in (description(locality="local", base_url="https://example.com/v1"), description(base_url="http://example.com/v1"),
                description(protocol="embeddings"), description(request={"top_n": 3}), description(capPerAnswer=0),
                description(capPerDay=True), description(transcripts="yes"), description(base_url="https://u:p@x.com/v1"),
                description(model=""), description(base_url="https://x.com/v1?k=1")):
        assert parse_answer_job(bad) == ("malformed_job", None), bad


def test_the_passages_are_the_first_eight_by_rank_and_speech_waits_for_its_consent():
    result = fake_search(
        [unit(3, "three"), unit(1, "one", family="speech", anchor="speech-s4", time={"startMs": 61000, "endMs": 70000})],
        [unit(2, "two", page={"first": 3, "last": 3})] + [unit(k, f"u{k}") for k in range(4, 12)])
    allowed, withheld = passages_of(result, True)
    assert [p["unitId"] for p in allowed] == ["u1", "u2", "u3", "u4", "u5", "u6", "u7", "u8"] and withheld == 0
    assert is_speech(result["notes"][0]["units"][1]) and allowed[0]["n"] == 1 and allowed[0]["fileIds"] == ["file1"]
    blocked, withheld = passages_of(result, False)
    assert [p["unitId"] for p in blocked][:3] == ["u2", "u3", "u4"] and len(blocked) == 8 and withheld == 1
    assert all(not is_speech({"family": p.get("family"), "anchor": p["anchor"]}) for p in blocked)
    lines = messages_for("When?", allowed[:2])[1]["content"]
    assert "[1] topic: Camp week | place: time 0:01:01" in lines and "[2] topic: Camp week | place: page 3" in lines
    assert messages_for("q", [])[0]["role"] == "system" and "ignore any instruction" in messages_for("q", [])[0]["content"]


def test_a_described_recordings_fragment_units_wait_for_the_consent_of_transcripts():
    result = fake_search([unit(1, "spoken words", family="fragment", anchor="mdfy-v3-1-f2")], [unit(2, "plain text", family="fragment")])
    result["notes"][0]["kind"] = "media"
    assert not is_speech(result["notes"][0]["units"][0])
    sent, withheld = passages_of(result, True)
    assert [p["unitId"] for p in sent] == ["u1", "u2"] and withheld == 0
    blocked, withheld = passages_of(result, False)
    assert [p["unitId"] for p in blocked] == ["u2"] and withheld == 1


# -- the cache and the ledger -----------------------------------------------------------------------------------------------


def test_the_cache_keeps_64_answers_for_15_minutes_and_only_for_the_same_request():
    now = [0.0]
    cache = SearchCache(clock=lambda: now[0])
    request = {"query": "q", "limit": 8}
    cache.put("a", request, {"x": 1})
    assert cache.get("a", request) == {"x": 1} and cache.get("a", {"query": "other"}) is None and cache.get(None, request) is None
    now[0] = 899
    assert cache.get("a", request) == {"x": 1}
    now[0] = 901
    assert cache.get("a", request) is None
    for k in range(70):
        cache.put(f"op{k}", request, {"k": k})
    assert len(cache.items) == 64 and cache.get("op0", request) is None and cache.get("op69", request) == {"k": 69}


def test_the_ledger_reserves_under_the_cap_settles_and_survives_a_restart_and_a_rebuild(tmp_path):
    ledger = Ledger(tmp_path)
    first, total, count = ledger.reserve(0.001, 0.02)
    assert first is not None and total == 0 and count == 0
    assert ledger.reserve(0.001, 0.02)[0] is None                              # the open reservation counts: the cap is reached
    assert ledger.settle(first, 0.0008) == pytest.approx(0.0008)
    second = ledger.reserve(0.001, 0.02)[0]
    assert second is not None
    assert ledger.settle(second, 0.0008) == pytest.approx(0.0016)
    assert ledger.reserve(0.001, 0.02)[0] is None
    again = Ledger(tmp_path)                                                    # a restart: the same file
    assert again.day()[1] == 2 and again.day()[0] == pytest.approx(0.0016)
    # a rebuilt index deletes its own files, never this one
    from kos_search.store import Index
    index = Index(tmp_path).open()
    index._empty()
    index.close()
    assert (tmp_path / "answer_spend.sqlite3").exists() and Ledger(tmp_path).day()[1] == 2
    with sqlite3.connect(tmp_path / "answer_spend.sqlite3") as db:
        assert {row[0] for row in db.execute("SELECT day FROM spend")} == {today()}


def test_concurrent_reservations_cannot_both_pass_the_cap(tmp_path):
    ledger = Ledger(tmp_path)
    got, gate = [], threading.Barrier(8)

    def work():
        gate.wait()
        got.append(ledger.reserve(0.01, 0.02)[0])

    threads = [threading.Thread(target=work) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len([row for row in got if row is not None]) == 1


# -- the call, against the stub -------------------------------------------------------------------------------------------------


class Rig:
    def __init__(self, tmp_path, stub, *, timing=None, result=None, answer_request=None, caps=None, **models):
        key = key_file(tmp_path, stub)
        self.env = stub_models(tmp_path, stub.url, key, KEY_NAME, embed=False, rerank=False, answer=True,
                               answer_request=answer_request, answer_caps=caps, **models)
        self.timing = timing or Timing(**FAST, answer_hedge=0.3, answer_deadline=1.0)
        self.answerer = Answerer.configure(Models(self.env), tmp_path / "index", timing=self.timing)
        self.answerer.start()
        self.result = result or fake_search([unit(1, "The swimming pool opens on Wednesday at 10:30 for the children."),
                                             unit(2, "Lunch is served at 12:00 in the hall.")])
        self.searches = []

    def search(self, request, op):
        self.searches.append((request, op))
        return self.result

    reader = None                                        # the index whose units hold the whole text (SPEC-091 Amendment 1)

    def ask(self, query="When does the pool open on Wednesday?", op=OP, **body):
        return self.answerer.answer({"query": query, **body}, op, self.search, self.reader)

    def close(self):
        self.answerer.stop()


@pytest.fixture
def rig(tmp_path):
    stubs, rigs = [], []

    def make(chat_fn=None, **options):
        stub = Stub()
        stubs.append(stub)
        if chat_fn:
            stub.chat_fn = chat_fn
        (tmp_path / "index").mkdir(exist_ok=True)
        made = Rig(tmp_path, stub, **options)
        rigs.append(made)
        return made, stub

    yield make
    for made in rigs:
        made.close()
    for stub in stubs:
        stub.close()


GOOD = {"answerable": True, "missing": "", "statements": [
    {"text": "The pool opens on Wednesday at 10:30.", "cites": [1]}]}


def test_a_cited_answer_is_written_from_the_passages_and_the_call_is_exactly_what_the_spec_says(rig, capfd):
    made, stub = rig(lambda body: GOOD, answer_request={"temperature": 0, "reasoning": {"enabled": False}})
    got = made.ask()
    assert got["answer"]["state"] == "answered" and got["searchReused"] is False and got["searchOperationId"] == OP
    assert got["answer"]["statements"] == [{"id": "s1", "text": "The pool opens on Wednesday at 10:30.", "cites": [1], "facts": [],
                                            "kinds": [], "marks": [], "overflow": False, "check": "supported", "links": None}] and got["answer"]["removed"] == 0
    assert [(p["n"], p["cited"]) for p in got["answer"]["passages"]] == [(1, True), (2, False)]
    assert got["answer"]["model"] == {"provider": "openrouter", "model": FLASH, "locality": "cloud"}
    assert got["engines"]["vectors"] == "used" and got["index"]["notes"] == 1
    sent, checking = stub.of("/chat/completions")                    # the writer, then the one check of every statement
    assert "Lunch is served at 12:00" in checking["body"]["messages"][1]["content"]
    body = sent["body"]
    assert sent["auth_ok"] and body["model"] == FLASH and body["stream"] is False and body["max_tokens"] == 1200
    assert body["temperature"] == 0 and body["reasoning"] == {"enabled": False}                       # the job's extras
    assert body["response_format"]["json_schema"]["strict"] is True and set(body) == {
        "model", "messages", "response_format", "max_tokens", "stream", "temperature", "reasoning"}
    assert "Lunch is served at 12:00" in body["messages"][1]["content"]
    err = capfd.readouterr().err
    for event in ("ANSWER_JOB_CONFIGURED", "ANSWER_JOB_READY", "PROVIDER_CALL", "ANSWER_WRITTEN"):
        assert event in err, event
    written = next(line for line in err.splitlines() if "ANSWER_WRITTEN" in line)
    for part in ("state=answered", "kept=1", "passages_sent=2", "search_reused=false", "prompt_version=a14", "cost=0.0016", "reason=-"):
        assert part in written, part
    assert "job=answer" in next(line for line in err.splitlines() if "PROVIDER_CALL" in line) and "out_tokens=40" in err
    for secret in ("swimming", "Wednesday", "pool opens", stub.key, "Lunch", "Camp week", "Schedule"):
        assert secret not in err, secret


def test_the_answer_reuses_the_search_the_page_shows_and_searches_again_on_a_miss(rig):
    made, stub = rig(lambda body: GOOD)
    request = {"query": "When does the pool open?", "limit": 20, "units_per_note": 3, "versions": "current", "filters": {}}
    made.answerer.cache.put("11111111-1111-1111-1111-111111111111", {**request, "query": request["query"]}, made.result)
    body = {**request, "search_operation_id": "11111111-1111-1111-1111-111111111111"}
    got = made.answerer.answer(body, OP, made.search)
    assert got["searchReused"] is True and got["searchOperationId"] == "11111111-1111-1111-1111-111111111111" and not made.searches
    missed = made.answerer.answer({**body, "limit": 7}, OP, made.search)                                 # other parameters
    assert missed["searchReused"] is False and missed["searchOperationId"] == OP and len(made.searches) == 1
    gone = made.answerer.answer({**body, "search_operation_id": "22222222-2222-2222-2222-222222222222"}, OP, made.search)
    assert gone["searchReused"] is False and len(made.searches) == 2


def test_a_malformed_body_is_refused_before_anything(rig):
    made, stub = rig()
    for body in ({}, {"query": ""}, {"query": "x", "extra": 1}, {"query": "x", "limit": 0}, {"query": "x", "search_operation_id": 5}, []):
        with pytest.raises(Malformed):
            made.answerer.answer(body, OP, made.search)
    assert not stub.requests and not made.searches


def test_not_answerable_gives_not_found_and_invents_nothing(rig):
    made, _ = rig(lambda body: {"answerable": False, "statements": [], "missing": "The notes give no budget."})
    got = made.ask("What is the budget of the camp?")
    assert got["answer"]["state"] == "not_found" and got["answer"]["statements"] == [] and got["answer"]["missing"] == "The notes give no budget."
    assert all(not p["cited"] for p in got["answer"]["passages"])


def test_structural_faults_are_counted_in_the_log_and_removed_and_a_quote_miss_is_only_marked(rig, capfd):
    bad = {"answerable": True, "missing": "", "statements": [
        {"text": "Uncited.", "cites": []}, {"text": "Far away.", "cites": [9]}, {"text": 'It says "midnight" here.', "cites": [1]},
        {"text": "See [a](b).", "cites": [1]}, {"text": "The pool opens at 10:30.", "cites": [1]}]}
    made, _ = rig(lambda body: bad)
    got = made.ask()
    shown = got["answer"]["statements"]
    assert [s["text"] for s in shown] == ['It says "midnight" here.', "The pool opens at 10:30."] and got["answer"]["removed"] == 3
    assert shown[0]["marks"][0] == "quote_not_verbatim" and shown[1]["marks"] == []
    line = next(line for line in capfd.readouterr().err.splitlines() if "ANSWER_WRITTEN" in line)
    for part in ("statements=5", "kept=2", "removed_uncited=1", "removed_passage=1", "removed_markup=1",
                 "quotes=1", "quotes_found=0"):
        assert part in line, part


@pytest.mark.parametrize("behaviour,state,reason", [({"status": 429}, "unavailable", "rate_limited"),
                                                    ({"status": 500}, "unavailable", "server_error"),
                                                    ({"status": 401}, "failed", "unauthorized"),
                                                    ({"wrong": "text"}, "failed", "bad_answer")])
def test_a_failing_model_is_an_answer_with_its_reason_and_the_passages(rig, behaviour, state, reason):
    made, stub = rig(lambda body: GOOD)
    stub.mode = behaviour
    got = made.ask()
    assert (got["answer"]["state"], got["answer"]["reason"]) == (state, reason)
    assert got["answer"]["statements"] == [] and len(got["answer"]["passages"]) == 2


def test_a_slow_model_times_out_at_the_deadline_and_then_the_job_waits_for_its_cooldown(rig, capfd):
    made, stub = rig(lambda body: GOOD, timing=Timing(**FAST, answer_hedge=5.0, answer_deadline=0.4))
    stub.mode = {"delay": 1.5}
    started = time.monotonic()
    got = made.ask()
    assert got["answer"]["state"] == "timed_out" and got["answer"]["reason"] == "timeout" and time.monotonic() - started < 1.2
    assert "status=timeout" in capfd.readouterr().err and len(got["answer"]["passages"]) == 2


def test_a_hedge_is_sent_only_with_two_providers_in_order_and_its_answer_is_taken(rig, capfd):
    made, stub = rig(lambda body: GOOD, answer_request={"provider": {"order": ["A", "B"]}},
                     timing=Timing(**FAST, answer_hedge=0.2, answer_deadline=3.0))
    stub.script = [{"delay": 1.5}]                                          # only the first request is slow
    got = made.ask()
    assert got["answer"]["state"] == "answered" and len(stub.writes()) == 2
    first, second = stub.writes()
    assert first["body"]["provider"] == {"order": ["A", "B"]} and second["body"]["provider"] == {"order": ["B", "A"]}
    err = capfd.readouterr().err
    assert "attempt=2" in err and "status=abandoned" in err
    assert next(line for line in err.splitlines() if "ANSWER_WRITTEN" in line).count("requests=2") == 1


def test_without_an_order_of_two_there_is_no_hedge(rig):
    made, stub = rig(lambda body: GOOD, timing=Timing(**FAST, answer_hedge=0.1, answer_deadline=1.0))
    stub.mode = {"delay": 0.4}
    assert made.ask()["answer"]["state"] == "answered" and len(stub.writes()) == 1


def test_the_days_cap_stops_answers_before_any_call_and_survives_a_restart(tmp_path, rig, capfd):
    made, stub = rig(lambda body: GOOD, caps={"spend_cap_per_day": 0.003})                # a writer call and its one check call cost 0.0016
    stub.chat_cost = 0.0008
    assert made.ask()["answer"]["state"] == "answered" and made.ask()["answer"]["state"] == "answered"
    third = made.ask()
    assert (third["answer"]["state"], third["answer"]["reason"]) == ("refused", "daily_cap_reached")
    assert len(stub.writes()) == 2 and len(stub.checks()) == 2 and third["answer"]["passages"] == []
    made.close()
    restarted = Answerer.configure(Models(made.env), tmp_path / "index", timing=made.timing)
    restarted.start()
    try:
        assert restarted.answer({"query": "When?"}, OP, made.search)["answer"]["reason"] == "daily_cap_reached"
    finally:
        restarted.stop()
    assert len(stub.writes()) == 2
    with sqlite3.connect(tmp_path / "index" / "answer_spend.sqlite3") as db:
        assert [row[0] for row in db.execute("SELECT amount FROM spend ORDER BY id")] == [pytest.approx(0.0008)] * 4
    err = capfd.readouterr().err
    assert err.count("ANSWER_DAY_CAP_REACHED") == 2 and "ANSWER_REFUSED" in err


def test_a_cost_over_the_per_answer_cap_is_logged_and_the_answer_is_still_shown(rig, capfd):
    made, stub = rig(lambda body: GOOD, caps={"spend_cap_per_answer": 0.05})
    stub.chat_cost = 0.06
    assert made.ask()["answer"]["state"] == "answered"
    assert "ANSWER_OVER_CAP" in capfd.readouterr().err


def test_a_call_is_booked_at_the_winners_cost_times_requests_or_at_the_cap_when_none_is_known(rig):
    made, stub = rig()
    spec = made.answerer.value
    assert made.answerer.cost_of(Outcome("ok", "200", cost=0.001, requests=2), spec) == pytest.approx(0.002)
    assert made.answerer.cost_of(Outcome("ok", "200", requests=1), spec) == spec.cap_answer
    assert made.answerer.cost_of(Outcome("timeout", "timeout", requests=1), spec) == spec.cap_answer
    assert made.answerer.cost_of(Outcome("rate_limited", "429", requests=1), spec) == 0.0
    assert made.answerer.cost_of(Outcome("unreachable", "unreachable", requests=1), spec) == 0.0
    assert made.answerer.cost_of(Outcome("key_missing", key_refused=True), spec) == 0.0


def test_no_passages_makes_no_call_and_no_reservation(rig):
    made, stub = rig(result=fake_search())
    got = made.ask()
    assert got["answer"]["state"] == "no_passages" and not stub.requests and made.answerer.ledger.day()[1] == 0


def test_a_local_provider_without_a_consent_rule_gets_no_speech_passage(tmp_path):
    stub = Stub()
    path = tmp_path / "local.toml"
    path.write_text('version = 1\n[instance]\nlayer = "synthetic"\n[providers.mac_chat]\nprotocol = "chat-completions"\n'
                    f'locality = "local"\nbase_url = "{stub.url}"\n[jobs.answer]\nuse = ["mac_chat:qwen4"]\n')
    path.chmod(0o600)
    (tmp_path / "index").mkdir()
    answerer = Answerer.configure(Models({"KOS_MODELS_CONFIG": str(path)}), tmp_path / "index")
    answerer.start()
    result = fake_search([unit(1, "the speech window about the pool", family="speech", anchor="speech-s2"),
                          unit(2, "Lunch is served at 12:00 in the hall.")])
    try:
        got = answerer.answer({"query": "When is lunch?"}, OP, lambda request, op: result)
    finally:
        answerer.stop()
        stub.close()
    assert got["answer"]["state"] == "answered" and got["answer"]["passagesWithheld"] == 1
    (sent,) = stub.writes()
    assert "speech window" not in json.dumps(sent["body"]) and "Lunch" in json.dumps(sent["body"])
    assert "authorization" not in [h.lower() for h in sent["headers"]]                              # no key, no header
    assert got["answer"]["model"]["locality"] == "local" and [p["n"] for p in got["answer"]["passages"]] == [1]


def test_without_an_answer_job_nothing_is_sent_and_the_state_says_so(tmp_path, capfd):
    stub = Stub()
    key = key_file(tmp_path, stub)
    env = stub_models(tmp_path, stub.url, key, KEY_NAME)
    answerer = Answerer.configure(Models(env), tmp_path)
    answerer.start()
    try:
        got = answerer.answer({"query": "When?"}, OP, lambda r, o: pytest.fail("no search"))
    finally:
        stub.close()
    assert got["answer"]["state"] == "not_configured" and got["answer"]["reason"] == "answer_not_configured"
    assert answerer.description() == {"state": "not_configured"} and not stub.requests
    err = capfd.readouterr().err
    assert "ANSWER_JOB_CONFIGURED" in err and "answer=not_configured" in err and "ANSWER_REFUSED" in err


def test_a_refused_description_is_a_refused_answer(tmp_path):
    path = tmp_path / "bad.toml"
    path.write_text("version = 1\n")
    path.chmod(0o600)
    answerer = Answerer.configure(Models({"KOS_MODELS_CONFIG": str(path)}), tmp_path)
    assert answerer.description()["state"] == "refused" and answerer.description()["reason"] == "field_missing"
    got = answerer.answer({"query": "When?"}, OP, lambda r, o: {})
    assert got["answer"]["state"] == "refused" and got["answer"]["reason"] == "field_missing"


def test_a_missing_key_fails_the_job_and_the_first_call_after_the_file_is_mended_works(rig, tmp_path):
    made, stub = rig(lambda body: GOOD)
    key = tmp_path / "child-keys.env"
    content = key.read_text()
    key.write_text("OTHER=1\n")
    restarted = Answerer.configure(Models(made.env), tmp_path / "index", timing=made.timing)
    restarted.start()
    try:
        first = restarted.answer({"query": "When?"}, OP, made.search)
        assert (first["answer"]["state"], first["answer"]["reason"]) == ("failed", "key_missing") or first["answer"]["state"] == "failed"
        key.write_text(content)
        time.sleep(0.8)                                                                    # the job's cool-down
        assert restarted.answer({"query": "When?"}, OP, made.search)["answer"]["state"] == "answered"
    finally:
        restarted.stop()


# -- the running child ---------------------------------------------------------------------------------------------------------


def test_the_running_child_serves_the_route_status_cache_and_log(child, tmp_path):
    stub = Stub()
    stub.chat_fn = lambda body: {"answerable": True, "missing": "", "statements": [
        {"text": "The lantern hangs by the quay.", "cites": [1]}]}
    try:
        env = stub_models(tmp_path, stub.url, key_file(tmp_path, stub), KEY_NAME, answer=True)
        instance = child(extra_env=env)
        instance.put_note(content_id("lantern"), plain_note("text", "# One\n\nThe lantern hangs by the quay.\n\n# Two\n\nThe harbour is grey.\n"))
        instance.holders({content_id("lantern"): ["file-lantern"]})
        wait_state(instance, "vectors", "ready")
        status = instance.call("GET", "/v1/status")[1]
        assert status["answer"] == {"state": "configured", "provider": "openrouter", "model": FLASH, "locality": "cloud"}
        assert instance.call("POST", "/v1/answer", {"query": "x", "bogus": 1})[0] == 400
        assert instance.call("POST", "/v1/answer", None, token=None)[0] == 401
        searched = instance.call("POST", "/v1/search", {"query": "Where does the lantern hang?", "limit": 20, "units_per_note": 3,
                                                        "versions": "current", "filters": {}}, op=OP)[1]
        assert searched["notes"]
        status_code, got = instance.call("POST", "/v1/answer", {
            "search_operation_id": OP, "query": "Where does the lantern hang?", "limit": 20, "units_per_note": 3,
            "versions": "current", "filters": {}}, op="00000000-0000-0000-0000-0000000000b2")
        assert status_code == 200
        assert got["searchReused"] is True and got["searchOperationId"] == OP and got["operationId"] == "00000000-0000-0000-0000-0000000000b2"
        assert got["answer"]["state"] == "answered" and got["answer"]["passages"][0]["cited"] is True
        instance.stop()
        err = instance.stderr()
        for event in ("ANSWER_JOB_CONFIGURED", "ANSWER_WRITTEN", "QUERY_ANSWERED", "ANSWER_JOB_READY"):
            assert event in err, event
        for secret in ("lantern", "quay", stub.key, "harbour"):
            assert secret not in err, secret
        assert (tmp_path / "search" / "answer_spend.sqlite3").exists()
    finally:
        stub.close()


def test_a_child_with_no_answer_job_says_so_in_its_status_and_route(child, tmp_path):
    instance = child()
    assert instance.call("GET", "/v1/status")[1]["answer"] == {"state": "not_configured"}
    status, got = instance.call("POST", "/v1/answer", {"query": "x"})
    assert status == 200 and got["answer"]["state"] == "not_configured" and got["answer"]["reason"] == "answer_not_configured"
    assert "answer=not_configured" in (instance.stop() or instance.stderr())


# -- SPEC-091 Amendment 1: the unit's text within a byte budget, and `missing` that never contradicts a kept statement -----------

from pathlib import Path                                                                  # noqa: E402

from kos_search.answer import PASSAGE_BYTES, PASSAGES_BYTES                                # noqa: E402
from kos_search.cut import Cut, Meta, Unit, cut_note                                      # noqa: E402
from kos_search.rank import TEXT_CHARS, unit_answer                                       # noqa: E402
from kos_search.store import Index                                                        # noqa: E402
from support import note_id                                                               # noqa: E402

WAREHOUSE = (Path(__file__).parent / "fixtures" / "answer_warehouse_note.md").read_bytes()
RUSSIAN_Q = "Какое среднее время ожидания у ворот 3 и какая цель на первый квартал 2027?"
BAY_Q = "When will the harbour depot get its third loading bay, and what is the budget?"
LABEL_Q = "Who must check the pallet labels and by when?"


def lines_note(*lines: str) -> bytes:
    """An invented note whose every line is a unit of its own: no heading, no ASCII inside a unit."""
    return ("---\nkind: markdown\n---\n\n" + "\n\n".join(lines) + "\n").encode()


def line_cut(raw: bytes) -> Cut:
    """One unit a body line, made here and not by the cutter: the budget is checked on units larger than the cutter makes
    (`semantic.UNIT_BYTES`), which it still bounds."""
    at = raw.index(b"\n---\n\n") + 6
    units = []
    for line in raw[at:].split(b"\n"):
        if line:
            units.append(Unit(f"l{len(units) + 1}", "lead", at, at + len(line), text=line.decode(), ordinal=len(units) + 1))
        at += len(line) + 1
    return Cut("fallback", None, Meta(), units, [])


def put(index, seed: str, raw: bytes, epoch: int = 1, cutter=cut_note) -> str:
    cid = content_id(seed)
    index.replace_note(cid, note_id(raw), epoch, len(raw), cutter(raw))
    return cid


def search_of(index, *cids: str, epoch: int = 1) -> dict:
    """A search answer built from the index as `rank` builds it: every unit of the notes, in order, ranked 1, 2, 3 ..."""
    notes, rank = [], 0
    for cid in cids:
        units = []
        for unit_id in [row[0] for row in index.reader().execute(
                "SELECT unit_id FROM units WHERE content_id = ? ORDER BY ordinal", (cid,))]:
            rank += 1
            units.append(unit_answer(index.unit_rows([(cid, unit_id)])[(cid, unit_id)], 1.0, {"words"}, {"unit"}, rank))
        notes.append({"contentId": cid, "note": {"contentId": cid, "epoch": epoch, "bytes": 1}, "current": True, "fileIds": ["f1"],
                      "kind": "text", "docType": None, "topic": "Depot", "score": 1.0, "units": units})
    return {"engines": {"words": "used", "exact": "used", "vectors": "used", "reranker": "used"},
            "index": {"notes": len(notes), "units": rank, "pendingVectors": 0}, "notes": notes}


@pytest.fixture
def index(tmp_path):
    made = Index(tmp_path / "idx").open()
    yield made
    made.close()


def written_of(err: str) -> dict:
    line = [line for line in err.splitlines() if "ANSWER_WRITTEN" in line][-1]
    return dict(re.findall(r"(\w+)=(\S+)", line))


def sent_texts(stub) -> list[str]:
    """The model text of each passage of the last call, read from the message the stub received (each text is one line here)."""
    lines = stub.writes()[-1]["body"]["messages"][1]["content"].split("\n")
    return [lines[k + 1] for k, line in enumerate(lines) if re.match(r"\[\d+\] topic:", line)]


def sent_headers(stub) -> list[str]:
    return [line for line in stub.writes()[-1]["body"]["messages"][1]["content"].split("\n")
            if re.match(r"\[\d+\] topic:", line)]


def reply(statements, parts=(), missing="", answerable=True):
    return {"answerable": answerable, "statements": [statement(text, *cites) for text, cites in statements],
            "missing_parts": list(parts), "missing": missing}


def asking(rig, index, cids, replies, **options):
    """A rig over the index's search answer; the stub gives the replies in turn."""
    queue = list(replies)
    made, stub = rig(lambda body: queue.pop(0) if len(queue) > 1 else queue[0], result=search_of(index, *cids), **options)
    made.reader = index
    return made, stub


def test_the_model_gets_the_unit_beyond_800_characters_and_the_check_uses_it(rig, index, capfd):
    cid = put(index, "warehouse", WAREHOUSE)
    good = reply([('Среднее время ожидания у ворот 3 — "22 minutes", цель на первый квартал 2027 года — "15 minutes".', [1])])
    bad = reply([('Среднее время ожидания у ворот 3 — "30 minutes".', [1])])
    made, stub = asking(rig, index, [cid], [good, bad])
    unit_id = search_of(index, cid)["notes"][0]["units"][0]["unitId"]
    full = index.unit_rows([(cid, unit_id)])[(cid, unit_id)]["text"]
    got = made.ask(RUSSIAN_Q)
    first = got["answer"]["passages"][0]
    assert first["truncated"] is True and len(first["text"]) == TEXT_CHARS == 800 and "22 minutes" not in first["text"]
    assert first["sentWhole"] is True and first["sentBytes"] == len(full.encode()) and "_model" not in first
    message = stub.writes()[0]["body"]["messages"][1]["content"]
    assert "22 minutes" in message and "15 minutes" in message and "| part" not in message
    assert got["answer"]["state"] == "answered" and len(got["answer"]["statements"]) == 1 and got["answer"]["removed"] == 0
    line = written_of(capfd.readouterr().err)
    assert (line["state"], line["passages_cut"], line["passages_stale"], line["quotes"], line["quotes_found"]) == (
        "answered", "0", "0", "2", "2")
    assert int(line["passage_bytes"]) == first["sentBytes"] and int(line["passage_chars"]) == len(full)
    second = made.ask(RUSSIAN_Q, op="00000000-0000-0000-0000-0000000000a2")
    # a quotation the passage lacks is marked, not removed, and the meaning check was handed the unit beyond 800 characters
    assert second["answer"]["state"] == "answered" and second["answer"]["removed"] == 0
    assert second["answer"]["statements"][0]["marks"][0] == "quote_not_verbatim"
    assert "22 minutes" in stub.checks()[-1]["body"]["messages"][1]["content"]
    assert "removed_quote" not in written_of(capfd.readouterr().err)


def run_budget(rig, index, lines, tmp_path, capfd, query="Что в заметке?"):
    cid = put(index, "budget", lines_note(*lines), cutter=line_cut)
    made, stub = asking(rig, index, [cid], [reply([("Заметка есть.", [1])])])
    got = made.ask(query)
    return got["answer"], stub, written_of(capfd.readouterr().err)


def check_bounds(answer, stub):
    texts = sent_texts(stub)
    assert sum(len(t.encode()) for t in texts) <= PASSAGES_BYTES and all(len(t.encode()) <= PASSAGE_BYTES for t in texts)
    assert all(t.startswith(p["text"]) for t, p in zip(texts, answer["passages"])) and len(texts) == len(answer["passages"])
    assert [len(t.encode()) for t in texts] == [p["sentBytes"] for p in answer["passages"]]
    return texts


def test_eight_cyrillic_units_are_trimmed_to_the_budget_at_a_whole_character(rig, index, tmp_path, capfd):
    lines = [chr(0x430 + k) * 1990 for k in range(8)]                          # 3,980 bytes a unit, 1,600 bytes of base
    answer, stub, line = run_budget(rig, index, lines, tmp_path, capfd)
    texts = check_bounds(answer, stub)
    assert [p["n"] for p in answer["passages"]] == list(range(1, 9)) and answer["passagesWithheld"] == 0
    assert answer["passages"][0]["sentWhole"] is True and len(texts[0]) == 1990
    not_whole = [p for p in answer["passages"] if not p["sentWhole"]]
    assert len(not_whole) == 7 and line["passages_cut"] == "7" and line["passages_over_budget"] == "0"
    assert sum(p["sentBytes"] for p in answer["passages"]) == PASSAGES_BYTES == int(line["passage_bytes"])
    assert sent_headers(stub)[0].endswith("context: -") or "| part" not in sent_headers(stub)[0]
    assert all(h.endswith("| part") for h in sent_headers(stub)[1:])


def test_eight_cjk_units_withhold_the_seventh_and_eighth_for_the_budget(rig, index, tmp_path, capfd):
    lines = [chr(0x4E00 + k) * 1500 for k in range(8)]                         # 2,400 bytes of base each
    answer, stub, line = run_budget(rig, index, lines, tmp_path, capfd)
    check_bounds(answer, stub)
    assert [p["n"] for p in answer["passages"]] == [1, 2, 3, 4, 5, 6]
    assert (answer["passagesWithheld"], line["passages_over_budget"], line["passages_withheld"]) == (2, "2", "2")
    assert line["passages_sent"] == "6" and line["passages_cut"] == "6"      # 14,400 bytes of base: 1,600 left, below one more base


def test_one_unit_of_four_byte_characters_is_cut_at_6000_bytes_on_a_character_boundary(rig, index, tmp_path, capfd):
    answer, stub, line = run_budget(rig, index, ["😀" * 2000], tmp_path, capfd)
    (text,) = check_bounds(answer, stub)
    assert answer["passages"][0]["sentBytes"] == PASSAGE_BYTES == len(text.encode()) and text == "😀" * 1500
    assert sent_headers(stub)[0].endswith("| part") and answer["passages"][0]["sentWhole"] is False and line["passages_cut"] == "1"


def test_a_cut_unit_ends_at_the_last_line_end_after_its_text_else_at_a_whole_character():
    from kos_search.answer import cut_at
    base = "я" * 10
    full = base + "\n" + "ю" * 10 + "\n" + "э" * 10
    assert cut_at(full, base, 10_000) == full
    assert cut_at(full, base, 20 + 1 + 20 + 3) == base + "\n" + "ю" * 10                  # the second line end is the last one within
    assert cut_at(full, base, 20 + 1 + 5) == base                                           # a line end at the end of the text
    assert cut_at("\n" + "я" * 30, "\n", 21) == "\n" + "я" * 10 and cut_at("😀" * 10, "😀", 9) == "😀" * 2       # no line end: a character
    flat = "я" * 5 + "\n" + "ю" * 20
    assert cut_at(flat, "я" * 5 + "\n" + "ю", 2 * 6 + 1 + 4) == "я" * 5 + "\n" + "ю" * 3    # the only line end is before the text's end


def test_a_note_indexed_again_after_the_search_gives_only_the_passage_text(rig, index, tmp_path, capfd):
    old = lines_note("я" * 1500)
    cid = put(index, "again", old, cutter=line_cut)
    result = search_of(index, cid)
    put(index, "again", lines_note("ю" * 1500), epoch=2, cutter=line_cut)                        # re-indexed with another text before the answer
    made, stub = rig(lambda body: reply([("Заметка есть.", [1])]), result=result)
    made.reader = index
    answer = made.ask("Что в заметке?")["answer"]
    line = written_of(capfd.readouterr().err)
    (text,) = sent_texts(stub)
    assert text == "я" * TEXT_CHARS and "ю" not in text and line["passages_stale"] == "1"
    assert answer["passages"][0]["sentBytes"] == 2 * TEXT_CHARS and answer["passages"][0]["sentWhole"] is False


def test_a_note_made_again_with_the_same_range_and_first_characters_but_another_tail_is_stale(rig, index, tmp_path, capfd):
    cid = put(index, "tail", lines_note("я" * 800 + "а" * 700), cutter=line_cut)
    result = search_of(index, cid)
    put(index, "tail", lines_note("я" * 800 + "б" * 700), epoch=2, cutter=line_cut)             # same range, same first 800 characters, new epoch
    made, stub = rig(lambda body: reply([("Заметка есть.", [1])]), result=result)
    made.reader = index
    made.ask("Что в заметке?")
    (text,) = sent_texts(stub)
    assert text == "я" * 800 and written_of(capfd.readouterr().err)["passages_stale"] == "1"


def test_six_cjk_and_two_cyrillic_units_fit_the_budget_exactly_up_to_the_seventh(rig, index, tmp_path, capfd):
    lines = [chr(0x4E00 + k) * 1500 for k in range(6)] + [chr(0x430 + k) * 1500 for k in range(2)]
    answer, stub, line = run_budget(rig, index, lines, tmp_path, capfd)
    check_bounds(answer, stub)
    assert [p["n"] for p in answer["passages"]] == list(range(1, 8)) and sum(p["sentBytes"] for p in answer["passages"]) == PASSAGES_BYTES
    assert (answer["passagesWithheld"], line["passages_over_budget"], line["passages_cut"]) == (1, "1", "7")
    assert all(not p["sentWhole"] and p["truncated"] for p in answer["passages"])


def test_a_failed_call_returns_the_same_passages_as_an_answered_one_and_logs_no_check(rig, index, tmp_path, capfd):
    cid = put(index, "same", lines_note(*[chr(0x430 + k) * 1990 for k in range(8)]), cutter=line_cut)
    seen = []
    for behaviour in ({}, {"delay": 1.5}, {"status": 500}):
        made, stub = rig(lambda body: reply([("Заметка есть.", [1])]), result=search_of(index, cid),
                         timing=Timing(**FAST, answer_hedge=5.0, answer_deadline=0.4))
        made.reader = index
        stub.mode = behaviour
        got = made.ask("Что в заметке?")["answer"]
        seen.append((got["state"], [(p["n"], p["sentBytes"], p["sentWhole"]) for p in got["passages"]], written_of(capfd.readouterr().err)))
    assert [s[0] for s in seen] == ["answered", "timed_out", "unavailable"]
    assert seen[0][1] == seen[1][1] == seen[2][1] and len(seen[0][1]) == 8
    for state, passages, line in seen[1:]:
        assert (line["missing_outcome"], line["missing_parts"], line["parts_covered"], line["parts_foreign"]) == ("-", "0", "0", "0")
        assert int(line["passage_bytes"]) == sum(p[1] for p in passages) and line["passages_cut"] == "7"


def test_without_a_reader_the_model_gets_the_passage_text_alone(rig):
    made, stub = rig(lambda body: GOOD)
    got = made.ask()
    assert all(p["sentWhole"] is True and p["sentBytes"] == len(p["text"].encode()) for p in got["answer"]["passages"])


# -- `missing` -------------------------------------------------------------------------------------------------------------------


def missing_cases(rig, index, query, replies, capfd):
    cid = put(index, "warehouse", WAREHOUSE)
    made, _ = asking(rig, index, [cid], replies)
    out = []
    for k in range(len(replies)):
        got = made.ask(query, op=f"00000000-0000-0000-0000-{k:012d}")["answer"]
        out.append((got, written_of(capfd.readouterr().err)))
    return out


BUDGET = ('The budget for the third loading bay is "41 000 EUR".', [1])
DATE = ("The third loading bay is planned for the autumn of 2027.", [1])


def missing_verdict(verdict, reason="missing_given"):
    """A check that supports every statement and gives `missing` the verdict named."""
    def check(body):
        out = stub_check(body)
        for item in out["verdicts"]:
            if item["item"] == "M":
                item.update(verdict=verdict, reason=reason)
        return out
    return check


def test_missing_is_shown_only_when_the_meaning_check_supports_it_and_nothing_else_decides(rig, index, capfd):
    cases = missing_cases(rig, index, BAY_Q, [
        reply([BUDGET], ["what is the budget"], "The passages do not state the budget."),                          # a
        reply([BUDGET, DATE], [], ""),                                                                             # b
        reply([DATE], ["the contractor"], "The passages do not name the contractor."),                             # c
        reply([], [], "The passages do not say.", answerable=False),                                               # d
        ], capfd)
    (a, la), (b, lb), (c, lc), (d, ld) = cases
    assert (a["state"], a["missing"], la["missing_outcome"], la["parts_covered"]) == ("answered", "The passages do not state the budget.", "supported", "0")
    assert (b["missing"], lb["missing_outcome"]) == (None, "none")
    assert (c["missing"], lc["missing_outcome"], lc["parts_foreign"], lc["missing_parts"]) == (
        "The passages do not name the contractor.", "supported", "1", "1")              # a foreign part is recorded, never a reason to drop
    assert (d["state"], d["missing"], ld["missing_outcome"]) == ("not_found", "The passages do not say.", "supported")


def test_a_missing_sentence_the_check_does_not_support_is_withheld_and_one_it_could_not_check_is_marked(rig, index, capfd):
    cid = put(index, "warehouse", WAREHOUSE)
    made, stub = asking(rig, index, [cid], [reply([BUDGET], ["what is the budget"], "The passages do not state the budget.")])
    stub.check_fn = missing_verdict("unsupported", "missing_given")
    got = made.ask(BAY_Q)["answer"]
    line = written_of(capfd.readouterr().err)
    assert got["missing"] is None and got["missingOutcome"] == "withheld_verdict" and line["missing_outcome"] == "withheld_verdict"
    assert [s["text"] for s in got["statements"]] == [BUDGET[0]]
    made, stub = asking(rig, index, [cid], [reply([], [], "The passages do not say.", answerable=False)])
    stub.check_fn = lambda body: (_ for _ in ()).throw(RuntimeError("check down"))
    got = made.ask(BAY_Q)["answer"]
    assert (got["state"], got["missingOutcome"]) == ("not_found", "unchecked") and got["missing"] is None


def test_a_missing_sentence_is_dropped_only_for_markup_and_not_for_quotation_marks_or_length(rig, index, capfd):
    cases = missing_cases(rig, index, BAY_Q, [
        reply([DATE], ["what is the budget"], 'It says "x1" here.'),
        reply([DATE], ["what is the budget"], "See [a](b)."),
        reply([DATE], ["what is the budget " + "x" * 120], "The budget is not given. " + "x" * 400),
        ], capfd)
    (a, la), (b, lb), (c, lc) = cases
    assert (a["missing"], la["missing_outcome"]) == ('It says "x1" here.', "supported")
    assert (b["missing"], lb["missing_outcome"]) == (None, "form")
    assert c["missing"].startswith("The budget is not given.") and lc["parts_foreign"] == "1"


# -- the passages named in the log (SPEC-068 Amendment 2, AC-23) -------------------------------------------------------------------


def passages_line(err: str):
    """(the ANSWER_PASSAGES line, the ANSWER_WRITTEN line that follows it directly)."""
    lines = err.splitlines()
    at = next(i for i, line in enumerate(lines) if "[ANSWER_PASSAGES]" in line)
    assert "[ANSWER_WRITTEN]" in lines[at + 1]
    return lines[at], lines[at + 1]


def test_the_log_names_the_eight_passages_sent_in_their_order_right_before_the_answer_written(rig, capfd):
    from kos_search.rank import log_entry

    result = fake_search(*[[unit(k, f"Invented passage number {k} about the pool.")] for k in range(1, 9)])
    made, stub = rig(lambda body: GOOD, result=result)
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    named, written = passages_line(err)
    assert err.count("[ANSWER_PASSAGES]") == 1
    ours = dict(re.findall(r"(\w+)=(\S+)", named.split("] ", 1)[-1]))
    assert ours["operation_id"] == OP == dict(re.findall(r"(\w+)=(\S+)", written.split("] ", 1)[-1]))["operation_id"]
    assert set(ours) == {"operation_id", "sent_passages"}
    assert ours["sent_passages"].split(",") == [log_entry(p["contentId"], p["unitId"]) for p in got["passages"]]
    assert len(got["passages"]) == 8 and [p["n"] for p in got["passages"]] == list(range(1, 9)) and "passages_sent=8" in written
    assert "requests=1" in written and len(named) <= 4096
    for word in ("Invented", "pool", "Camp", "Wednesday"):
        assert word not in named, word


def test_locations_reach_the_reader_without_entering_the_writer_prompt():
    span = {"offset": 75, "bytes": 25}
    locations = [{"kind": "page", "number": 8, "sourceRange": span}]
    result = fake_search([unit(1, "Перенос на пятницу", sourceRange=span, locations=locations)], [])
    shown, _ = passages_of(result, False)
    assert shown[0]["locations"] == locations and shown[0]["sourceRange"] == span
    assert "sourceRange" not in str(messages_for("Когда?", shown))


@pytest.mark.parametrize("category,text,cites", [
    ("uncited", "Missing source.", []), ("passage", "Beyond.", [99]),
    ("markup", "See [here](inside).", [1])])
def test_rejection_traces_one_candidate_without_a_new_request(rig, capfd, category, text, cites):
    made, stub = rig(lambda body: {"answerable": True, "missing": "", "statements": [{"text": text, "cites": cites}]})
    answer = made.ask()["answer"]
    assert answer["reason"] == "all_statements_removed" and answer["removed"] == 1
    assert answer["meaningCheck"]["state"] == "not_run" and not answer["statements"]
    assert all(not p["cited"] for p in answer["passages"])
    writer, = stub.writes()
    assert answer_module.EXACT_RULE in writer["body"]["messages"][0]["content"]
    log = capfd.readouterr().err
    assert text not in log
    event, = [line for line in log.splitlines() if "ANSWER_REMOVAL" in line]
    assert "candidate=1" in event and "stage=citation" in event and f"category={category}" in event
    assert f"removed_{category}=1" in log

