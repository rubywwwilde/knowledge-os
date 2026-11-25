"""Checks shared by the AC-2 and AC-12 tests of SPEC-015 (and by a scenario run against a real model)."""

import re

from markdown_it import MarkdownIt

from memory_os.markdown_escape import escape_block, escape_inline

STRUCTURAL = {"html_block", "html_inline", "fence", "code_block", "blockquote_open", "hr", "heading_open",
              "bullet_list_open", "ordered_list_open", "link_open", "image", "definition", "em_open", "strong_open",
              "s_open", "code_inline"}


def parser():
    return MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")


def token_types(body):
    """The sequence of token types of the body, inline children included, `text`-like tokens ignored."""
    out = []
    for token in parser().parse(body):
        for each in (token, *(token.children or [])):
            if each.type not in ("text", "text_special", "softbreak"):
                out.append(each.type)
    return out


def unescape(text):
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def reading_blocks(body, ranges):
    """The text of each reading between its two code-written lines: {picture: text}."""
    raw = body.encode("utf-8")
    out = {}
    for number, (start, end) in ranges.items():
        block = raw[start:end].decode("utf-8")
        head, tail = f"\n**Picture {number} · model reading**\n\n", f"\n\n**End of picture {number}**\n"
        assert block.startswith(head) and block.endswith(tail), number
        out[int(number)] = block[len(head):-len(tail)]
    return out


def assert_readings_are_inert(body, ranges, answers):
    """AC-2's inert-reading checks: no HTML or heading starts inside a reading range, each reading equals
    `escape_block` of the stored answer, and every picture's block is present."""
    raw = body.encode("utf-8")
    lines = body.split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line.encode("utf-8")) + 1)
    for token in parser().parse(body):
        if token.map is None:
            continue
        first = starts[token.map[0]]
        for number, (start, end) in ranges.items():
            if start <= first < end:
                assert token.type not in {"html_block", "heading_open", "fence", "code_block", "blockquote_open",
                                          "hr", "bullet_list_open", "ordered_list_open"}, (number, token.type)
                assert not any(child.type == "html_inline" for child in token.children or []), number
    texts = reading_blocks(body, ranges)
    for number, text in texts.items():
        assert text == escape_block(answers[number]), number
    assert raw.endswith(b"\n")
    return texts


__all__ = ["escape_block", "escape_inline"]
