"""Test physical GFM boundaries and exact source recovery."""

import re

import pytest
from markdown_it import MarkdownIt

from memory_os.section_map import SectionMapError, build_section_map
from memory_os.section_windows import SectionSource


def _source(parts):
    spans = []
    end = 0
    for text, page, eligible in parts:
        start = end
        end += len(text.encode("utf-8"))
        spans.append(dict(start_byte=start, end_byte=end, page=page, eligible=eligible))
    return "".join(part[0] for part in parts), spans


def _metadata(start, text):
    word = next(re.finditer(r"\w+", text)).group()[:30]
    return {"start": start, "title": "Literal [link] *text*", "summary": "<img src=remote>",
            "keywords": [word], "credits": [], "claims": []}


def test_contents_sections_recover_exact_physical_body():
    body, spans = _source([
        ("Scanned local prefix.\n\n", 1, False),
        ("# Élan mdfy-smap-0-\n\n- item one\n- item two\n\n", 2, True),
        ("<div>\nGenerated local middle.\n", 2, False),
        ("Inside HTML block.\n\n| a | b |\n| - | - |\n| c | d |\n\n", 2, True),
        ("\n\n", 2, False),
        ("```text\nfictional code\n```\n\n" + "А" * 60_025 + "\n", 3, True),
        ("\nLocal scanned tail.\n", 4, False),
    ])
    captured = []

    def discover(candidates):
        captured.append(candidates)
        return [_metadata(number, text) for number, text in candidates]

    toc, marked = build_section_map(body, spans, discover, recover=False)
    assert next(iter(toc)) == "mdfy-smap-1-1"
    assert len(captured) == 3
    assert sum(len(text) for window in captured for _, text in window) == len(
        SectionSource(body, spans).stream
    )
    assert all(sum(len(text) for _, text in window) <= 60_000 for window in captured)
    assert not any(text.startswith("Inside HTML") for window in captured for _, text in window)
    assert any(text.startswith("| a | b |") for window in captured for _, text in window)
    stripped = re.sub(r"^<!--mdfy:toc:mdfy-smap-1--->\n.*?<!--/mdfy:toc:mdfy-smap-1--->\n\n",
                      "", marked, count=1, flags=re.S)
    for identifier, entry in toc.items():
        anchor = f'<a id="{identifier}"></a><!--mdfy:section:{identifier}-->'
        closing = f"<!--/mdfy:section:{identifier}-->"
        assert stripped.count(anchor) == stripped.count(closing) == 1
        physical = stripped.split(f"\n\n{anchor}\n\n", 1)[1].split(f"\n\n{closing}\n\n", 1)[0]
        assert physical.encode("utf-8") == body.encode("utf-8")[entry["start_byte"]:entry["end_byte"]]
        assert entry["eligible_bytes"] + entry["local_bytes"] == len(physical.encode("utf-8"))
        stripped = stripped.replace(f"\n\n{anchor}\n\n", "").replace(f"\n\n{closing}\n\n", "")
    assert stripped == body
    assert next(iter(toc.values()))["first_page"] == 1
    assert next(reversed(toc.values()))["last_page"] == 4

    html = MarkdownIt("commonmark").enable("table").render(marked)
    assert html.count(">Literal [link] *text*</a>") == len(toc)
    assert html.count("&lt;img src=remote&gt;") == len(toc)
    for identifier in toc:
        assert html.count(f'href="#{identifier}"') == html.count(f'id="{identifier}"') == 1
    assert "<h1>Élan mdfy-smap-0-</h1>" in html
    assert "<table>" in html
    assert "<ul>" in html
    assert '<pre><code class="language-text">' in html


@pytest.mark.parametrize("body", [
    "```\n" + "x" * 60_001 + "\n```\n",
    "| a |\n| - |\n|" + "x" * 60_001 + "|\n",
    "heading " + "x" * 60_001 + "\n=========\n",
    "> " + "x" * 60_001 + "\n",
    "    " + "x" * 60_001 + "\n",
    "- " + "x" * 60_001 + "\n",
])
def test_oversized_protected_block_fails_before_discovery(body):
    body, spans = _source([(body, 1, True)])
    with pytest.raises(SectionMapError, match="section_map_limit"):
        build_section_map(body, spans, lambda _: pytest.fail("unexpected discovery"), recover=False)


@pytest.mark.parametrize("body", ["```\nabc\n", "<!-- abc\n", "<script>\nabc\n"])
def test_unterminated_protected_block_fails_before_discovery(body):
    body, spans = _source([(body, 1, True)])
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_section_map(body, spans, lambda _: pytest.fail("unexpected discovery"), recover=False)


@pytest.mark.parametrize("reply", [
    [dict(start=2, title="Title", summary="Summary", keywords=["fresh"], credits=[], claims=[])],
    [dict(start=True, title="Title", summary="Summary", keywords=["fresh"], credits=[], claims=[])],
    [dict(start=1, title="Title", summary="Summary", keywords=["fresh tail"], credits=[], claims=[])],
    [dict(start=1, title="Title", summary="Summary", keywords=["fresh", "fresh"], credits=[], claims=[])],
    [dict(start=1, title="Title", summary="Bad\x00summary", keywords=["fresh"], credits=[], claims=[])],
    [dict(start=1, title="Title", summary="Summary", keywords=["generated"], credits=[], claims=[])],
])
def test_model_metadata_and_grounding_rejected(reply):
    body, spans = _source([("fresh", 1, True), (" tail", 1, True), ("\n\ngenerated\n", 1, False)])
    with pytest.raises(SectionMapError, match="section_map_invalid"):
        build_section_map(body, spans, lambda _: reply, recover=False)


def test_adjacent_spans_can_declare_a_hidden_source_gap():
    body, spans = _source([("fresh", 1, True), ("tail\n", 1, True)])
    spans[1]["gap_before"] = True
    assert SectionSource(body, spans).stream == "fresh\n\ntail\n"
    toc, _ = build_section_map(body, spans, lambda blocks: [_metadata(1, blocks[0][1])], recover=False)
    assert next(iter(toc.values()))["eligible_bytes"] == 10


def test_no_nonblank_eligible_text():
    body, spans = _source([(" \n", 1, True), ("Only image description.\n", 2, False)])
    assert build_section_map(body, spans, lambda _: pytest.fail("unexpected discovery"), recover=False) == ({}, body)


def test_block_end_boundary_is_usable_when_next_block_starts_past_cap():
    heading = "# " + "x" * 59_996 + "\n"
    body, spans = _source([(heading + "\n\n\nNext paragraph.\n", 1, True)])
    requested = []

    def discover(candidates):
        requested.append(candidates)
        return [_metadata(number, text) for number, text in candidates]

    toc, marked = build_section_map(body, spans, discover, recover=False)
    assert requested == [[(1, heading)], [(1, "\n\n\nNext paragraph.\n")]]
    assert len(toc) == 2
    assert next(reversed(toc.values()))["start_byte"] == len(heading)
    assert "<h1>" in MarkdownIt("commonmark").render(marked)


def test_locally_generated_indentation_is_kept_with_its_markdown_block():
    body, spans = _source([
        ("Native prefix.\n\n", 1, True), ("    ", 1, False),
        ("code\n\nLast paragraph.\n", 1, True),
    ])
    toc, marked = build_section_map(
        body, spans, lambda chunks: [_metadata(number, text) for number, text in chunks], recover=False
    )
    assert len(toc) == 3
    code_entry = toc["mdfy-smap-0-2"]
    assert code_entry["start_byte"] == len("Native prefix.\n\n")
    assert code_entry["local_bytes"] == 4
    assert "<pre><code>code\n</code></pre>" in MarkdownIt("commonmark").render(marked)
