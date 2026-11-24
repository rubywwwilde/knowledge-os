"""SPEC-015, pre-merge review: AC-12 link targets, AC-14 trace vocabulary and AC-15 self-closing fields, footnotes
and the single assembly, through real documents."""

import logging
import re

import docx_fixtures
import docx_picture_stub as stub
import pytest
from docx_escaping_support import parser, token_types
from docx_support import digest, fixtures, read, split

from memory_os.converters import docx as docx_module
from test_host_vocabulary import keys_in_source, reasons_in_source
from host_vocabulary import load


# -- AC-12: link targets ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def link_notes():
    first, twin = read("link-targets.docx"), read("link-targets-twin.docx")
    return first, twin, split(first.markdown)[1], split(twin.markdown)[1]


def destinations(body):
    found = []
    for token in parser().parse(body):
        for each in token.children or []:
            if each.type == "link_open":
                found.append(each.attrGet("href"))
    return found


def test_each_link_target_is_one_link_in_a_paragraph_and_in_a_cell_written_by_the_four_steps(link_notes):
    first, twin, body, twin_body = link_notes
    assert (first.outcome, twin.outcome) == ("done", "done")
    targets = docx_fixtures.EXPECTED_TARGETS
    assert len(targets) == 18
    assert destinations(twin_body) == [docx_fixtures.TWIN_TARGET] * 36
    written = destinations(body)  # one link_open per paragraph and per cell, 36 in all
    raw = re.findall(r"\[l\]\(([^)]*)\)", body)
    assert raw == [t for t in targets for _ in range(2)]
    assert len(written) == 36
    assert token_types(body) == token_types(twin_body)


def test_no_written_destination_holds_a_marker_and_every_row_has_the_twins_pipes(link_notes):
    _, _, body, twin_body = link_notes
    for target in re.findall(r"\[l\]\(([^)]*)\)", body):
        assert not any(marker in target for marker in ("%%", "==", "\\", "|", "`")), target
    def pipes(text):
        return [len(re.findall(r"(?<!\\)\|", line)) for line in text.split("\n") if line.startswith("|")]
    assert pipes(body) == pipes(twin_body) and pipes(body)


# -- AC-14: the trace vocabulary -------------------------------------------------------------------

def picture_found(caplog):
    return [r.getMessage() for r in caplog.records if "[PICTURE_FOUND]" in r.getMessage()]


def test_the_vocabulary_has_the_media_type_form_and_the_key_uses_it():
    data, forms = load()
    assert data["keys"]["media_type"] == "media_type"
    entry = data["forms"]["media_type"]
    assert entry["pattern"] == "(?:[a-z0-9][a-z0-9.+-]{0,60}/[a-z0-9][a-z0-9.+-]{0,60}|other)"
    assert entry["sample"] == "image/svg+xml"
    assert "picture_budget" in data["trace_only_reasons"] and "picture_budget" not in data["reasons"]


def test_the_static_scan_sees_the_docx_names():
    keys, reasons = keys_in_source(), reasons_in_source()
    assert {"placements", "fields"} <= set(keys)
    assert {"picture_budget", "docx_xml_limit"} <= set(reasons)


def test_an_svg_part_named_directly_is_traced_with_its_plus_sign_and_unread_without_a_page_role(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        result = read("ac14-1-svg-direct.docx")
    assert result.outcome == "done"
    assert any("media_type=image/svg+xml bytes=" in line and line.endswith("placements=1") for line in picture_found(caplog))
    assert [(p["media_type"], p["reason"]) for p in result.pictures] == [("image/svg+xml", "model_not_configured")]


def decorative_visual():
    class Session(stub.VisualSession):
        def admit(self, unit, ordinal, mode, *, decoded=False):
            return None

    import types
    return types.SimpleNamespace(
        open_visual_session=lambda roles, digest: Session(roles, digest),
        inspect_picture=lambda data, declared: stub.PictureInfo(declared, (stub.PictureUnit(10, 10),)),
        normalize_picture=lambda *a, **k: stub.PictureRefusal("picture_limit"),
        read_visual=lambda *a, **k: stub.VisualRefusal("model_timeout"),
        PictureRefusal=stub.PictureRefusal, VisualRefusal=stub.VisualRefusal)


def test_the_sixty_fifth_picture_is_unread_picture_budget_and_the_conversion_is_done(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        result = read("ac14-2-65-pictures.docx", visual=decorative_visual())
    assert result.outcome == "done" and len(result.pictures) == 65
    assert [p["reason"] for p in result.pictures[:64]] == ["picture_decorative"] * 64
    assert result.pictures[64]["reason"] == "picture_budget"
    assert any("[PICTURE_UNREAD]" in r.getMessage() and "picture=65 reason=picture_budget" in r.getMessage()
               for r in caplog.records)


def test_an_inspection_clock_past_120_seconds_leaves_the_next_picture_unread_picture_budget(monkeypatch):
    ticks = iter(range(0, 10_000_000, 200))
    monkeypatch.setattr(docx_module, "monotonic", lambda: next(ticks))
    result = read("ac14-2-65-pictures.docx", visual=decorative_visual())
    assert result.outcome == "done"
    assert result.pictures[0]["reason"] == "picture_decorative"
    assert {p["reason"] for p in result.pictures[1:]} == {"picture_budget"}


def test_odd_content_types_are_lower_cased_when_they_fit_and_are_other_when_they_do_not(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        result = read("ac14-3-content-types.docx")
    assert result.outcome == "done"
    assert [p["media_type"] for p in result.pictures] == ["image/png", "other", "other"]
    assert [re.search(r"media_type=(\S+)", line).group(1) for line in picture_found(caplog)] == [
        "image/png", "other", "other"]


# -- AC-15: fields, footnotes and the single assembly ------------------------------------------------

@pytest.mark.parametrize("name,expected", [("ac15-field-last.docx", "Before\n\nAfter\n"),
                                           ("ac15-field-middle.docx", "Before tail\n\nAfter\n")])
def test_a_self_closing_field_is_judged_by_its_own_tag(name, expected):
    result = read(name)
    assert (result.outcome, result.reason) == ("done", None)
    assert split(result.markdown)[1] == expected


def test_a_footnote_naming_another_note_defines_no_label_twice_in_a_real_document():
    """Mammoth emits only the notes the body references, so the note a definition names is not defined (its
    reference stays); the collision case itself is tested on mammoth-shaped HTML in test_docx_render_review."""
    result = read("ac15-footnotes.docx")
    assert split(result.markdown)[1] == docx_fixtures.FOOTNOTE_NESTED_BODY
    labels = re.findall(r"^\[\^(\w+)\]:", split(result.markdown)[1], re.M)
    assert len(labels) == len(set(labels))


def count_assemblies(monkeypatch):
    calls = []
    original = docx_module.assemble
    monkeypatch.setattr(docx_module, "assemble", lambda *a, **k: calls.append(1) or original(*a, **k))
    return calls


def test_the_body_is_assembled_once_per_conversion_and_per_reverification(monkeypatch):
    calls = count_assemblies(monkeypatch)
    result = read("structure.docx")
    assert len(calls) == 1
    target, _, _ = fixtures()
    again = docx_module.reverify_docx(str(target / "structure.docx"), digest(target / "structure.docx"), result.to_json())
    assert again.outcome == "done" and len(calls) == 2





def test_body_bytes_in_the_layer_event_is_the_length_of_the_body_without_readings(caplog):
    with caplog.at_level(logging.DEBUG, logger="memory_os"):
        result = read("structure.docx")
    line = next(r.getMessage() for r in caplog.records if "[NATIVE_LAYER_RENDERED]" in r.getMessage())
    assert int(re.search(r"body_bytes=(\d+)", line).group(1)) == len(split(result.markdown)[1].encode("utf-8"))
