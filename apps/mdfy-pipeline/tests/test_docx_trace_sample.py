"""SPEC-015 AC-7: every event's keys equal its sample line, and no event carries document content."""

import logging
import re
from pathlib import Path

import pytest

import test_docx_pictures as pictures
from docx_support import digest, fixtures, read
from memory_os.converters.docx import reverify_docx

SAMPLE = Path(__file__).parent / "fixtures" / "trace_samples" / "docx.txt"
LINE = re.compile(r"\[IMP:(\d+)\]\[(\w+)\]\[(\w+)\] (.*)")
SENTINELS = [
    "Бақ", "шаруашылығының", "Invented Author", "Invented Editor", "Invented Reviewer",
    "Confidential invented header", "Check the count", "bylaws.example", "Spanning 812", "ledger.txt",
    "Invented chart", "Invented orchard photograph", "Orchard pictures", "Between pictures", "pear trees",
    "SENTINEL-CONTENT-INVENTED", "Қазақстан", "שלום", "4172",
]
TRACE_IDS = re.compile(r"\b(?:operation_id=[a-f0-9]{32}|sha256=(?:[a-f0-9]{64}|-))(?= |$)")


def sample():
    table = {}
    for line in SAMPLE.read_text().splitlines():
        importance, function, block, details = LINE.fullmatch(line).groups()
        keys = frozenset(item.split("=", 1)[0] for item in details.split())
        table.setdefault(block, []).append((int(importance), keys))
    return table


def events(caplog):
    found = []
    for record in caplog.records:
        match = LINE.fullmatch(record.getMessage())
        assert match, record.getMessage()
        importance, function, block, details = match.groups()
        found.append((int(importance), function, block,
                      frozenset(item.split("=", 1)[0] for item in details.split()), record.getMessage()))
    return found


FILES = ["structure.docx", "pictures.docx", "pictures-only.docx", "no-content.docx", "refuse-02-random.docx",
         "refuse-12-ill-formed.docx", "refuse-14-missing-link-relationship.docx", "hostile-06-depth-101.docx",
         "refuse-10-truncated.docx", "hostile-08-billion-laughs.docx",
         "hostile-10-external-entity.docx"]


@pytest.mark.parametrize("name", FILES)
def test_every_event_matches_its_sample_line_and_carries_no_document_content(name, caplog):
    table = sample()
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        read(name)
    found = events(caplog)
    assert found and found[0][2] == "STARTED" and found[-1][2] == "FINISHED"
    for importance, function, block, keys, message in found:
        assert (importance, keys) in table[block], message
        assert "operation_id" in keys and "sha256" in keys
        content = TRACE_IDS.sub("", message)
        assert not any(word in content for word in SENTINELS), message
    assert len({m[4].split("operation_id=")[1].split()[0] for m in found}) == 1


def test_a_failure_is_reported_once_with_its_stage_reason_and_class(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        read("refuse-14-missing-link-relationship.docx")
    failures = [m for m in events(caplog) if m[2] == "FAILED"]
    assert len(failures) == 1
    assert "stage=render reason=docx_malformed error_class=KeyError check=reader" in failures[0][4]


def test_the_trace_of_a_success_tells_the_story_in_order(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        read("pictures.docx")
    blocks = [m[2] for m in events(caplog)]
    assert blocks[:6] == ["STARTED", "VALIDATED", "SOURCE_OPENED", "SOURCE_READ", "IDENTITY_VERIFIED", "ROUTE_SELECTED"]
    order = ["ARCHIVE_CHECKED", "PACKAGE_INSPECTED", "XML_GUARDED", "CENSUS_COUNTED", "FIELDS_UNWRAPPED",
             "NATIVE_LAYER_RENDERED"]
    assert [b for b in blocks if b in order] == order
    assert blocks.count("PICTURE_FOUND") == 5 and blocks.count("PICTURE_UNREAD") == 5
    assert blocks[-3:] == ["NOTE_RENDERED", "SOURCE_CONFIRMED", "FINISHED"]


def test_reverification_events_match_the_sample(caplog):
    visual, _ = pictures.fake_visual()
    saved = pictures.saved_json(pictures.read_with(visual))
    target, _, _ = fixtures()
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        reverify_docx(str(target / "pictures.docx"), digest(target / "pictures.docx"), saved)
    table = sample()
    found = events(caplog)
    blocks = [m[2] for m in found]
    assert blocks[blocks.index("READINGS_REPLACED") - 1] == "NATIVE_LAYER_RENDERED"
    assert blocks[-4:] == ["NOTE_RENDERED", "REVERIFIED", "SOURCE_CONFIRMED", "FINISHED"]
    assert all(m[1] == "reverify_docx" for m in found)
    for importance, function, block, keys, message in found:
        assert (importance, keys) in table[block], message


def test_reading_runs_match_the_sample_and_carry_no_reading_or_document_text(caplog):
    from docx_support import PageStub, closed_port_endpoint, reading_answer
    from memory_os.model_roles import ModelRoles, Role
    answers = {1: "The bar chart labels its tallest bar 4172 kg.", 2: "A cottage.", 3: "Two boxes."}
    stub = PageStub(lambda number, body: reading_answer(answers[number]))
    table = sample()
    first = stub.roles()
    for roles in (first, ModelRoles(page_role=Role("stub-model", closed_port_endpoint(), ""))):
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger="memory_os"):
            read("pictures.docx", roles=roles)
        found = events(caplog)
        for importance, function, block, keys, message in found:
            assert (importance, keys) in table[block], message
            content = TRACE_IDS.sub("", message)
            assert not any(word in content for word in SENTINELS + list(answers.values())), message
        names = [m[2] for m in found]
        assert names.count("PICTURE_NORMALIZED") == 3
        if roles is first:
            assert names.count("PAGE_MODEL_ACCEPTED") == 3 and names.count("PICTURE_PLACED") == 3
            assert names.count("PAGE_EVIDENCE_VALIDATED") == 3
    assert "PAGE_MODEL_REFUSED" in names and names.count("PICTURE_UNREAD") == 5
