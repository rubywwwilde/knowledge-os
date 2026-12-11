import datetime as dt

import pytest

from kos_graph import history
from kos_graph.errors import InputRefused
from kos_graph.session import Session

from helpers import Env, batch, lake_id, person, role_claim, sha


def read(env, ref_or_id, as_of, all_=False):
    S = Session(env.store, None, env.reg, None, None, client=env.client)
    oid = ref_or_id if ref_or_id in env.lake.objs else lake_id(env, ref_or_id)
    return history.read_history(S, oid, dt.date.fromisoformat(as_of), all_)


def cls(out, key):
    return next(c for c in out["classes"] if c["key"] == key)


def contradiction_env(tmp_path):
    env = Env(tmp_path)
    env.enter([batch("deck", "deck", [dict(role_claim("p1", "CFO", "Ann is CFO.", None), unit="line-4", byte_range=[3, 14])],
                     [person()], document_date="2026-09-05")])
    env.enter([batch("room", "room", [role_claim("p1", "CEO", "In September 2026 Ann is CEO.", "September 2026")], [person()],
                     document_date="2026-10-20")])
    return env


@pytest.mark.parametrize("as_of", ["2026-09-05", "2026-11-09"])
def test_history_of_a_contradiction(tmp_path, as_of):
    env = contradiction_env(tmp_path)
    out = read(env, "p1", as_of)
    role = cls(out, "role")
    assert [v["value"] for v in role["values"]] == ["CEO"]
    assert [v["value"] for v in role["contradicted_by"]] == ["CFO"]
    assert role["projected"] == ["CFO"] and role["single_valued"]
    src = role["contradicted_by"][0]["sources"][0]
    assert src["quote"] == "Ann is CFO." and src["unit"] == "line-4" and src["byte_range"] == [3, 14]
    assert src["content_id"] == sha("deck") and src["file"] == "deck" and src["origin"] == "model"
    assert role["values"][0]["precision"] == "month" and role["values"][0]["status"] == "contradicted"
    assert out["object"]["name"] == "Ann Alpha"


def test_history_by_valid_time_of_documents_of_any_date(tmp_path):
    env = Env(tmp_path)
    env.enter([batch("a", "a", [role_claim("p1", "intern", "Ann is an intern from 1 June.", "from 1 June", "starts")],
                     [person()], document_date="2026-06-02")])
    env.enter([batch("b", "b", [role_claim("p1", "CTO", "Ann is CTO from 1 October.", "from 1 October", "starts")],
                     [person()], document_date="2026-10-02")])
    values = lambda d: [v["value"] for v in cls(read(env, "p1", d), "role")["values"]]
    assert values("2026-05-01") == [] and values("2026-07-01") == ["intern"] and values("2026-10-01") == ["CTO"]
    assert values("2026-11-09") == ["CTO"]
    sources = cls(read(env, "p1", "2026-11-09"), "role")["values"][0]["sources"]
    assert len(sources) == 1 and sources[0]["assertion"]


def test_a_withdrawn_assertion_is_never_a_value_or_a_source(tmp_path):
    env = Env(tmp_path)
    env.enter([batch("a", "a1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    env.lake.objs[lake_id(env, "p1")]["name"] = "Ann A."          # renamed in the app: touched, so not trashed (SPEC-069 amendment 37)
    env.enter([batch("a", "a2", [], [person()], content_id=sha("a2"))])
    out = read(env, "p1", "2026-11-09", all_=True)
    assert cls(out, "role")["values"] == [] and cls(out, "role")["projected"] == []
    assert [x["status"] for x in out["all"]] == ["withdrawn"]


def test_an_ended_value_names_its_day(tmp_path):
    env = Env(tmp_path)
    env.enter([batch("a", "a", [role_claim("p1", "CFO", "Ann was CFO until 5 October.", "until 5 October", "ends")],
                     [person()], document_date="2026-10-06")])
    role = cls(read(env, "p1", "2026-11-09"), "role")
    assert role["values"] == [] and role["ended"] == "2026-10-05"
    assert [v["value"] for v in cls(read(env, "p1", "2026-10-05"), "role")["values"]] == ["CFO"]


def test_object_without_assertions_and_unknown_objects(tmp_path):
    env = Env(tmp_path)
    plain = env.lake.t_create_object("Plain")["id"]
    out = read(env, plain, "2026-11-09")
    assert out["classes"] == [] and out["object"]["name"] == "Plain"
    S = Session(env.store, None, env.reg, None, None, client=env.client)
    with pytest.raises(InputRefused) as e:
        history.read_history(S, "nothing-here", dt.date(2026, 11, 9))
    assert e.value.reason == "object_not_found" and e.value.exit_code == 6


def test_history_writes_nothing(tmp_path):
    env = contradiction_env(tmp_path)
    before = env.lake.events
    read(env, "p1", "2026-11-09", True)
    assert env.lake.events == before


def test_lines_for_a_person(tmp_path):
    env = contradiction_env(tmp_path)
    text = history.format_lines(read(env, "p1", "2026-11-09"))
    assert "Ann Alpha" in text and "contradicted by CFO" in text
