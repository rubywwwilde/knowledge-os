"""SPEC-101 Amendment (a), AC-14 and AC-15 through the entry point: one real `process` command with injected answers on the fake Lake that
serves one invented note, the counts read from the store after it, and the statuses of the built-in entries after it and after a
`types apply --no-backfill`. The answers hold both notes' proposals in the one note the stand serves (the amendment's two notes are
placed in turn by `test_amendment_a_builtin_and_earlier.py`)."""

import json

from helpers import work_ext

from extraction_support import obj
from staged_support import links, proposal, roots, subtype, subtypes
from test_extraction_cli import CID, QUOTE, URL, last, process, run, stand  # noqa: F401  (the stand fixture)
from test_types_backfill import BY, CLIENT, apply, preview, rows

BUILTIN_ITEMS = [proposal("p1", "root", "Files", "d", QUOTE), obj("b1", "p1", "Alpha Shelf", QUOTE),
                 proposal("p2", "root", "Папки", "d", CLIENT), obj("b2", "p2", "Beta Shelf", CLIENT),
                 obj("b3", "file", "Gamma Shelf", QUOTE), obj("b4", "Файлов", "Delta Shelf", CLIENT)]
OTHER_ITEMS = [obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd", CLIENT),
               proposal("p3", "root", "Filing", "d", QUOTE), obj("f1", "p3", "Epsilon Shelf", QUOTE),
               proposal("p4", "root", "Content", "d", QUOTE),
               obj("w1", "Work (Thing)", "Work Alpha", QUOTE), obj("w2", "work (Folder)", "Work Beta", CLIENT),
               obj("g1", "Gadget (File)", "Gadget One", QUOTE)]
SUBTYPES = subtypes(subtype("s1", "w1", "Project (Thing)"), subtype("s2", "w2", "Folder"))


def command(lake, data, capsys, tmp, items, tag):
    (tmp / f"r{tag}.json").write_text(roots(*items))
    (tmp / f"s{tag}.json").write_text(SUBTYPES)
    (tmp / f"l{tag}.json").write_text(links())
    return process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/r{tag}.json",
                   "--answer-file", f"subtypes:work:{tmp}/s{tag}.json", "--answer-file", f"links:{tmp}/l{tag}.json", "--today", "2027-02-01")


def with_work_ext(lake, data, capsys, tmp):
    """Record an extension that gives Work a hidden subtype, so that the subtypes pass runs."""
    code, out, _ = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", str(work_ext(tmp))], lake, capsys)
    assert code == 0, out


def add_entries(lake, data, capsys):
    """A pending `File` (P-0001), a pending `Мәтін` (P-0002), a deferred `Folder` (P-0003) and an accepted ordinary `Supplier` (P-0004)."""
    for name in ("File", "Мәтін", "Folder", "Supplier"):
        code, out, _ = run(["inbox", "add", "--data", data, "--kind", "object_type", "--name", name, "--definition", f"A {name}.", *BY],
                           lake, capsys)
        assert code == 0, out
    assert run(["inbox", "defer", "--data", data, "--entry", "P-0003", *BY], lake, capsys)[0] == 0
    assert run(["inbox", "accept", "--data", data, "--entry", "P-0004", "--key", "supplier", *BY], lake, capsys)[0] == 0


def statuses(data):
    return (rows(data, "SELECT entry_id, status FROM inbox_entries WHERE entry_id IN ('P-0001','P-0002','P-0003') ORDER BY entry_id"),
            rows(data, "SELECT entry_id, action, decided_by, basis FROM inbox_decisions WHERE entry_id IN ('P-0001','P-0002','P-0003') "
                       "ORDER BY decision_id"))


def what_was_made(data):
    return (sorted((r["type_key"], r["name"]) for r in rows(data, "SELECT type_key, name FROM idx_objects WHERE owner=0")),
            rows(data, "SELECT COUNT(*) AS n FROM asrt_assertions")[0]["n"])


def test_ac14_one_real_command_places_no_builtin_proposal_and_drops_its_items(stand, capsys):     # noqa: F811
    lake, data, _, tmp = stand
    with_work_ext(lake, data, capsys, tmp)
    add_entries(lake, data, capsys)
    before = statuses(data)
    forms_before = rows(data, "SELECT form FROM inbox_forms WHERE entry_id='P-0001'")
    code, out, err = command(lake, data, capsys, tmp, [*OTHER_ITEMS, *BUILTIN_ITEMS], "a")
    assert code == 0, (out, err[-1500:])
    line = last(out)
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts ORDER BY draft_id DESC")[0]["draft_json"])
    by_id = {i["id"]: i for i in draft["items"] if i.get("stage") != "subtypes:work" or i["kind"] != "subtype"}
    subs = {i["id"]: i for i in draft["items"] if i["kind"] == "subtype"}
    # 2: no entry for Files or Папки; the pending File entry is as it was
    names = [r["name"] for r in rows(data, "SELECT name FROM inbox_entries ORDER BY entry_id")]
    assert names == ["File", "Мәтін", "Folder", "Supplier", "Filing"]
    assert rows(data, "SELECT form FROM inbox_forms WHERE entry_id='P-0001'") == forms_before
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_instances WHERE entry_id='P-0001'")[0]["n"] == 0
    assert statuses(data) == before
    assert sorted((p["name"], p["outcome"]) for p in draft["proposals"]) == [
        ("Content", "existing_type"), ("Files", "builtin"), ("Filing", "new"), ("Папки", "builtin")]
    held = {r["resolved_to"] for r in rows(data, "SELECT resolved_to FROM inbox_proposals WHERE outcome='existing_type'")}
    assert held == {"system:file", "system:folder", "content"}
    # 3: the four built-in items are reserved, and the store holds the other items' objects and claims only
    for ident in ("b1", "b2", "b3", "b4"):
        assert by_id[ident]["reserved"] and by_id[ident]["builtin"] in ("file", "folder") and by_id[ident]["decision"] == "reserved_type"
    made = what_was_made(data)
    assert not [n for t, n in made[0] if n.endswith("Shelf") and n != "Epsilon Shelf"]
    # 4: Work (Thing) and work (Folder) are objects of type work; Gadget (File) is dropped unknown_type
    assert by_id["w1"]["root"] == "work" and by_id["w2"]["root"] == "work" and by_id["g1"]["dropped"] == "unknown_type"
    assert not by_id["w1"].get("reserved") and not by_id["w2"].get("reserved")
    # 5: Filing keeps `new`, Content `existing_type`
    # 6: the one output line and the log
    assert (line["proposals_builtin"], line["proposals_existing_type"]) == (2, 1)
    found = next(x for x in err.splitlines() if "PROPOSALS_FOUND" in x)
    assert "builtin=2" in found and "builtin_items=5" in found          # four reserved items and the one subtype dropped `builtin`
    assert "reserved=4" in next(x for x in err.splitlines() if "MATCHES_DECIDED" in x)
    # 7: Project (Thing) refines to Project; Folder is dropped `builtin` and its object keeps its root type
    assert subs["s1"]["type"] == "project" and not subs["s1"].get("dropped") and by_id["w1"]["type"] == "project"
    assert subs["s2"]["dropped"] == "builtin" and by_id["w2"]["type"] == "work"
    assert ("project", "Work Alpha") in made[0] and ("work", "Work Beta") in made[0]
    # the same answers with the built-in items removed make the same objects and claims
    lake2, data2, tmp2 = fresh_stand(tmp, capsys)
    code, out, err = command(lake2, data2, capsys, tmp2, OTHER_ITEMS, "b")
    assert code == 0, (out, err[-1500:])
    assert what_was_made(data2) == made


def fresh_stand(tmp, capsys):
    from test_extraction_cli import NoteLake
    lake, data = NoteLake(), str(tmp / "second")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    sub = tmp / "second-answers"
    sub.mkdir()
    with_work_ext(lake, data, capsys, sub)
    return lake, data, sub


def test_ac15_statuses_are_unchanged_by_a_process_and_an_apply_and_a_merge_into_a_builtin_is_refused(stand, capsys):     # noqa: F811
    lake, data, _, tmp = stand
    with_work_ext(lake, data, capsys, tmp)
    add_entries(lake, data, capsys)
    before = statuses(data)
    code, out, err = command(lake, data, capsys, tmp, [*OTHER_ITEMS, *BUILTIN_ITEMS], "a")
    assert code == 0, (out, err[-1500:])
    assert statuses(data) == before
    price = preview(lake, data, capsys)
    assert price["release"] is not None
    apply(lake, data, capsys, price["digest"], "--no-backfill")
    assert statuses(data) == before
    assert rows(data, "SELECT status FROM inbox_entries WHERE entry_id='P-0004'")[0]["status"] == "applied"
    decisions = rows(data, "SELECT COUNT(*) AS n FROM inbox_decisions")[0]["n"]
    code, out, err = run(["inbox", "merge", "--data", data, "--entry", "P-0001", "--into", "file", *BY], lake, capsys)
    assert code == 6 and last(out)["reason"] == "merge_target_unknown"
    assert rows(data, "SELECT status FROM inbox_entries WHERE entry_id='P-0001'")[0]["status"] == "pending"
    assert rows(data, "SELECT COUNT(*) AS n FROM inbox_decisions")[0]["n"] == decisions
    code, out, _ = run(["inbox", "list", "--data", data, "--json", "--status", "pending", "--status", "deferred"], lake, capsys)
    assert {e["name"]: e["builtin"] for e in json.loads(out)["entries"] if e["entry"] in ("P-0001", "P-0002", "P-0003")} == {
        "File": "file", "Мәтін": "text", "Folder": "folder"}
    code, out, _ = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    assert code == 0
