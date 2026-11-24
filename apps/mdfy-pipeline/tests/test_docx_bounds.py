"""SPEC-015 AC-13: tables, repeated pictures and oversized bodies are bounded before the work multiplies."""

import logging
import time
import zipfile

import pytest

from docx_support import fixtures, measure_scenario, read, split

MB = 1024 * 1024


@pytest.mark.parametrize("name,check,seconds", [
    ("ac13-1-span-over-limit.docx", "table", 2), ("ac13-3-padding-over-limit.docx", "table", 2),
    ("ac13-4-three-tables-over-limit.docx", "table", 2)])
def test_tables_over_the_slot_limit_are_refused_at_render_fast_and_small(name, check, seconds):
    code, output, stderr, elapsed, peak = measure_scenario(fixtures()[0] / name)
    assert code == 1 and output["markdown"] is None
    assert (output["outcome"], output["reason"], output["check"]) == ("failed", "docx_xml_limit", check)
    assert "FAILED] " in stderr and "stage=render reason=docx_xml_limit error_class=DocxRefusal check=table" in stderr
    assert "NATIVE_LAYER_RENDERED" not in stderr
    assert elapsed < seconds and peak < 200 * MB, (elapsed, peak)


def test_a_table_at_exactly_the_limit_is_done_with_its_text_in_the_first_slot_of_each_row():
    code, output, _, elapsed, peak = measure_scenario(fixtures()[0] / "ac13-2-span-at-limit.docx")
    assert code == 0 and output["outcome"] == "done" and elapsed < 5 and peak < 400 * MB, (elapsed, peak)
    lines = split(output["markdown"])[1].split("\n")
    table = [line for line in lines if line.startswith("|")]
    assert len(table) == 1001  # 1,000 rows and the delimiter row
    assert table[0] == "| x |" + "  |" * 999 and table[1] == "|" + " --- |" * 1000
    assert all(line == table[0] for line in table[2:])


def test_a_wide_merge_covering_later_rows_renders_them_empty_with_the_second_cell_in_column_1001():
    result = read("ac13-5-wide-merge-covers-rows.docx")
    assert result.outcome == "done"
    table = [line for line in split(result.markdown)[1].split("\n") if line.startswith("|")]
    assert len(table) == 1000  # 999 rows and the delimiter row
    assert table[0] == "| a |" + "  |" * 999 + "  |"
    assert table[2] == "|" + "  |" * 1000 + " b |"
    assert len({len(line) for line in table[2:]}) == 1 and all(line.count(" b ") == 1 for line in table[2:])


def count_archive_activity(monkeypatch, name):
    opened, reads = [], []
    original_open, original_read = zipfile.ZipFile.open, zipfile.ZipExtFile.read

    def counting_open(self, member, *args, **kwargs):
        opened.append(getattr(member, "filename", member))
        return original_open(self, member, *args, **kwargs)

    def counting_read(self, *args, **kwargs):
        reads.append(self.name)
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(zipfile.ZipFile, "open", counting_open)
    monkeypatch.setattr(zipfile.ZipExtFile, "read", counting_read)
    return opened, reads


def test_one_picture_part_placed_ten_thousand_times_is_read_from_the_archive_once(monkeypatch, caplog):
    fixtures()
    opened, reads = count_archive_activity(monkeypatch, "word/media/big.png")
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        started = time.process_time()
        result = read("ac13-6-one-part-many-placements.docx")
        elapsed = time.process_time() - started
    assert result.outcome == "done" and elapsed < 5
    assert reads.count("word/media/big.png") == 1
    assert opened.count("word/media/big.png") == 10000  # an open only learns the entry name
    assert [(p["picture"], p["placements"]) for p in result.pictures] == [(1, 10000)]
    assert any("PICTURE_FOUND" in r.getMessage() and "picture=1" in r.getMessage() and "placements=10000" in r.getMessage()
               for r in caplog.records)


def test_a_part_that_fails_its_crc_is_read_once_and_every_placement_is_dropped(monkeypatch):
    fixtures()
    opened, reads = count_archive_activity(monkeypatch, "word/media/big.png")
    started = time.process_time()
    result = read("ac13-9-broken-part-many-placements.docx")
    assert time.process_time() - started < 5
    assert result.outcome == "done" and result.pictures == [] and result.counts["pictures"] == 0
    assert reads.count("word/media/big.png") == 1
    assert split(result.markdown)[1] == "Invented pictures\n"


def test_one_picture_part_placed_many_times_stays_within_five_seconds_and_six_hundred_megabytes():
    code, output, _, elapsed, peak = measure_scenario(fixtures()[0] / "ac13-6-one-part-many-placements.docx")
    assert code == 0 and output["outcome"] == "done" and elapsed < 5 and peak < 600 * MB, (elapsed, peak)


def test_one_picture_reference_too_many_is_refused_at_inspection_before_fields_and_mammoth(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        started = time.process_time()
        result = read("ac13-7-one-reference-too-many.docx")
        elapsed = time.process_time() - started
    assert (result.outcome, result.reason, result.check) == ("failed", "docx_xml_limit", "pictures") and elapsed < 2
    names = [r.getMessage().split("][")[2].split("]")[0] for r in caplog.records]
    assert names.index("CENSUS_COUNTED") < names.index("FAILED")
    assert "FIELDS_UNWRAPPED" not in names and "NATIVE_LAYER_RENDERED" not in names
    assert "stage=inspect reason=docx_xml_limit error_class=DocxRefusal check=pictures" in caplog.records[names.index("FAILED")].getMessage()
    assert "XML_GUARDED" in names


def test_a_body_over_the_note_limit_stops_the_render_before_the_layer_is_reported():
    code, output, stderr, elapsed, peak = measure_scenario(fixtures()[0] / "ac13-8-body-over-limit.docx")
    assert (output["outcome"], output["reason"]) == ("failed", "markdown_limit") and output["markdown"] is None
    assert "stage=render reason=markdown_limit error_class=DocxRefusal" in stderr
    assert "NATIVE_LAYER_RENDERED" not in stderr and peak < 1500 * MB, peak
