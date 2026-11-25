"""SPEC-015 AC-12 (authored text is inert) and AC-2's stub-answer check (placed readings are inert)."""

import re

import docx_fixtures
import pytest
from docx_escaping_support import assert_readings_are_inert, token_types, unescape
from docx_support import PageStub, fixtures, read, reading_answer, split

from memory_os.markdown_escape import escape_block, escape_inline

STRINGS = docx_fixtures.HOSTILE_STRINGS
LINK = "https://bylaws.example/coop"


def chunk(number, text):
    block, inline = escape_block(text), escape_inline(text)
    return "\n\n".join([
        block,
        f"first\\\n{block}",
        f"## {block}",
        f"- {block}\n  - {block}",
        f"1. item\\\n   {block}",
        f"| {inline} | ok |\n| --- | --- |\n| {inline} | ok |\n| a<br>{inline} | ok |\n| • {inline} | ok |",
        f"see[^{number}][^e{number}]",
        block,
        block,
        f"[{inline}]({LINK})",
        f"**{block}**",
        f"[Picture 1: {inline}]",
    ])


EXPECTED_TAIL = [
    "1\\. x", "## Plan \\#",
    f"x\\![l]({LINK})", f"x \\^[l]({LINK})", "x\\![Picture 1]", "x \\^[Picture 1]",
    "[Picture 1]\\(http://example.invalid)", "[Picture 1]\\: http://example.invalid",
    "[^29]\\(http://example.invalid)", "[^30]\\: http://example.invalid",
    f"a x\\![l]({LINK})", f"a x \\^[l]({LINK})", "a x\\![Picture 1]", "a x \\^[Picture 1]",
    "a [Picture 1]\\(http://example.invalid)", "a [Picture 1]\\: http://example.invalid",
    "a [^31]\\(http://example.invalid)", "a [^32]\\: http://example.invalid",
]


@pytest.fixture(scope="module")
def notes():
    first, twin = read("escaping.docx"), read("escaping-twin.docx")
    return first, twin, split(first.markdown)[1], split(twin.markdown)[1]


def test_both_notes_are_done_with_the_version_2_renderer(notes):
    first, twin, _, _ = notes
    for result in (first, twin):
        assert (result.outcome, result.reason) == ("done", None)
        assert "converter: mammoth 1.13.0; mdfy-docx 2\n" in split(result.markdown)[0]


def test_each_place_renders_as_its_function_of_the_string(notes):
    _, _, body, _ = notes
    assert len(STRINGS) == 28
    expected = "\n\n".join(chunk(number, text) for number, text in enumerate(STRINGS, 1))
    assert body.startswith(expected + "\n\n")
    rest_blocks = body[len(expected) + 2:].split("\n\n")
    assert rest_blocks[:len(EXPECTED_TAIL)] == EXPECTED_TAIL
    definitions = rest_blocks[len(EXPECTED_TAIL):]
    assert definitions[:28] == [f"[^{n}]: {escape_block(text)}" for n, text in enumerate(STRINGS, 1)]
    assert definitions[28:32] == [f"[^{n}]: note" for n in range(29, 33)]
    assert [d.rstrip("\n") for d in definitions[32:]] == [f"[^e{n}]: {escape_block(text)}" for n, text in enumerate(STRINGS, 1)]
    assert body.endswith(f"[^e28]: {escape_block(STRINGS[-1])}\n")


def test_the_token_sequence_equals_the_twins_so_nothing_structural_was_added(notes):
    _, _, body, twin = notes
    assert token_types(body) == token_types(twin)
    assert "\n1\\. x\n" in body and "\n## Plan \\#\n" in body
    assert "<!-- x" not in body.replace("\\<!-- x", "")


TAG = re.compile(r"(?:^|(?<=\s))#(?=[^\s#])")
BLOCK_ID = re.compile(r"(?:^|(?<=\s))\^(?=[A-Za-z0-9-])")


def test_no_obsidian_marker_forms_and_unescaping_gives_back_the_string(notes):
    _, _, body, _ = notes
    for text in STRINGS:
        for place in (escape_block(text), escape_inline(text)):
            assert not re.search(r"(?<!\\)%%|(?<!\\)==|(?<!\\)%(?=%)|(?<!\\)=(?==)", place), place
            assert not TAG.search(place) and not BLOCK_ID.search(place), place
            assert unescape(place) == text
    assert not re.search(r"(?<!\\)[!^](?=\[(?:Picture|\^|l\]))", body)   # the neighbours of generated items
    assert "\n[^27]: 50%\n" in body


def test_every_table_row_has_the_twins_number_of_unescaped_pipes(notes):
    _, _, body, twin = notes
    def counts(text):
        return [len(re.findall(r"(?<!\\)\|", line)) for line in text.split("\n") if line.startswith("|")]
    assert counts(body) == counts(twin) and counts(body)


def test_spans_cover_the_body_and_every_placement_is_non_eligible(notes):
    first, _, body, _ = notes
    raw = body.encode("utf-8")
    spans = first.spans
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(raw)
    for before, after in zip(spans, spans[1:]):
        assert before["end_byte"] == after["start_byte"]
    for span in spans:
        raw[span["start_byte"]:span["end_byte"]].decode("utf-8")
    found = 0
    for match in re.finditer(r"\[Picture 1(?::(?:\\.|[^\]\\])*)?\]", body):
        start = len(body[:match.start()].encode("utf-8"))
        end = start + len(match.group().encode("utf-8"))
        assert any(not s["eligible"] and s["start_byte"] <= start and end <= s["end_byte"] for s in spans)
        found += 1
    assert found == 28 + 8


ANSWER = "\n".join(["Plain line"] + STRINGS + ["**End of picture 1**", "<!-- x", "  # h", "\ttext"])


def test_placed_readings_are_inert_for_a_stub_answer_holding_every_hostile_string():
    stub = PageStub(lambda number, body: reading_answer(ANSWER))
    result = read("pictures.docx", roles=stub.roles())
    assert result.outcome == "done" and len(stub.requests) == 3
    _, body = split(result.markdown)
    answers = {int(n): text for n, text in result.provenance["visual_answers"].items()}
    assert all(text == ANSWER for text in answers.values())
    texts = assert_readings_are_inert(body, result.reading_ranges, answers)
    assert len(texts) == 3
    assert "[Picture 3: Invented vector diagram]" in body
    assert body.index("**End of picture 2**") < body.index("[Picture 3: Invented vector diagram]")
