"""AC-18 of SPEC-019: a picture is read in the workbook's language, from one code computed from its cells."""

from functools import lru_cache

import pytest

import sheet_fixtures as fixtures
from language_support import HintSpy, recording_roles
from memory_os import sheet_reader
from memory_os.converters import xlsx
from memory_os.model_roles import ModelRoles
from sheet_support import convert


@lru_cache(maxsize=1)
def books():
    return fixtures.language_workbooks()


@pytest.fixture
def spy(monkeypatch):
    return HintSpy(monkeypatch, sheet_reader)


def run(tmp_path, name, setting=None, kind="xlsx", data=None):
    roles, calls = recording_roles(setting)
    result, events, _ = convert(tmp_path, data or books()[name], kind, roles=roles)
    assert result.reason is None, result.reason
    return calls, events


@pytest.mark.parametrize("name, expected", [
    ("lang-1-russian.xlsx", ["ru"]), ("lang-2-english.xlsx", ["en"]), ("lang-3-short.xlsx", [None]),
    ("lang-4-left-out.xlsx", ["ru"]), ("lang-5-two-pictures.xlsx", ["ru", "ru"]),
])
def test_each_request_carries_the_code_of_the_cells_text(tmp_path, name, expected, spy):
    calls, _ = run(tmp_path, name)
    assert calls == expected
    assert spy.calls == 1


def test_a_text_too_short_for_a_hint_falls_back_to_the_instance_setting(tmp_path, spy):
    calls, _ = run(tmp_path, "lang-3-short.xlsx", "kk")
    assert calls == ["kk"] and spy.calls == 1


def test_the_copy_of_a_picture_is_reused_with_no_request_because_the_code_is_in_the_key(tmp_path):
    calls, events = run(tmp_path, "lang-5-two-pictures.xlsx")
    accepted = [e.facts for e in events if e.block == "PAGE_MODEL_ACCEPTED"]
    assert len(calls) == 2 and [a["reused"] for a in accepted] == ["0", "0", "1"]


def test_no_picture_csv_or_no_page_role_computes_no_hint(tmp_path, spy):
    assert run(tmp_path, "lang-6-no-picture.xlsx")[0] == []
    for name, data in fixtures.csv_variants().items():
        assert run(tmp_path, name, kind="csv", data=data)[0] == []
    result, _, _ = convert(tmp_path, books()["lang-1-russian.xlsx"], "xlsx", roles=ModelRoles())
    assert result.reason is None
    assert spy.calls == 0


def test_the_text_read_is_the_stored_strings_of_the_text_cells_only(tmp_path):
    data = books()["lang-4-left-out.xlsx"]
    path = tmp_path / "left-out.xlsx"
    path.write_bytes(data)
    events = []
    book = xlsx.open_book(data, lambda *a, **k: events.append(a))
    xlsx.read_native(book, len(data), lambda *a, **k: None)
    text = book.language_text()
    assert "pcs" not in text and "TRUE" not in text and "FALSE" not in text and "Sheet1" not in text
    assert text.split("\n\n")[0].startswith("Склад Поставки шли без задержек")
    assert len(text.split("\n\n")) == 8


def test_a_text_section_of_a_number_format_does_not_enter_the_text(tmp_path):
    data = fixtures.main_workbook()
    book = xlsx.open_book(data, lambda *a, **k: None)
    xlsx.read_native(book, len(data), lambda *a, **k: None)
    assert "Code: " not in book.language_text()
    assert "Қазақстан" in book.language_text()


def test_the_text_is_cut_at_sixteen_thousand_characters():
    data = books()["lang-1-russian.xlsx"]
    book = xlsx.open_book(data, lambda *a, **k: None)
    xlsx.read_native(book, len(data), lambda *a, **k: None)
    for _ in range(100):
        book.add_language("б" * 1000)
    assert len(book.language_text()) == 16000
    assert book.language_length < 16000 + 1002


def test_the_trace_says_the_code_actually_sent(tmp_path):
    lines = []
    for name in ("lang-1-russian.xlsx", "lang-2-english.xlsx", "lang-3-short.xlsx"):
        _, events = run(tmp_path, name)
        lines += [e.text for e in events if e.block == "PAGE_MODEL_STARTED"]
    assert [line.split("language=")[1].split()[0] for line in lines] == ["ru", "en", "none"]
    assert all("picture=1 mode=mixed" in line for line in lines)


def test_a_workbook_with_no_picture_is_the_same_with_and_without_a_page_role(tmp_path):
    plain, _, _ = convert(tmp_path, books()["lang-6-no-picture.xlsx"], "xlsx", roles=ModelRoles())
    roles, calls = recording_roles()
    with_role, events, _ = convert(tmp_path, books()["lang-6-no-picture.xlsx"], "xlsx", roles=roles)
    assert calls == [] and not any(e.block.startswith("PAGE_MODEL") for e in events)
    assert (plain.markdown, plain.spans, plain.provenance) == (with_role.markdown, with_role.spans, with_role.provenance)
