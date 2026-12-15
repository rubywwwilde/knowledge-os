"""T-144, SPEC-113 part 4: the header key `summary_from`. The writers add it right after `summary` and only with the value
`name`; `prepare` refuses it in the conversion header; both note readers accept only that value. Invented data."""

import importlib.util
from pathlib import Path

import pytest

from harness_support import HEADER, make_plan
from memory_os import harness_note_reader as reader, harness_validation as hv

BASE = "# Table\n\nMonth, Count\nJanuary, 4\n"
FIELDS = {"doc_type": "document", "summary": "An invented table."}
FORMATS = pytest.mark.parametrize("sections", [None, {}], ids=["format 1", "format 2"])


def render(sections, **more):
    return hv.render_note(make_plan(BASE), {**FIELDS, **more}, "m", sections)


def refused(raw):
    with pytest.raises(reader.ReaderError) as caught:
        reader.read_note(raw)
    return caught.value.reason


def scenario_reader():
    path = Path(reader.__file__).parents[2] / "scenarios" / "harness_note_reader.py"
    spec = importlib.util.spec_from_file_location("t144_scenario_reader", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@FORMATS
def test_a_note_without_the_key_has_none_and_reads_as_before(sections):
    note = render(sections)
    assert "summary_from" not in note
    assert "summary_from" not in reader.read_note(note.encode())["header"]


@FORMATS
def test_the_writer_puts_the_key_right_after_summary(sections):
    note = render(sections, summary_from="name")
    header = reader.read_note(note.encode())["header"]
    keys = list(header)
    assert header["summary_from"] == "name" and keys[keys.index("summary") + 1] == "summary_from"


@FORMATS
@pytest.mark.parametrize("value", ["text", "none", "", "Name", None, True, ["name"]])
def test_the_writer_refuses_any_other_value(sections, value):
    with pytest.raises(hv.ValidationError) as caught:
        render(sections, summary_from=value)
    assert caught.value.args[0] == "harness_summary_from"


@FORMATS
@pytest.mark.parametrize("read", [reader.read_note, None], ids=["package reader", "scenario reader"])
def test_both_readers_accept_name_and_refuse_every_other_value(sections, read):
    read = read or scenario_reader().read_note
    good = render(sections, summary_from="name").encode()
    assert read(good)["header"]["summary_from"] == "name"
    for value in ("text", "none", "''", "Name", "1", "true", "[name]", "null"):
        bad = good.replace(b"summary_from: name", f"summary_from: {value}".encode())
        assert bad != good
        with pytest.raises(Exception) as caught:
            read(bad)
        assert getattr(caught.value, "reason", None) == "harness_summary_from", value


def test_prepare_refuses_the_key_in_the_conversion_header():
    raw = BASE.encode()
    with pytest.raises(hv.ValidationError) as caught:
        hv.prepare(raw, raw, [(0, len(raw))], {**HEADER, "summary_from": "name"})
    assert caught.value.args[0] == "harness_envelope"
