"""AC-16 of SPEC-015: a picture is read in the document's language, from one code computed from its text."""

import base64
import hashlib
import json
import logging
from pathlib import Path

import pytest

from conftest import reading
from docx_support import fixtures, read
from language_support import HintSpy, recording_roles
from memory_os.converters import docx as converter
from memory_os.converters.docx_render import hint_text
from memory_os.model_roles import ModelRoles

PINS = json.loads((Path(__file__).parent / "fixtures" / "picture_pins.json").read_text())


@pytest.fixture
def spy(monkeypatch):
    return HintSpy(monkeypatch, converter)


def run(name, setting=None):
    roles, calls = recording_roles(setting)
    result = read(name, roles=roles)
    assert result.outcome == "done", result
    return calls


@pytest.mark.parametrize("name, expected", [
    ("lang-1-russian.docx", ["ru"]), ("lang-2-english.docx", ["en"]), ("lang-3-short.docx", [None]),
    ("lang-4-links-and-labels.docx", ["ru"]), ("lang-5-table-cells.docx", ["ru"]),
    ("lang-6-two-pictures.docx", ["ru", "ru"]),
])
def test_each_request_carries_the_code_of_the_documents_text(name, expected, spy):
    assert run(name) == expected
    assert spy.calls == 1


def test_a_text_too_short_for_a_hint_falls_back_to_the_instance_setting(spy):
    assert run("lang-3-short.docx", "kk") == ["kk"]
    assert spy.calls == 1


def test_a_hint_wins_over_the_setting(spy):
    assert run("lang-1-russian.docx", "kk") == ["ru"]


def test_no_picture_or_no_page_role_computes_no_hint(spy):
    assert run("lang-7-no-picture.docx") == []
    result = read("lang-1-russian.docx", roles=ModelRoles())
    assert result.outcome == "done" and result.pictures[0]["reason"] == "model_not_configured"
    assert read("lang-1-russian.docx").outcome == "done"
    assert spy.calls == 0


def test_the_text_read_leaves_out_link_targets_note_labels_and_table_breaks():
    target, _, _ = fixtures()
    for name, left_out in (("lang-4-links-and-labels.docx", ("https", "[^", "example.invalid")),
                           ("lang-5-table-cells.docx", ("<br>",))):
        _, layer = converter._admit_and_render((target / name).read_bytes(), lambda *a, **k: None)
        text = hint_text(layer.rendered.blocks)
        assert not any(word in text for word in left_out), name
        if "table" in name:
            assert "<br>" in "\n\n".join(block.native for block in layer.rendered.blocks)
            assert "Пункт 1 1.1" in text


def test_the_text_is_cut_at_sixteen_thousand_characters():
    _, layer = converter._admit_and_render((fixtures()[0] / "lang-1-russian.docx").read_bytes(),
                                           lambda *a, **k: None)
    layer.rendered.blocks[0].pieces[:] = [("б" * 20000, True, None)]
    assert len(hint_text(layer.rendered.blocks)) == 16000


def test_the_trace_says_the_code_actually_sent(caplog):
    roles, _ = recording_roles()
    with caplog.at_level(logging.DEBUG):
        read("lang-1-russian.docx", roles=roles)
        read("lang-2-english.docx", roles=roles)
        read("lang-3-short.docx", roles=roles)
    started = [r.getMessage() for r in caplog.records if "[PAGE_MODEL_STARTED]" in r.getMessage()]
    assert [line.split("language=")[1].split()[0] for line in started] == ["ru", "en", "none"]
    assert all("picture=1 mode=mixed" in line and line.endswith("transcription=none") for line in started)


def test_the_request_of_a_text_with_no_hint_and_no_setting_is_the_one_of_a_call_with_no_code(stub):
    server = stub(lambda body: reading("A figure."))
    roles = server.roles()
    result = read("lang-3-short.docx", roles=roles)
    assert result.outcome == "done" and len(server.requests) == 1
    body = server.requests[0]
    system, (prompt, image) = body["messages"][0]["content"], body["messages"][1]["content"]
    assert hashlib.sha256(system.encode()).hexdigest() == PINS["system"]
    assert hashlib.sha256(prompt["text"].encode()).hexdigest() == PINS["mixed"]
    # The same picture sent directly with no code gives the same body.
    png = base64.b64decode(image["image_url"]["url"].split(",", 1)[1])
    roles.page_reader("x", unit="picture")(1, png, "mixed")
    assert server.requests[1] == body


def test_a_russian_text_adds_only_the_one_sentence_naming_the_language(stub):
    server = stub(lambda body: reading("A figure."))
    read("lang-1-russian.docx", roles=server.roles())
    prompt = server.requests[0]["messages"][1]["content"][0]["text"]
    assert " Write descriptions, claims and summaries in Russian. " in prompt
    assert hashlib.sha256(prompt.replace(
        " Write descriptions, claims and summaries in Russian. Transcribe legible text exactly as written, in its "
        "own language.", "").encode()).hexdigest() == PINS["mixed"]


def test_a_document_with_no_picture_is_the_same_with_and_without_a_page_role():
    plain = read("lang-7-no-picture.docx")
    roles, calls = recording_roles()
    with_role = read("lang-7-no-picture.docx", roles=roles)
    assert calls == []
    assert (plain.markdown, plain.spans, plain.counts) == (with_role.markdown, with_role.spans, with_role.counts)
