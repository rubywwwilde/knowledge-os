"""A renewal of the graph never undoes a person's work (SPEC-070, "Projection"; SPEC-069 amendment 37): a value corrected in the app, a link
removed there and an object put in the trash there stay as the person left them, whatever makes the group's facts be counted again. The
program's own older values are still renewed. A page edit and an agent's edit over MCP are the same event to the Lake, so both are the hand's
here: a call of the test Lake's tools beside the module's writer. Invented data."""

import datetime as dt
import sys
from contextlib import contextmanager

import pytest

from fakelake import Crash
from test_amendment37 import people, run_row, writes, written_by

from kos_graph.history import read_history
from kos_graph.registry import load_with_base
from kos_graph.session import Session
from kos_graph.store import Store

from helpers import TODAY, Env, assertion_rows, batch, ext_registry, lake_id, lake_values, person, role_claim, sha


def relation(env, subject, name, text=None):
    """(property ID, the standing relations, those of one value when a text is given)."""
    view = env.lake.t_get_object(lake_id(env, subject))
    prop = next(p for group in (view["properties"], view["extraProperties"]) for p in group if p["name"] == name)
    return prop["propertyId"], [v["relationId"] for v in prop["values"] if text in (None, v["object"]["text"], v["object"]["name"])]


def by_hand(env, subject, name, text, instead_of=None):
    prop, old = relation(env, subject, name, instead_of)
    value = {"text": text, "formatId": "system:plaintext"}
    if instead_of is None:
        env.lake.t_add_value(lake_id(env, subject), prop, value)
    else:
        env.lake.t_replace_value(lake_id(env, subject), old[0], value)


def take_away(env, subject, name, text):
    env.lake.t_remove_value(lake_id(env, subject), relation(env, subject, name, text)[1][0])


def note(text, claims, objects=None, **kw):
    return batch("note", text, claims, objects or [person()], **kw)


def says(role, subject="p1"):
    return role_claim(subject, role, f"The role is {role}.")


def badge(text):
    return {"origin": "model", "subject": {"ref": "p1"}, "relation": "badge", "value": {"text": text}, "quote": f"A {text} badge."}


WORKS = {"ref": "o1", "type": "organization", "name": "Invented Works", "aliases": []}


def member(**time):
    """Ann is a member of the works; `starts` or `ends` gives a day."""
    out = {"origin": "model", "subject": {"ref": "p1"}, "relation": "member_of", "object": {"ref": "o1"}, "quote": " ".join(["A member.", *time.values()])}
    return {**out, "time": [{"as_written": day, "kind": kind} for kind, day in time.items()]} if time else out


def cfo(until=None):
    return role_claim("p1", "CFO", f"The role is CFO until {until}.", until, "ends")


@pytest.fixture
def new_env(monkeypatch):
    """`new_env(folder)` gives a new `(env, at)`: `at(day, note, ...)` is one command given on that day, and `project` when it names no note. The
    clock stands at the day, so the store holds the days on which its entries were made, as it does outside a test."""
    clock = {"now": dt.datetime(2026, 11, 9)}

    def now_iso():
        clock["now"] += dt.timedelta(milliseconds=1)
        return clock["now"].isoformat(timespec="milliseconds") + "Z"

    for name, module in list(sys.modules.items()):
        if name.startswith("kos_graph") and hasattr(module, "now_iso"):
            monkeypatch.setattr(module, "now_iso", now_iso)

    def stand(folder, **kw):
        env, clock["now"] = Env(folder, **kw), dt.datetime(2026, 11, 9)

        def at(day, *notes, run=None):
            clock["now"] = max(clock["now"], dt.datetime.fromisoformat(day))
            today = dt.date.fromisoformat(day)
            return env.enter(list(notes), today, run) if notes else env.project(today)

        return env, at

    return stand


@pytest.fixture
def days(tmp_path, new_env):
    return new_env(tmp_path)


def file(name, text, claims, **kw):
    return batch(name, text, claims, [person(), WORKS], **kw)


# ---- 1. a class of one value

def test_a_corrected_value_stays_and_the_notes_own_change_is_still_to_be_read(tmp_path):
    env = Env(tmp_path)
    env.enter([note("v1", [says("CFO")])])
    by_hand(env, "p1", "Role", "Chief of finance", instead_of="CFO")
    env.enter([note("v1", [says("CFO")])])                                          # the same note, read by another method
    assert lake_values(env, "p1", "Role") == ["Chief of finance"]
    env.enter([note("v2", [says("COO")], document_date="2026-10-01")])              # the note itself changes afterwards
    env.project()
    assert lake_values(env, "p1", "Role") == ["Chief of finance"]
    S = Session(env.store, None, env.reg, None, None, client=env.client)
    (role,) = [c for c in read_history(S, lake_id(env, "p1"), TODAY, True)["classes"] if c["key"] == "role"]
    assert role["projected"] == ["Chief of finance"] and "COO" in [v["value"] for v in role["values"]]


def test_a_page_nobody_touched_takes_the_notes_new_value(tmp_path):
    env = Env(tmp_path)
    env.enter([note("v1", [says("CFO")])])
    env.enter([note("v2", [says("COO")], document_date="2026-10-01")])
    assert lake_values(env, "p1", "Role") == ["COO"]


def test_the_programs_own_older_value_set_again_by_hand_stays(tmp_path):
    env = Env(tmp_path)
    env.enter([note("v1", [says("CFO")])])
    env.enter([note("v2", [says("COO")], document_date="2026-10-01")])
    by_hand(env, "p1", "Role", "CFO", instead_of="COO")
    env.enter([note("v2", [says("COO")], document_date="2026-10-01")])
    assert lake_values(env, "p1", "Role") == ["CFO"]


def test_a_value_the_person_sets_again_after_its_term_stays(days):
    env, at = days
    ends = file("a", "v1", [cfo("2026-11-30")])
    at("2026-11-09", ends)
    at("2026-12-05", ends)
    assert lake_values(env, "p1", "Role") == []
    by_hand(env, "p1", "Role", "CFO")
    at("2026-12-06", ends)                                                          # another method
    at("2026-12-07", file("a", "v2", [cfo("2026-11-30"), member()]))                # an edit elsewhere in the note
    assert lake_values(env, "p1", "Role") == ["CFO"]


def test_a_field_cleared_after_one_of_two_terms_ended_stays_empty(days):
    env, at = days
    other = file("b", "v1", [says("CFO")], document_date="2026-12-04")
    at("2026-11-09", file("a", "v1", [cfo("2026-11-30")]))
    at("2026-12-05", other)
    assert lake_values(env, "p1", "Role") == ["CFO"]
    take_away(env, "p1", "Role", "CFO")
    at("2026-12-06", other)
    assert lake_values(env, "p1", "Role") == []


def test_a_term_the_note_extends_is_written_after_project_took_the_value_off(days):
    env, at = days
    at("2026-11-09", file("a", "v1", [cfo("2026-11-30")]))
    at("2026-12-05")
    assert lake_values(env, "p1", "Role") == []                                     # the program's own removal, no person's
    at("2026-12-06", file("a", "v2", [cfo("2027-11-30")]))
    assert lake_values(env, "p1", "Role") == ["CFO"]


@pytest.mark.parametrize("theirs", [None, "COO"])
def test_what_a_person_made_of_a_contradicted_field_stays_when_the_contradiction_goes(days, theirs):
    """The entry of the contradicting note left the place alone, so the entry before it tells what the page had."""
    env, at = days
    at("2026-11-09", file("a", "v1", [says("COO")]))
    at("2026-11-10", file("b", "v1", [says("CFO")], document_date="2026-10-01"))
    at("2026-11-11", file("c", "v1", [says("CEO")], document_date="2026-10-01"))
    assert lake_values(env, "p1", "Role") == ["CFO"]
    if theirs:
        by_hand(env, "p1", "Role", theirs, instead_of="CFO")
    else:
        take_away(env, "p1", "Role", "CFO")
    at("2026-11-12", file("c", "v2", []))
    assert lake_values(env, "p1", "Role") == ([theirs] if theirs else [])


# ---- 2. a class of many values

@pytest.fixture
def badges(tmp_path):
    env = Env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    env.enter([note("v1", [badge("gold"), badge("silver")])])
    assert lake_values(env, "p1", "Badge") == ["gold", "silver"]
    return env


def test_a_removed_link_stays_removed_while_its_fact_is_current(badges):
    env = badges
    take_away(env, "p1", "Badge", "gold")
    by_hand(env, "p1", "Badge", "bronze")
    env.enter([note("v1", [badge("gold"), badge("silver")])])                       # another method, the same facts
    env.enter([note("v2", [badge("gold"), badge("silver"), badge("iron")])])        # another version of the note that still says it
    assert lake_values(env, "p1", "Badge") == ["silver", "bronze", "iron"]
    assert {r["status"] for r in assertion_rows(env, value="gold")} == {"current"}


def test_a_link_added_by_hand_after_its_fact_went_stays(badges):
    env = badges
    env.enter([note("v2", [badge("silver")])])
    assert lake_values(env, "p1", "Badge") == ["silver"]
    by_hand(env, "p1", "Badge", "gold")
    env.enter([note("v3", [badge("silver")])])
    assert lake_values(env, "p1", "Badge") == ["silver", "gold"]
    env.enter([note("v4", [])])                                                     # the program's own link goes with its fact
    assert lake_values(env, "p1", "Badge") == ["gold"]


def test_an_entry_cut_off_before_the_page_still_brings_its_links(tmp_path):
    both = [note("v1", [badge("gold"), badge("silver")])]
    whole, env = (Env(tmp_path / name, extra_registry=[ext_registry(tmp_path)]) for name in ("whole", "env"))
    for one in (whole, env):
        one.enter([note("v0", [])])
    start = whole.lake.events
    whole.enter(both)
    env.lake.crash_after_event = env.lake.events + (whole.lake.events - start) - 2  # the last write of the second fact: no link is written yet
    with pytest.raises(Crash):
        env.enter(both)
    assert [(r["value"], r["state"]) for r in assertion_rows(env)] == [("gold", "written"), ("silver", "pending")]
    assert lake_values(env, "p1", "Badge") == []
    env.enter(both)
    assert lake_values(env, "p1", "Badge") == ["gold", "silver"]


def test_a_link_removed_after_a_note_run_stays_removed_when_the_note_is_read_again(tmp_path, capsys, monkeypatch):
    """The command itself: `process`, whose first run was killed at a later note, so only the run's own hand-over proves its entry."""
    from extraction_support import link
    from staged_support import links
    from test_amendment6_retype import PERIOD, TITLE, TODAY as DAY, WORK, again, full_roots, lake_id_of, stand
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    work = lake_id_of(data, WORK)
    prop = next(p for p in lake.t_get_object(work)["properties"] if p["name"] == "About")
    assert [v["object"]["name"] for v in prop["values"]] == [TITLE]
    lake.t_remove_value(work, prop["values"][0]["relationId"])
    store = Store.open(data)
    store.conn.execute("UPDATE asrt_runs SET outcome=NULL, ended_at=NULL, started_at=? WHERE command='process'",
                       (f"{DAY}T08:00:00.000Z",))                                   # the day the stand's runs are given with --today
    store.close()
    _, err = again(lake, data, tmp, capsys, full_roots("product"), links(link("l1", "about", "o4", "o1", PERIOD)))
    assert lake.values_of(work, "About") == [] and "reason=removed_by_hand" in err


@pytest.mark.parametrize("files", [("a", "a"), ("a", "b")])
def test_the_programs_link_goes_though_its_last_fact_had_not_begun(days, files):
    """No hand work here: an entry leaves alone a link whose only fact begins later, which makes it nobody else's."""
    env, at = days
    ahead, plain = files
    at("2026-11-09", file(plain, "v1", [member()]))
    at("2026-11-10", file(ahead, "ahead", [member(starts="2027-01-01")]))
    if ahead != plain:
        at("2026-11-11", file(plain, "v2", []))
    assert lake_values(env, "p1", "Member of") == ["Invented Works"]
    at("2026-11-12", file(ahead, "v3", []))
    assert lake_values(env, "p1", "Member of") == [] and env.lake.objs[lake_id(env, "o1")]["trashed"]


@pytest.mark.parametrize("ended, stands", [("done", []), (None, ["Invented Works"])])
def test_a_link_removed_after_project_showed_it_stays_removed(days, ended, stands):
    """`project` is an entry too; one the store does not show as finished proves nothing, and then the missing link is written."""
    env, at = days
    later = file("a", "v1", [member(starts="2026-12-01")])
    at("2026-11-09", later)
    at("2026-12-05")
    take_away(env, "p1", "Member of", "Invented Works")
    env.store.conn.execute("UPDATE asrt_runs SET outcome=? WHERE command='project'", (ended,))
    env.store.conn.commit()
    at("2026-12-06", later)
    assert lake_values(env, "p1", "Member of") == stands


# ---- 3. the trash of what a new version of the program drops

def test_a_new_version_trashes_what_it_drops_and_no_object_a_person_worked_on(tmp_path, capsys):
    """22 of 32 objects lose their last fact. The seven a person worked on stay, two of them (`p4`, and `p5` with `o0`) only by what the person
    took away, which leaves no value on the page."""
    env = Env(tmp_path, level=4)
    objects, claims = people(30)
    objects += [{"ref": ref, "type": "organization", "name": f"Invented Works {ref}", "aliases": []} for ref in ("o0", "o1")]
    member = [{"origin": "model", "subject": {"ref": p}, "relation": "member_of", "object": {"ref": o}, "quote": "A member."}
              for p, o in (("p5", "o0"), ("p6", "o1"))]
    run_row(env, "r1", "3.11")
    env.enter([batch("f", "v1", claims + member, objects)], run="r1")
    written_by(env, "r1", "f")
    for d in objects:
        env.store.conn.execute("INSERT INTO idx_objects (object_id, ref, type_key, name, lake_id) VALUES (?,?,?,?,?)",
                               (d["ref"], d["ref"], d["type"], d["name"], lake_id(env, d["ref"])))
    env.store.conn.commit()
    by_hand(env, "p0", "Role", "Chief of finance", instead_of="CFO")
    env.lake.t_rename(lake_id(env, "p1"), "A name given in the app")
    env.lake.t_add_value(lake_id(env, "p2"), relation(env, "p2", "Member of")[0], {"objectId": lake_id(env, "o1")})
    take_away(env, "p4", "Role", "CFO")
    env.lake.t_remove_value(lake_id(env, "p5"), relation(env, "p5", "Member of")[1][0])
    run_row(env, "r2", "3.13")
    capsys.readouterr()
    env.enter([batch("f", "v2", claims[20:], objects[20:30], content_id=sha("v2"))], run="r2")
    trashed = {ref for ref in (d["ref"] for d in objects) if env.lake.objs[lake_id(env, ref)]["trashed"]}
    assert trashed == {f"p{i}" for i in range(20)} - {"p0", "p1", "p2", "p4", "p5"}
    assert capsys.readouterr().err.count("reason=touched") == 7


def test_an_object_a_person_trashed_and_took_out_again_is_never_trashed_by_the_program(tmp_path):
    env = Env(tmp_path)
    env.enter([note("v1", [says("CFO")])])
    env.lake.t_trash(lake_id(env, "p1"))
    env.enter([note("v2", [], [])])                                                 # the note drops its last fact while it lies there
    env.lake.t_restore(lake_id(env, "p1"))
    env.enter([note("v3", [says("CFO")])])
    env.enter([note("v4", [], [])])
    assert not env.lake.objs[lake_id(env, "p1")]["trashed"]


# ---- 4. a claim about an object a person put in the trash

def test_a_claim_about_an_object_in_the_trash_does_not_keep_the_other_old_facts(tmp_path):
    env = Env(tmp_path)
    both = [person(), person("p2", "Ben Beta")]
    env.enter([note("v1", [says("CFO"), says("dev", "p2"), says("clerk", "p3")], [*both, person("p3", "Cid Gamma")])])
    ben = lake_id(env, "p2")
    env.lake.t_trash(ben)
    about_ben = {**says("dev"), "subject": {"lake_id": ben}}
    out = env.enter([note("v2", [says("COO"), about_ben])])["batches"][0]
    assert out["withdrawal"] == "done" and [c["reason"] for c in out["claims"]] == [None, "object_in_trash"]
    assert {r["value"]: r["status"] for r in assertion_rows(env)} == {"CFO": "withdrawn", "COO": "current", "dev": "current", "clerk": "withdrawn"}
    assert lake_values(env, "p1", "Role") == ["COO"]
    env.enter([note("v3", [says("COO")])])                                          # the note drops the fact about the object too
    assert assertion_rows(env, value="dev")[0]["status"] == "withdrawn"
    env.enter([note("v4", [says("COO"), about_ben])])                               # and says it again: the person's trash stands
    assert env.lake.objs[ben]["trashed"] and not writes(env, "restore")


@pytest.mark.parametrize("ref, side", [("p1", "subject"), ("o1", "object")])
def test_a_note_with_no_date_of_its_own_keeps_what_it_says_of_an_object_in_the_trash(days, ref, side):
    """The day such a note counts from moves with the file, so the same words give a fact of another day."""
    env, at = days
    said = {"document_date": None}
    everyone = [person(), person("p2", "Ben Beta"), WORKS]
    at("2026-11-09", batch("a", "v1", [says("CFO"), member(), says("dev", "p2")], everyone, modified_at="2026-11-09T07:00:00Z", **said))
    thing = lake_id(env, ref)
    env.lake.t_trash(thing)
    again = [{**c, side: {"lake_id": thing}} if c.get(side) == {"ref": ref} else c for c in (says("CFO"), member())]
    note_ = batch("a", "v2", again, [d for d in everyone if d["ref"] != ref], modified_at="2026-11-10T07:00:00Z", **said)
    assert at("2026-11-10", note_)["batches"][0]["withdrawal"] == "done"
    assert assertion_rows(env, relation_key="member_of")[0]["status"] == "current"
    assert assertion_rows(env, value="dev")[0]["status"] == "withdrawn"                # what the note no longer says
    env.lake.t_restore(thing)
    at("2026-11-11")
    assert lake_values(env, "p1", "Member of") == ["Invented Works"] and lake_values(env, "p1", "Role") == ["CFO"]


def test_a_moved_deadline_of_a_task_in_the_trash_is_kept(days):
    env, at = days
    quote = "The deadline moved from 2026-11-20 to 2026-11-27."

    def due(task):
        old, new = ({"origin": "model", "subject": task, "relation": "due_date", "value": {"date": day}, "quote": quote}
                    for day in ("2026-11-20", "2026-11-27"))
        return [old, {**new, "change": {"previous_as_written": "2026-11-20", "modality": "decided"}}]

    at("2026-11-09", batch("a", "v1", due({"ref": "send"}), [{"ref": "send", "type": "task", "name": "Send the ledger", "aliases": []}]))
    task, before = lake_id(env, "send"), {r["key"]: r["status"] for r in assertion_rows(env)}
    env.lake.t_trash(task)
    at("2026-11-10", batch("a", "v1", due({"lake_id": task})))
    assert {r["key"]: r["status"] for r in assertion_rows(env)} == before
    env.lake.t_restore(task)
    at("2026-11-11")
    assert lake_values(env, "send", "Due date") == ["2026-11-27"]


# ---- 5. what one entry saw is written down, so that no later reading undoes it

def add_link(env, subject="p1", thing="o1"):
    env.lake.t_add_value(lake_id(env, subject), relation(env, subject, "Member of")[0], {"objectId": lake_id(env, thing)})


def page(env):
    return lake_values(env, "p1", "Role"), lake_values(env, "p1", "Member of")


def noted(env, value):
    return [r["reason"] for r in env.store.q("SELECT c.reason FROM asrt_status_changes c JOIN asrt_assertions a ON a.key=c.key "
                                             "WHERE a.value=? AND c.reason IS NOT NULL ORDER BY c.rowid", (value,))]


SETS = lambda env: by_hand(env, "p1", "Role", "CFO", instead_of=(lake_values(env, "p1", "Role") or [None])[0])
CLEARS = lambda env: take_away(env, "p1", "Role", "CFO")
REMOVES = lambda env: take_away(env, "p1", "Member of", "Invented Works")

# what the first reading found, what the person did then, what each later reading of the same unchanged note found (None is `project`), the page
READINGS = {
    "a corrected value, agreed with once": ([says("COO")], SETS, [[says("CFO")], [says("COO")], None, [says("CEO")]], (["CFO"], [])),
    "a corrected value, agreed with and missed": ([says("COO")], SETS, [[says("CFO")], None, [], [says("COO")]], (["CFO"], [])),
    "a value set in an empty field": ([], SETS, [[says("CFO")], [], None, [says("COO")]], (["CFO"], [])),
    "a cleared field": ([says("CFO")], CLEARS, [[says("CFO")], [], None, [says("CFO")], [says("COO")], [says("CFO")]], ([], [])),
    "a removed link": ([member()], REMOVES, [[member()], [], None, [member()], [], [member()]], ([], [])),
    "an added link": ([], add_link, [[member()], None, [], [member()], []], ([], ["Invented Works"])),
}


@pytest.mark.parametrize("name", READINGS)
def test_a_persons_work_stays_over_any_number_of_readings(days, name):
    env, at = days
    first, act, readings, stays = READINGS[name]
    at("2026-11-09", file("a", "v1", first), file("z", "v1", []))
    act(env)
    for n, found in enumerate(readings * 2):
        run = f"r{n}"                                                               # each reading under a method of a higher version
        run_row(env, run, f"3.{n}")
        at(f"2026-11-{10 + n}", *([] if found is None else [file("a", "v1", found)]), run=run)
        assert page(env) == stays, (n, found)
    assert not env.lake.objs[lake_id(env, "o1")]["trashed"]


def test_a_persons_work_stays_when_two_notes_state_the_same(days):
    env, at = days
    at("2026-11-09", file("a", "v1", [says("CFO"), member()]), file("b", "v1", [says("CFO"), member()]))
    CLEARS(env), REMOVES(env)
    for n, (name, found) in enumerate([("a", []), ("b", []), ("a", [says("CFO"), member()]), ("b", [member()]), ("b", [says("CFO")])]):
        at(f"2026-11-{10 + n}", file(name, f"v{n}", found))
        assert page(env) == ([], []), n


def test_a_note_of_the_hand_ends_when_the_person_acts_again(days):
    """Each act replaces the one before it; the program's own value, taken back, is the program's again."""
    env, at = days
    readings = iter(range(10, 30))

    def read(*found):
        at(f"2026-11-{next(readings)}", file("a", "v1", [says(role) for role in found]))
        return lake_values(env, "p1", "Role")

    assert [read("CEO"), read("COO")] == [["CEO"], ["COO"]]
    by_hand(env, "p1", "Role", "CFO", instead_of="COO")
    assert [read("CFO"), read("COO")] == [["CFO"]] * 2
    by_hand(env, "p1", "Role", "CEO", instead_of="CFO")
    assert [read("CEO"), read("COO"), read("CFO"), read("COO")] == [["CEO"]] * 4
    take_away(env, "p1", "Role", "CEO")
    assert [read("CEO"), read(), read("COO")] == [[]] * 3
    by_hand(env, "p1", "Role", "COO")
    assert [read("COO"), read("CFO"), read("CEO"), read()] == [["COO"], ["CFO"], ["CEO"], []]
    assert [noted(env, role) for role in ("CFO", "CEO", "COO")] == [["set_by_hand"], ["set_by_hand", "removed_by_hand"],
                                                                          ["removed_by_hand", "programs_own"]]


@pytest.mark.parametrize("said, after", [(True, []), (False, ["Invented Works"])])
def test_a_link_put_back_is_the_programs_while_a_note_says_it_and_else_the_persons(days, said, after):
    env, at = days
    at("2026-11-09", file("a", "v1", [member()]))
    REMOVES(env)
    at("2026-11-10", file("a", "v1", [member()] if said else []))
    add_link(env)
    at("2026-11-11", file("a", "v1", [member()]))
    assert page(env)[1] == ["Invented Works"]
    at("2026-11-12", file("a", "v1", []))
    assert page(env)[1] == after


# as READINGS; the first of the later readings is cut off
CUTS = {
    "a corrected value": ([says("COO")], SETS, [[says("CFO")], [says("CFO")], [says("COO")], []], (["CFO"], [])),
    "a cleared field": ([says("CFO")], CLEARS, [[], [], [says("CFO")]], ([], [])),
    "a removed link": ([member()], REMOVES, [[], [], [member()]], ([], [])),
    "an added link": ([], add_link, [[member()], [member()], []], ([], ["Invented Works"])),
    "nobody's value": ([says("COO")], None, [[says("CFO")], [says("CFO")], [says("CEO")]], (["CEO"], [])),
    "nobody's link": ([says("CFO"), member()], None, [[says("CFO")], [says("CFO")], [says("CFO"), member()]], (["CFO"], ["Invented Works"])),
    "nobody's link, dropped": ([says("CFO")], None, [[says("CFO"), member()], [says("CFO"), member()], [says("CFO")]], (["CFO"], [])),
}


@pytest.mark.parametrize("where", ["the Lake", "the store"])
@pytest.mark.parametrize("name", CUTS)
def test_a_cut_at_any_point_loses_no_work_of_a_person_and_invents_none(tmp_path, monkeypatch, new_env, name, where):
    """The reading is cut after its first write to the Lake (or commit of the store), then after its second, until it comes to its end."""
    first, act, readings, stays = CUTS[name]
    left, real = {"n": 0}, Store.tx

    @contextmanager
    def tx(store):
        with real(store):
            yield
        left["n"] -= 1
        if left["n"] == 0:
            raise Crash

    monkeypatch.setattr(Store, "tx", tx)
    other = batch("z", "v1", [{**member(), "subject": {"ref": "p2"}}], [person("p2", "Ben Beta"), WORKS])      # keeps the works out of the trash
    for cut in range(1, 200):
        env, at = new_env(tmp_path / str(cut))
        at("2026-11-09", file("a", "v1", first), other)
        if act:
            act(env)
        if where == "the Lake":
            env.lake.crash_after_event = env.lake.events + cut
        else:
            left["n"] = cut
        try:
            at("2026-11-10", file("a", "v1", readings[0]))
            break
        except Crash:
            pass
        finally:
            env.lake.crash_after_event, left["n"] = None, 0
        for n, found in enumerate(readings[1:]):
            at(f"2026-11-{11 + n}", file("a", "v1", found))
            assert act is None or page(env) == stays, (cut, n)
        assert page(env) == stays, cut
        env.store.close()
    assert cut > 1 or where == "the store"


def test_what_was_held_for_the_trash_is_written_when_the_object_is_taken_out(days):
    """The program held its own value back, so nobody took it away."""
    env, at = days
    ann = [person(), person("p2", "Ben Beta"), WORKS]
    at("2026-11-09", batch("a", "v1", [says("CFO"), says("dev", "p2")], ann, document_date="2026-09-01"))
    at("2026-11-10", batch("b", "v1", [says("COO"), says("dev", "p2")], ann, document_date="2026-10-01"))
    env.lake.t_trash(lake_id(env, "p1"))
    at("2026-11-11", batch("b", "v2", [says("dev", "p2")], ann[1:], document_date="2026-10-01"))
    env.lake.t_restore(lake_id(env, "p1"))
    at("2026-11-12", batch("a", "v1", [says("CFO"), says("dev", "p2")], ann, document_date="2026-09-01"))
    assert lake_values(env, "p1", "Role") == ["CFO"]
    take_away(env, "p1", "Role", "CFO")                                             # and now a person did
    at("2026-11-13")
    assert lake_values(env, "p1", "Role") == []


def test_a_link_that_began_while_its_object_was_in_the_trash_is_written_after(days):
    env, at = days
    others = {"ref": "o2", "type": "organization", "name": "Second Works", "aliases": []}
    later = file("a", "v1", [member(starts="2026-12-01")])
    at("2026-11-09", later)
    env.lake.t_trash(lake_id(env, "o1"))
    at("2026-12-02", batch("b", "v1", [{**member(), "object": {"ref": "o2"}}], [person(), others]))
    env.lake.t_restore(lake_id(env, "o1"))
    at("2026-12-03", later)
    assert lake_values(env, "p1", "Member of") == ["Second Works", "Invented Works"]


@pytest.mark.parametrize("ahead", ["a", "b"])
@pytest.mark.parametrize("readings", [[[], [], None, [member()], []], [None, []]])
def test_a_link_put_back_stays_while_another_of_its_kind_begins_later(days, ahead, readings):
    """The later link is in the same note or in another one. A reading missed the first link, and the person put it back."""
    env, at = days
    second = {"ref": "o2", "type": "organization", "name": "Second Works", "aliases": []}
    later = {**member(starts="2026-12-01"), "object": {"ref": "o2"}}
    ben = {**member(), "subject": {"ref": "p2"}}                                    # he keeps the works out of the trash

    def read(day, found):
        said = {"a": [*found, ben], "b": []}
        said[ahead].append(later)
        at(day, *(batch(name, "v1", claims, [person(), person("p2", "Ben Beta"), WORKS, second]) for name, claims in said.items()))
        return page(env)[1]

    assert [read("2026-11-09", [member()]), read("2026-11-10", [])] == [["Invented Works"], []]
    add_link(env)
    for n, found in enumerate(readings):
        day = f"2026-11-{11 + n}"
        at(day) if found is None else read(day, found)
        assert page(env)[1] == ["Invented Works"], (n, found)
    assert read("2026-12-01", []) == ["Invented Works", "Second Works"]


def test_a_field_cleared_stays_empty_while_another_value_begins_later(days):
    """A reading missed the value of today, which stays on the page, and the person clears the field."""
    env, at = days
    now, later = says("CFO"), role_claim("p1", "CEO", "CEO from 2026-12-01.", "2026-12-01", "starts")
    at("2026-11-09", file("a", "v1", [now, later]))
    at("2026-11-10", file("a", "v1", [later]))
    assert lake_values(env, "p1", "Role") == ["CFO"]
    CLEARS(env)
    for n, found in enumerate([[now, later], [later], None, [now, later]]):
        at(f"2026-11-{11 + n}", *([] if found is None else [file("a", "v1", found)]))
        assert lake_values(env, "p1", "Role") == [], (n, found)


def test_what_a_person_took_away_stays_away_when_the_class_becomes_one_of_many_values(tmp_path, new_env):
    """The class's present mark does not explain what the last entry stored, and the mark of that time does."""
    env, at = new_env(tmp_path, extra_registry=[ext_registry(tmp_path)])
    both = file("a", "v1", [{"origin": "model", "subject": {"ref": "p1"}, "relation": "weight", "value": {"number": n}, "quote": f"{n} from {day}",
                             "time": [{"as_written": day, "kind": "starts"}]} for n, day in (("70", "2026-08-01"), ("75", "2026-10-01"))])
    at("2026-11-09", both)
    take_away(env, "p1", "Weight", "75")
    env.reg = load_with_base([ext_registry(tmp_path, "false")])
    at("2026-11-10", both)
    assert lake_values(env, "p1", "Weight") == ["70"]


def test_a_value_a_person_sets_before_its_day_stays(days):
    env, at = days
    both = [says("CFO"), role_claim("p1", "COO", "COO from 2027-01-01.", "2027-01-01", "starts")]
    at("2026-11-09", file("a", "v1", both))
    by_hand(env, "p1", "Role", "COO", instead_of="CFO")
    at("2026-11-10", file("a", "v1", both))
    at("2026-11-11", file("a", "v2", [says("CFO")]))
    assert lake_values(env, "p1", "Role") == ["COO"]


@pytest.mark.parametrize("theirs", [None, "COO"])
def test_a_field_long_in_contradiction_is_followed_without_asking_every_entry(days, theirs):
    env, at = days
    one, other = file("a", "v1", [says("CFO")]), file("b", "v1", [says("COO")])
    at("2026-11-09", one)
    for n in range(70):
        at("2026-11-10", *([other] if n % 2 else [one, other]))
    assert lake_values(env, "p1", "Role") == ["CFO"] and 0 < len(noted(env, "CFO")) < 20
    if theirs:
        by_hand(env, "p1", "Role", theirs, instead_of="CFO")
    else:
        CLEARS(env)
    at("2026-11-11", other)
    at("2026-11-12", file("b", "v2", []))
    assert lake_values(env, "p1", "Role") == ([theirs] if theirs else [])


def test_an_object_whose_only_trace_is_a_removed_link_stays_when_its_last_fact_goes_later(days):
    env, at = days
    two = [person(), person("p2", "Ben Beta"), WORKS]
    ben = {**member(), "subject": {"ref": "p2"}}
    at("2026-11-09", batch("a", "v1", [member(), ben], two))
    REMOVES(env)
    at("2026-11-10", batch("a", "v2", [ben], two))
    at("2026-11-11", batch("a", "v3", [], two))
    assert lake_values(env, "p2", "Member of") == [] and not env.lake.objs[lake_id(env, "o1")]["trashed"]
    assert env.lake.objs[lake_id(env, "p2")]["trashed"]                              # nobody touched this one
