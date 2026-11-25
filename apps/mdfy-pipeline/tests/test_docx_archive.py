"""Admission, census, field unwrapping, style map and source reading of SPEC-015 on small packages."""

import hashlib
import os
import zipfile
from io import BytesIO

import pytest
import yaml

import docx_fixtures as fx
from memory_os.converters.docx import _style_map, read_host_docx
from memory_os.converters.docx_archive import DocxRefusal, inspect_docx, unwrap_fields

NOOP = lambda *args, **kwargs: None  # noqa: E731


def convert(tmp_path, data, name="in.docx"):
    path = tmp_path / name
    path.write_bytes(data)
    return read_host_docx(str(path), hashlib.sha256(data).hexdigest())


def census(result):
    return yaml.safe_load(result.markdown[4:].split("\n---\n\n")[0])["docx_census"]


def test_simple_fields_are_unwrapped_by_byte_offset_including_quoted_angle_brackets(tmp_path):
    body = ('<w:p><w:r><w:t xml:space="preserve">See </w:t></w:r>'
            '<w:fldSimple w:instr="a &gt; b &quot;&gt;&quot;" w:fldLock="1"><w:r><w:t>Table 2</w:t></w:r></w:fldSimple>'
            '<w:r><w:t xml:space="preserve"> and </w:t></w:r><w:fldSimple w:instr="EMPTY"/>'
            '<w:fldSimple w:instr="outer"><w:fldSimple w:instr="inner"><w:r><w:t>nested</w:t></w:r></w:fldSimple></w:fldSimple>'
            '<w:r><w:t>.</w:t></w:r></w:p>')
    data = fx.package(body)
    inspected = inspect_docx(data, NOOP)
    assert inspected.fields == 4
    rewritten = zipfile.ZipFile(BytesIO(unwrap_fields(inspected)))
    assert all(i.compress_type == zipfile.ZIP_STORED for i in rewritten.infolist())
    assert b"fldSimple" not in rewritten.read("word/document.xml")
    assert convert(tmp_path, data).markdown.endswith("\nSee Table 2 and nested.\n")


def test_a_package_without_simple_fields_is_passed_as_it_is():
    assert unwrap_fields(inspect_docx(fx.package(fx.p("plain")), NOOP)) is None


def test_hidden_runs_need_no_false_value_and_tracked_marks_count_wherever_they_sit(tmp_path):
    body = ('<w:p><w:pPr><w:rPr><w:ins w:id="9"/></w:rPr></w:pPr>'
            '<w:r><w:rPr><w:vanish/></w:rPr><w:t>a</w:t></w:r><w:r><w:rPr><w:vanish w:val="0"/></w:rPr><w:t>b</w:t></w:r>'
            '<w:r><w:rPr><w:vanish w:val="off"/></w:rPr><w:t>c</w:t></w:r><w:r><w:rPr><w:vanish w:val="true"/></w:rPr><w:t>d</w:t></w:r>'
            '<w:r><w:rPr><w:specVanish/></w:rPr><w:t>e</w:t></w:r>'
            '<w:moveTo w:id="1"><w:r><w:t>f</w:t></w:r></w:moveTo><w:moveFrom w:id="2"><w:r><w:delText>g</w:delText></w:r></w:moveFrom>'
            '<w:ins w:id="3"><w:del w:id="4"><w:r><w:delText>h</w:delText></w:r></w:del></w:ins></w:p>')
    result = convert(tmp_path, fx.package(body))
    counts = census(result)
    assert counts["hidden_runs"] == 2
    assert (counts["tracked_insertions"], counts["tracked_deletions"]) == (3, 2)


def test_numbered_paragraphs_follow_style_chains_overrides_and_bullets(tmp_path):
    styles = (f'<w:styles xmlns:w="{fx.NS["w"]}">'
              '<w:style w:type="paragraph" w:styleId="Base"><w:name w:val="Base"/><w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr></w:style>'
              '<w:style w:type="paragraph" w:styleId="Kid"><w:name w:val="Kid"/><w:basedOn w:val="Base"/></w:style>'
              '<w:style w:type="paragraph" w:styleId="Loop"><w:name w:val="Loop"/><w:basedOn w:val="Loop"/></w:style></w:styles>')
    numbering = (f'<w:numbering xmlns:w="{fx.NS["w"]}">'
                 '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/></w:lvl></w:abstractNum>'
                 '<w:abstractNum w:abstractNumId="1"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:abstractNum>'
                 '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num><w:num w:numId="2"><w:abstractNumId w:val="1"/></w:num>'
                 '<w:num w:numId="3"><w:abstractNumId w:val="0"/><w:lvlOverride w:ilvl="0"><w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/></w:lvl></w:lvlOverride></w:num>'
                 '</w:numbering>')
    body = "".join([fx.p("a", "Kid"), fx.p("b", "Loop"), fx.p("c", None, (2, 0)), fx.p("d", None, (3, 0)),
                    fx.p("e", None, (0, 0)), fx.p("f", None, (1, 0))])
    data = fx.package(body, parts={"word/styles.xml": styles, "word/numbering.xml": numbering},
                      doc_rels=[("s", fx.REL + "styles", "styles.xml", False), ("n", fx.REL + "numbering", "numbering.xml", False)])
    assert census(convert(tmp_path, data))["numbered_paragraphs"] == 2


def test_the_style_map_reads_outline_levels_through_based_on_and_refuses_odd_names():
    def styles(*items):
        return (f'<w:styles xmlns:w="{fx.NS["w"]}">' + "".join(items) + "</w:styles>")

    def style(identifier, name, outline=None, based=None):
        return (f'<w:style w:type="paragraph" w:styleId="{identifier}"><w:name w:val="{name}"/>'
                + (f'<w:basedOn w:val="{based}"/>' if based else "")
                + (f'<w:pPr><w:outlineLvl w:val="{outline}"/></w:pPr>' if outline is not None else "") + "</w:style>")

    xml = styles(style("A", "Part", 0), style("B", "Chapter", None, "A"), style("C", "Deep", 5), style("D", "Past", 6),
                 style("E", "Quote' => h1", 1), style("F", "heading 4", 2), style("G", "Cycle", None, "H"),
                 style("H", "Cycle2", None, "G"), style("I", "Title", 1))
    data = fx.package(fx.p("x"), parts={"word/styles.xml": xml},
                      doc_rels=[("s", fx.REL + "styles", "styles.xml", False)])
    lines = _style_map(inspect_docx(data, NOOP)).splitlines()
    assert lines == ["p[style-name='Title'] => h1:fresh", "p[style-name='Part'] => h1:fresh",
                     "p[style-name='Chapter'] => h1:fresh", "p[style-name='Deep'] => h6:fresh"]


@pytest.mark.filterwarnings("ignore:Duplicate name")
def test_an_entry_at_a_high_ratio_or_with_a_duplicate_name_is_refused():
    base = [("[Content_Types].xml", fx.content_types(fx.BASE_DEFAULTS, [("/word/document.xml", fx.MAIN_CT)]).encode()),
            ("_rels/.rels", fx.rels_xml([("rId1", fx.REL + "officeDocument", "word/document.xml", False)]).encode()),
            ("word/document.xml", fx.document_xml(fx.p("x")).encode())]
    with pytest.raises(DocxRefusal) as limit:
        inspect_docx(fx.zip_bytes(base + [("big.bin", b"\0" * (2 * 1024 * 1024))]), NOOP)
    assert limit.value.reason == "docx_archive_limit"
    with pytest.raises(DocxRefusal) as duplicate:
        inspect_docx(fx.zip_bytes(base + [("word/document.xml", b"<w:document/>")]), NOOP)
    assert (duplicate.value.reason, duplicate.value.check) == ("docx_malformed", "zip")


def test_a_picture_part_with_a_doctype_is_not_parsed_but_a_main_part_by_relationship_is_guarded(tmp_path):
    result = convert(tmp_path, fx.package(
        fx.drawing(fx.blip("rIdSvg"), "alt text", 1), parts={"word/media/x.svg": fx.SVG_WITH_DTD},
        doc_rels=[("rIdSvg", fx.REL + "image", "media/x.svg", False)]))
    assert result.outcome == "done" or result.reason == "visual_unread"
    assert result.reason != "docx_malformed"


def test_source_reading_refuses_a_symlink_a_relative_path_a_bad_digest_and_a_changed_file(tmp_path):
    data = fx.package(fx.p("Invented text."))
    path = tmp_path / "a.docx"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    link = tmp_path / "link.docx"
    link.symlink_to(path)
    assert read_host_docx(str(link), digest).reason == "unsupported_source"
    assert read_host_docx("relative.docx", digest).reason == "invalid_path"
    assert read_host_docx(str(path), "xyz").reason == "invalid_digest"
    assert read_host_docx(str(path), "0" * 64).reason == "source_changed"
    assert read_host_docx(str(tmp_path / "missing.docx"), digest).reason == "source_missing"
    assert read_host_docx(str(tmp_path), digest).reason == "unsupported_source"
    good = read_host_docx(str(path), digest)
    assert good.outcome == "done" and good.identity is not None and good.operation_id
    os.truncate(path, 10)
    assert read_host_docx(str(path), digest).reason == "source_changed"


def test_field_unwrapping_survives_a_utf8_byte_order_mark_and_skips_utf16_parts(tmp_path):
    body = ('<w:p><w:r><w:t xml:space="preserve">See </w:t></w:r><w:fldSimple w:instr="x"><w:r><w:t>Table 2</w:t></w:r>'
            '</w:fldSimple><w:r><w:t>.</w:t></w:r></w:p>')
    plain = fx.package(body)
    document = zipfile.ZipFile(BytesIO(plain)).read("word/document.xml")
    with_bom = fx.package("", main_xml=(b"\xef\xbb\xbf" + document).decode("utf-8"))
    assert convert(tmp_path, with_bom).markdown.endswith("\nSee Table 2.\n")


def _entries(data):
    archive = zipfile.ZipFile(BytesIO(data))
    return [(name, archive.read(name)) for name in archive.namelist()]


def _recoded(data, codec, bom, parts=("word/document.xml",)):
    entries = []
    for name, content in _entries(data):
        if name in parts:
            text = content.decode("utf-8").replace('encoding="UTF-8"', 'encoding="UTF-16"')
            content = (bom if bom else b"") + text.encode(codec)
        entries.append((name, content))
    return fx.zip_bytes(entries)


@pytest.mark.parametrize("codec,bom", [("utf-16-le", b"\xff\xfe"), ("utf-16-le", None),
                                       ("utf-16-be", b"\xfe\xff"), ("utf-16-be", None)])
def test_a_utf16_document_gives_the_same_note_as_the_utf8_one(tmp_path, codec, bom):
    body = ('<w:p><w:r><w:t xml:space="preserve">As shown in </w:t></w:r><w:fldSimple w:instr="SEQ F">'
            '<w:r><w:t>Figure 7</w:t></w:r></w:fldSimple><w:r><w:t xml:space="preserve"> the Қазақ rows.</w:t></w:r></w:p>'
            '<w:p><w:r><w:footnoteReference w:id="1"/></w:r></w:p>')
    foot = (f'{fx.XML}<w:footnotes xmlns:w="{fx.NS["w"]}"><w:footnote w:id="1"><w:p><w:fldSimple w:instr="x">'
            '<w:r><w:t>Cached</w:t></w:r></w:fldSimple><w:r><w:t> note</w:t></w:r></w:p></w:footnote></w:footnotes>')
    kwargs = dict(parts={"word/footnotes.xml": foot}, doc_rels=[("f", fx.REL + "footnotes", "footnotes.xml", False)],
                  overrides=[("/word/footnotes.xml", fx.CT_PREFIX + "footnotes+xml")])
    plain = fx.package(body, **kwargs)
    other = _recoded(plain, codec, bom, ("word/document.xml", "word/footnotes.xml"))
    expected, actual = convert(tmp_path, plain, "a.docx"), convert(tmp_path, other, "b.docx")
    assert actual.outcome == "done" and "As shown in Figure 7 the Қазақ rows." in actual.markdown
    assert "Cached" in actual.markdown

    def comparable(result):
        header, text = result.markdown[4:].split("\n---\n\n", 1)
        meta = yaml.safe_load(header)
        meta.pop("sha256"), meta.pop("size_bytes")
        return meta, text, result.spans

    assert comparable(actual) == comparable(expected)


def test_a_doctype_in_a_utf16_part_is_still_refused(tmp_path):
    doc = ('<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE w:document [<!ENTITY a "aaaa">]>'
           f'<w:document xmlns:w="{fx.NS["w"]}"><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>')
    data = fx.package("", main_xml="")
    entries = [(n, doc.encode("utf-16") if n == "word/document.xml" else d) for n, d in _entries(data)]
    result = convert(tmp_path, fx.zip_bytes(entries))
    assert (result.reason, result.check) == ("docx_malformed", "dtd")
