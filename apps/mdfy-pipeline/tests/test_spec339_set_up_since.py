"""SPEC-339: a picture that a setting kept from the page model is seen, and read with one press, once the settings let its whole file go there.
Invented files; the page model is a loopback stub, also where the models file calls it a cloud model."""

import json
from pathlib import Path
from time import sleep

import pytest

from memory_os import later_reading, not_run
from memory_os.converters import docling_comparison, docling_image_trial
from memory_os.model_roles import ModelRoles
from test_a2_later_reading import (  # noqa: F401 - fixtures
    OPERATION, consistent, described, frozen, groups, made_cloud, page, rows_of, stand, wait_for, without_pages)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures


def models_file(stand, *changes):
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    text = path.read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    path.write_text(text)


def listed(stand, entry):
    models_file(stand, ('sources = "all"', f'sources = "listed"\nlisted = [{{ {entry} }}]\nrecorded = "an invented record"'))


def converted(stand, service):
    """A described file whose five pictures no page model was asked for."""
    path, digest = stand.source()
    stand.submit(service, path, digest)
    wait_for(lambda: stand.row(digest).get("describe") == "done")
    return digest


def reasons(service, digest):
    return {entry["reason"] for entry in rows_of(service, digest)["stages"]["convert"]["jobs_not_run"]}


def quiet(stand, service, digest, reason):
    """As before the change: no group, no word, the reason of the conversion."""
    assert groups(service) == [] and "unread_pages" not in rows_of(service, digest) and reasons(service, digest) == {reason}


@pytest.mark.parametrize("where", ["local", "cloud"])
def test_1_a_page_model_that_is_set_up_later_makes_the_file_a_group_and_reads_nothing_by_itself(stand, monkeypatch, where):
    runs = described(monkeypatch, stand)
    text = Path(stand.env["KOS_MODELS_CONFIG"]).read_text()
    without_pages(stand)
    with stand.door() as service:
        digest = converted(stand, service)
        quiet(stand, service, digest, "model_not_configured")
    Path(stand.env["KOS_MODELS_CONFIG"]).write_text(text)
    if where == "cloud":
        made_cloud(stand)
    before = frozen(stand, digest)
    with stand.door() as service:
        sleep(0.5)
        assert frozen(stand, digest) == before and stand.page.asked == 0 and stand.events("pages_reading_started") == []
        assert [group["count"] for group in groups(service)] == [1] and rows_of(service, digest)["unread_pages"] == "person"
        assert reasons(service, digest) == {later_reading.SET_UP_SINCE}
        assert stand.lost(digest) == {"model_not_configured": 5}            # the store keeps the reason of the conversion
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.read_whole(digest) and stand.row(digest)["describe"] == "done")
        assert groups(service) == [] and len(runs) == 2 and stand.page.asked == 5
        consistent(stand, digest)


def test_2_without_the_model_or_without_leave_for_the_whole_file_nothing_changes(stand, monkeypatch):
    described(monkeypatch, stand)
    text = Path(stand.env["KOS_MODELS_CONFIG"]).read_text()
    without_pages(stand)
    with stand.door() as service:
        digest = converted(stand, service)
    for what, counted in (("off", 0), ("removed", 0), ("no rule for the file", 0), ("some pages", 0), ("the whole file", 1)):
        Path(stand.env["KOS_MODELS_CONFIG"]).write_text(text)
        if what == "off":
            models_file(stand, ('use = ["mac_llm:m-page"]', 'use = []'))
        elif what == "removed":
            without_pages(stand)
        else:
            made_cloud(stand)
            listed(stand, f'sha256 = "{"0" * 64 if what == "no rule for the file" else digest}"' + (", pages = [1, 2]" if what == "some pages" else ""))
        with stand.door() as service:
            if counted:
                assert [group["count"] for group in groups(service)] == [counted] and reasons(service, digest) == {later_reading.SET_UP_SINCE}, what
            else:
                quiet(stand, service, digest, "model_not_configured")
        assert stand.page.asked == 0, what


def test_3_a_rule_that_is_added_later_opens_what_a_rule_refused(stand, monkeypatch):
    described(monkeypatch, stand)
    made_cloud(stand)
    allowed = Path(stand.env["KOS_MODELS_CONFIG"]).read_text()
    listed(stand, f'sha256 = "{"0" * 64}"')
    with stand.door() as service:
        digest = converted(stand, service)
        quiet(stand, service, digest, "egress_not_allowed")
    Path(stand.env["KOS_MODELS_CONFIG"]).write_text(allowed)
    with stand.door() as service:
        assert [group["count"] for group in groups(service)] == [1] and reasons(service, digest) == {later_reading.SET_UP_SINCE}
        with service.changed:
            service.store._refresh_skipped(stand.row(digest)["item_id"])       # what every change of one file does while the service runs
        assert [group["count"] for group in groups(service)] == [1]


def test_4_other_reasons_and_other_jobs_keep_their_words():
    entries = [{"job": "read_pages", "reason": "no_ocr", "units": 1}, {"job": "other", "reason": "model_not_configured", "units": 2},
               {"job": "read_pages", "reason": "model_not_configured", "units": 3}]
    assert [entry["reason"] for entry in later_reading.today(entries, "d", lambda digest: True)] == ["no_ocr", "model_not_configured", later_reading.SET_UP_SINCE]
    assert later_reading.today(entries, "d", lambda digest: False) == entries


def test_5_a_page_model_given_by_variables_for_one_document_reads_no_whole_file(stand):
    role = ModelRoles.from_env(stand.env).page_role
    assert ModelRoles().reads_whole("a" * 64) is False and ModelRoles(role).reads_whole("a" * 64) is True
    assert ModelRoles(role, "a" * 64, frozenset({1})).reads_whole("a" * 64) is False


@pytest.mark.parametrize("reason", ["model_not_configured", "egress_not_allowed"])
def test_6_a_scan_that_the_second_local_reader_read_is_not_counted(reason):
    trial = docling_comparison.Trial(None, None, None, "local-office", True)
    with not_run.collecting() as noted:
        docling_comparison.note_unread_crops(trial, "pdf", {1: reason, 2: reason}, {2}, {1}, scans={1, 2})
    assert dict(noted) == {reason: 1}
    # a frame of a photograph whose words it read is counted for its picture, which no model has described
    ledger = [{"picture": 1, "mode": mode, "outcome": reason} for mode in ("scan", "describe")]
    with not_run.collecting() as noted:
        docling_image_trial.note_unread_pictures([1], {}, ledger, local={1})
    assert dict(noted) == {reason: 1}
