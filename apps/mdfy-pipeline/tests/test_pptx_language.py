"""AC-16 of SPEC-016: a picture is read in the deck's language, from one code computed from its text."""

import logging
from functools import lru_cache

import pytest

import pptx_fixtures as fixtures
from language_support import HintSpy, recording_roles
from memory_os import pptx_reader
from memory_os.converters import pptx as converter
from memory_os.model_roles import ModelRoles
from pptx_support import convert


@lru_cache(maxsize=1)
def decks():
    return fixtures.language_decks()


@pytest.fixture
def spy(monkeypatch):
    return HintSpy(monkeypatch, pptx_reader)


def run(tmp_path, name, setting=None):
    roles, calls = recording_roles(setting)
    result, events, _ = convert(tmp_path, decks()[name], roles=roles)
    assert result.reason is None, result.reason
    return calls, events


@pytest.mark.parametrize("name, expected", [
    ("lang-1-russian.pptx", ["ru"]), ("lang-2-english.pptx", ["en"]), ("lang-3-short.pptx", [None]),
    ("lang-4-left-out.pptx", ["ru"]), ("lang-5-two-pictures.pptx", ["ru", "ru"]),
])
def test_each_request_carries_the_code_of_the_decks_text(tmp_path, name, expected, spy):
    calls, _ = run(tmp_path, name)
    assert calls == expected
    assert spy.calls == 1


def test_a_text_too_short_for_a_hint_falls_back_to_the_instance_setting(tmp_path, spy):
    calls, _ = run(tmp_path, "lang-3-short.pptx", "kk")
    assert calls == ["kk"] and spy.calls == 1


def test_the_copy_of_a_picture_is_reused_with_no_request_because_the_code_is_in_the_key(tmp_path):
    calls, events = run(tmp_path, "lang-5-two-pictures.pptx")
    accepted = [e.facts for e in events if e.block == "PAGE_MODEL_ACCEPTED"]
    assert len(calls) == 2 and [a["reused"] for a in accepted] == ["0", "0", "1"]


def test_no_picture_or_no_page_role_computes_no_hint(tmp_path, spy):
    calls, _ = run(tmp_path, "lang-6-no-picture.pptx")
    assert calls == []
    result, _, _ = convert(tmp_path, decks()["lang-1-russian.pptx"], roles=ModelRoles())
    assert result.reason is None
    assert spy.calls == 0


def test_the_text_read_leaves_out_labels_and_chart_blocks_and_holds_every_slide_title_and_notes():
    native, _ = converter.read_native(decks()["lang-4-left-out.pptx"])
    text = native.language_text()
    assert "Speaker notes" not in text and "Chart" not in text and "Slide" not in text
    assert text.count("Заметка докладчика.") == 12
    assert all(title in text for title in fixtures.LANGUAGE_TITLES)
    assert "**Chart 1**" in "\n".join(native.slide_text(slide) for slide in native.slides)


def test_the_text_is_cut_at_sixteen_thousand_characters():
    native, _ = converter.read_native(decks()["lang-1-russian.pptx"])
    native.slides[0].items.append(("text", "б" * 20000))
    assert len(native.language_text()) == 16000


def test_the_trace_says_the_code_actually_sent(tmp_path):
    lines = []
    for name in ("lang-1-russian.pptx", "lang-2-english.pptx", "lang-3-short.pptx"):
        _, events = run(tmp_path, name)
        lines += [e.text for e in events if e.block == "PAGE_MODEL_STARTED"]
    assert [line.split("language=")[1].split()[0] for line in lines] == ["ru", "en", "none"]
    assert all("picture=1 mode=mixed" in line for line in lines)


def test_a_deck_with_no_picture_is_the_same_with_and_without_a_page_role(tmp_path):
    plain, _, _ = convert(tmp_path, decks()["lang-6-no-picture.pptx"], roles=ModelRoles())
    roles, calls = recording_roles()
    with_role, events, _ = convert(tmp_path, decks()["lang-6-no-picture.pptx"], roles=roles)
    assert calls == [] and not any(e.block.startswith("PAGE_MODEL") for e in events)
    assert (plain.markdown, plain.spans, plain.provenance) == (with_role.markdown, with_role.spans, with_role.provenance)
