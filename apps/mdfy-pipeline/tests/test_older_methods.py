"""The files whose note an older method made: which they are, which part is older, and that saying so starts nothing. Invented files; Docling and
the description are doubles."""

from contextlib import closing
from dataclasses import replace

import pytest

from memory_os import methods
from memory_os.door_store import DoorStore
from memory_os.older_methods import listing
from test_a2_later_reading import OPERATION, described, page, stand, wait_for  # noqa: F401 - fixtures
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_door_http import call, running
from test_failed_reread import FAILED, breaks, press, recording
from test_method_marks import first_release, schema_10  # noqa: F401 - fixtures


def ready(stand, service, *names):  # noqa: F811
    """Described files of these names, oldest first: their paths and digests."""
    made = []
    for name in names:
        path, digest = stand.source(name, f"The words of {name}.")
        stand.submit(service, path, digest)
        wait_for(lambda digest=digest: stand.row(digest).get("describe") == "done")
        made.append((path, digest))
    return made


def older(service):
    return {file.pop("sha256"): file for file in listing(service, OPERATION)["files"]}


def test_a_current_file_and_a_kind_whose_number_was_not_raised_never_count(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
        assert older(service) == {}
        monkeypatch.setitem(methods.READING, "pdf", 2)
        monkeypatch.setitem(methods.DESCRIPTION, "media", (2, "3" * 64))
    with stand.door() as service:
        assert older(service) == {}
        epoch = stand.row(digest)["epoch"]
        monkeypatch.setitem(methods.READING, "docx", 2)
    with stand.door() as service:
        assert older(service) == {digest: {"epoch": epoch, "older": "convert", "step": "full", "pages": True}}


def test_a_file_without_a_number_is_older_until_it_is_made_again(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, first), (_, second)] = ready(stand, service, "a.docx", "b.docx")
    stand.write("UPDATE items SET convert_method = NULL, describe_method = NULL, describe_rules = NULL")
    with stand.door() as service:
        assert list(older(service)) == [first, second]
        press(service, stand, first)
        assert list(older(service)) == [second]
    with stand.door() as service:
        assert list(older(service)) == [second]


def test_an_older_description_alone_is_told_from_an_older_reading(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    monkeypatch.setitem(methods.DESCRIPTION, "text", (2, "3" * 64))
    with stand.door() as service:
        # The converted text of a described document is not kept beside it, so the file is read again with its new description.
        assert older(service)[digest] | {"epoch": 0} == {"epoch": 0, "older": "describe", "step": "full", "pages": True}
    stand.write("UPDATE items SET describe = 'skipped', describe_reason = 'model_not_configured', describe_method = NULL")
    with stand.door() as service:
        assert older(service) == {}      # there is no description to renew


def test_a_recording_is_described_again_from_its_transcript_and_read_again_only_for_its_reading(tmp_path, monkeypatch):
    with closing(DoorStore(tmp_path)) as store:
        item_id = recording(store)      # its last description failed: the failed files of that reason offer it, not this list
        with store.db:
            store.db.execute("UPDATE items SET describe = 'done', describe_reason = 'described', describe_method = 1")
    monkeypatch.setitem(methods.DESCRIPTION, "media", (2, "3" * 64))
    with closing(DoorStore(tmp_path)) as store:
        entry = store.older[item_id]
        assert (entry.mark, entry.step, entry.recording) == ("describe", "describe", True)
    monkeypatch.setitem(methods.READING, "media", 2)
    with closing(DoorStore(tmp_path)) as store:
        entry = store.older[item_id]
        assert (entry.mark, entry.step, entry.recording) == ("convert", "full", True)


def test_a_store_of_the_former_schema_says_every_finished_file_is_older(tmp_path):
    before = schema_10(tmp_path)["items"]
    finished = {row["item_id"].decode() for row in before if row["convert"] == b"done" and row["describe"] != b"waiting" and row["note"]}
    assert finished
    with closing(DoorStore(tmp_path)) as store:
        assert set(store.older) == finished


def test_a_file_whose_original_cannot_be_read_and_one_that_waits_already_are_left_out(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(gone, _), (_, second), (_, third)] = ready(stand, service, "a.docx", "b.docx", "c.docx")
    monkeypatch.setitem(methods.READING, "docx", 2)
    with stand.door() as service:
        stand.root.joinpath(gone).unlink()
        assert list(older(service)) == [second, third]
        with service.changed:      # the worker cannot take the request while the test holds the condition
            service.again(second, 0, OPERATION)
            answer = listing(service, OPERATION)
            assert [file["sha256"] for file in answer["files"]] == [third] and answer["idle"] is False
            assert listing(service, OPERATION, when_idle=True)["files"] == []
        wait_for(lambda: stand.row(second)["convert_method"] == 2 and listing(service, OPERATION)["idle"])


def test_a_file_that_got_its_note_back_stays_offered_under_its_new_epoch_with_the_reason(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    monkeypatch.setitem(methods.READING, "docx", 2)
    with stand.door() as service:
        head = listing(service, OPERATION)["head"]
        assert older(service)[digest]["epoch"] <= head
        breaks(monkeypatch, FAILED)
        press(service, stand, digest)
        assert older(service)[digest] == {"epoch": stand.row(digest)["epoch"], "older": "convert", "step": "full", "pages": True,
                                          "failed": "docling_failed"}
        assert stand.row(digest)["epoch"] > head


def test_a_recording_says_why_it_cannot_be_transcribed_now(stand, monkeypatch, tmp_path):  # noqa: F811
    source = tmp_path / "a.m4a"
    source.write_bytes(b"invented sound")
    with closing(DoorStore(stand.instance)) as store:
        item_id = recording(store)
        with store.db:
            store.db.execute("UPDATE items SET source = ?, convert_method = NULL, reread_failed = NULL, reread_step = NULL", (str(source),))
        digest = store.item(item_id)["sha256"]
    with stand.door() as service:
        assert older(service)[digest]["recording"] is True and older(service)[digest]["refused_part"] == "speech"
        assert older(service)[digest]["refused"] == "media_not_configured"
        weights = tmp_path / "weights.bin"
        service.roles = replace(service.roles, whisper=(str(weights), "small"))
        assert older(service)[digest]["refused"] == "weights_missing"
        weights.write_bytes(b"w")
        # Its note has a description, though the last one failed, and nothing could make another one here.
        assert (older(service)[digest]["refused"], older(service)[digest]["refused_part"]) == ("model_not_configured", "description")


def test_the_route_answers_without_a_line_in_the_log_and_starts_nothing(tmp_path):
    with running(tmp_path) as (port, _):
        assert [call(port, "GET", f"/v1/older?{query}")[0] for query in ("x=1", "when_idle=yes", "when_idle=1")] == [400, 400, 200]
        status, answer = call(port, "GET", "/v1/older", **{"X-Log": "failures"})
        assert status == 200 and (answer["files"], answer["idle"], answer["head"]) == ([], True, 0)
