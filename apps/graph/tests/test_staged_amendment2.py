"""SPEC-074 Amendment 2 in a staged run: the retry that carries the reason, references by name through `same as`, dropped items kept in
the draft with their dates, the single run's retry unchanged, the owner's roots, and the types a roots answer may name (AC-3, AC-4, AC-17)."""

import json

import pytest

from kos_graph import fault, log
from kos_graph.extraction import draft as draft_mod, model as model_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex

from extraction_support import StubReader, date, link, make_note, obj, params, value
from staged_support import hand_off, links, roots, staged_note
from test_staged_run import (CID, Q_IDEA, Q_MEET, Q_PROJECT, Q_TASK1, Q_WORK, basic_answers, blocks_of, env, note,  # noqa: F401
                             real_source, run_real)


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


def test_the_retry_hint_names_the_reason_and_the_path_or_a_dollar_for_the_whole_answer():
    hint = lambda reason, where="": model_mod.retry_hint(draft_mod.AnswerRejected(reason, where))      # noqa: E731
    tail = "Write the whole JSON object again and follow the rules above."
    assert hint("id_repeated", "items[3].id") == f"Your previous answer was refused: id_repeated at items[3].id. {tail}"
    assert hint("field_missing", "items[0].quote") == f"Your previous answer was refused: field_missing at items[0].quote. {tail}"
    for reason, where in (("not_json", ""), ("not_an_object", ""), ("items_missing", ""), ("too_many_items", ""),
                          ("field_unknown", "answer"), ("field_type", "items")):
        assert hint(reason, where) == f"Your previous answer was refused: {reason} at $. {tail}"


def test_a_refused_pass_is_retried_with_the_first_body_and_one_more_message_naming_the_reason_and_the_path(env, tmp_path):
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()
    reused = links(link("p1", "member_of", "p1", "o1", Q_WORK))
    src, transport = real_source(tmp_path, a["roots"], reused, a["links"])
    outcome = run_real(env, reader, raw, src, tmp_path)
    assert outcome.result == "handoff" and len(transport.calls) == 3
    first, second = json.loads(transport.calls[1][2]), json.loads(transport.calls[2][2])
    assert second["messages"][:2] == first["messages"] and len(second["messages"]) == 3
    assert second["messages"][2] == {"role": "user", "content": (
        "Your previous answer was refused: id_repeated at items[0].id. Write the whole JSON object again and follow the rules above.")}
    import hashlib
    rows = env.store.q("SELECT request_sha256, request_body FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))
    assert rows[1]["request_sha256"] != rows[2]["request_sha256"] and rows[2]["request_sha256"] == hashlib.sha256(transport.calls[2][2]).hexdigest()


def test_the_single_runs_retry_stays_the_same_request(env, tmp_path):
    reader = StubReader()
    raw = note(reader)
    good = json.dumps({"items": [obj("p1", "person", "Камила Нурланова", Q_WORK)]})
    src, transport = real_source(tmp_path, "not json", good)
    p = params(env.store, src, reader)                                   # a single run
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert outcome.result == "handoff" and len(transport.calls) == 2 and transport.calls[0][2] == transport.calls[1][2]
    assert len(json.loads(transport.calls[1][2])["messages"]) == 2


def test_a_reference_by_name_resolves_through_same_as_and_an_unknown_or_ambiguous_one_drops_that_item_and_its_dates(env, capsys):
    index = ObjectIndex(env.store)
    with env.store.tx():
        index.add_object("person", "Камила Нурланова", [], run=None)
    reader = StubReader()
    raw = note(reader)
    answers = {
        "roots": roots(obj("p1", "person", "Камила Нурланова", Q_WORK, match="K-0001"), obj("o1", "organization", "Альфа Ресурс", Q_WORK),
                       obj("w1", "Project", "Запуск", Q_PROJECT), obj("w2", "Project", "Запуск", Q_PROJECT)),
        "links": links(
            link("l1", "member_of", "Камила Нурланова", "Альфа Ресурс", Q_WORK),        # the item and its known object are one object
            link("l2", "member_of", "Камила Нурланова", "никто", Q_WORK),              # unknown
            link("l3", "part_of", "Запуск", "Запуск", Q_PROJECT),                        # two objects of that name
            date("d1", "l1", "3 ноября", "holds at", Q_MEET), date("d2", "l2", "3 ноября", "holds at", Q_MEET),
            value("v1", "Альфа Ресурс", "role", "клиент", Q_WORK), value("v2", "нет такого", "role", "клиент", Q_WORK),
            date("d3", "v2", "3 ноября", "holds at", Q_MEET)),
    }
    capsys.readouterr()
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    p, outcome = staged_note(env, reader, raw, CID, answers)
    err = capsys.readouterr().err
    assert outcome.result == "handoff", err
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    items = {i["id"]: i for i in draft["items"]}
    assert (items["l1"]["from"], items["l1"]["from_as_given"], items["l1"]["to"], items["l1"]["ref_by"]) == ("p1", "Камила Нурланова", "o1", "name")
    assert items["l1"]["from_key"] == "r.p1" and "dropped" not in items["l1"] and items["l1"]["range"] == "ok"
    assert items["l2"]["dropped"] == "unknown_reference" and items["l3"]["dropped"] == "unknown_reference"
    assert items["d1"].get("dropped") is None and items["d2"]["dropped"] == "unknown_reference"
    assert items["v1"]["about"] == "o1" and items["v2"]["dropped"] == "unknown_reference" and items["d3"]["dropped"] == "unknown_reference"
    assert draft["failures"] == []
    done = next(l for l in err.splitlines() if "STAGE_FINISHED" in l and "stage=links" in l)
    assert "dropped=5" in done and "by_name=3" in done and "requests=1" in done
    assert "links=1 ok=1 out_of_range=0" in next(l for l in err.splitlines() if "LINKS_CHECKED" in l)      # a dropped link is no link checked
    hand_off(env, p, outcome)
    v1 = draft_mod.export_v1(draft)
    assert {i["id"] for i in v1["items"] if i["kind"] in ("link", "date", "value")} == {"l1", "d1"}   # dropped items and what they carry stay out
    claims = [c for c in outcome.batch["claims"] if c["relation"] == "member_of"]
    assert len(claims) == 1 and len([c for c in outcome.batch["claims"] if c["relation"] == "role"]) == 1


def test_a_roots_item_of_an_unknown_type_is_dropped_kept_and_not_listed_to_the_links_pass(env):
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("p1", "person", "Камила Нурланова", Q_WORK), obj("x", "Gizmo", "Штука", Q_IDEA)),
               "links": links(link("l1", "member_of", "p1", "x", Q_WORK))}
    p, outcome = staged_note(env, reader, raw, CID, answers)
    assert outcome.result == "handoff"
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    items = {i["id"]: i for i in draft["items"]}
    assert items["x"]["dropped"] == "unknown_type" and "decision" not in items["x"]
    assert "x |" not in blocks_of(env, outcome.run, "links")["objects"] and items["l1"]["dropped"] == "unknown_reference"
    assert not [o for o in outcome.batch["objects"] if o.get("name") == "Штука"]


def test_system_work_is_made_by_code_in_a_staged_run_so_the_roots_pass_never_shows_it(env):
    reader = StubReader()
    raw = note(reader)
    _, outcome = staged_note(env, reader, raw, CID, {"roots": roots(obj("s", "System work", "Деплой", Q_TASK1)), "links": links()})
    roots_block = blocks_of(env, outcome.run)["registry"]
    assert "System work" not in roots_block and "Meeting" in roots_block
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    item = next(i for i in draft["items"] if i["id"] == "s")
    assert item["reserved"] is True and item["decision"] == "reserved_type"
