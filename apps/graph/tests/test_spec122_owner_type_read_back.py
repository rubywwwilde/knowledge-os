"""SPEC-122: the graph reads the owner's type change back from the Lake at the start of each command, records it once as an owner row of the
retype ledger and holds it. The module's invented agreement (`test_amendment6_retype.stand`: the Product "Harbour Works Agreement", the Person
"Wen Okafor", the Work "period Q1 2027" `about` the agreement, the Organization "Kestrel Shelving Ltd") on the fake Lake, with checking runs and
injected answers. "The owner sets T" is the fake Lake's `set_type` to the Lake ID of T, as the app's tool does."""

import json
import re

import pytest

from conftest import write_stand_models
from extraction_support import answer, link, obj
from harness_support import HARNESS_MODELS
from staged_support import links, roots
from test_amendment6_retype import (AUTHOR, ORG, PERIOD, TITLE, TODAY, WORK, again, apply, backfill, first_run, full_links, full_roots,  # noqa: F401
                                    labels, lake_id_of, lake_types, latest_draft, preview, retyped, set_type_writes, stand, type_of)
from test_cli import write_claims
from test_extraction_cli import CID, URL, last, process, run
from test_types_backfill import BY, HEX, rows

from helpers import batch


@pytest.fixture(autouse=True)
def checking(monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")


def type_id(data, key):
    return rows(data, "SELECT lake_id FROM asrt_registry_ids WHERE kind='object_type' AND key=?", (key,))[0]["lake_id"]


def owner_sets(lake, data, lake_id, key):
    """The app's type select, or its MCP tool `set_type`: the Lake's `Objects.setType` replaces every type of the object."""
    lake.t_set_type(lake_id, type_id(data, key))


def retypes(data, lake_id=None):
    sql = "SELECT * FROM asrt_retypes" + (" WHERE lake_id=?" if lake_id else "") + " ORDER BY retype_id"
    return rows(data, sql, (lake_id,) if lake_id else ())


def ref_type(data, lake_id):
    return rows(data, "SELECT type_key FROM asrt_refs WHERE lake_id=?", (lake_id,))[0]["type_key"]


def count(err, block):
    return err.count(f"[{block}]")


def read_line(err):
    return next(line for line in err.splitlines() if "[LAKE_TYPES_READ]" in line)


def run_id_of(err):
    return re.search(r"run_id=(\S+)", err).group(1)


def enter_nothing(lake, data, tmp, capsys, *claims, objects=(), name="c.jsonl"):
    path = write_claims(tmp, [batch(claims=list(claims), objects=list(objects))], name)
    return run(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", path, "--today", TODAY, "--log-level", "6"], lake, capsys)


def process_again(lake, data, capsys, *more):
    return process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--again", "--today", TODAY, *more)


def first_command(way, lake, data, tmp, capsys, n=1):
    """The first graph command after the owner's edit, as `process` (no `--again`: the shortcut ends it `unchanged`), `types apply` or `enter`."""
    if way == "process":
        code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                                 "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
        assert code == 0 and last(out)["unchanged"] == 1, (out, err[-1500:])
        return err
    if way == "apply":
        return apply(lake, data, capsys, "--no-backfill")[1]
    code, out, err = enter_nothing(lake, data, tmp, capsys, name=f"e{n}.jsonl")
    assert code == 0, (out, err[-1500:])
    return err


@pytest.mark.parametrize("way", ["process", "apply", "enter"])
def test_ac1_the_first_command_after_the_owners_change_records_it_once(tmp_path, capsys, way):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    writes = len(lake.writes())
    err = first_command(way, lake, data, tmp, capsys)
    assert type_of(data, TITLE) == "work" and ref_type(data, agreement) == "work"
    (row,) = retypes(data, agreement)
    assert (row["decided_by"], row["from_type"], row["to_type"], row["run"]) == ("owner", "product", "work", run_id_of(err))
    assert all(row[k] is None for k in ("release", "entry", "content_id", "assertion_key", "undone_at"))
    assert count(err, "OWNER_RETYPE_READ") == 1 and f"lake_id={agreement}" in err
    assert "calls=4" in read_line(err) and "changed=1" in read_line(err)
    assert len(lake.writes()) == writes and not set_type_writes(lake)
    second = first_command(way, lake, data, tmp, capsys, 2)
    assert len(retypes(data, agreement)) == 1 and count(second, "OWNER_RETYPE_READ") == 0 and "changed=0" in read_line(second)


# ---- AC-2: the next run shows the object with the owner's type, and items join it by that type

def known_lines(data, run=None):
    """The candidates block of the latest roots pass: `{name: (label, type label)}`."""
    text = rows(data, "SELECT b.text FROM draft_blocks b WHERE b.block='candidates' ORDER BY b.rowid DESC LIMIT 1")[0]["text"]
    out = {}
    for line in text.splitlines():
        label, type_, name, *_ = [x.strip() for x in line.split("|")]
        out[name] = (label, type_)
    return out


def roots_with(o1, title_type="product"):
    return roots(o1, obj("o2", "product", "ledger", "read-only access to the ledger"), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                 obj("o4", "work", WORK, PERIOD), obj("o5", "organization", ORG, ORG))


def test_ac2_the_blocks_say_the_owners_type_and_items_join_by_it(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    # (1) the direct route: the block's line, then a Work item, then a Product item of the same name
    again(lake, data, tmp, capsys, roots_with(obj("o1", "work", TITLE, TITLE)), full_links(), name="a")
    label, type_ = known_lines(data)[TITLE]
    assert type_ == "Work"
    assert latest_draft(data)["given"]["labels"][label] == rows(data, "SELECT object_id FROM idx_objects WHERE lake_id=?", (agreement,))[0]["object_id"]
    o1 = next(i for i in latest_draft(data)["items"] if i["id"] == "o1")
    assert (o1["decision"], o1.get("retype_held")) == ("enriched", None)
    out, err = again(lake, data, tmp, capsys, roots_with(obj("o1", "work", TITLE, TITLE, match=label)), full_links(), name="b")
    assert next(i for i in latest_draft(data)["items"] if i["id"] == "o1")["decision"] == "enriched"
    out, err = again(lake, data, tmp, capsys, roots_with(obj("o1", "product", TITLE, TITLE, match=label)), full_links(), name="c")
    o1 = next(i for i in latest_draft(data)["items"] if i["id"] == "o1")
    assert (o1["decision"], o1["retype_held"]) == ("enriched", "owner")
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_objects WHERE name=?", (TITLE,))[0]["n"] == 1
    assert type_of(data, TITLE) == "work" and lake_types(lake, agreement) == ["Work"]
    assert "OBJECT_CREATED" not in err and "OBJECT_RETYPED" not in err and not set_type_writes(lake)
    # (2) the Harness route's KNOWN.tsv and (3) the backfill's known block, after the read-back
    names, known = labels(tmp, lake, data, capsys, monkeypatch)
    assert next(r.split("\t")[1] for r in known if r.split("\t")[2] == TITLE) == "Work"
    backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]),
             link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG))
    block = rows(data, "SELECT text FROM draft_stage_blocks WHERE stage='backfill' AND block='known' ORDER BY rowid DESC LIMIT 1")[0]["text"]
    assert next(line for line in block.splitlines() if TITLE in line).split(" | ")[1] == "work"
    assert not set_type_writes(lake) and lake_types(lake, agreement) == ["Work"] and type_of(data, TITLE) == "work"


# ---- AC-3: a link through the object is judged by the owner's type, by ref and by Lake ID alike

def ref_of(data, lake_id):
    return rows(data, "SELECT ref FROM asrt_refs WHERE lake_id=? ORDER BY at LIMIT 1", (lake_id,))[0]["ref"]


def claim(subject, relation, object_, quote):
    return {"origin": "model", "subject": subject, "relation": relation, "object": object_, "quote": quote}


def test_ac3_links_are_judged_by_the_owners_type_on_the_run(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    assert rows(data, "SELECT status FROM asrt_assertions WHERE relation_key='about'")[0]["status"] == "current"
    again(lake, data, tmp, capsys, full_roots("work"), links(link("l1", "participant_of", "o3", "K-0001", f"By {AUTHOR}"),
                                                              link("l2", "about", "o4", "K-0001", PERIOD)), name="a")
    items_ = {i["id"]: i for i in latest_draft(data)["items"]}
    assert items_["l1"]["range"] == "ok" and items_["l2"]["range"] == "out_of_range"
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='participant_of' AND status='current'")[0]["n"] == 1
    about = rows(data, "SELECT key, status FROM asrt_assertions WHERE relation_key='about'")
    assert [a["status"] for a in about] == ["withdrawn"]
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_status_changes WHERE key=? AND new='withdrawn'", (about[0]["key"],))[0]["n"] == 1


def test_ac3_the_entry_judges_the_by_ref_and_the_by_lake_id_end_alike(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement, wen, period = lake_id_of(data, TITLE), lake_id_of(data, AUTHOR), lake_id_of(data, WORK)
    owner_sets(lake, data, agreement, "work")
    by_ref, by_id = {"ref": ref_of(data, agreement)}, {"lake_id": agreement}
    claims = [claim({"ref": ref_of(data, wen)}, "participant_of", by_ref, f"By {AUTHOR}"),
              claim({"lake_id": wen}, "participant_of", by_id, f"By {AUTHOR}"),
              claim({"ref": ref_of(data, period)}, "about", by_ref, PERIOD),
              claim({"lake_id": period}, "about", by_id, PERIOD)]
    code, out, err = enter_nothing(lake, data, tmp, capsys, *claims)
    assert code == 0, (out, err[-1500:])
    unexpected = [line for line in err.splitlines() if "[TYPE_UNEXPECTED]" in line]
    assert sorted(re.search(r"claim=(\d+)", line).group(1) for line in unexpected) == ["2", "3"]
    assert all("role=object" in line for line in unexpected)


# ---- AC-4: the fill judges a stored item of the object by the owner's type

def stand_with_participant(tmp_path, capsys, accept=False):
    """The module's stand, but the first run's draft also holds `participant_of` from Wen Okafor to the agreement's item, `out_of_range`."""
    from test_extraction_cli import NoteLake
    lake, data, tmp = NoteLake(), str(tmp_path / "s"), tmp_path / "s"
    tmp.mkdir()
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    (tmp / "r.json").write_text(full_roots("product"))
    (tmp / "l.json").write_text(links(link("l1", "about", "o4", "o1", PERIOD), link("l2", "participant_of", "o3", "o1", f"By {AUTHOR}")))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r.json",
                             "--answer-file", f"links:{tmp}/l.json", "--today", TODAY)
    assert code == 0, (out, err[-1500:])
    assert {i["id"]: i["range"] for i in latest_draft(data)["items"] if i["kind"] == "link"} == {"l1": "ok", "l2": "out_of_range"}
    return lake, data, tmp


def test_ac4_the_fill_claims_the_link_the_owners_type_puts_in_range(tmp_path, capsys):
    lake, data, tmp = stand_with_participant(tmp_path, capsys)
    agreement = lake_id_of(data, TITLE)
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='participant_of'")[0]["n"] == 0
    p = preview(lake, data, capsys)
    owner_sets(lake, data, agreement, "work")
    code, out, err = run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", p["digest"], *BY, "--today", TODAY,
                          "--no-backfill"], lake, capsys)
    assert code == 6 and "reason=preview_stale" in err and count(err, "OWNER_RETYPE_READ") == 1, (out, err[-1500:])
    assert len(retypes(data, agreement)) == 1 and rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='participant_of'")[0]["n"] == 0
    assert "FILL_DECIDED" not in err
    before = rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions")[0]["n"]
    out, err = apply(lake, data, capsys, "--no-backfill")
    assert count(err, "OWNER_RETYPE_READ") == 0 and "FILL_DECIDED" in err
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions WHERE relation_key='participant_of' AND status='current'")[0]["n"] == 1
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions")[0]["n"] == before + 1
    pair = rows(data, "SELECT subject_id, value FROM asrt_assertions WHERE relation_key='participant_of'")[0]
    assert (pair["subject_id"], pair["value"]) == (lake_id_of(data, AUTHOR), agreement)


# ---- AC-5: a type the owner set is never undone by a later run or release

def pub_links(names):
    return [link("b2", "authored_by", "b1", names[AUTHOR], f"By {AUTHOR}"), link("b3", "published_by", "b1", names[ORG], ORG)]


def test_ac5_a_release_and_a_later_run_never_retype_what_the_owner_set(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    first_command("process", lake, data, tmp, capsys)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)                 # the release, with a backfill that is not answered
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), *pub_links(names))
    b1 = next(i for i in latest_draft(data)["items"] if i["id"] == "b1")
    assert (b1["decision"], b1["retype_held"]) == ("enriched", "owner")
    assert "OBJECT_RETYPED" not in err and "RETYPE_SKIPPED" not in err
    out, err = again(lake, data, tmp, capsys, full_roots("publication"), full_links(), name="p")
    o1 = next(i for i in latest_draft(data)["items"] if i["id"] == "o1")
    assert (o1["decision"], o1["retype_held"]) == ("enriched", "owner")
    assert "OBJECT_RETYPED" not in err and "RETYPE_SKIPPED" not in err and not set_type_writes(lake)
    assert lake_types(lake, agreement) == ["Work"] and type_of(data, TITLE) == "work"
    (row,) = retypes(data, agreement)
    assert row["decided_by"] == "owner"


# ---- AC-6: the owner reverses a retype the graph made, and the former type is not claimed again

def test_ac6_the_former_type_is_not_claimed_again_and_the_undo_is_refused(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    agreement = lake_id_of(data, TITLE)
    assert lake_types(lake, agreement) == ["Publication"] and len(retypes(data, agreement)) == 1
    owner_sets(lake, data, agreement, "work")
    out, err = again(lake, data, tmp, capsys, full_roots(), full_links(), name="o")
    assert count(err, "OWNER_RETYPE_READ") == 1 and type_of(data, TITLE) == "work" and ref_type(data, agreement) == "work"
    assert [(r["decided_by"], r["from_type"], r["to_type"]) for r in retypes(data, agreement)] == [
        ("rule", "product", "publication"), ("owner", "publication", "work")]
    status = lambda sql: [r["status"] for r in rows(data, sql)]      # noqa: E731
    assert status("SELECT status FROM asrt_assertions WHERE relation_key='publication'") == ["withdrawn"]
    assert status("SELECT status FROM asrt_assertions WHERE relation_key IN ('authored_by','published_by')") == ["withdrawn", "withdrawn"]
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key IN ('publication','authored_by','published_by') AND status='current'")
    assert not lake.objs[agreement]["trashed"]
    again(lake, data, tmp, capsys, full_roots("work"), full_links(), name="w")          # the model now names the book Work: no run claims the membership again
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='publication' AND status='current'")
    code, out, _ = run(["retype", "list", "--data", data, "--json"], lake, capsys)
    first, second = json.loads(out)["retypes"]
    assert (first["decided_by"], second["decided_by"], second["quote"]) == ("rule", "owner", None)
    code, out, _ = run(["retype", "list", "--data", data], lake, capsys)
    assert "set by the owner" in out.splitlines()[-1] and out.splitlines()[-1].endswith("| -")
    calls, writes = len(lake.calls), len(lake.writes())
    code, out, err = run(["retype", "undo", "--data", data, "--mcp", URL, "--test-lake", "--object", agreement, *BY], lake, capsys)
    assert code == 6 and "reason=owner_set" in err and len(lake.calls) == calls and len(lake.writes()) == writes
    assert lake_types(lake, agreement) == ["Work"] and not any(r["undone_at"] for r in retypes(data, agreement))


# ---- AC-7: a change the store cannot name is left as it is and never overwritten

def app_type(lake, name, supertype):
    return lake.t_create_type(name, supertype)["id"]


def make_beside(lake, data, agreement):
    other = app_type(lake, "Reading list", "system:thing")
    lake.objs[agreement]["typeIds"] = list(lake.objs[agreement]["typeIds"]) + [other]


def make_under_product(lake, data, agreement):
    lake.objs[agreement]["typeIds"] = [app_type(lake, "Reading list", type_id(data, "product"))]


def make_under_thing(lake, data, agreement):
    lake.objs[agreement]["typeIds"] = [app_type(lake, "Idea", "system:thing")]


def make_thing(lake, data, agreement):
    lake.objs[agreement]["typeIds"] = ["system:thing"]


def make_system_work(lake, data, agreement):
    lake.objs[agreement]["typeIds"] = [type_id(data, "system_work")]


@pytest.mark.parametrize("make, counted", [(make_beside, "kept"), (make_under_product, "kept"), (make_under_thing, "unlisted"),
                                           (make_thing, "unlisted"), (make_system_work, "kept")])
def test_ac7_a_type_the_store_cannot_name_is_left_as_it_is(tmp_path, capsys, monkeypatch, make, counted):
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    agreement = lake_id_of(data, TITLE)
    make(lake, data, agreement)
    before = list(lake.objs[agreement]["typeIds"])
    err = first_command("process", lake, data, tmp, capsys)
    assert f"{counted}=1" in read_line(err) and "changed=0" in read_line(err) and count(err, "OWNER_RETYPE_READ") == 0
    assert not retypes(data) and type_of(data, TITLE) == "product" and ref_type(data, agreement) == "product"
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE), *pub_links(names))
    assert "reason=type_changed" in err and not set_type_writes(lake)
    assert lake.objs[agreement]["typeIds"] == before and not retypes(data) and type_of(data, TITLE) == "product"


# ---- AC-8: a change made while a command runs is skipped by the entry and read back by the next command

def test_ac8_a_change_after_the_read_back_is_skipped_by_the_entry_and_read_by_the_next_command(tmp_path, capsys, monkeypatch):
    from kos_graph import retype
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    agreement = lake_id_of(data, TITLE)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    real = retype.read_back

    def wrapped(*args, **kwargs):
        done = real(*args, **kwargs)
        owner_sets(lake, data, agreement, "work")                    # the owner sets Work after the command's read-back and before its entry
        return done
    with monkeypatch.context() as m:
        m.setattr(retype, "read_back", wrapped)
        out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), *pub_links(names))
    assert not set_type_writes(lake) and not retypes(data) and "reason=type_changed" in err and "RETYPE_SKIPPED" in err
    assert json.loads(out.strip().splitlines()[-1])["fills"]["claims"] >= 0 and lake_types(lake, agreement) == ["Work"]
    err = apply(lake, data, capsys, "--no-backfill")[1]               # the release changed the note's prompt: the next command is an apply
    (row,) = retypes(data, agreement)
    assert (row["decided_by"], row["from_type"], row["to_type"]) == ("owner", "product", "work")
    assert count(err, "OWNER_RETYPE_READ") == 1


# ---- AC-10: an object whose type the owner set is kept from the empty-object trash, by its owner row

def trash_calls(lake):
    return [c for c in lake.calls if c[0] == "trash"]


def run_without_the_agreement(lake, data, tmp, capsys, name):
    """A complete run whose answers no longer name the agreement: it withdraws every assertion that names it, and the entry reaches the trash step.
    Nothing of `emptied` is stubbed."""
    return again(lake, data, tmp, capsys,
                 roots(obj("o2", "product", "ledger", "read-only access to the ledger"), obj("o3", "person", AUTHOR, f"By {AUTHOR}"),
                       obj("o4", "work", WORK, PERIOD), obj("o5", "organization", ORG, ORG)), links(), name=name)


def after_the_read_back(monkeypatch, then):
    """Wraps the read-back as AC-8 does: `then` runs after it and before the command's entry."""
    from kos_graph import retype
    real = retype.read_back

    def wrapped(*args, **kwargs):
        done = real(*args, **kwargs)
        then()
        return done
    monkeypatch.setattr(retype, "read_back", wrapped)


def test_ac10_b_control_the_run_reaches_the_trash_and_the_hold_does_not_apply(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    out, err = run_without_the_agreement(lake, data, tmp, capsys, "b")
    assert count(err, "OBJECT_TRASHED") == 1 and f"lake_id={agreement}" in next(l for l in err.splitlines() if "[OBJECT_TRASHED]" in l)
    assert [c[1]["id"] for c in trash_calls(lake)] == [agreement] and lake.objs[agreement]["trashed"]
    assert rows(data, "SELECT trashed_at FROM asrt_emptied WHERE lake_id=?", (agreement,))[0]["trashed_at"]
    assert not retypes(data)


def kept_as_touched(err, agreement):
    kept = [line for line in err.splitlines() if "[EMPTY_KEPT]" in line]
    assert len(kept) == 1 and f"lake_id={agreement}" in kept[0] and "reason=touched" in kept[0], kept
    assert "OBJECT_TRASHED" not in err


def test_ac10_a_the_owner_sets_work_before_the_run(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    out, err = run_without_the_agreement(lake, data, tmp, capsys, "a")
    assert ref_type(data, agreement) == "work" and len(retypes(data, agreement)) == 1
    assert not lake.objs[agreement]["trashed"] and not trash_calls(lake)
    kept_as_touched(err, agreement)


def test_ac10_c_the_owner_sets_work_after_the_read_back_and_before_the_entry(tmp_path, capsys, monkeypatch):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    after_the_read_back(monkeypatch, lambda: owner_sets(lake, data, agreement, "work"))
    out, err = run_without_the_agreement(lake, data, tmp, capsys, "c")
    assert not retypes(data) and not lake.objs[agreement]["trashed"] and not trash_calls(lake)
    kept_as_touched(err, agreement)


def test_ac10_d_away_and_back_the_ref_equals_the_lake_and_only_the_owner_row_keeps_the_object(tmp_path, capsys):
    lake, data, tmp = stand(tmp_path, capsys, accept=False)
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    first_command("process", lake, data, tmp, capsys)
    owner_sets(lake, data, agreement, "product")
    out, err = run_without_the_agreement(lake, data, tmp, capsys, "d")
    assert [(r["from_type"], r["to_type"]) for r in retypes(data, agreement)] == [("product", "work"), ("work", "product")]
    assert ref_type(data, agreement) == "product" and lake_types(lake, agreement) == ["Product"]      # the ref's type equals the Lake's
    assert not lake.objs[agreement]["trashed"] and not trash_calls(lake)
    kept_as_touched(err, agreement)


# ---- AC-9: inbox entries and held candidates follow the owner's type

def held_book(tmp_path, capsys, monkeypatch):
    """SPEC-104 B11's held fixture: the agreement held as a Product with a Publication candidate, the model's author and publisher links merged
    into `authored_by` and `published_by`, so only the candidate puts them in range."""
    from test_spec104_publications_lift import ONE, held_stand, hold_both
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)
    for name, into in ((aname, "authored_by"), (pname, "published_by")):
        assert merge(name, into)[0] == 0
    assert type_of(data, ONE) == "product" and not retypes(data)
    return lake, data, tmp, merge, (aname, pname), ONE


def claims_of(data, name):
    return rows(data, "SELECT a.relation_key FROM asrt_assertions a JOIN idx_objects o ON o.lake_id=a.subject_id WHERE o.name=? AND a.status='current' "
                      "AND a.relation_key IN ('authored_by','published_by')", (name,))


@pytest.mark.parametrize("away_and_back", [False, True])
def test_ac9_an_owner_row_ends_a_held_candidate(tmp_path, capsys, monkeypatch, away_and_back):
    lake, data, tmp, merge, _, one = held_book(tmp_path, capsys, monkeypatch)
    book = lake_id_of(data, one)
    owner_sets(lake, data, book, "work")
    assert enter_nothing(lake, data, tmp, capsys, name="e1.jsonl")[0] == 0
    if away_and_back:
        owner_sets(lake, data, book, "product")
        assert enter_nothing(lake, data, tmp, capsys, name="e2.jsonl")[0] == 0
        assert [(r["from_type"], r["to_type"]) for r in retypes(data, book)] == [("product", "work"), ("work", "product")]
        assert type_of(data, one) == "product"                         # the index equals the type the hold gave it
    want = "Product" if away_and_back else "Work"
    before = preview(lake, data, capsys)
    assert before["from_draft"]["objects_retyped"] == 0
    out, err = apply(lake, data, capsys, "--no-backfill")
    fills = json.loads(out.strip().splitlines()[-1])["fills"]
    assert fills["retyped"] == 0 and "OBJECT_RETYPED" not in err and not set_type_writes(lake)
    assert not claims_of(data, one) and lake_types(lake, book) == [want]
    assert type_of(data, one) == want.lower()


@pytest.mark.parametrize("away_and_back", [False, True])
def test_ac9_the_inverse_fit_judges_the_endpoint_as_the_owners_type(tmp_path, capsys, monkeypatch, away_and_back):
    from test_spec104_publications_lift import ONE, held_stand, hold_both
    lake, data, tmp, names, entries, merge, (aname, pname) = held_stand(tmp_path, capsys, monkeypatch, "inverse")
    hold_both(lake, data, tmp, names, capsys)                          # the agreement is held as a Product with a Publication candidate
    book = lake_id_of(data, ONE)
    owner_sets(lake, data, book, "work")
    assert enter_nothing(lake, data, tmp, capsys, name="e1.jsonl")[0] == 0
    if away_and_back:                                                  # the index equals the type the hold gave; only the owner row ends the candidacy
        owner_sets(lake, data, book, "product")
        assert enter_nothing(lake, data, tmp, capsys, name="e2.jsonl")[0] == 0
        assert type_of(data, ONE) == "product" and len(retypes(data, book)) == 2
    before = rows(data, "SELECT COUNT(*) AS n FROM asrt_retypes")[0]["n"]
    code, out, err = merge(aname, "authored_by")                       # the inverse fit by the type the object has now: no candidate
    assert code == 6 and "reason=inverse_does_not_fit" in err, (code, err[-600:])
    assert not claims_of(data, ONE)
    assert rows(data, "SELECT COUNT(*) AS n FROM asrt_retypes")[0]["n"] == before      # the refused merge wrote no ledger row


def test_ac9_a_link_naming_the_object_by_its_label_does_not_lift_a_publication_after_the_owner_set_its_type(tmp_path, capsys, monkeypatch):
    """The fill reads a note's candidates through `held_candidates(...).of_note(...)`: an owner row must end the candidacy there too, not only in the
    top-level map, or a link of the note that names the book by its label would read it as a Publication and lift it."""
    from types import SimpleNamespace
    from kos_graph import retype
    from kos_graph.inbox import fill
    from kos_graph.store import Store
    lake, data, tmp, merge, _, one = held_book(tmp_path, capsys, monkeypatch)
    book = lake_id_of(data, one)
    owner_sets(lake, data, book, "work")
    assert enter_nothing(lake, data, tmp, capsys, name="e1.jsonl")[0] == 0
    owner_sets(lake, data, book, "product")
    assert enter_nothing(lake, data, tmp, capsys, name="e2.jsonl")[0] == 0
    assert type_of(data, one) == "product"                             # away and back: the index equals the type the hold gave it
    store = Store.open(data, write=False)
    try:
        draft = json.loads(store.q("SELECT draft_json FROM draft_drafts WHERE status='complete' AND draft_json LIKE '%held_type%' "
                                   "ORDER BY draft_id DESC")[0]["draft_json"])
        held = {i["object_id"] for i in draft["items"] if i["kind"] == "object" and i.get("held_type")}
        oid = store.one("SELECT object_id FROM idx_objects WHERE lake_id=?", (book,))["object_id"]
        assert oid in held                                             # the hold's draft does name the book
        cands = retype.held_candidates(store)
        note = draft["source"]["note_content_id"]
        assert oid not in cands and oid not in cands.of_note(note)
        label = "K-9"
        draft["given"]["labels"] = {label: oid}
        mem = SimpleNamespace(type_of=lambda oid: "product")
        got = fill._endpoint(label, None, (draft, {}, {}, {}, set(), mem, None, cands.of_note(note)))
    finally:
        store.close()
    assert got == {"tok": label, "type": "product"}                    # read as the Product the owner left it: not a Publication, no label endpoint planned
    assert fill.lifts(fill.FillPlan("c1", note, 1, "run", draft, "v", (), cands=cands.of_note(note)),
                      [{"type": "published_by", "from_key": label, "to_key": "x"}], {label: oid}, SimpleNamespace(), None, 0) == ([], [], {})


def test_ac9_the_open_widening_entry_of_a_retyped_object_stays_open(retyped, capsys):
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    entry = rows(data, "SELECT entry_id FROM inbox_entries WHERE origin='code'")[0]["entry_id"]

    def shown():
        code, out, _ = run(["inbox", "show", "--data", data, "--entry", entry, "--json"], lake, capsys)
        assert code == 0
        body = json.loads(out.strip().splitlines()[-1])
        body.pop("run_id", None)
        return body
    before = shown()
    agreement = lake_id_of(data, TITLE)
    owner_sets(lake, data, agreement, "work")
    again(lake, data, retyped["tmp"], capsys, full_roots(), full_links(), name="w")
    assert shown() == before
    assert rows(data, "SELECT status FROM inbox_entries WHERE entry_id=?", (entry,))[0]["status"] == "pending"
    assert not rows(data, "SELECT * FROM asrt_assertions WHERE relation_key='about' AND status='current'")


# ---- AC-11: where the owner changed nothing, nothing else changes

@pytest.mark.parametrize("way", ["process", "apply", "enter"])
def test_ac11_without_a_change_no_row_and_only_the_list_objects_reads_more(tmp_path, capsys, monkeypatch, way):
    from collections import Counter
    from kos_graph import retype
    seen = {}
    for name, patched in (("with", False), ("without", True)):
        (tmp_path / name).mkdir()
        lake, data, tmp = stand(tmp_path / name, capsys, accept=False)
        before = len(lake.calls)
        with monkeypatch.context() as m:
            if patched:
                m.setattr(retype, "read_back", lambda *a, **k: {"changed": 0})
            err = first_command(way, lake, data, tmp, capsys)
        seen[name] = Counter(c[0] for c in lake.calls[before:]), err, data
        assert not retypes(data)
    extra, missing = seen["with"][0] - seen["without"][0], seen["without"][0] - seen["with"][0]
    assert dict(extra) == {"list_objects": 4} and not missing
    err = seen["with"][1]
    assert count(err, "OWNER_RETYPE_READ") == 0 and "changed=0" in read_line(err) and "calls=4" in read_line(err)


# ---- a known limit: a stop between the rule's `set_type` and its ledger row


def test_known_limit_a_stop_between_the_rules_set_type_and_its_ledger_row_is_read_back_as_an_owner_row_and_held(tmp_path, capsys, monkeypatch):
    """`enter._retype` calls the app's `set_type` and only then writes the rule row. A stop between them leaves the Lake retyped by code and the
    store without a row; the next command's read-back records it as an owner row, which holds the type for good (SPEC-122 "Known limits")."""
    from fakelake import Crash
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    agreement = lake_id_of(data, TITLE)
    names, _ = labels(tmp, lake, data, capsys, monkeypatch)
    ans = tmp / "ans"
    ans.mkdir(exist_ok=True)
    (ans / f"{HEX}.backfill.1.json").write_text(answer(obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), *pub_links(names)))
    digest = preview(lake, data, capsys)["digest"]
    lake.crash_after_event = lake.events + 1                           # the first write of the entry is the `set_type`
    with pytest.raises(Crash):
        run(["types", "apply", "--data", data, "--mcp", URL, "--test-lake", "--preview", digest, *BY, "--today", TODAY, "--answer-dir", str(ans)],
            lake, capsys)
    assert lake_types(lake, agreement) == ["Publication"] and not retypes(data)             # the Lake is ahead of the store: no owner involved
    assert enter_nothing(lake, data, tmp, capsys, name="after.jsonl")[0] == 0
    (row,) = retypes(data)
    assert (row["decided_by"], row["from_type"], row["to_type"]) == ("owner", "product", "publication")
    assert type_of(data, TITLE) == "publication" and lake_types(lake, agreement) == ["Publication"]
    out, err = backfill(lake, data, tmp, capsys, obj("b1", "publication", TITLE, TITLE, match=names[TITLE]), *pub_links(names))      # held: no later rule retypes it
    assert len(retypes(data)) == 1 and "OBJECT_RETYPED" not in err


# ---- the guards the reviews found untested

def test_the_publisher_item_the_owner_retyped_does_not_support_a_publication(tmp_path, capsys):
    """`batch.kept_type_of` reads `retype_held: owner` like `undone`: a link through an item the owner holds is judged by the owner's type."""
    lake, data, tmp = stand(tmp_path, capsys, accept=True)
    apply(lake, data, capsys, "--no-backfill")
    publisher = lake_id_of(data, ORG)
    owner_sets(lake, data, publisher, "person")                         # Kestrel is not an organization: `published_by` does not admit it
    assert enter_nothing(lake, data, tmp, capsys, name="e1.jsonl")[0] == 0
    out, err = again(lake, data, tmp, capsys, roots_with(obj("o1", "publication", TITLE, TITLE)),
                     links(link("l2", "authored_by", "o1", "o3", f"By {AUTHOR}"), link("l3", "published_by", "o1", "o5", ORG)), name="k")
    o5 = next(i for i in latest_draft(data)["items"] if i["id"] == "o5")
    assert o5["retype_held"] == "owner"
    assert "PUBLICATION_HELD" in err and "OBJECT_RETYPED" not in err and type_of(data, TITLE) == "product"


def test_a_store_with_no_lake_id_is_not_asked_for_types(tmp_path, capsys, monkeypatch):
    from kos_graph import retype
    from test_extraction_cli import NoteLake
    listed = {}
    for name, patched in (("with", False), ("without", True)):
        lake, data = NoteLake(), str(tmp_path / name)
        assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
        assert not rows(data, "SELECT * FROM idx_objects WHERE lake_id IS NOT NULL")
        before = len(lake.calls)
        with monkeypatch.context() as m:
            if patched:
                m.setattr(retype, "read_back", lambda *a, **k: {"changed": 0})
            code, out, err = enter_nothing(lake, data, tmp_path, capsys, name=f"{name}.jsonl")
        assert code == 0
        listed[name] = len([c for c in lake.calls[before:] if c[0] == "list_objects"])
        if not patched:
            assert "calls=0" in read_line(err) and "objects=0" in read_line(err)
    assert listed["with"] == listed["without"]


def test_a_lagging_index_is_not_read_back_as_the_owners(retyped, capsys):
    """The read-back first lets the index follow the ledger: after a stopped hand-off the rule's own retype is not an owner row."""
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    agreement = lake_id_of(data, TITLE)
    from kos_graph.store import Store
    store = Store.open(data)
    store.conn.execute("UPDATE idx_objects SET type_key='product' WHERE lake_id=?", (agreement,))
    store.close()
    assert enter_nothing(lake, data, tmp, capsys)[0] == 0
    assert [r["decided_by"] for r in retypes(data, agreement)] == ["rule"] and type_of(data, TITLE) == "publication"


def test_an_object_a_rule_retyped_is_still_trashed_when_it_empties(retyped, capsys):
    """`_touched` keeps an object for an owner row only: a rule row alone does not hold it."""
    data, lake, tmp = retyped["data"], retyped["lake"], retyped["tmp"]
    agreement = lake_id_of(data, TITLE)
    assert [r["decided_by"] for r in retypes(data, agreement)] == ["rule"]
    out, err = run_without_the_agreement(lake, data, tmp, capsys, "r")
    assert count(err, "OBJECT_TRASHED") == 1 and lake.objs[agreement]["trashed"] and [c[1]["id"] for c in trash_calls(lake)] == [agreement]
