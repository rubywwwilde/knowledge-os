"""SPEC-016's pre-merge amendment: numbered lists (AC-1, AC-15), re-derivation traces (AC-2), the
`reader` key (AC-1) and hostile picture readings (AC-14).

AC-14 is tested on the native layer (`render` with readings given), so it does not depend on the
shared picture input.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest
from markdown_it import MarkdownIt

import pptx_fixtures as fixtures
from memory_os.converters import pptx
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from pptx_support import convert, failure

ROOT = Path(__file__).resolve().parents[1]


def parse(text):
    return MarkdownIt("commonmark").enable("table").parse(text)


def span_of(tokens, index):
    """The index of the token that closes the container opened at `index`."""
    opening = tokens[index]
    for found in range(index + 1, len(tokens)):
        if tokens[found].level == opening.level and tokens[found].nesting == -1 and tokens[found].type == opening.type.replace("_open", "_close"):
            return found
    raise AssertionError("unclosed")


def lists_in(tokens, start, end, level):
    """(index, type) of the lists opened at `level` between two token indexes."""
    return [i for i in range(start, end) if tokens[i].level == level and tokens[i].type in ("bullet_list_open", "ordered_list_open")]


def items_of(tokens, index):
    """For the list opened at `index`: [(item open, item close)]."""
    close = span_of(tokens, index)
    level = tokens[index].level + 1
    return [(i, span_of(tokens, i)) for i in range(index + 1, close) if tokens[i].type == "list_item_open" and tokens[i].level == level]


def slide_part(body, number):
    start = body.index(f"## Slide {number} ")
    following = body.find(f"\n## Slide {number + 1} ")
    return body[start:] if following < 0 else body[start:following]


# -- AC-1 · the numbered box ---------------------------------------------------------------


def test_ac1_the_numbered_box_is_one_ordered_list_with_the_nested_item_inside_item_four(tmp_path):
    result, _, _ = convert(tmp_path, fixtures.main_deck(), roles=ModelRoles())
    part = slide_part(split_note(result.markdown)[1], 2)
    assert "3. First step\n4. Second step\n   - a detail\n5. Third step" in part
    tokens = parse(part)
    lists = [i for i, t in enumerate(tokens) if t.type == "ordered_list_open"]
    assert len(lists) == 1 and tokens[lists[0]].attrs["start"] == 3
    items = items_of(tokens, lists[0])
    assert len(items) == 3
    nested = lists_in(tokens, items[1][0], items[1][1], tokens[lists[0]].level + 2)
    assert [tokens[i].type for i in nested] == ["bullet_list_open"]
    assert not lists_in(tokens, items[0][0], items[0][1], tokens[lists[0]].level + 2)


# -- AC-15 ---------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def lists_note(tmp_path_factory):
    result, events, _ = convert(tmp_path_factory.mktemp("lists"), fixtures.inherited_deck(), roles=ModelRoles())
    assert result.reason is None
    return result, events, split_note(result.markdown)[1]


def test_ac15_case_1_numbering_from_nine_nests_a_bullet_in_nine_and_ten(lists_note):
    _, _, body = lists_note
    tokens = parse(slide_part(body, 1))
    nine = next(i for i, t in enumerate(tokens) if t.type == "ordered_list_open" and t.attrs.get("start") == 9)
    items = items_of(tokens, nine)
    assert len(items) == 3
    kinds = [[tokens[i].type for i in lists_in(tokens, a, b, tokens[nine].level + 2)] for a, b in items]
    assert kinds == [["bullet_list_open"], ["bullet_list_open"], []]


def test_ac15_case_2_a_deep_item_after_a_plain_paragraph_is_a_list_not_code(lists_note):
    _, _, body = lists_note
    part = slide_part(body, 1)
    tokens = parse(part)
    assert not [t for t in tokens if t.type == "code_block"]
    assert "A plain paragraph\n\n- Deep item" in part
    types = [t.type for t in tokens if t.level == 0]
    assert types.index("bullet_list_open") > types.index("paragraph_open")


def test_ac15_case_3_a_table_without_cells_gives_no_table(lists_note):
    result, _, body = lists_note
    assert result.slides["tables"] == 0
    assert not [line for line in slide_part(body, 1).splitlines() if line.startswith("|")]


def test_ac15_cases_4_and_5_wrapped_text_and_smartart_without_parts(lists_note):
    result, _, body = lists_note
    part = slide_part(body, 1)
    assert part.index("Choice words") < part.index("More words") and "Fallback words" not in body
    assert part.count("*Content (slide 1) — not read*") == 1
    assert "*SmartArt (slide 1) — not read*" in part
    assert result.slides["other_unread"] == 2


def test_ac15_case_6_the_master_placeholder_gives_the_size_and_the_list_style(lists_note):
    result, events, body = lists_note
    decided = [e.facts for e in events if e.block == "PPTX_PICTURE_DECIDED"]
    assert decided == [{**decided[0], "slide": "2", "picture": "1", "decision": "decorative"}]
    assert result.slides["decorative"] == 1
    assert "- Inherited item" in slide_part(body, 3)


def test_ac15_case_7_a_nested_numbered_list_from_three_opens_after_a_blank_line(lists_note):
    _, _, body = lists_note
    part = slide_part(body, 1)
    assert "- Lead\n\n  3. Third\n  4. Fourth" in part
    tokens = parse(part)
    lead = next(i for i, t in enumerate(tokens) if t.type == "bullet_list_open" and "Lead" in
                "".join(x.content for x in tokens[i:i + 4]))
    item = items_of(tokens, lead)[0]
    inner = lists_in(tokens, item[0], item[1], tokens[lead].level + 2)
    assert [tokens[i].type for i in inner] == ["ordered_list_open"] and tokens[inner[0]].attrs["start"] == 3
    assert len(items_of(tokens, inner[0])) == 2


def test_ac15_case_8_start_at_is_clamped_to_the_schema_range(lists_note):
    _, _, body = lists_note
    assert "\n1. Zero start" in body and "\n32767. Huge start" in body


def test_ac15_run_rules_in_block_text():
    block = pptx.block_text
    # a plain paragraph ends the run; a skipped level indents to the nearest earlier lower item
    assert block([(0, "a", "char"), (2, "b", "char")]) == "- a\n  - b"
    assert block([(1, "x", "char")]) == "- x"
    assert block([(0, "p", "none"), (3, "q", "char")]) == "p\n\n- q"
    # a number other than 1 opening a nested list gets a blank line, a continuing item does not
    assert block([(0, "a", "char"), (1, "b", 2), (1, "c", 2)]) == "- a\n\n  2. b\n  3. c"
    assert block([(0, "a", "char"), (1, "b", 1)]) == "- a\n  1. b"
    # continuation lines go to the item's own content column
    assert block([(0, "a\nb", 10), (1, "c", "char")]) == "10. a\n    b\n    - c"


# -- AC-2 · re-derivation -------------------------------------------------------------------


@pytest.mark.parametrize("saved_text", ["__missing__", "not json at all", "{}", '{"sha256": "x"}', "null", "[]",
                                        '{"provenance": {"readings": 5, "unread": {}}}'])
def test_ac2_a_saved_file_that_cannot_give_provenance_is_a_mismatch_with_one_trace_line(tmp_path, saved_text):
    data = fixtures.main_deck()
    deck = tmp_path / "deck.pptx"
    deck.write_bytes(data)
    arguments = [sys.executable, "-B", str(ROOT / "scenarios" / "read_host_pptx.py"), str(deck), hashlib.sha256(data).hexdigest(),
                 "--reverify", str(tmp_path / "saved.json")]
    if saved_text != "__missing__":
        (tmp_path / "saved.json").write_text(saved_text)
    env = {k: v for k, v in os.environ.items() if not k.startswith("MEMORY_OS_") and k != "OPENAI_API_KEY"}
    env["PYTHONPATH"] = str(ROOT / "src")
    done = subprocess.run(arguments, capture_output=True, text=True, env=env, timeout=120)
    assert done.returncode == 1
    assert json.loads(done.stdout)["reason"] == "pptx_note_invalid"
    lines = [line for line in done.stderr.splitlines() if "[PPTX_REVERIFIED]" in line or "[FAILED]" in line]
    assert len(lines) == 2 and "[PPTX_REVERIFIED]" in lines[0] and "outcome=mismatch spans=0" in lines[0]
    assert "[FAILED]" in lines[1] and "reason=pptx_note_invalid" in lines[1]


def test_ac2_a_failure_before_the_slides_has_no_reverified_line(tmp_path):
    saved = json.loads(json.dumps(asdict(convert(tmp_path, fixtures.main_deck(), roles=ModelRoles())[0])))
    _, events, _ = convert(tmp_path, fixtures.main_deck(), roles=ModelRoles(), saved=saved, digest="1" * 64)
    assert not [e for e in events if e.block == "PPTX_REVERIFIED"]
    _, events, _ = convert(tmp_path, fixtures.cut_slide_deck(), roles=ModelRoles(), saved=saved)
    assert not [e for e in events if e.block == "PPTX_REVERIFIED"]
    _, events, _ = convert(tmp_path, fixtures.main_deck(), roles=ModelRoles(), saved=saved)
    assert [e.facts["outcome"] for e in events if e.block == "PPTX_REVERIFIED"] == ["match"]


# -- AC-1 · the `reader` key ---------------------------------------------------------------


def readers(events):
    return [(e.block, e.facts["reader"]) for e in events]


@pytest.mark.parametrize("build,digest", [(fixtures.main_deck, "1" * 64), (lambda: b"", None), (lambda: fixtures.cfb(True), None),
                                          (lambda: b"not a zip at all", None)])
def test_ac1_before_the_route_every_line_says_reader_dash(tmp_path, build, digest):
    """A changed source, an empty file, a CFB container and a file with no ZIP signature stop before a route."""
    options = {"digest": digest} if digest else {}
    result, events, _ = convert(tmp_path, build(), roles=ModelRoles(), **options)
    assert result.reader is None and result.reason is not None
    assert "ROUTE_SELECTED" not in [e.block for e in events]
    assert {r for _, r in readers(events)} == {"-"}
    assert failure(events).facts["reader"] == "-" and events[-1].facts["reader"] == "-"


def test_ac1_from_the_route_on_the_reader_is_pptx(tmp_path):
    result, events, _ = convert(tmp_path, fixtures.main_deck(), roles=ModelRoles())
    pairs = readers(events)
    route = [b for b, _ in pairs].index("ROUTE_SELECTED")
    assert {r for _, r in pairs[:route]} == {"-"} and {r for _, r in pairs[route:]} == {"pptx"}
    assert result.reader == "pptx-ooxml/1" and split_note(result.markdown)[0]["converter"] == "pptx-ooxml/1"


# -- AC-14 · hostile readings are inert ------------------------------------------------------

HOSTILE_READING = "\n".join([
    "<!-- x", "-->", "<script>", "&lt;", "```", "~~~", "# H", "#tag", "> [!note]", "- item", "1. item", "---", "===",
    "[a](http://e.example)", "![i](http://e.example/x.png)", "[[Wiki]]", "[^1]: n", "$$x$$", "%%c%%", "==hi==",
    "^block", "| a | b |", "    four spaces # H", "\tafter a tab > q", "<!--mdfy-pptx-0-picture-{n}-end-->"])


def unescape(text):
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def two_readable(native):
    """The numbers of the first two qualifying, embedded pictures with distinct media parts."""
    chosen, seen = [], set()
    for picture in native.pictures:
        if picture.qualifies and not picture.linked and picture.media_part not in seen:
            seen.add(picture.media_part)
            chosen.append(picture.number)
    return chosen[:2]


def placed(data, readings, unread=None):
    native, _ = pptx.read_native(data)
    return native, pptx.render(native, readings, unread or {})


def line_range(body, start, end):
    first = body[:start].count("\n")
    return first, first + body[start:end].count("\n") + 1


def tokens_inside(tokens, first, last):
    flat = [child for token in tokens for child in [token, *(token.children or [])]]
    return [t for t in flat if t.map and first <= t.map[0] and t.map[1] <= last]


def test_ac14_a_hostile_reading_stays_inert_and_decodes_to_its_stored_text():
    data = fixtures.picture_deck()
    native, _ = pptx.read_native(data)
    one, two = two_readable(native)
    hostile = HOSTILE_READING.format(n=one)
    readings = {one: hostile, two: "Ящик 7, вес 50%."}
    native, rendered = placed(data, readings)
    body_bytes = rendered.body.encode()
    # the prefix steps over the forged `mdfy-pptx-0-` token of the reading
    assert rendered.prefix == "mdfy-pptx-1-"
    tokens = parse(rendered.body)
    headings = [t for t in tokens if t.type == "heading_open"]
    slides = [t for t in headings if t.tag == "h2"]
    assert len(slides) == len(native.slides)
    assert len([t for t in headings if t.tag == "h3"]) == 2
    html_blocks = [t.content.strip() for t in tokens if t.type == "html_block"]
    assert html_blocks == [f"<!--{rendered.prefix}picture-{n}-->" if end == 0 else f"<!--{rendered.prefix}picture-{n}-end-->"
                           for n in (one, two) for end in (0, 1)]
    for number, text in readings.items():
        start, end = rendered.reading_ranges[number]
        shown = body_bytes[start:end].decode()
        first, last = line_range(rendered.body, len(body_bytes[:start].decode()), len(body_bytes[:end].decode()))
        forbidden = {"fence", "code_block", "html_inline", "html_block", "blockquote_open", "bullet_list_open",
                     "ordered_list_open", "hr", "link_open", "image"}
        assert not [t.type for t in tokens_inside(tokens, first, last) if t.type in forbidden]
        for needle in ("%%", "==", "[["):
            assert needle not in shown.replace("\\" + needle[0], "")
        assert not re.search(r"(?:^|(?<=\s))#(?![\s#])", shown, re.M) and not re.search(r"(?:^|(?<=\s))\^[\w-]", shown, re.M)
        expected = "\n".join(line.lstrip(" \t") for line in text.split("\n"))
        assert unescape(shown) == expected
    assert body_bytes[slice(*rendered.reading_ranges[two])].decode() == "Ящик 7, вес 50%."
    for span in rendered.spans:
        for number, (start, end) in rendered.reading_ranges.items():
            assert not (span["eligible"] and span["start_byte"] < end and start < span["end_byte"])


def saved_result(data, readings):
    native, _ = pptx.read_native(data)
    unread = {n: "model_not_configured" for n, (d, _) in pptx.render(native, readings, {}).decisions.items() if d == "unread"}
    rendered = pptx.render(native, readings, unread)
    digest = hashlib.sha256(data).hexdigest()
    markdown = pptx.render_pptx_note(rendered.body, digest, len(data))
    provenance = {"epoch": 0, "note_sha256": hashlib.sha256(markdown.encode()).hexdigest(), "spans": rendered.spans,
                  "readings": {str(n): t for n, t in sorted(readings.items())},
                  "unread": {str(n): r for n, r in sorted(unread.items())}}
    return {"operation_id": "x", "sha256": digest, "reader": pptx.READER, "markdown": markdown, "reason": None,
            "slides": rendered.summary, "spans": rendered.spans, "provenance": provenance, "model": "stub-model"}


def test_ac14_rederivation_places_the_saved_readings_again_and_refuses_an_altered_one(tmp_path):
    data = fixtures.picture_deck()
    native, _ = pptx.read_native(data)
    one, two = two_readable(native)
    readings = {one: HOSTILE_READING.format(n=one), two: "Ящик 7, вес 50%."}
    saved = saved_result(data, readings)
    result, events, _ = convert(tmp_path, data, roles=ModelRoles(), saved=json.loads(json.dumps(saved)))
    assert result.reason is None and result.markdown == saved["markdown"] and result.spans == saved["spans"]
    assert [e.facts["outcome"] for e in events if e.block == "PPTX_REVERIFIED"] == ["match"]
    altered = json.loads(json.dumps(saved))
    altered["provenance"]["readings"][str(one)] = "```\n# another hostile text\n<!--"
    result, events, _ = convert(tmp_path, data, roles=ModelRoles(), saved=altered)
    assert result.reason == "pptx_note_invalid" and result.markdown is None
    assert [e.facts["outcome"] for e in events if e.block == "PPTX_REVERIFIED"] == ["mismatch"]


def test_ac14_the_stored_reading_is_the_unescaped_text():
    data = fixtures.picture_deck()
    native, _ = pptx.read_native(data)
    one, _ = two_readable(native)
    saved = saved_result(data, {one: "# H\n- item"})
    assert saved["provenance"]["readings"][str(one)] == "# H\n- item"
    assert "\\# H\n\\- item" in saved["markdown"]


def test_ac14_cr_and_crlf_line_ends_cannot_start_a_block():
    data = fixtures.picture_deck()
    native, _ = pptx.read_native(data)
    one, _ = two_readable(native)
    own = [t.type for t in parse(placed(data, {one: "a"})[1].body) if t.type in ("bullet_list_open", "blockquote_open")]
    for ending in ("\r", "\r\n"):
        reading = ending.join(["a", "# H", "- item", "> q"])
        _, rendered = placed(data, {one: reading})
        tokens = parse(rendered.body)
        assert len([t for t in tokens if t.type == "heading_open"]) == 4  # the three slides and the one picture heading
        assert [t.type for t in tokens if t.type in ("bullet_list_open", "blockquote_open")] == own  # the deck's own list only
