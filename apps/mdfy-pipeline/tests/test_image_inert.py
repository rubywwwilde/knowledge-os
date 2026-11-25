"""Hostile model text stays inert in an image note (SPEC-014 AC-21)."""

import hashlib
import re

import pytest
import yaml
from markdown_it import MarkdownIt

from memory_os.converters.image import convert_picture, reverify_note, unit_view
from memory_os.model_roles import ModelRoles, Role
from memory_os.visual_render import validate_flowchart
from test_visual_structure import answer, callout, edge, node, reader_factory, scan_answer

OPEN = "<!" + "--"
CLOSE = "--" + ">"
HOSTILE = [
    OPEN + " x", CLOSE, "<script>", "&lt;", "```", "~~~", "# H", "#tag", "> [!note]", "- item", "1. item", "---", "===",
    "[a](http://e.example)", "![i](x.png)", "[[Wiki]]", "[^1]: n", "$$x$$", "%%c%%", "==hi==", "^block", "| a | b |",
    "    indented code", "\tTab indented", "Ящик 7, вес 50%.", "Тип C#, 2^3 и x^2"]
HOSTILE_TEXT = "\n".join(HOSTILE)
PUNCT = re.compile(r"\\([!-/:-@\[-`{-~])")
FORBIDDEN = {"html_block", "html_inline", "blockquote_open", "bullet_list_open", "ordered_list_open", "hr",
             "link_open", "image", "code_block", "code_inline", "em_open", "strong_open", "s_open"}


def decode(text):
    return PUNCT.sub(r"\1", text)


def unindent(text):
    return "\n".join(line.lstrip(" \t") for line in text.split("\n"))


def parse(markdown):
    body = markdown.split("\n---\n\n", 1)[1]
    tokens = MarkdownIt("commonmark").enable("table").parse(body)
    return body, tokens


def types(tokens):
    return [token.type for token in tokens]


def check_inert(tokens, fences):
    assert not (set(types(tokens)) & FORBIDDEN), set(types(tokens)) & FORBIDDEN
    assert [t.info for t in tokens if t.type == "fence"] == fences


def check_text_rules(escaped_range):
    plain = re.sub(r"```mermaid\n.*?\n```", "", escaped_range, flags=re.S)
    assert "%%" not in plain and "==" not in plain and "[[" not in plain
    assert not re.search(r"(^|\s)#[^\s#]", plain) and not re.search(r"(^|\s)\^[\w-]", plain)


def make(pictures, monkeypatch, name, scan, describe):
    raw = (pictures[0] / name).read_bytes()
    monkeypatch.setattr(ModelRoles, "page_reader", reader_factory(scan, describe, []))
    roles = ModelRoles(page_role=Role("m", "http://127.0.0.1:1/v1", ""))
    digest = hashlib.sha256(raw).hexdigest()
    return raw, digest, convert_picture(raw, digest, roles, lambda *a, **k: None)


def claim(quote):
    return {"subject": "Надпись", "relation": "содержит", "object": "строку", "attribution": "Наблюдение",
            "quote": quote}


def ranges_of(markdown, ranges):
    body = markdown.split("\n---\n\n", 1)[1].encode()
    return [body[start:end].decode() for start, end in ranges]


def test_hostile_scene_and_callouts_stay_inert_text(pictures, monkeypatch):
    legend = "1 A | B\n2 C " + OPEN + " x\n3 D ]]"
    transcription = HOSTILE_TEXT + "\n\n" + legend
    claims = [claim("[a](http://e.example)"), claim("[[Wiki]]"), claim("Ящик 7, вес 50%."), claim("Tab indented")]
    summary = "Сводка " + HOSTILE[0] + " **x**"  # a scene shows only its prose; summaries head tables

    def describe(ordinal):
        if ordinal == 1:
            return answer("scene", summary=summary, prose=HOSTILE_TEXT)
        return answer("callouts", summary="Список [x](y)", callouts=[
            callout("1", "A | B"), callout("2", "C " + OPEN + " x"), callout("3", "D ]]", False)])

    raw, digest, result = make(pictures, monkeypatch, "scan.tif", lambda n: scan_answer(transcription, claims), describe)
    body, tokens = parse(result.markdown)
    assert result.pictures["readings"][0]["kind"] == "scene" and result.pictures["readings"][1]["kind"] == "callouts"
    expected = ["Picture 1", "Visual content (picture 1)", "Picture 2", "Visual content (picture 2)"]
    headings = [tokens[i + 1].content for i, t in enumerate(tokens) if t.type == "heading_open"]
    assert headings == expected
    check_inert(tokens, [])
    assert types(tokens).count("table_open") == 1 and types(tokens).count("tr_open") == 4  # header and 3 rows
    assert types(tokens).count("th_open") == 3
    assert [i for i, t in enumerate(tokens) if t.type == "heading_open"] == sorted(
        i for i, t in enumerate(tokens) if t.type == "heading_open")
    # the second picture is present and parsed after the first
    assert body.index("## Picture 2") > body.index("### Visual content (picture 1)")
    assert "Ящик 7, вес 50%." in body                      # ordinary punctuation is placed byte for byte
    again = reverify_note(raw, digest, result.markdown, result.provenance)
    assert again.markdown == result.markdown
    pieces = ranges_of(result.markdown, again.reading_ranges)
    for piece in pieces:
        check_text_rules(piece)
    entries = result.provenance["readings"]
    view1, view2 = unit_view(entries["1"]), unit_view(entries["2"])
    assert decode(pieces[0]) == unindent(view1.shown) and decode(pieces[2]) == unindent(view2.shown)
    assert decode(pieces[1]) == unindent(entries["1"]["description"])
    assert decode(pieces[3]) == unindent(entries["2"]["description"])
    assert pieces[3].startswith("Список \\[x\\](y)") and decode(pieces[3].split("\n\n")[0]) == "Список [x](y)"
    # evidence: the published quote is exactly the body slice, and decodes to the grounded quote
    header = yaml.safe_load(result.markdown.split("\n---\n\n", 1)[0][4:])
    data = body.encode()
    seen = 0
    for entry in header["picture_evidence"]:
        for found in entry["claims"]:
            ev = found["evidence"]
            assert data[ev["start_byte"]:ev["end_byte"]].decode() == ev["quote"]
            assert decode(ev["quote"]) in {unindent(c["quote"]) for c in claims}
            seen += 1
    assert seen >= 6
    raw_quotes = {c["quote"] for e in result.provenance["visual_evidence"].values() for c in e["transcription"]["claims"]}
    assert {"[a](http://e.example)", "[[Wiki]]"} <= raw_quotes


def test_hostile_diagram_labels_and_text_stay_inert(pictures, monkeypatch):
    labels = ["Узел ``` один", "%%{init: {theme: dark}}%% два", 'Три "q" #quot; z']
    transcription = HOSTILE_TEXT + "\n" + "\n".join(labels)
    described = answer("diagram", summary="Схема " + HOSTILE[2], nodes=[
        node("a", labels[0]), node("b", labels[1]), node("c", labels[2])], edges=[edge("a", "b"), edge("b", "c")])
    raw, digest, result = make(pictures, monkeypatch, "still.png", scan_answer(transcription, [claim("[^1]: n")]),
                               described)
    body, tokens = parse(result.markdown)
    check_inert(tokens, ["mermaid"])
    assert [tokens[i + 1].content for i, t in enumerate(tokens) if t.type == "heading_open"] == [
        "Visual content (picture 1)"]
    fence = next(t for t in tokens if t.type == "fence").content.rstrip("\n")
    block = "```mermaid\n" + fence + "\n```"
    validate_flowchart(block)
    assert "%%" not in fence and "```" not in fence
    entities = {"quot": '"', "lt": "<", "gt": ">", "35": "#", "96": "`", "37": "%"}
    decoded = [re.sub(r"#(quot|lt|gt|35|96|37);", lambda m: entities[m.group(1)], m)
               for m in re.findall(r'n[0-9]+\["(.*)"\]', fence)]
    assert decoded == labels
    assert reverify_note(raw, digest, result.markdown, result.provenance).markdown == result.markdown
    for piece in re.split(r"```mermaid.*?```", body, flags=re.S):
        check_text_rules(piece)


def test_chart_header_cells_and_prose_fallback_are_inert(pictures, monkeypatch):
    text = "Север 12 | 7\nИтого *жирно* [x](y)\nПлан <b>"
    described = answer("chart", summary="# Заголовок", chart={
        "unit": "т", "categories": ["Север"], "series": [{"name": "План <b>", "values": ["12"]}]})
    raw, digest, result = make(pictures, monkeypatch, "still.png", scan_answer(text), described)
    body, tokens = parse(result.markdown)
    check_inert(tokens, [])
    assert [tokens[i + 1].content for i, t in enumerate(tokens) if t.type == "heading_open"] == [
        "Visual content (picture 1)"]
    assert types(tokens).count("table_open") == 1 and "План \\<b>" in body
    assert reverify_note(raw, digest, result.markdown, result.provenance).markdown == result.markdown
    fallback = answer("diagram", prose="> цитата\n- пункт\n```", nodes=[node("a", "Нет"), node("b", "Нет2")],
                      edges=[edge("a", "b")])
    raw, digest, result = make(pictures, monkeypatch, "still.png", scan_answer("Текст"), fallback)
    body, tokens = parse(result.markdown)
    check_inert(tokens, [])
    assert reverify_note(raw, digest, result.markdown, result.provenance).markdown == result.markdown
