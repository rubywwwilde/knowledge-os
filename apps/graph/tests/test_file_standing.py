"""One file's state does not stop "Update graph". `processing` says where a file stands (its folder, its hand-off) and shows no note for one that is
gone, handed over again or not readable now; `read_note` answers from what the pipeline holds of the content and may still say final and ready. Both
are right. The one note is left with its reason and the run goes on; an answer that breaks the protocol still stops it. No provider, no service."""

import json

import pytest

from kos_graph.extraction import model
from kos_graph.store import Store
from test_extraction_cli import CID, last, process, stand  # noqa: F401
from test_revisit import LATE, OTHER, case  # noqa: F401

GONE = dict(state="not_watched", why="not_watched", final=False)


@pytest.fixture
def lake(case, stand, monkeypatch):  # noqa: F811
    """`case.host[file]` is the server's own answer for a file, given as the server gives it: no note, no stages (ProcessingState.ts)."""
    case.host, case.notes, case.data = {}, {}, stand[1]
    status, read = case.lake.t_processing, case.lake.call_raw

    def processing(fileIds=None, contentIds=None):
        answer = status(fileIds=fileIds or [f for f, (content, _) in case.lake.files.items() if content in contentIds])
        for row in answer["versions"]:
            row.update({"note": None, "stages": None, **case.host[row["fileId"]]} if row["fileId"] in case.host else {})
        return answer

    def read_note(tool, args):
        answer = case.notes.get(args["contentId"])
        if isinstance(answer, Exception):
            raise answer
        return read(tool, args) if answer is None else {"content": [{"text": json.dumps(answer)}]}

    monkeypatch.setattr(case.lake, "t_processing", processing)
    monkeypatch.setattr(case.lake, "call_raw", read_note)
    return case


def outcomes(case):  # noqa: F811
    """The last run's notes: content -> (result, reason)."""
    last_run = case.db.one("SELECT run_id FROM run_runs ORDER BY rowid DESC")["run_id"]
    return {r["source_content_id"]: (r["result"], r["reason"]) for r in case.db.q("SELECT * FROM run_runs WHERE run_id=?", (last_run,))}


def facts(case):  # noqa: F811
    return case.db.q("SELECT key, status, state FROM asrt_assertions ORDER BY key")


def test_a_deleted_file_is_left_out_with_its_facts_kept_and_the_notes_after_it_are_taken(lake):
    assert lake.execute()[1]["done"] == 1                      # entered while the file was in its folder
    before = facts(lake)
    store = Store.open(lake.data)                              # an update raised the extractor: the note would be entered again
    with store.tx():
        store.conn.execute("UPDATE run_runs SET extractor_version='3.11'")
    store.close()
    lake.host["F1"] = GONE
    lake.lake.files["F2"] = (LATE, None)                       # goes after the deleted file's note
    asked = len(lake.replies)
    code, result, events = lake.execute()
    assert code == 0 and (result["notes"], result["done"], result["skipped"], result["not_done"]) == (2, 1, 1, 0)
    assert outcomes(lake) == {CID: ("skipped", "not_watched"), LATE: ("done", None)}
    assert len(lake.replies) == asked + 2 and "reason=identity_unavailable" not in events      # the model read the other note only
    kept = {row["key"]: row for row in facts(lake)}
    assert before and all(kept[row["key"]] == row for row in before) and result["withdrawn"] == 0
    # every later press goes through as well
    code, result, _ = lake.execute()
    assert code == 0 and (result["unchanged"], result["skipped"]) == (1, 1)
    # the file is back in its folder: its note is entered again
    lake.host.clear()
    code, result, _ = lake.execute()
    assert code == 0 and (result["done"], result["unchanged"], result["skipped"]) == (1, 1, 0)


def test_a_deleted_file_waits_for_nothing_whatever_its_note_was(lake):
    """It is counted by its folder, not as a note that awaits its description, and a run that stopped does not count it as left."""
    lake.lake.files.update(F2=(LATE, None), F3=(OTHER, None))
    lake.host.update(F2=GONE, F3=GONE)
    lake.states[LATE] = "enriching"

    def stop():
        raise model.QuotaExhausted(1, "insufficient_quota")

    lake.hook = stop
    code, result, _ = lake.execute()
    assert code == 8 and (result["notes"], result["not_started"]) == (1, 0)
    lake.hook = lambda: None
    assert lake.execute()[0] == 0
    assert outcomes(lake) == {CID: ("done", None), LATE: ("skipped", "not_watched"), OTHER: ("skipped", "not_watched")}


@pytest.mark.parametrize("more", [(), ("--again",)])
def test_the_same_content_in_a_watched_folder_is_taken_from_there(lake, capsys, more):
    """A file moved to another folder: the old one is gone, the new one holds the same bytes."""
    lake.host["F1"] = GONE
    lake.lake.files["F2"] = (CID, None)
    code, out, _ = process(lake.lake, lake.data, capsys, "--all", "--passes", "staged", *more)
    assert code == 0 and (last(out)["notes"], last(out)["done"]) == (1, 1)
    batches = Store.open(lake.data, write=False).q("SELECT file FROM asrt_batches")
    assert {row["file"] for row in batches} == {"F2"}


@pytest.mark.parametrize("state,why,final,expected", [
    ("queued", "host_queue", False, ("skipped", "not_final")),                 # handed over again, as after a restart
    ("converting", None, False, ("skipped", "not_final")),
    ("not_handed_over", "not_offered", False, ("skipped", "not_final")),       # given back: the pipeline takes it at its next start
    ("not_read", "invalid_response", True, ("not_done", "identity_unavailable")),
    ("not_supported", "unsupported_source", True, ("not_done", "identity_unavailable")),
    ("unavailable", "request_timeout", False, ("not_done", "identity_unavailable")),
    ("unavailable", "server_behind", False, ("not_done", "identity_unavailable")),
    ("not_watched", "not_watched", False, ("skipped", "version_changed")),     # it left its folder after it was chosen
])
def test_a_file_state_met_before_entering_leaves_that_one_note(lake, state, why, final, expected):
    lake.lake.files.update(F2=(LATE, None), F3=(OTHER, None))
    lake.hook = lambda: lake.host.update(F2=dict(state=state, final=final, **({"why": why} if why else {})))
    code, result, _ = lake.execute()
    assert code == (7 if expected[0] == "not_done" else 0) and result["notes"] == 3 and "stopped" not in result
    assert outcomes(lake) == {CID: ("done", None), LATE: expected, OTHER: ("done", None)}
    lake.hook = lake.host.clear
    lake.host.clear()
    assert lake.execute()[0] == 0 and outcomes(lake)[LATE] == ("done", None)      # nothing of it was lost: the next run takes it


@pytest.mark.parametrize("host,reason", [
    (dict(state="unavailable", why="request_timeout", final=False), "identity_unavailable"),
    (dict(state="queued", why="host_queue", final=False), "version_changed"), (GONE, "version_changed")])
def test_a_file_state_met_after_the_reading_withholds_that_result_only(lake, host, reason):
    lake.costs = True
    lake.lake.files["F2"] = (LATE, None)
    lake.hook = lambda: lake.host.update(F1=host)
    code, result, _ = lake.execute()
    assert code == 7 and outcomes(lake) == {CID: ("not_done", reason), LATE: ("done", None)}
    assert result["cost_usd"] == 0.04 and {r["content_id"] for r in lake.db.q("SELECT content_id FROM asrt_batches")} == {LATE}


@pytest.mark.parametrize("answer", ["request_timeout", "refused", "state_unavailable"])
def test_a_note_that_cannot_be_read_now_is_not_done_and_the_others_are_taken(lake, answer):
    from kos_graph.errors import LakeRefused
    lake.lake.files["F2"] = (LATE, None)
    lake.notes[CID] = {
        "request_timeout": dict(found=False, reason="request_timeout"),
        "refused": LakeRefused("The server couldn't read this note: note_digest_mismatch.", tool="read_note"),
        "state_unavailable": dict(found=True, final=False, state="unavailable", note=dict(contentId=CID, epoch=3)),
    }[answer]
    code, result, events = lake.execute()
    assert code == 7 and (result["done"], result["not_done"], result["skipped"]) == (1, 1, 0)
    assert outcomes(lake) == {CID: ("not_done", "identity_unavailable"), LATE: ("done", None)} and "reason=no_note" not in events


@pytest.mark.parametrize("host", [
    dict(state="ready", final=False), dict(state="enriching", final=False),       # says the pipeline holds the file's note, shows none
    dict(state="ready_base", final=True), dict(state="invented", final=False), dict(state="queued", final="no"),
    dict(state="unavailable", why="pipeline_down", final=False),                  # no note of the run can be verified
    dict(state="unavailable", why="pipeline_unavailable", final=False),
])
def test_a_break_of_the_protocol_and_a_pipeline_that_is_out_still_stop_the_run(lake, host):
    lake.lake.files["F2"] = (LATE, None)
    lake.host["F1"] = host
    code, result, events = lake.execute()
    assert code == 5 and result["reason"] == "protocol" and "reason=identity_unavailable" in events
    assert not lake.replies and not lake.db.q("SELECT * FROM run_runs WHERE source_content_id=?", (LATE,))
