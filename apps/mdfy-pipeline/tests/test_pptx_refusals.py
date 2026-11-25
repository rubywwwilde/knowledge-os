"""AC-6 and AC-7: files that are not readable decks, and hostile structure."""

import time
import zipfile
from io import BytesIO

import pytest

import pptx_fixtures as fixtures
from memory_os.model_roles import ModelRoles
from pptx_support import convert, failure

REFUSALS = [
    ("docx", fixtures.docx_bytes, "pptx_not_presentation"),
    ("plain zip", fixtures.plain_zip, "pptx_not_presentation"),
    ("cfb encrypted", lambda: fixtures.cfb(True), "pptx_encrypted"),
    ("cfb plain", lambda: fixtures.cfb(False), "pptx_legacy_binary"),
    ("pk only", fixtures.pk_without_directory, "pptx_malformed"),
    ("duplicate names", fixtures.duplicate_names, "pptx_malformed"),
    ("strict", fixtures.strict_deck, "pptx_strict_unsupported"),
    ("no slides", fixtures.no_slides_deck, "empty_source"),
    ("cut slide", fixtures.cut_slide_deck, "pptx_malformed"),
    ("outside target", fixtures.outside_target_deck, "pptx_malformed"),
    ("empty", lambda: b"", "empty_source"),
]


@pytest.mark.parametrize("name,build,reason", REFUSALS, ids=[r[0] for r in REFUSALS])
def test_refusals_have_stable_reasons(tmp_path, name, build, reason):
    result, events, _ = convert(tmp_path, build(), roles=ModelRoles())
    assert result.reason == reason and result.markdown is None
    fail = failure(events)
    assert fail.facts["reason"] == reason
    assert events[-1].block == "FINISHED" and events[-1].facts["outcome"] == "failed"
    assert [e.block for e in events].count("FAILED") == 1
    assert not any(block.startswith("PPTX_PICTURE") for block in (e.block for e in events))
    for event in events:
        assert str(tmp_path) not in event.text and "deck.pptx" not in event.text


def test_checks_are_named_in_the_trace(tmp_path):
    checks = {"pk only": "zip", "duplicate names": "duplicate", "cut slide": "xml", "outside target": "target"}
    for name, build, reason in REFUSALS:
        if name in checks:
            _, events, _ = convert(tmp_path, build(), roles=ModelRoles())
            assert failure(events).facts["check"] == checks[name]


def test_a_wrong_digest_gives_source_changed(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.main_deck(), roles=ModelRoles(), digest="0" * 64)
    assert result.reason == "source_changed" and failure(events).facts["stage"] == "identity"


def test_a_zip_with_an_encrypted_member_is_refused(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.slide(fixtures.title(2, "x"), layout=False)
    data = fixtures.zip_bytes(list(deck.build_parts().items()), flags={"ppt/slides/slide1.xml": 1})
    result, events, _ = convert(tmp_path, data, roles=ModelRoles())
    assert result.reason == "pptx_encrypted" and failure(events).facts["check"] == "member"


def test_an_invalid_model_configuration_is_refused(tmp_path):
    from memory_os.pptx_reader import read_host_pptx
    path = tmp_path / "deck.pptx"
    data = fixtures.main_deck()
    path.write_bytes(data)
    import hashlib, os
    os.environ["MEMORY_OS_PAGE_MODEL"] = "model-only"
    try:
        result = read_host_pptx(str(path), hashlib.sha256(data).hexdigest())
    finally:
        del os.environ["MEMORY_OS_PAGE_MODEL"]
    assert result.reason == "invalid_model_config"


LIMITS = [
    (fixtures.declared_size_deck, "declared_size"), (fixtures.ratio_deck, "ratio"),
    (fixtures.members_deck, "members"), (fixtures.xml_bytes_deck, "xml_bytes"),
    (fixtures.slides_deck, "slides"), (fixtures.depth_deck, "depth"), (fixtures.table_cells_deck, "table_cells"),
]


@pytest.mark.parametrize("build,limit", LIMITS, ids=[name for _, name in LIMITS])
def test_hostile_structure_hits_a_named_limit(tmp_path, build, limit):
    started = time.monotonic()
    result, events, _ = convert(tmp_path, build(), roles=ModelRoles())
    assert time.monotonic() - started < 5
    assert result.reason == "pptx_limit" and failure(events).facts["limit_kind"] == limit
    assert failure(events).facts["stage"] in {"inspect", "read"}


def test_a_document_type_declaration_is_refused_without_expanding_it(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.doctype_deck(), roles=ModelRoles())
    assert result.reason == "pptx_malformed" and failure(events).facts["check"] == "doctype"
    assert "boom" not in str(result)


def test_a_utf16_part_is_refused_by_its_encoding(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.utf16_deck(), roles=ModelRoles())
    assert result.reason == "pptx_malformed" and failure(events).facts["check"] == "encoding"


def test_a_non_utf8_declaration_is_refused(tmp_path):
    deck = fixtures.DeckBuilder()
    raw = fixtures.slide_xml(fixtures.title(2, "x")).replace(b'encoding="UTF-8"', b'encoding="ISO-8859-1"')
    deck.slide("", raw=raw, layout=False)
    result, events, _ = convert(tmp_path, deck.build(), roles=ModelRoles())
    assert failure(events).facts["check"] == "encoding"
    for spelling in (b"utf-8", b"UTF8"):
        raw = fixtures.slide_xml(fixtures.title(2, "x")).replace(b'encoding="UTF-8"', b'encoding="' + spelling + b'"')
        ok = fixtures.DeckBuilder()
        ok.slide("", raw=raw, layout=False)
        assert convert(tmp_path, ok.build(), roles=ModelRoles())[0].reason is None


def test_a_dense_part_under_the_limit_is_read(tmp_path):
    started = time.monotonic()
    result, _, _ = convert(tmp_path, fixtures.dense_deck(), roles=ModelRoles())
    assert result.reason is None and time.monotonic() - started < 5


def test_a_macro_enabled_deck_is_read_and_its_macro_part_never_inflated(tmp_path, monkeypatch):
    opened = []
    original = zipfile.ZipFile.open

    def spy(self, name, *args, **kwargs):
        opened.append(getattr(name, "filename", name))
        return original(self, name, *args, **kwargs)

    data = fixtures.macro_deck()
    monkeypatch.setattr(zipfile.ZipFile, "open", spy)
    result, events, _ = convert(tmp_path, data, roles=ModelRoles())
    assert result.reason is None and "ppt/vbaProject.bin" not in opened
    assert [e for e in events if e.block == "PPTX_INSPECTED"][0].facts["main_type"] == "presentation_macro"


def test_external_links_are_counted_and_never_fetched(tmp_path):
    result, _, _ = convert(tmp_path, fixtures.external_links_deck(), roles=ModelRoles())
    assert result.reason is None and result.slides["linked"] == 2 and result.slides["media"] == 1
    assert "*Linked picture (slide 1) — not fetched*" in result.markdown
    assert "*Video (slide 1) — not read*" in result.markdown


def test_a_part_that_lies_about_its_size_is_refused_not_inflated(tmp_path):
    data = fixtures.main_deck()
    result, events, _ = convert(tmp_path, fixtures.declare_size(data, "ppt/slides/slide1.xml", 9 * 1024 * 1024),
                                roles=ModelRoles())
    assert failure(events).facts["limit_kind"] == "declared_size"


def test_the_main_part_name_is_matched_without_case(tmp_path):
    deck = fixtures.DeckBuilder()
    deck.slide(fixtures.title(2, "Cases"), layout=False)
    parts = deck.build_parts()
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(b"/ppt/presentation.xml", b"/PPT/Presentation.xml")
    result, _, _ = convert(tmp_path, fixtures.zip_bytes(list(parts.items())), roles=ModelRoles())
    assert result.reason is None
