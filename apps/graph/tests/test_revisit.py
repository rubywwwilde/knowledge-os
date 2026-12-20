"""One bounded revisit on the normal staged all-content command. No provider or external service."""

import hashlib
import json
from collections import Counter
from types import SimpleNamespace

import pytest

from kos_graph.errors import LakeProtocolError, LakeRefused, LakeUnreachable
from kos_graph.extraction import commands, model, source
from kos_graph.store import Store
from test_extraction_cli import CID, NOTE, NOTE_ID, last, process, stand  # noqa: F401
from test_staged_cli import staged_files

LATE, WAIT, BASE, MISSING, OTHER = ["sha256:" + c * 64 for c in "bcdef"]


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


@pytest.fixture
def case(stand, monkeypatch, capsys):
    lake, data, _, tmp = stand
    trial = SimpleNamespace(lake=lake, states={}, epochs={}, reads=Counter(), replies=[], hook=lambda: None,
                            metadata=True, fail=False, trash=set(), missing=set(), costs=False)
    first, second = staged_files(tmp)
    with open(first) as r, open(second) as l:
        replies = {"roots": [r.read()], "links": [l.read()]}

    def note(cid):
        state = trial.states.get(cid, "ready")
        body = NOTE if state == "ready" else b"intermediate"
        return dict(contentId=cid, final=state != "enriching", state=state,
                    note=dict(contentId=digest(body), epoch=trial.epochs.get(cid, 3), bytes=len(body))), body

    def read(tool, args):
        lake.calls.append((tool, dict(args)))
        cid = args["contentId"]
        trial.reads[cid] += 1
        if cid in trial.missing:
            return {"content": [{"text": json.dumps(dict(found=False, reason="no_note"))}]}
        meta, body = note(cid)
        meta.update(found=True, page=dict(offset=0, next=None, bytes=len(body)))
        return {"content": [{"text": json.dumps(meta)}, {"text": body.decode()}]}

    def status(fileIds=None, contentIds=None):
        if trial.fail:
            raise LakeUnreachable(tool="processing")
        assert fileIds and len(fileIds) <= 200 and contentIds is None
        versions = []
        for f, (c, _) in lake.files.items():
            if f in fileIds and f not in trial.trash:
                meta, _ = note(c)
                if not trial.metadata:
                    del meta["note"]
                versions.append(dict(fileId=f, **meta))
        return dict(versions=versions, inTrash=list(trial.trash.intersection(fileIds)))

    class Replies(model.StagedInjectedSource):
        def get(self, *args, **kwargs):
            trial.replies.append((self.run, kwargs["stage"]))
            trial.hook()
            record = super().get(*args, **kwargs)
            if trial.costs:
                # Synthetic billing fields exercise accounting for a non-injected record.
                record.injected, record.cost = False, 0.01
            return record

    def execute():
        code, out, events = process(lake, data, capsys, "--all", "--passes", "staged", "--log-level", "6")
        trial.db = Store.open(data, write=False)
        return code, last(out), events

    monkeypatch.setattr(lake, "call_raw", read)
    monkeypatch.setattr(lake, "t_processing", status)
    monkeypatch.setattr(commands, "_configure", lambda a, environ: (
        Replies(replies), model.configure_injected(environ), None, None))
    trial.execute = execute
    return trial


def test_one_revisit_one_terminal_per_content_and_no_late_additions(case):
    case.lake.files.update(F2=(LATE, None), F3=(WAIT, None), F4=(BASE, None), F5=(MISSING, None), F6=(LATE, None))
    case.states.update({LATE: "enriching", WAIT: "enriching", BASE: "ready_base"})
    case.missing.add(MISSING)

    def finish_late():
        case.states[LATE] = "ready"
        case.lake.files["F7"] = (OTHER, None)

    case.hook = finish_late
    code, result, events = case.execute()
    assert code == 0 and (result["notes"], result["done"], result["skipped"]) == (5, 2, 3)
    assert events.count("[NOTE_WAITING]") == events.count("[NOTE_REVISITED]") == 2
    assert events.count("[NOTE_RUN_FINISHED]") == 5 and events.count("[RUN_FINISHED]") == 1
    assert events.index("[NOTE_WAITING]") < events.index("[ANSWER_INJECTED]") < events.index("[NOTE_REVISITED]")
    assert case.reads == {CID: 1, LATE: 2, WAIT: 2, BASE: 1, MISSING: 1}
    rows = case.db.q("SELECT source_content_id, note_content_id, result, reason FROM run_runs")
    assert len(rows) == 4
    assert {row["source_content_id"]: row["reason"] for row in rows} == {CID: None, LATE: None, WAIT: "not_final", BASE: "not_enriched"}
    assert [row["note_content_id"] for row in rows if row["result"] == "done"] == [NOTE_ID, NOTE_ID]
    assert len(case.replies) == 4 and result["assertions_written"] > 0
    case.hook = lambda: None
    del case.lake.files["F7"]
    case.states.clear()
    case.missing.clear()
    code, result, events = case.execute()
    assert code == 0 and (result["done"], result["unchanged"]) == (3, 2)
    calls, writes = len(case.replies), len(case.lake.writes())
    case.states[LATE] = "enriching"
    assert case.execute()[1]["skipped"] == 1
    case.states.clear()
    assert case.execute()[1]["unchanged"] == 5
    case.epochs[LATE] = 4
    code, result, events = case.execute()
    assert code == 0 and result["unchanged"] == 5 and "reason=epoch_updated" in events
    assert case.db.one("SELECT epoch FROM idx_renderings WHERE epoch=4") == {"epoch": 4}
    assert (len(case.replies), len(case.lake.writes())) == (calls, writes)


@pytest.mark.parametrize("change", ["epoch", "replace", "remove", "trash"])
def test_changing_selected_holder_does_not_substitute_another(case, change):
    case.lake.files.update(F2=(LATE, None), F3=(LATE, None))
    case.states[LATE] = "enriching"

    def change_late():
        case.states[LATE] = "ready"
        if change == "epoch":
            case.epochs[LATE] = 4
        elif change == "replace":
            case.lake.files["F2"] = (OTHER, None)
        elif change == "remove":
            case.lake.files.pop("F2", None)
        else:
            case.trash.add("F2")

    case.hook = change_late
    code, result, events = case.execute()
    assert code == 0 and result["skipped"] == result["done"] == 1 and "reason=version_changed" in events
    assert len(case.replies) == 2 and not case.reads[OTHER]


@pytest.mark.parametrize("transport", [False, True])
def test_final_check_keeps_costs_without_publishing(case, transport):
    case.costs = True
    case.metadata = False
    writes = []

    def supersede():
        writes.append(len(case.lake.writes()))
        if transport:
            case.fail = True
        else:
            case.epochs[CID] = 4

    case.hook = supersede
    code, result, events = case.execute()
    reason = "identity_unavailable" if transport else "version_changed"
    assert code == (5 if transport else 7) and result["not_done"] == 1 and result["cost_usd"] == 0.02
    assert f"reason={reason}" in events and "stage=publish" in events
    assert case.db.one("SELECT result, reason, calls FROM run_runs") == {"result": "not_done", "reason": reason, "calls": 2}
    assert len(case.db.q("SELECT * FROM draft_calls")) == 2
    for table in ("draft_drafts", "run_writes", "idx_renderings", "inbox_entries"):
        assert not case.db.q("SELECT * FROM " + table)
    assert not case.db.q("SELECT * FROM idx_objects WHERE owner=0")
    assert len(case.lake.writes()) == writes[0]


def test_quota_stops_before_revisit(case):
    case.states[LATE] = "enriching"
    case.lake.files["F2"] = (LATE, None)

    def stop():
        raise model.QuotaExhausted(1, "insufficient_quota")

    case.hook = stop
    code, result, events = case.execute()
    assert code == 8 and result["notes"] == result["not_started"] == 1
    assert len(case.replies) == 1 and case.reads[LATE] == 1 and "NOTE_REVISITED" not in events


def test_pending_batches_choose_smallest_holder_globally(case):
    files = {"Z" + str(i): ("sha256:" + format(i, "064x"), None) for i in range(201)}
    repeated = files["Z0"][0]
    files["A"] = (repeated, None)
    case.lake.files = files
    case.states = {cid: "enriching" for cid, _ in files.values()}
    code, result, events = case.execute()
    assert code == 0 and result["notes"] == result["skipped"] == 201 and not case.replies
    assert len(case.reads) == 201 and set(case.reads.values()) == {2}
    assert events.count("[NOTE_REVISITED]") == events.count("[NOTE_RUN_FINISHED]") == 201
    assert all("lake_id=" + digest(b"A")[7:] in line for line in events.splitlines()
               if "[NOTE_REVISITED]" in line and repeated in line)


@pytest.mark.parametrize("before", [False, True])
def test_cancellation_stops_before_the_next_read(before):
    stop = []
    route = SimpleNamespace(cancelled=lambda: before or bool(stop), end=lambda: stop.append("end"))
    params = SimpleNamespace(harness=route)
    client = SimpleNamespace(processing=lambda **kw: stop.append("processing") or dict(versions=[]))
    pending = commands.Planned(CID, skip="not_final", file_id="F")
    with pytest.raises(InterruptedError):
        list(commands._ready_plan(client, [pending], params))
    assert stop == (["end"] if before else ["processing", "end"])


@pytest.mark.parametrize("change", ["refusal", "changed", "later_epoch", "unavailable", "digest"])
def test_page_identity_requires_independent_evidence(change):
    def read(cid, offset, size, note_content_id=None):
        if offset:
            assert note_content_id == NOTE_ID
            if change in ("refusal", "changed"):
                raise LakeRefused("synthetic")
            if change == "unavailable":
                return dict(found=False, reason="pipeline_unavailable"), None
        epoch = 4 if (change == "changed" and size == 4096) or (change == "later_epoch" and offset) else 3
        return dict(found=True, state="ready", final=True, note=dict(contentId=NOTE_ID, epoch=epoch),
                    page=dict(next=None if offset else 4)), "part"

    client = SimpleNamespace(read_note_page=read)
    if change in ("changed", "later_epoch"):
        assert source.fetch_note(client, CID, planning=True).reason == "version_changed"
    else:
        with pytest.raises(LakeRefused if change == "refusal" else LakeProtocolError):
            source.fetch_note(client, CID, planning=True)


def test_ready_item_changed_while_processing_an_earlier_note(case):
    case.lake.files.update(F2=(LATE, None), F3=(LATE, None))
    case.hook = lambda: case.epochs.update({LATE: 4})
    code, result, events = case.execute()
    assert code == 0 and result["done"] == result["skipped"] == 1
    assert len(case.replies) == 2 and "NOTE_REVISITED" not in events
    assert case.db.one("SELECT reason FROM run_runs WHERE source_content_id=?", (LATE,)) == {"reason": "version_changed"}


def test_only_pending_can_finish_without_a_description(case, monkeypatch):
    case.states[CID] = "enriching"
    read = case.lake.call_raw

    def complete(*args):
        page = read(*args)
        case.states[CID] = "ready_base"
        return page

    monkeypatch.setattr(case.lake, "call_raw", complete)
    code, result, events = case.execute()
    assert code == 0 and result["skipped"] == 1 and not case.replies
    assert case.reads[CID] == 2 and events.count("[NOTE_REVISITED]") == 1
    assert case.db.one("SELECT reason FROM run_runs") == {"reason": "not_enriched"}


def test_unavailable_on_initial_read_cannot_be_a_missing_note(case, monkeypatch):
    monkeypatch.setattr(case.lake, "call_raw", lambda *args: {
        "content": [{"text": json.dumps({"found": False, "reason": "pipeline_unavailable"})}]})
    code, result, events = case.execute()
    assert code == 5 and result["reason"] == "protocol" and "reason=identity_unavailable" in events
    assert "NOTE_RUN_SKIPPED" not in events and not case.replies


def test_changed_attempt_leaves_an_earlier_publication_intact(case):
    assert case.execute()[1]["assertions_written"] > 0
    writes = list(case.lake.writes())
    previous = case.db.q("SELECT * FROM run_writes")
    case.lake.files["F2"] = (LATE, None)
    case.hook = lambda: case.epochs.update({LATE: 4})
    code, result, events = case.execute()
    assert code == 7 and result["unchanged"] == result["not_done"] == 1
    assert "reason=version_changed" in events and result["assertions_written"] == 0
    assert case.lake.writes() == writes and case.db.q("SELECT * FROM run_writes") == previous
