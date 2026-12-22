"""`process` with its staged passes through the entry point: `--passes`, `STAGE:FILE` answer files, the shown and exported draft;
and the recorded registry files through the commands that compose a registry (SPEC-074 slices 1 and 2; AC-2, AC-3, AC-5)."""

import json

import pytest

from kos_graph.store import Store

from extraction_support import link, obj
from staged_support import links, roots
from test_extraction_cli import CID, NOTE_ID, QUOTE, URL, last, process, run, stand  # noqa: F401  (the stand fixture)


def write(tmp, name, text):
    path = tmp / name
    path.write_text(text)
    return str(path)


def staged_files(tmp):
    r = write(tmp, "r.json", roots(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE),
                                   obj("o2", "organization", "Brightwater Ltd", '(the "Client")')))
    li = write(tmp, "l.json", links(link("l1", "mentioned_in", "o1", "C-NOTE", QUOTE)))
    return r, li


def test_process_is_staged_by_default_and_takes_the_answers_of_each_pass(stand, capsys):
    lake, data, _, tmp = stand
    r, li = staged_files(tmp)
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}",
                             "--answer-file", f"links:{li}", "--today", "2027-02-01")
    assert code == 0 and last(out)["done"] == 1
    assert "mode=staged" in err and "STAGE_STARTED" in err and "STAGE_FINISHED" in err
    store = Store.open(data, write=False)
    row = store.one("SELECT * FROM run_runs")
    assert (row["mode"], row["extractor_version"], row["result"], row["registry_release"]) == ("staged", "3.14", "done", 0)
    assert [c["stage"] for c in store.q("SELECT stage FROM draft_calls ORDER BY attempt")] == ["roots", "links"]
    # the default is staged: no --passes at all
    code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--content-id", CID, "--answer-file", f"roots:{r}",
                          "--answer-file", f"links:{li}", "--again"], lake, capsys)
    assert code == 0 and "mode=staged" in err


def test_answer_files_must_match_the_passes_and_name_a_pass_of_process(stand, capsys):
    lake, data, answers, tmp = stand
    r, li = staged_files(tmp)
    before = len(lake.calls)
    code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--content-id", CID, "--answer-file", answers],
                         lake, capsys)
    assert code == 2 and last(out)["reason"] == "answer_file_stage_missing"
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", f"roots:{r}")      # single by the helper
    assert code == 2 and last(out)["reason"] == "answer_file_stage_in_single"
    for bad in (f"backfill:{r}", f"subtypes:work", f"subtypes::{r}"):
        code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", bad)
        assert code == 2 and last(out)["reason"] == "answer_file_stage_unknown"
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{tmp}/none.json")
    assert code == 2 and last(out)["reason"] == "answer_file_unreadable"
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID + "x", "--content-id", CID,
                             "--answer-file", f"roots:{r}")
    assert code == 2 and last(out)["reason"] == "answer_files_need_one_content"
    code, out, err = run(["process", "--data", data, "--mcp", URL, "--test-lake", "--content-id", CID, "--passes", "weird"], lake, capsys)
    assert code == 2
    assert not [c for c in lake.calls[before:] if c[0] in ("read_note", "processing")]


def test_a_pass_whose_answer_is_not_given_ends_the_run_schema_failed(stand, capsys):
    lake, data, _, tmp = stand
    r, _ = staged_files(tmp)
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}")
    assert code == 7 and last(out)["not_done"] == 1
    store = Store.open(data, write=False)
    assert store.one("SELECT result, reason FROM run_runs") == {"result": "not_done", "reason": "schema_failed"}
    assert json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])["failures"] == [
        {"stage": "links", "attempt": 1, "reason": "not_json"}, {"stage": "links", "attempt": 2, "reason": "not_json"}]


def test_show_prints_each_items_stage_stored_id_and_range_and_export_writes_the_first_version_from_it(stand, capsys):
    lake, data, _, tmp = stand
    r, li = staged_files(tmp)
    process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}",
            "--answer-file", f"links:{li}")
    code, out, _ = run(["show", "--data", data, "--mcp", URL, "--content-id", CID], lake, capsys)
    shown = last(out)
    assert code == 0 and shown["draft_version"] == 3 and shown["mode"] == "staged" and shown["proposals"] == []
    assert [(i["stage"], i["key"]) for i in shown["items"]] == [("roots", "r.o1"), ("roots", "r.o2"), ("links", "l.l1")]
    assert shown["items"][2]["range"] == "ok" and shown["later_runs"] == []
    out_dir = tmp / "exp"
    code, _, _ = run(["export", "--data", data, "--out", str(out_dir), "--run", shown["run"]], lake, capsys)
    exported = json.loads((out_dir / "drafts" / f"{NOTE_ID.split(':')[1]}.json").read_text())
    assert exported["draft_version"] == 1 and [i["id"] for i in exported["items"]] == ["o1", "o2", "l1"]
    assert exported["items"][2]["type"] == "mentioned in" and exported["items"][2]["from"] == "o1"


# ---- the recorded registry files

EXT = 'format = "kos-graph.registry/1"\nversion = "0.1"\n[[object_type]]\nkey = "badge"\nname = "Badge"\nparent = "thing"\nsince = "0.1"\n'


def test_schema_ensure_records_the_files_and_the_commands_after_it_use_them(stand, capsys):
    lake, data, _, tmp = stand
    ext = write(tmp, "ext.toml", EXT)
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", ext], lake, capsys)
    assert code == 0 and "REGISTRY_FILES_RECORDED" in err and "files=F-1" in err and str(tmp) not in err
    code, out, err = run(["registry", "show", "--data", data, "--json"], lake, capsys)
    d = json.loads(out)
    assert d["version"] == "0.1" and [f["file_id"] for f in d["files"]] == ["F-1"] and "badge" in [r["key"] for r in d["roots"]]
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake"], lake, capsys)   # the set stays as recorded
    assert code == 0 and "REGISTRY_FILES_RECORDED" not in err and "badge" not in err
    code, out, err = run(["history", "--url", URL, "--data", data, "--object", "x", "--as-of", "2027-01-01", "--registry", ext],
                         lake, capsys)
    assert last(out).get("reason") != "registry_files_differ"                      # the recorded set given again is accepted
    other = write(tmp, "other.toml", EXT.replace("badge", "medal").replace("Badge", "Medal"))
    code, out, err = run(["history", "--url", URL, "--data", data, "--object", "x", "--as-of", "2027-01-01", "--registry", other],
                         lake, capsys)
    assert code == 6 and last(out)["reason"] == "registry_files_differ" and "REGISTRY_REFUSED" in err
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry-none"], lake, capsys)
    assert code == 0 and "files=" in err.split("REGISTRY_FILES_RECORDED")[1].split("\n")[0]
    assert json.loads(run(["registry", "show", "--data", data, "--json"], lake, capsys)[1])["files"] == []
    code, out, err = run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", ext, "--registry-none"],
                         lake, capsys)
    assert code == 2 and last(out)["reason"] == "registry_options_conflict"


@pytest.mark.parametrize("command", ["schema ensure", "process", "project"])
def test_a_recorded_file_changed_or_gone_is_refused_before_any_write_and_before_the_lake_is_opened(stand, capsys, command):
    lake, data, answers, tmp = stand
    ext = write(tmp, "ext.toml", EXT)
    run(["schema", "ensure", "--url", URL, "--data", data, "--test-lake", "--registry", ext], lake, capsys)
    events, calls = lake.events, len(lake.calls)
    runs = Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM asrt_runs")[0]["n"]
    args = {"schema ensure": ["schema", "ensure", "--url", URL, "--data", data, "--test-lake"],
            "project": ["project", "--url", URL, "--data", data, "--test-lake"],
            "process": ["process", "--data", data, "--mcp", URL, "--test-lake", "--passes", "single", "--content-id", CID]}[command]
    with open(ext, "a") as fh:
        fh.write("# changed\n")
    code, out, err = run(args, lake, capsys)
    assert code == 6 and last(out)["reason"] == "registry_file_changed" and "file=F-1" in err
    import os
    os.unlink(ext)
    code, out, err = run(args, lake, capsys)
    assert code == 6 and last(out)["reason"] == "registry_file_missing"
    assert lake.events == events and len(lake.calls) == calls
    store = Store.open(data, write=False)
    assert store.q("SELECT COUNT(*) AS n FROM asrt_runs")[0]["n"] == runs and store.q("SELECT COUNT(*) AS n FROM run_runs")[0]["n"] == 0
    assert str(tmp) not in err


def test_the_output_line_names_every_entry_the_command_touched_and_counts_suppressed_and_existing_types(stand, capsys):
    from staged_support import proposal
    lake, data, _, tmp = stand
    r = write(tmp, "r.json", roots(obj("o1", "tp", "Kestrel Shelving Ltd", QUOTE), proposal("tp", "root", "Идея", "An idea.", QUOTE),
                                   obj("o2", "tq", "Brightwater Ltd", '(the "Client")'), proposal("tq", "root", "People", "d", '(the "Client")')))
    li = write(tmp, "l.json", links())
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", CID, "--answer-file", f"roots:{r}",
                             "--answer-file", f"links:{li}")
    summary = last(out)
    assert code == 0 and summary["proposals_existing_type"] == 1 and summary["proposals_suppressed"] == 0
    assert summary["proposals"] == [{"entry": "P-0001", "name": "Идея", "kind": "object_type", "level": "root", "parent": None,
                                     "status": "pending", "new": True, "instances": 1, "notes": 1, "notes_total": 1}]
    assert "PROPOSALS_FOUND" in err and "new=1" in err and "existing_type=1" in err
    code, out, err = run(["inbox", "list", "--data", data, "--json"], lake, capsys)
    assert [e["entry"] for e in json.loads(out)["entries"]] == ["P-0001"]
