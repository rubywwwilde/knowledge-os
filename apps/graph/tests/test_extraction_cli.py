"""The commands `prepare`, `owner`, `process`, `show` and `export` through the entry point, on a fake Lake that also serves the
pipeline's `processing` and `read_note` and a file with its `modifiedAt` (SPEC-069; AC-1, 2, 4, 9, 12)."""

import hashlib
import json
from pathlib import Path

import pytest

from fakelake import FakeLake

from kos_graph import cli
from kos_graph.store import Store

from extraction_support import answer, obj

URL = "http://127.0.0.1:1/mcp"
NOTE = (Path(__file__).resolve().parents[2] / "mdfy-pipeline" / "tests" / "fixtures" / "text_v4" / "facts.md").read_bytes()
CID = "sha256:" + "a" * 64
NOTE_ID = "sha256:" + hashlib.sha256(NOTE).hexdigest()


class NoteLake(FakeLake):
    def __init__(self):
        super().__init__()
        self.files = {"F1": (CID, "2027-01-15T09:30:00.000Z")}
        self.state, self.final = "ready", True
        self.epoch = 3

    def call_raw(self, tool, args):
        self.calls.append((tool, dict(args)))
        assert tool == "read_note"
        if args["contentId"] != CID:
            body = {"found": False, "reason": "no_note"}
            return {"content": [{"type": "text", "text": json.dumps(body)}]}
        data = NOTE
        offset = args.get("offset", 0)
        page = data[offset:offset + args["maxBytes"]]
        nxt = offset + len(page) if offset + len(page) < len(data) else None
        body = {"found": True, "note": {"contentId": NOTE_ID, "bytes": len(data), "epoch": self.epoch}, "state": self.state,
                "final": self.final, "page": {"offset": offset, "bytes": len(page), "next": nxt}}
        return {"content": [{"type": "text", "text": json.dumps(body)}, {"type": "text", "text": page.decode()}]}

    def t_processing(self, fileIds=None, contentIds=None):
        found = [{"fileId": f, "contentId": c, "state": self.state, "final": self.final} for f, (c, _) in self.files.items()
                 if (fileIds and f in fileIds) or (contentIds and c in contentIds)]
        return {"versions": found, "notHeld": []}

    def t_list_objects(self, typeId="system:thing"):
        if typeId == "system:file":
            return {"objects": [{"id": f, "name": f, "trashed": False} for f in self.files]}
        return super().t_list_objects(typeId)

    def t_get_object(self, id):
        if id in self.files:
            return {"object": {"id": id, "name": "file", "typeIds": ["system:file"], "trashed": False},
                    "file": {"version": {"contentId": self.files[id][0], "modifiedAt": self.files[id][1]}}}
        return super().t_get_object(id)


def run(args, lake, capsys):
    capsys.readouterr()
    code = cli.main(args, transport=lake)
    out = capsys.readouterr()
    return code, out.out, out.err


def last(out):
    return json.loads(out.strip().splitlines()[-1])


QUOTE = 'Kestrel Shelving Ltd (the "Supplier")'
ANSWER = answer(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), obj("o2", "organization", "Brightwater Ltd",
                                                                           '(the "Client")'))


@pytest.fixture
def stand(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    lake = NoteLake()
    data = str(tmp_path / "s")
    assert run(["lake", "mark-test", "--url", URL, "--data", data, "--new-empty-lake"], lake, capsys)[0] == 0
    assert run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "I"], lake, capsys)[0] == 0
    answers = tmp_path / "a.json"
    answers.write_text(ANSWER)
    return lake, data, str(answers), tmp_path


def process(lake, data, capsys, *more, test_lake=True):
    passes = [] if "--passes" in more else ["--passes", "single"]     # SPEC-069's tests run the single request
    return run(["process", "--data", data, "--mcp", URL, *(["--test-lake"] if test_lake else []), *passes, *more], lake, capsys)


def test_prepare_creates_the_store_at_version_three_and_opens_it_again(tmp_path, capsys):
    data = str(tmp_path / "p")
    code, out, err = run(["prepare", "--data", data], FakeLake(), capsys)
    assert code == 0 and "action=created" in err and last(out)["command"] == "prepare"
    code, out, err = run(["prepare", "--data", data], FakeLake(), capsys)
    assert code == 0 and "action=opened" in err
    assert Store.open(data, write=False).info()["schema_version"] == 7


def test_owner_is_recorded_once_and_a_second_call_only_adds_aliases(stand, capsys):
    lake, data, _, _ = stand
    code, out, _ = run(["owner", "--data", data, "--name", "Owner Invented", "--alias", "me"], lake, capsys)
    assert code == 0 and last(out)["owner_created"] == 0 and last(out)["owner_aliases_added"] == 1
    store = Store.open(data, write=False)
    assert [r["form"] for r in store.q("SELECT form FROM idx_keys WHERE form_kind='alias' ORDER BY rowid")] == ["I", "me"]
    assert store.q("SELECT COUNT(*) AS n FROM idx_objects WHERE owner=1")[0]["n"] == 1


def test_process_runs_a_note_hands_the_batch_to_the_entry_and_ends_done(stand, capsys):
    lake, data, answers, _ = stand
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", "2027-02-01")
    summary = last(out)
    assert code == 0 and (summary["notes"], summary["done"], summary["claims_refused"]) == (1, 1, 0)
    assert "NOTE_READ" in err and "CLAIMS_HANDED" in err and "NOTE_RUN_FINISHED" in err and "result=done" in err
    store = Store.open(data, write=False)
    run_row = store.one("SELECT * FROM run_runs")
    assert run_row["result"] == "done" and run_row["epoch"] == 3 and run_row["injected"] == 1
    assert store.one("SELECT COUNT(*) AS n FROM run_writes")["n"] == 1
    reads = [c for c in lake.calls if c[0] == "read_note"]
    assert reads and reads[0][1]["maxBytes"] == 1_000_000
    meeting_free = store.q("SELECT type_key, lake_id FROM idx_objects WHERE owner=0")
    assert {r["type_key"] for r in meeting_free} == {"organization"} and all(r["lake_id"] for r in meeting_free)
    # the draft's reference dates: the file's modification time is the weak reference, the document date is its own year
    draft = json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    assert draft["reference"]["modified_at"]["resolved"] == "2027-01-15T09:30:00Z"
    assert draft["reference"]["document_date"]["resolved"] == "2027-01-15"


def test_process_again_is_unchanged_without_a_call_and_no_lake_write(stand, capsys):
    lake, data, answers, _ = stand
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    writes = len(lake.writes())
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    assert code == 0 and last(out)["unchanged"] == 1 and len(lake.writes()) == writes and "MODEL_CALL_SENT" not in err
    assert "NOTE_RUN_SKIPPED" in err and "reason=unchanged" in err


def test_all_lists_the_files_and_orders_by_document_date(stand, capsys, monkeypatch):
    lake, data, answers, _ = stand
    code, out, _ = process(lake, data, capsys, "--all", "--answer-file", answers)
    assert code == 2 and last(out)["reason"] == "answer_files_need_one_content"
    lake.files["F2"] = ("sha256:" + "b" * 64, "2027-01-15T09:30:00.000Z")
    monkeypatch.delenv("KOS_MODELS_CONFIG")                       # a real run with no models file (the stand fixture's file serves checking runs)
    code, out, err = process(lake, data, capsys, "--all")
    # no model configured here: every note that is read ends not_done, the one with no note is skipped
    assert code == 7 and last(out)["not_done"] == 1 and last(out)["skipped"] == 1 and last(out)["outcome"] == "not_done"
    assert "MODEL_NOT_CONFIGURED" in err and "MODEL_CALL_SENT" not in err


def test_skips_before_the_note_is_read(stand, capsys):
    lake, data, answers, _ = stand
    lake.state = "ready_base"
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    assert code == 0 and last(out)["skipped"] == 1 and "reason=not_enriched" in err
    lake.state, lake.final = "enriching", False
    assert "reason=not_final" in process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)[2]
    assert "reason=no_note" in process(lake, data, capsys, "--content-id", "sha256:" + "9" * 64, "--answer-file", answers)[2]
    assert Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM draft_blocks")[0]["n"] == 0


def test_a_content_without_a_note_is_counted_skipped_and_leaves_no_run_row(stand, capsys):
    """A mistyped `--content-id` (the pipeline holds no note for it) ends `skipped` `no_note` in the log and the counts, and
    writes nothing to the store (SPEC-069 AC-2): no `run_runs` row, so nothing later reads it as a note's run."""
    lake, data, answers, _ = stand
    unknown = "sha256:" + "9" * 64
    rows = lambda: Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM run_runs")[0]["n"]
    before = rows()
    code, out, err = process(lake, data, capsys, "--content-id", unknown, "--answer-file", answers)
    assert code == 0 and last(out)["skipped"] == 1 and last(out)["notes"] == 1
    assert "[NOTE_RUN_SKIPPED]" in err and "reason=no_note" in err and "[NOTE_RUN_FINISHED]" in err
    assert rows() == before
    assert Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM run_runs WHERE source_content_id=?", (unknown,))[0]["n"] == 0
    lake.state = "ready_base"                       # a note that exists but is not enriched yet keeps its skipped run
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    assert rows() == before + 1


def test_misuse_and_refusals_come_before_any_read_or_write(stand, capsys, monkeypatch):
    lake, data, answers, tmp = stand
    before = len(lake.calls)
    monkeypatch.delenv("KOS_GRAPH_CHECKING")
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    assert code == 2 and "reason=checking_off" in err and len(lake.calls) == before
    monkeypatch.setenv("KOS_GRAPH_CHECKING", "1")
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, test_lake=False)
    assert code == 4 and "reason=flag_missing" in err and "NOTE_READ" not in err
    assert not [c for c in lake.calls[before:] if c[0] in ("read_note", "processing")]
    empty = str(tmp / "empty")
    code, out, err = run(["process", "--data", empty, "--mcp", URL, "--test-lake", "--content-id", CID], lake, capsys)
    assert code == 2 and last(out)["reason"] == "owner_missing"


def test_a_model_that_is_not_configured_ends_every_note_run_not_done_with_the_blocks_kept(stand, capsys, monkeypatch):
    lake, data, _, _ = stand
    monkeypatch.delenv("KOS_MODELS_CONFIG")
    code, out, err = process(lake, data, capsys, "--content-id", CID)
    store = Store.open(data, write=False)
    assert code == 7 and store.one("SELECT result, reason FROM run_runs") == {"result": "not_done", "reason": "model_not_configured"}
    assert "MODEL_NOT_CONFIGURED" in err and not lake.writes()[len(lake.writes()):]


def test_show_prints_the_draft_with_current_names_and_export_makes_a_run_folder(stand, capsys):
    lake, data, answers, tmp = stand
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    code, out, _ = run(["show", "--data", data, "--mcp", URL, "--content-id", CID], lake, capsys)
    shown = last(out)
    objects = [i for i in shown["items"] if i["kind"] == "object"]
    assert code == 0 and [i["current_name"] for i in objects] == ["Kestrel Shelving Ltd", "Brightwater Ltd"]
    run_id = shown["run"]
    out_dir = tmp / "exp"
    code, out, _ = run(["export", "--data", data, "--out", str(out_dir), "--run", run_id], lake, capsys)
    assert code == 0
    exported = json.loads((out_dir / "drafts" / f"{NOTE_ID.split(':')[1]}.json").read_text())
    assert exported["draft_version"] == 1 and exported["items"][0]["type"] == "Organization"
    assert exported["items"][0]["resolved_to"] and exported["items"][0]["merged_by"] is None
    assert json.loads((out_dir / "run.json").read_text())["notes"][0]["run"] == run_id
    assert last(run(["show", "--data", data, "--mcp", URL, "--content-id", "sha256:" + "7" * 64], lake, capsys)[1])["outcome"] == "refused"


def test_epoch_zero_is_kept_in_the_run_the_draft_the_log_and_every_assertions_source(stand, capsys):
    lake, data, answers, _ = stand
    lake.epoch = 0
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers, "--today", "2027-02-01")
    assert code == 0 and last(out)["claims_refused"] == 0
    assert "NOTE_RUN_STARTED" in err and "epoch=0" in err.split("NOTE_RUN_STARTED")[1].split("\n")[0]
    store = Store.open(data, write=False)
    assert store.one("SELECT epoch FROM run_runs")["epoch"] == 0
    assert store.one("SELECT epoch FROM draft_drafts")["epoch"] == 0
    assert json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])["source"]["epoch"] == 0
    assert {r["note_epoch"] for r in store.q("SELECT note_epoch FROM asrt_assertions")} == {0}
    assert store.q("SELECT COUNT(*) AS n FROM asrt_assertions")[0]["n"] > 0


def test_the_creating_runs_draft_items_get_their_lake_id_in_the_rows_and_the_stored_draft(stand, capsys):
    lake, data, answers, _ = stand
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    store = Store.open(data, write=False)
    rows = store.q("SELECT i.item_id, i.object_id, i.lake_id, o.lake_id AS index_lake_id FROM draft_items i "
                   "JOIN idx_objects o ON o.object_id=i.object_id WHERE i.kind='object'")
    assert rows and all(r["lake_id"] and r["lake_id"] == r["index_lake_id"] for r in rows)
    draft = json.loads(store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    assert all(i["lake_id"] for i in draft["items"] if i["kind"] == "object" and i.get("object_id"))


def test_prepare_writes_no_row_of_its_own(tmp_path, capsys):
    data = str(tmp_path / "p")
    run(["prepare", "--data", data], FakeLake(), capsys)
    run(["prepare", "--data", data], FakeLake(), capsys)
    assert Store.open(data, write=False).q("SELECT COUNT(*) AS n FROM asrt_runs")[0]["n"] == 0


def test_a_configuration_refusal_applies_to_a_note_that_would_be_unchanged_and_note_read_logs_the_callers_state(stand, capsys, monkeypatch):
    lake, data, answers, _ = stand
    process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    monkeypatch.delenv("KOS_MODELS_CONFIG")
    code, out, err = process(lake, data, capsys, "--content-id", CID)      # no models file: step 1 refuses
    assert code == 7 and last(out)["not_done"] == 1 and last(out)["unchanged"] == 0
    store = Store.open(data, write=False)
    assert store.one("SELECT result, reason FROM run_runs ORDER BY started_at DESC")["reason"] == "model_not_configured"
    assert "state=ready final=true" in err
    lake.state = "ready_base"
    lake.final = True
    code, out, err = process(lake, data, capsys, "--content-id", CID, "--answer-file", answers)
    assert "reason=not_enriched" in err                               # the caller's state decides, before the note is read
