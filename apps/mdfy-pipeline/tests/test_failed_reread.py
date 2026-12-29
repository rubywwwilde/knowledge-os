"""A person starts a file again whole and the conversion ends without a note, or the described note that stood gets no new description: that
note is the file's again, with its description and everything beside it, and the failure is said. A source that is gone or has other bytes
gets no note back. Invented files; Docling and the description's container are doubles, and the page model is a loopback stub."""

import hashlib
import json
from contextlib import closing
from pathlib import Path

import pytest

from memory_os import door_steps
from memory_os.converters import docling_comparison
from memory_os.door_store import DoorStore
from memory_os.notes import render_note
from test_a2_later_reading import (OPERATION, consistent, convert_stub, described, groups, left_described, page,  # noqa: F401
                                   partly_read, rows_of, stand, wait_for)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures

MOVED = {"epoch", "stage_at", "provenance", "publication_seq", "reread_failed", "reread_step"}      # all that a failed reading again may change


def finished(stand, service):
    """A described file whose pictures were all read."""
    path, digest = stand.source()
    stand.submit(service, path, digest)
    wait_for(lambda: stand.row(digest).get("describe") == "done")
    return Path(path), digest, stand.row(digest)


def breaks(monkeypatch, *codes):
    """Docling ends each of the next conversions with one of these codes, and works again after them. The list holds the epochs."""
    left, epochs, real = list(codes), [], convert_stub()

    def prepare(trial, path, kind, digest, epoch, *args, **kwargs):
        epochs.append(epoch)
        if left:
            real(trial, path, kind, digest, epoch, *args, **kwargs)      # it had written its files
            raise docling_comparison.ComparisonError(*left.pop(0))
        return real(trial, path, kind, digest, epoch, *args, **kwargs)

    monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
    return epochs


FAILED, TIMEOUT = ("handoff", "comparison_result_invalid"), ("worker", "comparison_worker_timeout")


def not_described(monkeypatch, *reasons, before=lambda: None):
    """Each of the next descriptions ends with one of these reasons, and they work again after them."""
    left, real = list(reasons), door_steps.describe

    def describe(item, *args, **kwargs):
        result = real(item, *args, **kwargs)
        if not left:
            return result
        before()
        return door_steps.StepResult("failed", left.pop(0))

    monkeypatch.setattr(door_steps, "describe", describe)


def press(service, stand, digest):
    """What "Retry now" sends; returns the epoch that it opened when nothing is due any more."""
    before = stand.row(digest)["epoch"]
    service.again(digest, 0, OPERATION)
    wait_for(lambda: (row := stand.row(digest))["epoch"] > before and "waiting" not in (row["convert"], row["describe"]))
    with service.changed:
        return [seq for seq, change, fields in stand.events("restarted") if "step" not in fields][-1]


def as_before(stand, digest, before, reason, step="convert"):
    after = stand.row(digest)
    assert after["note"] == before["note"] and after["convert"] == "done"
    assert {name for name in after if after[name] != before[name]} == MOVED
    old, new = json.loads(before["provenance"]), json.loads(after["provenance"])
    assert new == {**old, "epoch": after["epoch"], "base_epoch": old["epoch"]}
    assert (after["reread_step"], after["reread_failed"]) == (step, reason)
    consistent(stand, digest)


def shown(service, reason):
    """The Operations groups of this reason: the stage, the state, the starts used and the files."""
    return [(group["stage"], group["state"], group["attempts"], group["count"]) for group in groups(service, reason)]


def test_a_failed_reading_again_gives_the_note_and_its_description_back_and_the_next_one_may_succeed(stand, monkeypatch):  # noqa: F811
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, before = finished(stand, service)
        epochs = breaks(monkeypatch, FAILED, FAILED)
        for _ in range(2):      # also a second press keeps the first good note
            pressed = press(service, stand, digest)
            as_before(stand, digest, before, "docling_failed")
        # The feed says that the start failed and why, and then that the note of before is the file's again.
        own = [(change, fields.get("step"), fields.get("outcome"), fields.get("reason"), fields.get("route"))
               for seq, change, fields in stand.events() if seq >= pressed]
        assert own == [("restarted", None, None, None, None), ("step_started", "convert", None, None, None),
                       ("failed", None, None, "docling_failed", None), ("step_finished", "convert", "failed", "docling_failed", docling_comparison.READER),
                       ("restarted", "describe", None, None, None), ("step_started", "convert", None, None, None),
                       ("converted", None, None, None, None), ("note_written", None, None, None, None),
                       ("step_finished", "convert", "done", None, "reused"), ("step_started", "describe", None, None, None),
                       ("described", "describe", None, "described", None), ("note_written", "describe", None, None, None),
                       ("step_finished", "describe", "done", "described", None)]
        written = [fields["note_sha256"] for seq, change, fields in stand.events("note_written") if seq > pressed]
        assert written == [json.loads(before["provenance"])["note_sha256"], before["note_sha256"]]
        # The person reads the note and the failure; nothing starts by itself.
        reply, row = service.get(digest, 0, OPERATION), rows_of(service, digest)
        assert reply["note"] == json.loads(before["note"]) and "previous_note" not in reply and reply["final"]
        assert reply["stages"]["convert"]["reread_failed"] == row["stages"]["convert"]["reread_failed"] == "docling_failed"
        assert (row["state"], row["reason"], row["activity"], row["position"]) == ("done", "described", "idle", None)
        assert shown(service, "docling_failed") == [("convert", "failed", 1, 1)]
        assert len(epochs) == 2 and len(runs) == 1
        press(service, stand, digest)
        after = consistent(stand, digest)
        assert after["reread_failed"] is None and len(epochs) == 3 and runs == [before["epoch"], after["epoch"]]
        assert "reread_failed" not in service.get(digest, 0, OPERATION)["stages"]["convert"] and groups(service, "docling_failed") == []


def test_the_note_comes_back_after_three_starts_with_a_stop_of_the_service_between_them(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, before = finished(stand, service)
        epochs = breaks(monkeypatch, TIMEOUT, TIMEOUT, TIMEOUT)
        monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "1500")
        service.again(digest, 0, OPERATION)
        wait_for(lambda: len(epochs) == 1 and stand.events("retry_scheduled"))
        assert stand.row(digest)["note"] is None      # not while a start is left
    monkeypatch.setenv("KWIZ_RETRY_FIRST_MS", "60")
    with stand.door() as service:
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        with service.changed:
            as_before(stand, digest, before, "attempts_exhausted")
        assert len(epochs) == 3 and len(set(epochs)) == 1
        assert shown(service, "attempts_exhausted") == [("convert", "exhausted", 3, 1)]
    with stand.door() as service:      # the reason is kept, and a start of the service is no start of the file
        assert rows_of(service, digest)["stages"]["convert"]["reread_failed"] == "attempts_exhausted" and len(epochs) == 3


def test_a_note_given_back_before_its_description_goes_on_as_it_was(stand, monkeypatch):  # noqa: F811
    """The pictures that an outage left are still read by themselves, by the reader that made the note, and the description follows."""
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        digest = partly_read(stand, service)
        before = stand.row(digest)
        assert before["describe"] == "waiting"
        epochs = breaks(monkeypatch, FAILED)
        service.again(digest, 0, OPERATION)
        wait_for(lambda: epochs and stand.row(digest)["convert"] == "done")
        with service.changed:
            as_before(stand, digest, before, "docling_failed")
        assert runs == [] and rows_of(service, digest)["unread_pages"] == "first"
        stand.page.up()
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        row = consistent(stand, digest)
        assert stand.read_whole(digest) and row["reread_failed"] is None and runs == [row["epoch"]] and len(epochs) == 2


@pytest.mark.parametrize("reasons, said, state", [(["model_key_refused"], "model_key_refused", "failed"),
                                                  (["model_timeout"] * 3, "attempts_exhausted", "exhausted")])
def test_a_described_note_gives_way_only_to_another_described_one(stand, monkeypatch, reasons, said, state):  # noqa: F811
    runs = described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, before = finished(stand, service)
        not_described(monkeypatch, *reasons)
        press(service, stand, digest)
        as_before(stand, digest, before, said, "describe")
        reply, row = service.get(digest, 0, OPERATION), rows_of(service, digest)
        assert (row["state"], row["reason"], row["activity"]) == ("done", "described", "idle") and "previous_note" not in reply
        assert reply["stages"]["describe"]["reread_failed"] == said and "reread_failed" not in reply["stages"]["convert"]
        assert shown(service, said) == [("describe", state, len(reasons), 1)]
        press(service, stand, digest)
        after = consistent(stand, digest)
        assert (after["previous_note"], after["previous_epoch"], after["reread_failed"], after["epoch"]) == (None, None, None, runs[-1])


@pytest.mark.parametrize("check", ["docker_missing", "image_missing"])
def test_operations_say_what_to_repair_for_a_description_that_was_given_back(stand, monkeypatch, check):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, before = finished(stand, service)
        real, off = door_steps.describe, [True]
        monkeypatch.setattr(door_steps, "describe", lambda item, *args, **kwargs: door_steps.StepResult(
            "skipped", "model_not_configured", check=check) if off[0] else real(item, *args, **kwargs))
        for _ in range(2):      # the second failure is another epoch, and the feed has the earlier description after each
            press(service, stand, digest)
            as_before(stand, digest, before, "model_not_configured", "describe")
            assert [(group["stage"], group["check"], group["count"]) for group in groups(service, "model_not_configured")] == [("describe", check, 1)]
        breaks(monkeypatch, FAILED)     # a later reading that fails names its own cause, and not the one of the description
        press(service, stand, digest)
        assert [(group["stage"], group["check"]) for group in groups(service, "docling_failed")] == [("convert", None)]
        assert groups(service, "model_not_configured") == []


def test_a_press_or_a_reading_of_the_pictures_meanwhile_does_not_put_the_bare_text_in_its_place(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        digest = left_described(stand, monkeypatch, service)
        before = stand.row(digest)
        not_described(monkeypatch, "model_key_refused")
        for _ in range(2):      # the second press comes while the description waits for the pictures
            opened = stand.row(digest)["epoch"]
            service.again(digest, 0, OPERATION)
            wait_for(lambda: (row := stand.row(digest))["epoch"] > opened and (row["convert"], row["describe"]) == ("done", "waiting"))
            reply = service.get(digest, 0, OPERATION)
            assert reply["note"] != json.loads(before["note"])
            assert reply["previous_note"] == {"epoch": before["epoch"], "note": json.loads(before["note"])}
        stand.page.up()      # the pictures are read under an epoch of their own, and the description follows
        wait_for(lambda: stand.row(digest)["describe"] != "waiting")
        assert stand.outcomes()[-1] == "published"
        after = stand.row(digest)
        assert after["note"] == before["note"] and (after["reread_step"], after["reread_failed"]) == ("describe", "model_key_refused")
        assert {name for name in after if after[name] != before[name]} == MOVED


def test_without_its_source_the_described_note_is_still_kept_until_there_is_another(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        path, digest, before = finished(stand, service)
        words = path.read_bytes()
        not_described(monkeypatch, "model_key_refused", "model_key_refused", before=lambda: path.write_bytes(b"other words"))
        press(service, stand, digest)
        after, reply = stand.row(digest), service.get(digest, 0, OPERATION)
        assert (after["describe"], after["describe_reason"], after["reread_failed"]) == ("failed", "model_key_refused", None)
        assert reply["note"] != json.loads(before["note"]) and reply["previous_note"]["note"] == json.loads(before["note"])
        path.write_bytes(words)
        monkeypatch.setattr(door_steps, "describe", lambda *args, **kwargs: door_steps.StepResult("failed", "model_key_refused"))
        press(service, stand, digest)
        assert stand.row(digest)["note"] == before["note"] and stand.row(digest)["reread_step"] == "describe"


@pytest.mark.parametrize("source, code, reason", [("gone", TIMEOUT, "attempts_exhausted"), ("changed", FAILED, "docling_failed")])
def test_no_note_comes_back_for_a_source_that_is_gone_or_has_other_bytes(stand, monkeypatch, source, code, reason):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        path, digest, before = finished(stand, service)
        real = breaks(monkeypatch, code, code, code)
        inner = docling_comparison.prepare_office

        def prepare(*args, **kwargs):
            try:
                return inner(*args, **kwargs)
            finally:
                if len(real) == (3 if source == "gone" else 1):      # it goes during the last start; the code does not say so
                    path.unlink() if source == "gone" else path.write_bytes(b"other words")

        monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.row(digest)["convert"] == "failed")
        after, reply = stand.row(digest), service.get(digest, 0, OPERATION)
        assert (after["reason"], after["note"], after["describe"], after["reread_failed"]) == (reason, None, None, None)
        assert reply["note"] is None and reply["previous_note"] == {"epoch": before["epoch"], "note": json.loads(before["note"])}


def test_a_note_that_an_earlier_release_kept_alone_is_not_half_restored(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        _, digest, before = finished(stand, service)
    with closing(DoorStore(stand.instance)) as store:
        store.restart(before["item_id"])
    stand.write("UPDATE items SET previous_note = json_remove(previous_note, '$.beside')")
    breaks(monkeypatch, FAILED)
    with stand.door() as service:
        wait_for(lambda: stand.row(digest)["convert"] == "failed")
        row = stand.row(digest)
        assert (row["note"], row["describe"], row["provenance"]) == (None, None, None)
        assert service.get(digest, 0, OPERATION)["previous_note"]["note"] == json.loads(before["note"])


def recording(store, digest="a" * 64):
    """A described recording whose second description failed: its described note stands. Returns the item's id."""
    item_id = store.receive("/invented/a.m4a", digest, "media")[1]

    def note(text):
        markdown = render_note(text, digest, 1, "whisper", kind="media")
        return {"markdown": markdown, "sha256": hashlib.sha256(markdown.encode()).hexdigest()}

    base = note("[0:00-0:01] Invented words.\n")
    item = store.item(item_id)
    store.started(item, "u1")
    store.finish(item, "u1", "done", None, "whisper", base, 1, describe_due=True,
                 provenance={"epoch": item["epoch"], "note_sha256": base["sha256"]})
    item = store.item(item_id)
    store.started(item, "u2", "describe")
    store.finish_description(item, "u2", "done", "described", "m-local", note("[0:00-0:01] Invented words.\n\nA guide.\n"), 1)
    store.reopen_for_description(item_id)
    item = store.item(item_id)
    store.started(item, "u3", "describe")
    store.finish_description(item, "u3", "failed", "model_timeout", "m-local", None, 1)
    return item_id


@pytest.mark.parametrize("outcome, reason", [("failed", "media_timeout"), ("unsupported", "unsupported_media")])
def test_a_recording_gets_its_described_note_back_in_an_epoch_that_may_hold_one(tmp_path, outcome, reason):
    with closing(DoorStore(tmp_path)) as store:
        item_id = recording(store)
        before = dict(store.item(item_id))
        store.restart(item_id)
        item = store.item(item_id)
        store.started(item, "u4")
        with store.db:
            store.db.execute("INSERT INTO speech_checkpoints VALUES (?, ?, 0, '{}')", (item_id, item["epoch"]))
        kept = store.replaced(item)
        store.give_back(item, "u4", outcome, reason, None, kept, 1)
        after = dict(store.item(item_id))
        assert {name for name in after if after[name] != before[name]} == MOVED
        assert json.loads(after["provenance"]) == {**json.loads(before["provenance"]), "epoch": after["epoch"]}
        assert store.describe_only(store.item(item_id)) and store.due() is None and after["reread_failed"] == reason
        assert store.db.execute("SELECT COUNT(*) FROM speech_checkpoints").fetchone()[0] == 0
        # The host's reader takes the note of an epoch from the feed: the one that stands is the one the conversion's part names.
        feed = store.changes(item["epoch"] - 1, 100, item_id)["items"]
        assert [event["note_sha256"] for event in feed if event["change"] == "note_written"] == [after["note_sha256"]]
        with pytest.raises(RuntimeError):
            store.give_back(item, "u4", outcome, reason, None, kept, 1)


def test_a_recordings_described_note_waits_for_another_and_the_marks_say_only_what_is_so(tmp_path):
    """The described note stands though a later description of it failed. What a failed reading says is of the text alone, so it stays when
    the description is made again; what a failed description says goes with the next one."""
    with closing(DoorStore(tmp_path)) as store:
        item_id = recording(store)
        before = dict(store.item(item_id))

        def read(unit):
            item = store.item(item_id)
            store.started(item, unit)
            base = json.loads(before["note"])["markdown"].replace("\n\nA guide.\n", "\n")
            note = {"markdown": base, "sha256": hashlib.sha256(base.encode()).hexdigest()}
            store.finish(item, unit, "done", None, "whisper", note, 1, describe_due=True, provenance={"epoch": item["epoch"], "note_sha256": note["sha256"]})
            return store.item(item_id)

        for unit in ("u4", "u5"):      # and a press meanwhile
            store.restart(item_id)
            item = read(unit)
            assert store.described_before(item)["note"] == json.loads(before["note"])
        store.started(item, "u6", "describe")
        store.give_back(item, "u6", "failed", "model_timeout", None, store.described_before(item), 1, step="describe")
        after = dict(store.item(item_id))
        assert {name for name in after if after[name] != before[name]} == MOVED and after["reread_step"] == "describe"
        store.reopen_for_description(item_id)
        assert store.item(item_id)["reread_failed"] is None and store.item(item_id)["reread_step"] is None

        store.restart(item_id)
        item = store.item(item_id)
        store.started(item, "u7")
        store.give_back(item, "u7", "failed", "media_timeout", None, store.replaced(item), 1)
        store.reopen_for_description(item_id)
        item = store.item(item_id)
        store.started(item, "u8", "describe")
        markdown = json.loads(before["note"])["markdown"].replace("A guide.", "Another guide.")
        store.finish_description(item, "u8", "done", "described", "m-local", {"markdown": markdown, "sha256": hashlib.sha256(markdown.encode()).hexdigest()}, 1)
        row = store.item(item_id)
        assert row["note_sha256"] != before["note_sha256"] and (row["reread_step"], row["reread_failed"]) == ("convert", "media_timeout")
