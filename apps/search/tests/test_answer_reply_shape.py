"""SPEC-106 Amendment 7 (T-129), AC-26: `ANSWER_WRITTEN` carries the shape of the reply the state was judged from (a flag, counts and the
validator's refusal code, never a word of the reply). A stub is the only model; every text is invented."""

from __future__ import annotations

import pytest

from kos_search.answer import answer_validator
from kos_search.log import _BAD
from test_answer import fake_search, rig, unit  # noqa: F401  (the `rig` fixture)
from test_answer_graph import written
from test_router_and_select import ASK, RETRY_TIMING, RIGHT, WRONG, answer_calls, make, scripted  # noqa: F401  (the fixture)

SHAPE = ("reply_answerable", "reply_facts_listed", "reply_cites", "reply_statement_chars", "reply_missing_chars")
FIVE = fake_search([unit(k, f"Invented passage number {k} about the camp.") for k in range(1, 9)])
NO_SHAPE = {"reply_answerable", "reply_facts_listed", "reply_cites", "reply_statement_chars", "reply_missing_chars"}


def line_of(err: str) -> str:
    return [line for line in err.splitlines() if "ANSWER_WRITTEN" in line][-1]


def shape_of(fields: dict) -> dict:
    return {key: fields[key] for key in SHAPE if key in fields}


def quiet(err: str, *texts: str) -> None:
    """None of the texts stands in the log, as written or as `log.py` would write it (whitespace and `=` become `_`). Every invented
    reply text of these tests holds the marker `zqx`, so a text cut or changed on its way to the log is found by it too."""
    for text in ("zqx", *texts):
        assert text not in err and _BAD.sub("_", text) not in err, text


def test_an_empty_answer_is_rejected_and_its_line_says_what_the_reply_held(rig, capfd):
    missing = "Nothing about the zqxswimming schedule was found."
    reply = {"answerable": True, "statements": [], "missing_parts": ["x"], "missing": missing}
    made, _stub = rig(lambda body: reply)
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert (got["state"], got["reason"]) == ("rejected", "no_statements") and fields["state"] == "rejected"
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "0", "reply_statement_chars": "0",
                                "reply_missing_chars": str(len(missing))}
    assert fields["statements"] == "0" and fields["missing_parts"] == "1" and fields["reply_error"] == "-"
    quiet(err, missing)


def test_a_reply_that_copies_its_cites_into_facts_with_the_graph_off_is_answered_with_the_facts_dropped(rig, capfd):
    texts = ["The invented zqxpool opens on Wednesday.", "The invented lunch is served at noon.", "The invented zqxhall is open all week.",
             "The invented zqxbus leaves at nine."]
    cites = [[1], [1, 5], [1], [1, 2, 4]]
    reply = {"answerable": True, "missing": "", "statements": [
        {"text": t, "cites": c, "facts": c, "kinds": []} for t, c in zip(texts, cites)]}
    made, _stub = rig(lambda body: reply, result=FIVE)
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert got["state"] == "answered" and len(got["statements"]) == 4 and all(s["facts"] == [] for s in got["statements"])
    assert fields["state"] == "answered" and fields["facts_sent"] == "0" and fields["removed_fact"] == "0"
    assert (fields["facts_cited"], fields["facts_uncited"], fields["statements_with_facts"]) == ("0", "0", "0")
    assert fields["reply_facts_listed"] == "4" and fields["reply_cites"] == "7"
    quiet(err, *texts)


def test_facts_listed_with_the_graph_off_are_counted_as_entries_not_as_values(rig, capfd):
    texts = ["The invented zqxpool opens on Wednesday.", "The invented lunch is served at noon.", "The invented zqxhall is open all week."]
    reply = {"answerable": True, "missing": "", "statements": [
        {"text": texts[0], "cites": [1], "facts": [1], "kinds": []}, {"text": texts[1], "cites": [1, 5], "facts": [1, 5], "kinds": []},
        {"text": texts[2], "cites": [2], "facts": [2], "kinds": []}]}
    made, _stub = rig(lambda body: reply, result=FIVE)
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert got["state"] == "answered" and len(got["statements"]) == 3 and fields["removed_fact"] == "0"
    assert all(s["facts"] == [] for s in got["statements"])
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "3", "reply_cites": "4",
                                "reply_statement_chars": str(sum(len(t) for t in texts)), "reply_missing_chars": "0"}
    assert fields["reply_error"] == "-"
    quiet(err, *texts)


def test_an_answered_reply_carries_the_same_fields_and_statements_with_facts_is_unchanged(rig, capfd):
    text, missing = "The invented zqxpool opens on Wednesday at 10:30.", "No zqxprice was found."
    reply = {"answerable": True, "missing_parts": ["price"], "missing": missing,
             "statements": [{"text": text, "cites": [1], "facts": [], "kinds": []}]}
    made, _stub = rig(lambda body: reply)
    assert made.ask(query="When does the pool open and what is the price?")["answer"]["state"] == "answered"
    err = capfd.readouterr().err
    fields = written(err)
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "1",
                                "reply_statement_chars": str(len(text)), "reply_missing_chars": str(len(missing))}
    assert fields["statements_with_facts"] == "0" and fields["kept"] == "1" and fields["reply_error"] == "-"
    quiet(err, text, missing)


def test_an_unanswerable_reply_has_its_flag_false(rig, capfd):
    made, _stub = rig(lambda body: {"answerable": False, "statements": [], "missing_parts": [], "missing": "Not found."})
    made.ask()
    assert written(capfd.readouterr().err)["reply_answerable"] == "false"


def test_a_retried_answer_carries_the_shape_of_the_retrys_reply_and_no_first_fields(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG, RIGHT)
    assert rig.ask(query=ASK)["answer"]["state"] == "answered"
    err = capfd.readouterr().err
    fields = written(err)
    assert fields["retried"] == "1" and fields["reply_error"] == "-"
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "1",
                                "reply_statement_chars": str(len(RIGHT["statements"][0]["text"])), "reply_missing_chars": "0"}
    quiet(err, RIGHT["statements"][0]["text"], WRONG["statements"][0]["text"])
    assert not [key for key in fields if key.startswith("first_")]


def test_a_retry_that_fails_validation_leaves_the_first_replys_shape_and_the_retrys_code(make, capfd):
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, WRONG, "this is not json")
    got = rig.ask(query=ASK)["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert (got["state"], got["reason"]) == ("rejected", "wrong_language") and len(answer_calls(rig)) == 2
    assert fields["retried"] == "1" and fields["retry_result"] == "bad_answer" and fields["reply_error"] == "json"
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "1",
                                "reply_statement_chars": str(len(WRONG["statements"][0]["text"])), "reply_missing_chars": "0"}
    assert not [key for key in fields if key.startswith("first_")]
    quiet(err, WRONG["statements"][0]["text"], "this is not json")


STATEMENT = {"text": "zqx text with spaces", "cites": [1], "facts": [], "kinds": []}
FAILURES = [
    ("json", "this is not zqxjson at all"),
    ("shape", ["zqx list reply"]),
    ("statement", {"answerable": True, "missing": "", "statements": [{"note": "zqx no text here", "cites": [1], "facts": [], "kinds": []}]}),
    ("kinds", {"answerable": True, "missing": "", "statements": [{**STATEMENT, "kinds": ["zqxgossip"]}]}),
    ("integers", {"answerable": True, "missing": "", "statements": [{**STATEMENT, "facts": ["zqx1"]}]}),
    ("missing", {"answerable": True, "missing": 3, "statements": [STATEMENT]}),
    ("missing_parts", {"answerable": True, "missing": "", "missing_parts": ["zqx part", 1], "statements": [STATEMENT]}),
]


@pytest.mark.parametrize("code,reply", FAILURES)
def test_a_reply_that_fails_validation_has_no_shape_and_the_code_of_the_step_that_refused_it(rig, capfd, code, reply):
    made, _stub = rig(lambda body: reply)
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert (got["state"], got["reason"]) == ("failed", "bad_answer") and fields["state"] == "failed" and fields["reason"] == "bad_answer"
    assert not NO_SHAPE & set(fields) and fields["reply_error"] == code
    quiet(err, STATEMENT["text"])


@pytest.mark.parametrize("code,raw", [
    ("envelope", {"usage": {"prompt_tokens": 1}, "zqx": "no choices here"}),
    ("envelope", {"choices": [], "zqx": "empty choices"}),
    ("content", {"choices": [{"message": {"content": None, "role": "zqx role"}}]}),
    ("content", {"choices": [{"message": {"content": 7, "role": "zqx role"}}]}),
])
def test_an_envelope_without_content_and_a_content_that_is_not_text_are_told_apart(rig, capfd, code, raw):
    made, stub = rig()
    stub.script = [{"raw_body": raw}]
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert (got["state"], got["reason"]) == ("failed", "bad_answer")
    assert not NO_SHAPE & set(fields) and fields["reply_error"] == code
    quiet(err)


def test_a_200_that_is_not_a_json_object_has_no_code_for_the_validator_never_saw_it(rig, capfd):
    made, stub = rig()
    stub.script = [{"raw_body": ["zqx list", 2]}]
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    quiet(err)
    assert (got["state"], got["reason"]) == ("failed", "bad_answer") and fields["reply_error"] == "-" and not NO_SHAPE & set(fields)


def test_an_answer_that_never_got_a_reply_has_no_shape_and_no_code(rig, capfd):
    made, stub = rig()
    stub.mode = {"status": 500}
    made.ask()
    fields = written(capfd.readouterr().err)
    assert fields["state"] in ("failed", "unavailable") and not NO_SHAPE & set(fields) and fields["reply_error"] == "-"


def test_a_hedged_call_whose_first_attempt_was_refused_and_whose_second_is_valid_has_no_code_and_the_shape(rig, capfd):
    reply = {"answerable": True, "missing": "", "statements": [{"text": "The invented zqxpool opens on Wednesday.", "cites": [1]}]}
    made, stub = rig(lambda body: reply, answer_request={"provider": {"order": ["alpha", "beta"]}})
    # The first attempt is slow and not JSON: it is refused at 0.4 s, after the hedge started (0.3 s) and before the hedge's valid reply (0.6 s).
    stub.script = [{"delay": 0.4, "wrong": "text"}, {"delay": 0.3}]
    got = made.ask()["answer"]
    err = capfd.readouterr().err
    fields = written(err)
    assert got["state"] == "answered" and len(stub.of("/chat/completions")) == 2 and fields["requests"] == "2"
    assert fields["reply_error"] == "-" and shape_of(fields) == {
        "reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "1", "reply_statement_chars": str(len(reply["statements"][0]["text"])),
        "reply_missing_chars": "0"}
    quiet(err, reply["statements"][0]["text"])


def test_the_validator_records_the_code_of_its_last_refusal_and_nothing_else():
    validate = answer_validator()
    assert validate.code is None
    with pytest.raises(ValueError):
        validate({"choices": [{"message": {"content": "{"}}]})
    assert validate.code == "json"
    with pytest.raises(ValueError):
        validate({"choices": [{"message": {"content": '{"answerable": true, "statements": [], "missing": 3}'}}]})
    assert validate.code == "missing"
    with pytest.raises(ValueError):
        validate({"choices": [{"message": {"content": '{"answerable": true, "statements": [], "missing_parts": [1]}'}}]})
    assert validate.code == "missing_parts"
    with pytest.raises(Exception):
        validate(None)
    assert validate.code == "envelope"

    class Odd(dict):                                          # an input no step of the validator names: it is `other`, never its message
        def __getitem__(self, key):
            raise RuntimeError("zqx message that must not be kept")

    with pytest.raises(RuntimeError):
        validate(Odd())
    assert validate.code == "other"
    assert validate({"choices": [{"message": {"content": '{"answerable": true, "statements": []}'}}]})["statements"] == []


def test_the_widest_line_stays_under_the_relays_bound(make, capfd):
    wide = "The invented camp schedule is long and has many parts. " * 8
    first = {"answerable": True, "missing": "", "statements": [{"text": "Stub text in Latin script.", "cites": [1]}]}
    second = {"answerable": True, "missing_parts": [f"part {k}" for k in range(8)], "missing": "m" * 1000,
              "statements": [{"text": wide[:400], "cites": list(range(1, 9)), "facts": list(range(1, 9)), "kinds": []} for _ in range(8)]}
    rig = make(answer="cloud", timing=RETRY_TIMING)
    scripted(rig, first, second)
    got = rig.ask(query=ASK)["answer"]
    err = capfd.readouterr().err
    line = line_of(err)
    fields = written(err)
    assert got["state"] == "rejected" and fields["retried"] == "1" and len(line) < 4096, len(line)
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "8", "reply_cites": "64",
                                "reply_statement_chars": "3200", "reply_missing_chars": "1000"}


@pytest.mark.parametrize("layer", ["synthetic", "owner"])
def test_the_fields_are_the_same_whatever_the_layer_of_the_answer_job(rig, capfd, layer):
    reply = {"answerable": True, "missing": "", "statements": [{"text": "The invented pool opens on Wednesday.", "cites": [1]}]}
    made, _stub = rig(lambda body: reply, layer=layer)
    assert made.ask()["answer"]["state"] == "answered"
    fields = written(capfd.readouterr().err)
    assert shape_of(fields) == {"reply_answerable": "true", "reply_facts_listed": "0", "reply_cites": "1",
                                "reply_statement_chars": str(len(reply["statements"][0]["text"])), "reply_missing_chars": "0"}
    assert fields["reply_error"] == "-"
