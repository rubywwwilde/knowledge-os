"""SPEC-069 amendment 37, AC-29 to AC-31 (injected and command tests on invented data): empty objects go to the trash, logged and
restorable; a task is named by its action, and code only warns; a deadline is a Due date value, and a retry names the field, the value
sent and the allowed values. The stub Lake records each write and answers `trash`, `restore` and `get_object` as the app's tools do."""

import json

from kos_graph import cli
from kos_graph.extraction import draft as draft_mod, model as model_mod, prompt as prompt_mod, tasknames
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.registry_view import DEFINITIONS
from kos_graph.harness import passes

from helpers import Env, batch, lake_id, person, role_claim, sha

from test_cli import URL
PRODUCT = ("A product, tool, app or service that is made, sold or used; not an idea, teaching, principle or term that a text names or "
           "explains, nor a written work such as a book, article or essay.")


def writes(env, tool):
    return [c for c in env.lake.calls if c[0] == tool]


def trashed_once(tmp_path):
    env = Env(tmp_path, level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    out = env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    return env, out


# ---- AC-29

def test_ac29_i_product_leaves_out_written_works():
    assert DEFINITIONS["product"] == PRODUCT


def test_ac29_ii_an_object_whose_every_assertion_is_withdrawn_goes_to_the_trash(tmp_path, capsys):
    env, out = trashed_once(tmp_path)
    lid = lake_id(env, "p1")
    assert len(writes(env, "trash")) == 1 and env.lake.objs[lid]["trashed"]
    rows = env.store.q("SELECT * FROM asrt_emptied")
    assert len(rows) == 1 and rows[0]["lake_id"] == lid and rows[0]["assertions"] == 1 and rows[0]["trashed_at"]
    assert out["summary"]["objects_trashed"] == 1
    err = capsys.readouterr().err
    assert "OBJECT_TRASHED" in err and f"lake_id={lid}" in err and "Ann Alpha" not in err


def test_ac29_iii_an_object_touched_in_the_app_is_kept(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    env.lake.objs[lake_id(env, "p1")]["name"] = "Ann A."                       # renamed in the app
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    assert not writes(env, "trash") and "EMPTY_KEPT" in capsys.readouterr().err


def test_ac29_iv_an_incomplete_batch_trashes_nothing(tmp_path):
    env = Env(tmp_path, level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"), complete=False)])
    assert not writes(env, "trash") and not env.store.q("SELECT * FROM asrt_emptied")


def test_ac29_v_the_command_restores_and_history_reads_the_trash_and_the_restore(tmp_path, capsys):
    env, _ = trashed_once(tmp_path)
    lid = lake_id(env, "p1")
    data = str(tmp_path / "store")
    env.store.close()
    capsys.readouterr()
    code = cli.main(["emptied", "restore", "--data", data, "--mcp", URL, "--test-lake", "--object", lid], transport=env.lake)
    assert code == 6 and "reason=by_missing" in capsys.readouterr().err and not writes(env, "restore")
    code = cli.main(["emptied", "restore", "--data", data, "--mcp", URL, "--test-lake", "--object", "nothing-here", "--by", "tester",
                     "--basis", "invented"], transport=env.lake)
    assert code == 6 and "reason=object_unknown" in capsys.readouterr().err
    code = cli.main(["emptied", "restore", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, "--by", "tester", "--basis",
                     "invented"], transport=env.lake)
    err = capsys.readouterr().err
    assert code == 0 and len(writes(env, "restore")) == 1 and not env.lake.objs[lid]["trashed"]
    assert "OBJECT_RESTORED" in err and "reason=command" in err
    code = cli.main(["emptied", "restore", "--data", data, "--mcp", URL, "--test-lake", "--object", lid, "--by", "tester", "--basis",
                     "invented"], transport=env.lake)
    assert code == 6 and "reason=not_trashed" in capsys.readouterr().err
    code = cli.main(["history", "--url", URL, "--data", data, "--object", lid, "--as-of", "2026-11-09", "--json"], transport=env.lake)
    h = json.loads(capsys.readouterr().out)
    (change,) = h["trash_changes"]
    assert change["trashed_at"] and (change["restored_by"], change["restored_who"], change["restored_basis"]) == ("command", "tester", "invented")
    code = cli.main(["emptied", "list", "--data", data, "--json"], transport=env.lake)
    listed = json.loads(capsys.readouterr().out)["emptied"]
    assert [(r["lake_id"], r["state"], r["name"]) for r in listed] == [(lid, "restored", None)]


def test_ac29_vi_an_app_restore_is_recorded_by_the_list_with_the_lake(tmp_path, capsys):
    env, _ = trashed_once(tmp_path)
    lid = lake_id(env, "p1")
    env.lake.objs[lid]["trashed"] = False                                   # the owner restored it in the app
    data = str(tmp_path / "store")
    env.store.close()
    capsys.readouterr()
    assert cli.main(["emptied", "list", "--data", data, "--mcp", URL, "--json"], transport=env.lake) == 4      # R5-1 S-3: the guard
    assert "reason=flag_missing" in capsys.readouterr().err
    assert cli.main(["emptied", "list", "--data", data, "--json"], transport=env.lake) == 0
    assert json.loads(capsys.readouterr().out)["emptied"][0]["restored_by"] is None                     # nothing recorded
    assert cli.main(["emptied", "list", "--data", data, "--mcp", URL, "--test-lake", "--json"], transport=env.lake) == 0
    listed = json.loads(capsys.readouterr().out)["emptied"]
    assert listed[0]["restored_by"] == "app"


def test_ac29_vii_a_later_claim_by_lake_id_restores_first(tmp_path, capsys):
    env, _ = trashed_once(tmp_path)
    lid = lake_id(env, "p1")
    claim = {"origin": "model", "subject": {"lake_id": lid}, "relation": "role", "value": {"text": "CTO"}, "quote": "Ann is CTO."}
    out = env.enter([batch("g", "w1", [claim], [{"lake_id": lid, "aliases": []}])])
    assert len(writes(env, "restore")) == 1 and not env.lake.objs[lid]["trashed"]
    assert out["summary"]["refused"] == 0 and out["summary"]["objects_restored"] == 1
    row = env.store.q("SELECT * FROM asrt_emptied")[0]
    assert row["restored_by"] == "claim" and row["restore_content_id"] == sha("w1")
    assert "reason=claimed" in capsys.readouterr().err


# ---- AC-30

def test_ac30_i_the_task_name_sentence_is_in_every_names_paragraph():
    sentence = passes.TASK_NAME_SENTENCE
    assert sentence in prompt_mod.PROMPT and sentence in prompt_mod.ROOTS_PROMPT and sentence in passes.NAMES


def task_items(name, doer_label):
    return [{"id": "o1", "kind": "object", "type": "task", "name": name, "aliases": [], "match": "new", "quote": name},
            {"id": "l1", "kind": "link", "type": "assigned_to", "from": "o1", "to": doer_label, "quote": name}]


def test_ac30_ii_iii_a_doer_in_the_name_is_warned_never_rewritten(tmp_path):
    env = Env(tmp_path, level=4)
    index = ObjectIndex(env.store)
    with env.store.tx():
        owner = index.add_object("person", "Dauren Alzhanov", ["Даурен Альжанов", "Даурен"], run="r0", owner=True)
        tobin = index.add_object("person", "Tobin Vale", [], run="r0")
    items = task_items("Даурен покажет архитектуру Hermes", "K-0000")
    assert tasknames.check(items, index, {"K-0000": owner.object_id}) == 1 and items[0]["name_has_doer"] is True
    assert items[0]["name"] == "Даурен покажет архитектуру Hermes"
    clean = task_items("показать архитектуру Hermes", "K-0000")
    assert tasknames.check(clean, index, {"K-0000": owner.object_id}) == 0 and "name_has_doer" not in clean[0]
    other = task_items("send the venue contract to Mira", "K-0001")
    assert tasknames.check(other, index, {"K-0001": tobin.object_id}) == 0
    alone = task_items("Даурен покажет архитектуру Hermes", "K-0000")[:1]
    assert tasknames.check(alone, index, {"K-0000": owner.object_id}) == 0


# ---- AC-31

def test_ac31_i_the_deadline_sentence_is_in_every_date_line():
    assert passes.DEADLINE_SENTENCE in passes.DATE_LINE
    assert "A deadline, the date by which a task is to be done, is never a date item" in passes.BACKFILL_DATE_LINE
    assert passes.DEADLINE_SENTENCE in prompt_mod.PROMPT
    assert "A deadline, the date by which a task is to be done, is never a date item" in prompt_mod.BACKFILL_PROMPT


def test_ac31_ii_iii_the_retry_names_the_field_the_value_sent_and_the_allowed_values():
    rejected = draft_mod.AnswerRejected("field_type", "items[2].date_kind", given="due", allowed=("starts", "ends", "holds at"))
    hint = model_mod.retry_hint(rejected)
    assert 'items[2].date_kind' in hint and 'you gave "due"' in hint and 'allowed: "starts", "ends", "holds at"' in hint
    unknown = model_mod.retry_hint(draft_mod.AnswerRejected("unknown_reference", "items[1].about", given="K-0099"))
    assert 'you gave "K-0099"' in unknown and "allowed" not in unknown


def test_ac31_v_a_harness_remark_row_names_the_field_and_its_values():
    remark = passes.Remark("o1", "date", "field_type", True, False, 1, "date_kind", ("starts", "ends", "holds at"))
    row = remark.row()
    assert row["field"] == "date_kind" and list(row["allowed"]) == ["starts", "ends", "holds at"]


# ---- round 6: the reviews of round 5

def test_ac29_ii_history_reads_an_object_in_the_trash(tmp_path, capsys):
    env, _ = trashed_once(tmp_path)
    lid = lake_id(env, "p1")
    data = str(tmp_path / "store")
    env.store.close()
    capsys.readouterr()
    code = cli.main(["history", "--url", URL, "--data", data, "--object", lid, "--as-of", "2026-11-09", "--json", "--all"],
                    transport=env.lake)
    h = json.loads(capsys.readouterr().out)
    assert code == 0 and h["object"]["in_trash"] is True and len(h["trash_changes"]) == 1
    assert any(a["status"] == "withdrawn" for a in h["all"])
    env.lake.objs[lid]["trashed"] = True
    other = Env(tmp_path / "other", level=4)                    # an object in the trash that code did not trash is not found
    other.enter([batch("g", "w1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    olid = lake_id(other, "p1")
    other.lake.objs[olid]["trashed"] = True
    odata = str(tmp_path / "other" / "store")
    other.store.close()
    capsys.readouterr()
    assert cli.main(["history", "--url", URL, "--data", odata, "--object", olid, "--as-of", "2026-11-09", "--json"],
                    transport=other.lake) == 6


def test_s4_the_lists_refuse_a_store_below_step_7(tmp_path, capsys):
    from kos_graph.store import Store
    data = tmp_path / "old"
    store = Store.open(data)
    store.conn.execute("UPDATE meta SET value='6' WHERE key='schema_version'")
    store.conn.commit()
    store.close()
    for command in (["retype", "list"], ["emptied", "list"]):
        capsys.readouterr()
        code = cli.main([*command, "--data", str(data)], transport=None)
        err = capsys.readouterr().err
        assert code == 6 and "reason=store_too_old" in err and "OperationalError" not in err


def run_row(env, run, version):
    env.store.conn.execute("INSERT INTO run_runs (run, run_id, trigger, source_content_id, extractor_version, prompt_digest, "
                           "registry_version, model, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                           (run, run, "test", "c", version, "digest-" + version, "0.1", "none", "2027-01-01T00:00:00Z"))
    env.store.conn.commit()


def written_by(env, run, file):
    digest = env.store.one("SELECT digest FROM asrt_batches WHERE file=? AND complete=1 ORDER BY batch_id DESC LIMIT 1", (file,))["digest"]
    env.store.conn.execute("INSERT INTO run_writes (run, batch_digest, batch_json, refs_json, answers_json, at) VALUES (?,?,?,?,?,?)",
                           (run, digest, "{}", "{}", "[]", "2027-01-01T00:00:00Z"))
    env.store.conn.commit()


def people(n, keep=()):
    objects = [person(f"p{i}", f"Invented Person{chr(65 + i // 26)}{chr(65 + i % 26)}") for i in range(n)]
    claims = [role_claim(f"p{i}", "CFO", f"Person {i} is CFO.") for i in range(n) if not keep or i in keep]
    return objects, claims


def held_stand(tmp_path, n, keep, first="3.11", second="3.11", run2="r2"):
    """`n` people with one role each, entered by run r1; then run `run2` keeps the roles of `keep` only."""
    env = Env(tmp_path, level=4)
    run_row(env, "r1", first)
    objects, claims = people(n)
    env.enter([batch("f", "v1", claims, objects)], run="r1")
    written_by(env, "r1", "f")
    if run2:
        run_row(env, run2, second)
    objects, claims = people(n, keep)
    out = env.enter([batch("f", "v2", claims, objects, content_id=sha("v2"))], run=run2)
    return env, out


def test_ac29_iv_the_same_build_holds_3_of_4_and_21_and_a_new_version_trashes_22_of_32(tmp_path, capsys):
    env, out = held_stand(tmp_path / "a", 4, keep={3})
    assert not writes(env, "trash") and len(env.store.q("SELECT * FROM asrt_emptied WHERE held_at IS NOT NULL")) == 3
    err = capsys.readouterr().err
    assert "EMPTY_HELD" in err and "would=3" in err and "supported=4" in err
    env, out = held_stand(tmp_path / "b", 50, keep=set(range(21, 50)))
    assert not writes(env, "trash") and "would=21" in capsys.readouterr().err
    env, out = held_stand(tmp_path / "c", 32, keep=set(range(22, 32)), second="3.12")
    assert len(writes(env, "trash")) == 22 and out["summary"]["objects_trashed"] == 22 and "EMPTY_HELD" not in capsys.readouterr().err


def test_ac29_iv_enter_without_a_run_never_holds(tmp_path, capsys):
    env, out = held_stand(tmp_path, 4, keep={3}, run2=None)
    assert len(writes(env, "trash")) == 3 and "EMPTY_HELD" not in capsys.readouterr().err


def test_ac29_iv_held_objects_claimed_again_are_released_and_the_rest_judged_again(tmp_path, capsys):
    env, _ = held_stand(tmp_path, 4, keep={3})
    run_row(env, "r3", "3.12")
    objects, claims = people(4, keep={0, 1, 3})
    env.enter([batch("f", "v3", claims, objects, content_id=sha("v3"))], run="r3")
    rows = {r["lake_id"]: r for r in env.store.q("SELECT * FROM asrt_emptied")}
    released = [r for r in rows.values() if r["released_at"]]
    trashed = [r for r in rows.values() if r["trashed_at"]]
    assert len(released) == 2 and {r["released_by"] for r in released} == {"claim"}
    assert len(trashed) == 1 and trashed[0]["lake_id"] == lake_id(env, "p2") and len(writes(env, "trash")) == 1


def test_ac29_iv_a_refused_claim_trashes_nothing(tmp_path):
    env = Env(tmp_path, level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    bad = {"origin": "model", "subject": {"ref": "nobody"}, "relation": "role", "value": {"text": "x"}, "quote": "x"}
    env.enter([batch("f", "v2", [bad], [person()], content_id=sha("v2"))])
    assert not writes(env, "trash")


def test_ac29_v_the_same_second_batch_again_trashes_nothing_more(tmp_path):
    env, _ = trashed_once(tmp_path)
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    assert len(writes(env, "trash")) == 1 and len(env.store.q("SELECT * FROM asrt_emptied")) == 1


def test_ac29_iii_the_owner_an_added_value_and_an_alias_the_index_lacks_are_kept(tmp_path, capsys):
    env = Env(tmp_path / "owner", level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    env.store.conn.execute("INSERT INTO idx_objects (object_id, ref, type_key, name, lake_id, owner) VALUES ('o', 'object:o', 'person', "
                           "'Ann Alpha', ?, 1)", (lake_id(env, "p1"),))
    env.store.conn.commit()
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    assert not writes(env, "trash") and "reason=owner" in capsys.readouterr().err
    env = Env(tmp_path / "alias", level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person(aliases=["Ann"])])])
    env.enter([batch("f", "v2", [], [person(aliases=["Ann"])], content_id=sha("v2"))])
    assert not writes(env, "trash") and "reason=touched" in capsys.readouterr().err
    env = Env(tmp_path / "value", level=4)
    env.enter([batch("f", "v1", [role_claim("p1", "CFO", "Ann is CFO.")], [person()])])
    lid = lake_id(env, "p1")
    member_of = next(k for k, v in env.lake.props.items() if v.get("name") == "Member of")     # a class no assertion of the file holds
    env.lake.t_add_value(lid, member_of, {"objectId": lid})                                    # a value the owner set in the app
    env.enter([batch("f", "v2", [], [person()], content_id=sha("v2"))])
    assert not writes(env, "trash") and "reason=touched" in capsys.readouterr().err


def test_ac29_viii_no_event_holds_a_name(tmp_path, capsys):
    trashed_once(tmp_path)
    err = capsys.readouterr().err
    assert "Ann Alpha" not in err and "CFO" not in err.split("OBJECT_TRASHED", 1)[1].splitlines()[0]


# ---- AC-30 (ii) through a run, AC-31 (ii), (iv) and (vi) through the staged and single routes

def test_ac30_ii_a_run_logs_the_doer_in_the_task_name_and_keeps_the_name(tmp_path, capsys, monkeypatch):
    from test_amendment6_retype import AUTHOR, stand, again
    from extraction_support import link, obj
    from staged_support import links, roots
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    name = "Wen Okafor gives read-only access to the ledger"
    out, err = again(lake, data, tmp, capsys, roots(obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                                                    obj("o5", "task", name, "read-only access to the ledger")),
                     links(link("l1", "assigned_to", "o5", "o3", "read-only access to the ledger")))
    assert "TASK_NAME_HAS_DOER" in err and "count=1" in err.split("TASK_NAME_HAS_DOER", 1)[1].splitlines()[0]
    assert "task_names_with_doer=1" in err.split("NOTE_RUN_FINISHED", 1)[1].splitlines()[0]
    assert any(o.get("name") == name for o in lake.objs.values())
    assert AUTHOR not in err.split("TASK_NAME_HAS_DOER", 1)[1].splitlines()[0]


def test_ac31_ii_iv_a_due_date_kind_is_refused_and_the_retry_names_the_field_the_value_and_the_allowed_values(tmp_path, capsys):
    from extraction_support import StubReader, date, link, value
    from staged_support import links
    from test_staged_run import Q_MEET, Q_WORK, basic_answers, note, real_source, run_real
    import types
    log_env = Env(tmp_path / "e", level=4)
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()
    bad = links(link("l1", "member_of", "p1", "o1", Q_WORK), date("d1", "l1", "3 ноября", "due", Q_MEET))
    good = links(link("l1", "member_of", "p1", "o1", Q_WORK), value("v1", "l1", "due_date", "3 ноября", Q_MEET))
    src, transport = real_source(tmp_path, a["roots"], bad, good)
    env = types.SimpleNamespace(store=log_env.store)
    capsys.readouterr()
    outcome = run_real(env, reader, raw, src, tmp_path)
    err = capsys.readouterr().err
    assert outcome.result == "handoff" and len(transport.calls) == 3
    retry = json.loads(transport.calls[2][2])["messages"][-1]["content"]
    assert "items[1].date_kind" in retry and 'you gave "due"' in retry and 'allowed: "starts", "ends", "holds at"' in retry
    rejected = err.split("ANSWER_REJECTED", 1)[1].splitlines()[0]
    assert "reason=field_type" in rejected and "given" not in rejected and "allowed" not in rejected


def test_ac31_vi_the_single_routes_retry_is_its_first_body(tmp_path):
    from extraction_support import StubReader, date, obj, params
    from staged_support import links
    from test_staged_run import CID, Q_MEET, Q_WORK, note, real_source
    from kos_graph.extraction import run as run_mod
    log_env = Env(tmp_path / "e", level=4)
    reader = StubReader()
    raw = note(reader)
    bad = links(obj("p1", "person", "Камила Нурланова", Q_WORK), date("d1", "p1", "3 ноября", "due", Q_MEET))
    good = links(obj("p1", "person", "Камила Нурланова", Q_WORK))
    src, transport = real_source(tmp_path, bad, good)
    p = params(log_env.store, src, reader)
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert outcome.result == "handoff" and len(transport.calls) == 2 and transport.calls[0][2] == transport.calls[1][2]


def test_ac31_v_the_review_files_name_the_given_invalid_row():
    assert "given_invalid, a person's \"given\" that is not one word of its name" in passes.REVIEW_FILES
