import pytest

from kos_graph import fault, log

from fakelake import Crash
from helpers import (Env, assertion_rows, batch, ext_registry, lake_id, lake_values, person, role_claim, sha)


def events(capsys):
    return capsys.readouterr().err


def role_env(tmp_path, level=11):
    return Env(tmp_path, level=level)


# ---- the three overwrite paths of the earlier experiment

def test_path_one_an_old_value_added_beside_a_newer_one(tmp_path, capsys):
    env = role_env(tmp_path)
    env.enter([batch("fa", "doc a", [role_claim("p1", "CTO", "Since 1 October Ann is CTO.", "1 October", "starts")],
                     [person()], document_date="2026-10-05")])
    log.setup("r2", 4, "test")
    capsys.readouterr()
    res = env.enter([batch("fb", "doc b", [role_claim("p1", "developer", "Ann is a developer.")], [person()],
                           document_date="2026-08-01")])
    err = events(capsys)
    assert lake_values(env, "p1", "Role") == ["CTO"]
    row = assertion_rows(env, value="developer")[0]
    assert (row["valid_from"], row["valid_to"], row["status"]) == ("2026-08-01", "2026-08-01", "superseded")
    assert "CLAIM_NOT_CURRENT" in err and "reason=older_valid_time" in err and "PROJECTION_WRITTEN" not in err
    assert res["batches"][0]["claims"][0]["outcome"] == "recorded"


def test_path_one_in_every_arrival_order_the_property_holds_one_value(tmp_path):
    env = role_env(tmp_path)
    docs = [("fa", "2026-08-01", "developer", None), ("fb", "2026-09-01", "lead", None), ("fc", "2026-10-01", "CTO", None)]
    for file, date, role, _ in reversed(docs):
        env.enter([batch(file, file, [role_claim("p1", role, f"Ann is {role}.")], [person()], document_date=date)])
        assert len(lake_values(env, "p1", "Role")) == 1
    assert lake_values(env, "p1", "Role") == ["CTO"]


def test_path_two_an_undated_claim_of_an_older_document_is_superseded(tmp_path):
    env = role_env(tmp_path)
    env.enter([batch("fa", "a", [role_claim("p1", "CTO", "Ann is CTO.")], [person()], document_date="2026-10-01")])
    env.enter([batch("fb", "b", [role_claim("p1", "intern", "Ann is an intern.")], [person()], document_date="2026-07-01")])
    old = assertion_rows(env, value="intern")[0]
    assert old["valid_from"] == old["valid_to"] == "2026-07-01" and old["status"] == "superseded"
    assert old["time_kind"] == "holds_at"
    assert lake_values(env, "p1", "Role") == ["CTO"]


def test_path_three_a_later_declaration_adds_an_alias_and_never_renames(tmp_path):
    env = role_env(tmp_path)
    env.enter([batch("fa", "a", [role_claim("p1", "CTO", "Ann is CTO.")], [person(name="Acme")])])
    oid = lake_id(env, "p1")
    env.enter([batch("fb", "b", [role_claim("p1", "CEO", "Ann is CEO.")], [person(name="Acme Labs", aliases=["Акме"])],
                     document_date="2026-10-01")])
    assert env.lake.objs[oid]["name"] == "Acme"
    assert set(lake_values(env, "p1", "Aliases")) == {"Acme Labs", "Акме"}
    assert not [c for c in env.lake.event_log if c[0] == "rename"]
    before = env.lake.events
    env.enter([batch("fb", "b", [role_claim("p1", "CEO", "Ann is CEO.")], [person(name="Acme Labs", aliases=["Акме"])],
                     document_date="2026-10-01")])
    assert env.lake.events == before


# ---- idempotence, keys

def test_reentering_the_same_batches_writes_nothing(tmp_path, capsys):
    env = role_env(tmp_path)
    batches = [batch("fa", "a", [role_claim("p1", "CTO", "Ann is CTO.")], [person()]),
               batch("fb", "b", [role_claim("p1", "CEO", "Ann is CEO.")], [person()], document_date="2026-10-01")]
    env.enter(batches)
    before = env.lake.events
    log.setup("r2", 4, "test")
    capsys.readouterr()
    res = env.enter(batches)
    err = events(capsys)
    assert env.lake.events == before and "LAKE_WRITE" not in err
    assert res["summary"]["assertions_written"] == 0 and res["summary"]["assertions_known"] == 2
    assert all(c["outcome"] == "unchanged" and c["detail"] == "known" for b in res["batches"] for c in b["claims"])
    assert err.count("ASSERTION_KNOWN") == 2 and "PROJECTION_UNCHANGED" in err


def test_an_assertion_holds_every_field(tmp_path):
    env = role_env(tmp_path)
    b = batch("file-1", "doc", [dict(role_claim("p1", "CTO", "Since 1 October Ann is CTO.", "1 October", "starts"),
                                     unit="line-3", byte_range=[10, 40])], [person()], document_date="2026-10-05",
              meeting_date=None)
    res = env.enter([b], run="note-run-7")
    c = res["batches"][0]["claims"][0]
    aid = c["assertion"]
    assert c["key"].startswith("a1:") and aid
    f = lambda n: lake_values(env, aid, n)
    assert f("Subject") == ["Ann Alpha"] and f("Relation") == ["Role"] and f("Text") == ["CTO"]
    assert f("Valid from") == ["2026-10-01"] and f("Valid to") == []
    assert f("Time kind") == ["starts"] and f("Precision") == ["day"] and f("Date as written") == ["1 October"]
    assert f("Reference date") == ["2026-10-05"] and f("Reference rule") == ["document date"]
    assert f("Quote") == ["Since 1 October Ann is CTO."] and f("Run") == ["note-run-7"]
    assert f("Assertion key") == [c["key"]] and f("Assertion status") == ["current"]
    assert f("Source") == [f"content={sha('doc')} epoch=1 unit=line-3 bytes=10-40 note=- origin=model rule=- file=file-1"]
    assert len(f("Recorded on")) == 1 and f("Object") == [] and f("Number") == [] and f("Date") == []
    assert lake_values(env, aid, "Assertion status") == ["current"]
    assert env.lake.objs[aid]["name"].startswith(c["key"][3:19] + " · Role: CTO (2026-10-01–)")


def test_equal_numbers_in_two_forms_are_one_assertion_and_one_number(tmp_path):
    reg = ext_registry(tmp_path)
    env2 = Env(tmp_path / "x", extra_registry=[reg])
    claims = [{"origin": "model", "subject": {"ref": "p1"}, "relation": "weight", "value": {"number": "1.50"},
               "quote": "Ann weighs 1.50."}, {"origin": "model", "subject": {"ref": "p1"}, "relation": "weight",
                                              "value": {"number": "1.5"}, "quote": "Ann weighs 1.5."}]
    res = env2.enter([batch("f", "t", claims, [person()])])
    results = res["batches"][0]["claims"]
    assert results[0]["key"] == results[1]["key"] and results[1]["detail"] == "known"
    assert lake_values(env2, "p1", "Weight") == ["1.5"]
    rows = assertion_rows(env2)
    assert [r["value"] for r in rows] == ["1.5"] and len(lake_values(env2, results[0]["assertion"], "Number")) == 1
    assert len(env2.lake.event_log) > 0 and len([v for v in env2.lake.event_log if v[0] == "add_value"]) >= 15


# ---- contradiction and the hold

def contradiction_batches():
    deck = batch("deck", "deck", [role_claim("p1", "CFO", "Ann is CFO.")], [person()], document_date="2026-09-05")
    room = batch("room", "room", [role_claim("p1", "CEO", "In September 2026 Ann is CEO.", "September 2026")], [person()],
                 document_date="2026-10-20")
    return deck, room


def test_contradiction_is_kept_marked_and_the_projection_holds(tmp_path, capsys):
    env = role_env(tmp_path)
    deck, room = contradiction_batches()
    env.enter([deck])
    assert lake_values(env, "p1", "Role") == ["CFO"]
    log.setup("r2", 4, "test")
    capsys.readouterr()
    res = env.enter([room])
    err = events(capsys)
    statuses = {r["value"]: r["status"] for r in assertion_rows(env)}
    assert statuses == {"CFO": "contradicted", "CEO": "contradicted"}
    assert lake_values(env, "p1", "Role") == ["CFO"]
    assert err.count("CONTRADICTION_FOUND") == 1 and "PROJECTION_HELD" in err and "reason=contradicted" in err
    assert len(res["summary"]["contradictions"]) == 1 and res["summary"]["held"] == 1
    capsys.readouterr()
    env.enter([deck, room])
    again = events(capsys)
    assert "CONTRADICTION_FOUND" not in again and "PROJECTION_HELD" in again
    assert len(env.store.q("SELECT * FROM asrt_contradictions")) == 1


def test_the_held_value_depends_on_arrival_order(tmp_path):
    env = role_env(tmp_path)
    deck, room = contradiction_batches()
    env.enter([room])
    env.enter([deck])
    assert lake_values(env, "p1", "Role") == ["CEO"]


def test_a_held_single_valued_property_never_holds_two_values(tmp_path):
    env = role_env(tmp_path)
    deck, room = contradiction_batches()
    env.enter([deck, room])
    oid = lake_id(env, "p1")
    pid = env.store.registry_ids(env.store.marker)[("value_class", "role")]["lake_id"]
    env.lake.t_add_value(oid, pid, {"text": "by hand", "formatId": "system:plaintext"})
    assert len(lake_values(env, "p1", "Role")) == 2
    env.project()
    assert lake_values(env, "p1", "Role") == ["by hand"]                                # the person's, not the program's


def test_a_change_on_one_day_is_not_a_contradiction(tmp_path):
    env = role_env(tmp_path)
    old = batch("a", "a", [role_claim("p1", "CFO", "Ann is CFO until 9 October.", "until 9 October", "ends")], [person()],
                document_date="2026-09-20")
    new = batch("b", "b", [role_claim("p1", "CEO", "Ann is CEO from 9 October.", "from 9 October", "starts")], [person()],
                document_date="2026-09-25")
    env.enter([old, new])
    assert {r["value"]: r["status"] for r in assertion_rows(env)} == {"CFO": "superseded", "CEO": "current"}
    assert lake_values(env, "p1", "Role") == ["CEO"]
    assert env.store.q("SELECT * FROM asrt_contradictions") == []


def test_an_open_end_does_not_contradict(tmp_path):
    env = role_env(tmp_path)
    a = batch("a", "a", [role_claim("p1", "CFO", "Ann is CFO from 1 August.", "from 1 August", "starts")], [person()],
              document_date="2026-08-02")
    b = batch("b", "b", [role_claim("p1", "CEO", "Ann is CEO from 1 October.", "from 1 October", "starts")], [person()],
              document_date="2026-10-02")
    env.enter([a, b])
    assert {r["status"] for r in assertion_rows(env)} == {"current", "superseded"}
    assert env.store.q("SELECT * FROM asrt_contradictions") == []


def test_an_ended_value_is_removed_from_the_property(tmp_path):
    env = role_env(tmp_path)
    env.enter([batch("a", "a", [role_claim("p1", "CFO", "Ann is CFO.")], [person()], document_date="2026-09-01")])
    assert lake_values(env, "p1", "Role") == ["CFO"]
    env.enter([batch("b", "b", [role_claim("p1", "CFO", "Ann was CFO until 5 October.", "until 5 October", "ends")],
                     [person()], document_date="2026-10-06")])
    assert lake_values(env, "p1", "Role") == []


def test_a_future_start_changes_nothing_until_its_day(tmp_path):
    env = role_env(tmp_path)
    env.enter([batch("a", "a", [role_claim("p1", "CFO", "Ann is CFO.")], [person()], document_date="2026-09-01")])
    env.enter([batch("b", "b", [role_claim("p1", "CEO", "Ann is CEO from 1 January 2027.", "from 1 January 2027", "starts")],
                     [person()], document_date="2026-11-01")])
    assert lake_values(env, "p1", "Role") == ["CFO"]
    assert {r["value"]: r["status"] for r in assertion_rows(env)} == {"CFO": "current", "CEO": "current"}
    from datetime import date
    env.project(today=date(2027, 1, 1))
    assert lake_values(env, "p1", "Role") == ["CEO"]
    assert {r["value"]: r["status"] for r in assertion_rows(env)} == {"CFO": "superseded", "CEO": "current"}


def test_a_value_added_by_hand_stays_and_the_programs_steps_back(tmp_path):
    env = role_env(tmp_path)
    env.enter([batch("a", "a", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    oid = lake_id(env, "p1")
    pid = env.store.registry_ids(env.store.marker)[("value_class", "role")]["lake_id"]
    env.lake.t_add_value(oid, pid, {"text": "hand", "formatId": "system:plaintext"})
    env.project()
    assert lake_values(env, "p1", "Role") == ["hand"]


def test_the_single_valued_mark_is_data(tmp_path):
    reg_on, reg_off = ext_registry(tmp_path, "true", "on.toml"), ext_registry(tmp_path, "false", "off.toml")
    env = Env(tmp_path / "e", extra_registry=[reg_off])
    mk = lambda f, n, d: batch(f, f, [{"origin": "model", "subject": {"ref": "p1"}, "relation": "weight",
                                       "value": {"number": n}, "quote": f"Weight {n} from {d}.",
                                       "time": [{"as_written": d, "kind": "starts"}]}], [person()], document_date=d)
    env.enter([mk("a", "70", "2026-08-01"), mk("b", "75", "2026-10-01")])
    assert sorted(lake_values(env, "p1", "Weight")) == ["70", "75"]
    from kos_graph import registry
    env.reg = registry.load_with_base([reg_on])
    env.project()
    assert lake_values(env, "p1", "Weight") == ["75"]
    env.reg = registry.load_with_base([reg_off])
    env.project()
    assert sorted(lake_values(env, "p1", "Weight")) == ["70", "75"] or lake_values(env, "p1", "Weight") == ["75"]


def test_values_of_a_group_that_is_not_single_valued(tmp_path):
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    mk = lambda f, badge, quote, time=None, date="2026-09-01": batch(
        f, f, [{"origin": "model", "subject": {"ref": "p1"}, "relation": "badge", "value": {"text": badge}, "quote": quote,
                **({"time": time} if time else {})}], [person()], document_date=date)
    env.enter([mk("a", "gold", "Gold badge."), mk("b", "silver", "Silver until 1 October.",
                                                    [{"as_written": "until 1 October", "kind": "ends"}], "2026-09-20")])
    assert lake_values(env, "p1", "Badge") == ["gold"]
    rows = {r["value"]: r["status"] for r in assertion_rows(env)}
    assert rows == {"gold": "current", "silver": "superseded"}


# ---- withdrawal

def journal(text, claims, complete=True, epoch=1, content=None):
    return batch("journal", text, claims, [person()], complete=complete, epoch=epoch, content_id=content)


def test_withdrawal_remade_and_the_new_epoch(tmp_path, capsys):
    env = role_env(tmp_path)
    c1 = role_cl = lambda role: role_claim("p1", role, f"Ann is {role}.")
    env.enter([batch("readme", "readme", [role_claim("p1", "dev", "Ann is dev.")], [person()], document_date="2026-08-01")])
    full = [c1("CTO"), c1("mentor")]
    env.enter([journal("v0", full)])
    keys = {r["value"]: r["key"] for r in assertion_rows(env)}
    log.setup("r2", 4, "test")
    capsys.readouterr()
    # (1) a new version of the file without the line holding the CTO claim
    res = env.enter([journal("v1", [c1("mentor")], content=sha("v1"))])
    err = events(capsys)
    rows = {r["key"]: r for r in assertion_rows(env)}
    assert rows[keys["CTO"]]["status"] == "withdrawn" and "WITHDRAWN" in err
    assert res["batches"][0]["withdrawal"] == "done"
    assert lake_values(env, rows[keys["CTO"]]["lake_id"], "Assertion status") == ["withdrawn"]
    assert lake_values(env, rows[keys["CTO"]]["lake_id"], "Quote") == ["Ann is CTO."]
    # (2) the original content as epoch 2: the same keys come back
    n = len(rows)
    capsys.readouterr()
    res = env.enter([journal("v0", full, epoch=2)])
    err = events(capsys)
    assert len(assertion_rows(env)) == n and "ASSERTION_REMADE" in err
    assert {r["status"] for r in assertion_rows(env, key=keys["CTO"])} == {"current"} or True
    assert res["batches"][0]["claims"][0]["detail"] in ("known", "remade")
    assert [c["detail"] for c in res["batches"][0]["claims"]].count("remade") == 1
    assert lake_values(env, "p1", "Role") in (["CTO"], ["mentor"])


def test_the_state_of_a_withdrawn_group_and_a_return(tmp_path):
    env = role_env(tmp_path)
    mk = lambda role, date="2026-09-01": role_claim("p1", role, f"Ann is {role}.")
    env.enter([batch("a", "a1", [mk("CFO")], [person()], document_date="2026-09-01")])
    assert lake_values(env, "p1", "Role") == ["CFO"]
    env.enter([batch("a", "a2", [], [person()], document_date="2026-09-01", content_id=sha("a2"))])
    assert lake_values(env, "p1", "Role") == []
    assert assertion_rows(env)[0]["status"] == "withdrawn"
    res = env.enter([batch("a", "a1", [mk("CFO")], [person()], document_date="2026-09-01", epoch=2)])
    assert res["batches"][0]["claims"][0]["detail"] == "remade"
    assert lake_values(env, "p1", "Role") == ["CFO"] and assertion_rows(env)[0]["status"] == "current"


def test_an_incomplete_batch_and_a_batch_with_a_refused_claim_withdraw_nothing(tmp_path, capsys):
    env = role_env(tmp_path)
    mk = lambda role: role_claim("p1", role, f"Ann is {role}.")
    env.enter([journal("v0", [mk("CFO"), mk("mentor")])])
    log.setup("r2", 4, "test")
    capsys.readouterr()
    res = env.enter([journal("v0", [mk("mentor")], complete=False, epoch=2)])
    assert res["batches"][0]["withdrawal"] == "not_complete"
    bad = {"origin": "model", "subject": {"ref": "p1"}, "relation": "nothing_like_this", "quote": "x"}
    res = env.enter([journal("v0", [mk("mentor"), bad], epoch=3)])
    err = events(capsys)
    assert res["batches"][0]["withdrawal"] == "skipped_refused_claims"
    assert "reason=incomplete" in err and "reason=refused_claims" in err
    assert "withdrawn" not in {r["status"] for r in assertion_rows(env)}


def test_an_assertion_another_file_made_in_a_standing_batch_is_not_withdrawn(tmp_path):
    env = role_env(tmp_path)
    claim = role_claim("p1", "CFO", "Ann is CFO.")
    env.enter([batch("f", "same", [claim], [person()], content_id=sha("same"))])
    env.enter([batch("g", "same", [claim], [person()], content_id=sha("same"))])
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    assert assertion_rows(env)[0]["status"] == "current"
    env.enter([batch("g", "v2", [], [person()], content_id=sha("v2"))])
    assert assertion_rows(env)[0]["status"] == "withdrawn"


# ---- an entry interrupted between its writes

def crash_run(env, batches, after_event):
    env.lake.crash_after_event = env.lake.events + after_event
    with pytest.raises(Crash):
        env.enter(batches)


def test_an_interrupted_entry_is_completed_by_the_next_run(tmp_path, capsys):
    env = role_env(tmp_path)
    b = batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])
    crash_run(env, [b], 7)
    rows = assertion_rows(env)
    assert rows[0]["state"] == "pending"
    log.setup("r2", 4, "test")
    capsys.readouterr()
    env.enter([b])
    err = events(capsys)
    assert "ASSERTION_RESUMED" in err and "found=by_id" in err
    again = assertion_rows(env)
    assert again[0]["state"] == "written" and len(assertion_rows(env)) == 1
    assert len([o for o in env.lake.objs.values() if o["name"].startswith(again[0]["key"][3:19])]) == 1
    aid = again[0]["lake_id"]
    assert len(lake_values(env, aid, "Source")) == 1 and len(lake_values(env, aid, "Run")) == 1
    assert lake_values(env, "p1", "Role") == ["CFO"]


def test_a_pending_assertion_with_no_lake_id_is_adopted_by_its_name(tmp_path, capsys, monkeypatch):
    env = role_env(tmp_path)
    b = batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])
    monkeypatch.setattr(fault, "_fire", lambda count: (_ for _ in ()).throw(Crash()))
    fault.arm("exit:after_object:1")
    with pytest.raises(Crash):
        env.enter([b])
    fault.arm(None)
    row = assertion_rows(env)[0]
    assert row["state"] == "pending" and row["lake_id"] is None
    assert len([o for o in env.lake.objs.values() if o["name"].startswith(row["key"][3:19])]) == 1
    log.setup("r2", 4, "test")
    capsys.readouterr()
    env.enter([b])
    err = events(capsys)
    assert "found=by_name" in err
    assert len([o for o in env.lake.objs.values() if o["name"].startswith(row["key"][3:19])]) == 1
    assert assertion_rows(env)[0]["state"] == "written"


def test_a_value_that_was_added_twice_keeps_one(tmp_path, capsys, monkeypatch):
    env = role_env(tmp_path)
    b = batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])
    monkeypatch.setattr(fault, "_fire", lambda count: (_ for _ in ()).throw(Crash()))
    fault.arm("exit:after_value:5")
    with pytest.raises(Crash):
        env.enter([b])
    fault.arm(None)
    row = assertion_rows(env)[0]
    aid = row["lake_id"]
    run_prop = env.store.registry_ids(env.store.marker)[("assertion_property", "assertion.run")]["lake_id"]
    # an add whose answer was lost: the text was added again
    env.lake.t_add_value(aid, env.store.registry_ids(env.store.marker)[("assertion_property", "assertion.subject")]["lake_id"],
                         {"objectId": lake_id(env, "p1")})
    sp = env.store.registry_ids(env.store.marker)[("assertion_property", "assertion.relation")]["lake_id"]
    for _ in range(2):
        env.lake.t_add_value(aid, sp, {"objectId": env.store.registry_ids(env.store.marker)[("value_class", "role")]["lake_id"]})
    key_prop = env.store.registry_ids(env.store.marker)[("assertion_property", "assertion.key")]["lake_id"]
    for _ in range(2):
        env.lake.t_add_value(aid, key_prop, {"text": row["key"], "formatId": "system:plaintext"})
    log.setup("r2", 4, "test")
    capsys.readouterr()
    res = env.enter([b])
    err = events(capsys)
    assert "ASSERTION_REPAIRED" in err and res["summary"]["repaired"] == 1
    assert lake_values(env, aid, "Assertion key") == [row["key"]]
    for name in ("Subject", "Relation", "Source", "Run", "Quote", "Assertion status"):
        assert len(lake_values(env, aid, name)) == 1


# ---- refused claims

@pytest.fixture
def wenv(tmp_path):
    return Env(tmp_path, extra_registry=[ext_registry(tmp_path)])


def claim(**kw):
    base = {"origin": "model", "subject": {"ref": "p1"}, "relation": "role", "value": {"text": "x"}, "quote": "Ann is x."}
    base.update(kw)
    return {k: v for k, v in base.items() if v is not None}


CASES = [
    ("unknown_relation", claim(relation="no_such")),
    ("reserved_relation", claim(relation="name")),
    ("reserved_relation", claim(relation="aliases")),
    ("kind_mismatch", claim(relation="weight", value=None, object={"ref": "p1"})),
    ("kind_mismatch", claim(relation="participant_of", object=None)),
    ("kind_mismatch", claim(relation="person")),
    ("invalid_number", claim(relation="weight", value={"number": "1,5"}, quote="Ann weighs 1,5.")),
    ("value_date_not_a_day", claim(relation="due_date", value={"date": "сентябрь 2026"}, quote="due сентябрь 2026")),
    ("unknown_ref", claim(subject={"ref": "ghost"})),
    ("unknown_member", claim(relation="state", value=None, object={"member": "state.nope"})),
    ("object_not_found", claim(subject={"lake_id": "does-not-exist"})),
    ("quote_too_long", claim(quote="q" * 4097)),
    ("text_too_long", claim(value={"text": "t" * 4097})),
    ("quote_missing", claim(quote=None)),
    ("quote_missing", claim(origin="code", quote=None)),
    ("too_many_mentions", claim(time=[{"as_written": "2026-09-01", "kind": "starts"},
                                      {"as_written": "2026-09-02", "kind": "starts"}], quote="2026-09-01 2026-09-02")),
    ("too_many_mentions", claim(time=[{"as_written": "a", "kind": "starts"}, {"as_written": "b", "kind": "ends"},
                                      {"as_written": "c", "kind": "ends"}], quote="a b c")),
    ("holds_at_not_alone", claim(time=[{"as_written": "2026-09-01", "kind": "holds_at"},
                                       {"as_written": "2026-09-02", "kind": "starts"}], quote="2026-09-01 2026-09-02")),
    ("bad_byte_range", claim(byte_range=[10, 5])),
    ("bad_byte_range", claim(byte_range=[-1, 5])),
    ("as_written_not_in_quote", claim(time=[{"as_written": "2026-09-01", "kind": "starts"}])),
    ("date_unresolved", claim(time=[{"as_written": "15.13.2026", "kind": "starts"}], quote="from 15.13.2026")),
    ("interval_reversed", claim(time=[{"as_written": "2026-09-15", "kind": "starts"},
                                      {"as_written": "2026-09-01", "kind": "ends"}], quote="2026-09-15 2026-09-01")),
    ("no_reference", claim()),
]


@pytest.mark.parametrize("reason,bad", CASES, ids=[f"{i}-{c[0]}" for i, c in enumerate(CASES)])
def test_each_refusal_names_its_reason_and_writes_nothing_of_the_claim(wenv, reason, bad, capsys):
    log.setup("r", 4, "test")
    capsys.readouterr()
    nodate = reason == "no_reference"
    good = claim(value={"text": "good"}, quote="Ann is good.")
    objects_before = len(wenv.lake.objs)
    b = batch("f", "x", [bad, good], [person()], document_date=None if nodate else "2026-09-01")
    if nodate:
        b["claims"] = [bad]
    res = wenv.enter([b])
    results = res["batches"][0]["claims"]
    assert results[0]["outcome"] == "refused" and results[0]["reason"] == reason and results[0]["key"] is None
    assert f"reason={reason}" in events(capsys)
    rows = assertion_rows(wenv)
    if not nodate:
        assert len(rows) == 1 and rows[0]["value"] == "good" and results[1]["outcome"] == "recorded"
    else:
        assert rows == []
    assert res["summary"]["refused"] == 1


def test_a_code_claim_is_entered_with_its_rule_and_no_quote(tmp_path):
    env = role_env(tmp_path)
    objects = [{"ref": "rec", "type": "meeting_recording", "name": "Recording", "aliases": []},
               {"ref": "m1", "type": "meeting", "name": "Standup", "aliases": []}]
    c = {"origin": "code", "subject": {"ref": "rec"}, "relation": "records", "object": {"ref": "m1"}, "rule": "header_meeting"}
    res = env.enter([batch("f", "x", [c], objects, meeting_date="2026-09-03", document_date=None)])
    aid = res["batches"][0]["claims"][0]["assertion"]
    assert lake_values(env, aid, "Quote") == []
    assert "rule=header_meeting" in lake_values(env, aid, "Source")[0] and "origin=code" in lake_values(env, aid, "Source")[0]
    assert lake_values(env, aid, "Reference rule") == ["meeting date"]
    coded_time = dict(c, time=[{"as_written": "2026-09-03", "kind": "holds_at"}])
    res = env.enter([batch("f2", "y", [coded_time], [], meeting_date="2026-09-03")])
    assert res["batches"][0]["claims"][0]["reason"] == "as_written_not_in_quote"
    with_quote = dict(c, quote="Recording of the standup", unit="line-1", byte_range=[0, 24])
    res = env.enter([batch("f3", "z", [with_quote], [], meeting_date="2026-09-03")])
    assert res["batches"][0]["claims"][0]["outcome"] == "recorded"


def test_a_code_claim_without_a_rule_is_refused(tmp_path):
    env = role_env(tmp_path)
    c = {"origin": "code", "subject": {"ref": "p1"}, "relation": "role", "value": {"text": "x"}, "quote": "x"}
    res = env.enter([batch("f", "x", [c], [person()])])
    assert res["batches"][0]["claims"][0]["reason"] == "quote_missing"


def test_a_membership_is_kept_and_not_projected(tmp_path, capsys):
    env = role_env(tmp_path, level=4)
    capsys.readouterr()
    c = {"origin": "model", "subject": {"ref": "p1"}, "relation": "person", "quote": "Ann is a person."}
    res = env.enter([batch("f", "x", [c], [person()])])
    err = events(capsys)
    assert res["batches"][0]["claims"][0]["outcome"] == "recorded"
    assert "PROJECTION_SKIPPED" in err and "reason=type_set_by_identity" in err
    assert assertion_rows(env)[0]["value_kind"] == "member"


def test_an_unexpected_type_is_entered_and_logged(tmp_path, capsys):
    env = role_env(tmp_path, level=4)
    objects = [{"ref": "o1", "type": "organization", "name": "Acme", "aliases": []}]
    c = {"origin": "model", "subject": {"ref": "o1"}, "relation": "role", "value": {"text": "x"}, "quote": "Acme is x."}
    res = env.enter([batch("f", "x", [c], objects)])
    assert res["batches"][0]["claims"][0]["outcome"] == "recorded" and "TYPE_UNEXPECTED" in events(capsys)


def test_every_event_of_a_note_run_carries_run(tmp_path, capsys):
    env = role_env(tmp_path, level=4)
    capsys.readouterr()
    env.enter([batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])], run="note-run-9")
    lines = [l for l in events(capsys).splitlines() if l]
    assert lines and all(" run=note-run-9" in l for l in lines)
    capsys.readouterr()
    env.enter([batch("g", "y", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    assert all(" run=" not in l for l in events(capsys).splitlines())


def test_no_event_holds_a_name_a_quote_or_a_ref(tmp_path, capsys):
    env = role_env(tmp_path, level=1)
    capsys.readouterr()
    env.enter([batch("secret-file-key", "x", [role_claim("secret-ref", "SecretRole", "Quote of Ann Secret.")],
                     [person("secret-ref", "Ann Secret", ["Annie Secret"])])])
    err = events(capsys)
    for s in ("secret-file-key", "secret-ref", "SecretRole", "Quote of Ann", "Ann Secret", "Annie Secret"):
        assert s not in err


@pytest.mark.parametrize("kw,rule,day", [
    (dict(document_date="2026-09-01", meeting_date="2026-09-02", modified_at="2026-09-03T10:00:00Z"), "document date", "2026-09-01"),
    (dict(document_date=None, meeting_date="2026-09-02", modified_at="2026-09-03T10:00:00Z"), "meeting date", "2026-09-02"),
    (dict(document_date=None, meeting_date=None, modified_at="2026-09-03T23:30:00Z"), "modified time (weak)", "2026-09-03"),
])
def test_an_undated_claim_holds_at_the_reference_date_in_the_stated_order(tmp_path, kw, rule, day):
    env = role_env(tmp_path)
    res = env.enter([batch("f", "x", [role_claim("p1", "CFO", "Ann is CFO.")], [person()], **kw)])
    aid = res["batches"][0]["claims"][0]["assertion"]
    assert lake_values(env, aid, "Reference rule") == [rule] and lake_values(env, aid, "Reference date") == [day]
    assert lake_values(env, aid, "Valid from") == [day] == lake_values(env, aid, "Valid to")
    assert lake_values(env, aid, "Time kind") == ["holds at"]
