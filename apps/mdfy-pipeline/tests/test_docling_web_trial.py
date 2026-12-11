import json
from html import unescape

import pytest

from memory_os.converters import docling_comparison as comparison
from memory_os.converters import docling_web_trial as web


def admit(data):
    return web.admit(data, "html", lambda *_args, **_facts: None, comparison.SOURCE_LIMIT)


@pytest.mark.parametrize(("codec", "declaration", "word"), [
    ("utf-16", "", "Порт 🧭"), ("utf-8-sig", "", "Порт 🧭"),
    ("cp1251", "windows-1251", "Порт"), ("cp1252", "windows-1252", "quai €"),
    ("cp1252", "iso-8859-1", "quai €"),
])
def test_intervals_address_original_bytes_with_optional_tags(codec, declaration, word):
    source = (f'<meta charset="{declaration}"><title>metadata</title><p hidden>hidden'
              f'<p>{word} &amp; <em>{word}</em><ul><li>one<li>two</ul>'
              '<p aria-hidden="true">omitted<p>last').encode(codec)
    book, wire = admit(source)
    chapter, = book.chapters
    assert [outer.tag for outer in chapter.blocks] == ["p", "ul", "p"]
    assert chapter.aria_excluded == 1
    assert all(hidden not in wire for hidden in (b"metadata", b"hidden", b"omitted"))
    for content in chapter.nodes:
        for part in content:
            if isinstance(part, str):
                a, b = part.origin
                assert unescape(source[a:b].decode(chapter.encoding)) == part


def test_occurrence_bindings_do_not_move_captions_or_resource_paths():
    source = (b'<figure><img src="outside.png" alt="same"><figcaption>A</figcaption></figure>'
              b'<p><img src="https://outside.example/test" alt="same"></p>')
    book, wire = admit(source)
    assert b"outside" not in wire and b"src=" not in wire
    a, b = (next(iter(web.bindings(outer, book).values())) for outer in book.chapters[0].blocks)
    assert (a["label"], a["label_source"], a["reason"]) == ("A", "figcaption", "picture_missing")
    assert (b["label"], b["label_source"], b["reason"]) == ("same", "alt", "picture_external")
    assert a["slot"] != b["slot"] and a["tag_interval"] != b["tag_interval"]


def test_source_verification_rejects_foreign_native_and_table_values():
    book, _ = admit(b"<p>quay</p><table><tr><td>42</td></tr></table>")
    paragraph, table = book.chapters[0].blocks
    with pytest.raises(ValueError, match="literal_mismatch"):
        web.reconcile(paragraph, [{"label": "text", "text": "foreign"}], None)
    grid = web.prepare_grids(book)[id(table)]
    with pytest.raises(ValueError, match="cell_mismatch"):
        web.reconcile(table, [{"cells": [{"text": "41"}]}], grid)


def test_manifest_preserves_old_html_and_selects_only_explicit_epub(tmp_path, monkeypatch):
    source = "a" * 64
    tokenizer = tmp_path / "tokenizer.json"
    tokenizer.touch()
    monkeypatch.setenv("MEMORY_OS_T325_DIRECTORY", str(tmp_path))
    monkeypatch.setenv("MEMORY_OS_T325_PYTHON", "/isolated/bin/python")
    monkeypatch.setenv("MEMORY_OS_T325_TOKENIZER", str(tokenizer))
    manifest = tmp_path / "allow.json"
    manifest.write_text(json.dumps({source: "html"}))
    assert comparison.select("html", source).mode is None
    assert comparison.select("epub", source) is None
    manifest.write_text(json.dumps({source: "epub"}))
    assert comparison.select("epub", source) is None
    manifest.write_text(json.dumps({source: {"kind": "epub", "mode": "local-web"}}))
    assert comparison.select("epub", source).mode == "local-web"
    assert comparison.select("html", source) is None


def test_source_punctuation_survives_docling_unicode_cleaning():
    book, _ = admit('<p>Élodie said “west”. Cost €4 &amp; tax.</p>'.encode())
    paragraph, = book.chapters[0].blocks
    assert web.reconcile(paragraph, [{"label": "text", "text": 'Élodie said "west". Cost €4 & tax.'}], None) == "source-literal-unicode"
    assert "“west”" in web.literal(paragraph)


def test_projection_keeps_uncovered_native_text_and_foreign_chapters_out_of_handoff():
    def item(number):
        return {"id": str(number), "location": {"spine": number,
                "docling_items": [{"ref": f"{number}/#/texts/0", "label": "text"}]}}
    records = [item(1), item(2)]
    with pytest.raises(ValueError, match="chunk_chapter_invalid"):
        web.project_proposals(records, [["1/#/texts/0", "2/#/texts/0"]])
    with pytest.raises(ValueError, match="chunk_coverage_invalid"):
        web.project_proposals(records, [["1/#/texts/0"]])
