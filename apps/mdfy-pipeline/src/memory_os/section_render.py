"""Render and verify the generated navigation and section markers."""

import re
from string import punctuation

from .compact_index import FACT_FIELDS
from .compact_wire import fact_parts
from .section_windows import SectionMapError, markdown_blocks


def section_prefix(body: str) -> str:
    nonces = set(re.findall(r"mdfy-smap-(0|[1-9][0-9]*)-", body))
    nonce = 0
    while str(nonce) in nonces:
        nonce += 1
    return f"mdfy-smap-{nonce}-"


_LITERAL_PUNCTUATION = str.maketrans({char: f"&#{ord(char)};" for char in punctuation})


def _literal(value: str) -> str:
    return value.translate(_LITERAL_PUNCTUATION)


def fact_line(row):
    """The visible text of a fact row without links: `**K** statement · Label=Value`."""
    fields = {**({"statement": row["statement"]} if "statement" in row else {}), **row["values"]}
    return " · ".join(fact_parts(row["kind"], fields))


def _contents(prefix: str, toc: dict, identity=()) -> str:
    """The Contents list. Identity rows open it as a bullet list; a section's other facts follow its row as
    items nested at the row's content column."""
    lines = [f"<!--mdfy:toc:{prefix}-->", "", "## Contents", ""]
    if identity:
        lines.extend(f"- {fact_line(row)}" for row in identity)
        lines.append("")
    for number, entry in enumerate(toc.values(), 1):
        title = _literal(entry["title"])
        summary = _literal(entry["summary"])
        keywords = ", ".join(_literal(keyword) for keyword in entry["keywords"])
        lines.append(f"{number}. [{title}]({entry['anchor']}) — {summary} — Keywords: {keywords}")
        for fact in entry.get("facts", ()):
            if fact["kind"] != "identity":
                lines.append(f"{' ' * (len(str(number)) + 2)}- {fact_line(shown(fact))}")
    lines.extend(["", f"<!--/mdfy:toc:{prefix}-->", "", ""])
    return "\n".join(lines)


def contents_titles(prefix: str, toc: dict) -> str:
    """The Contents of a PDF note of fact version 2: one row per section, its title and its anchor."""
    lines = [f"<!--mdfy:toc:{prefix}-->", "", "## Contents", ""]
    lines.extend(f"{number}. [{_literal(entry['title'])}]({entry['anchor']})"
                 for number, entry in enumerate(toc.values(), 1))
    lines.extend(["", f"<!--/mdfy:toc:{prefix}-->", "", ""])
    return "\n".join(lines)


def shown(fact):
    """A stored fact as a row of visible values."""
    values = {field: fact[field]["value"] for field in ("title", *FACT_FIELDS) if field in fact}
    return {"kind": fact["kind"], "values": values, **({"statement": fact["statement"]} if "statement" in fact else {})}


def contents_text(prefix: str, toc: dict, identity=()) -> str:
    return _contents(prefix, toc, identity)


def _opening(identifier: str) -> str:
    return f'<a id="{identifier}"></a><!--mdfy:section:{identifier}-->'


def _closing(identifier: str) -> str:
    return f"<!--/mdfy:section:{identifier}-->"


def _wrapped(token: str) -> bytes:
    return f"\n\n{token}\n\n".encode("ascii")


def render_sections(base: bytes, prefix: str, toc: dict, *, navigation: str | None = None) -> str:
    contents = (_contents(prefix, toc) if navigation is None else navigation).encode("utf-8")
    parts = [contents]
    for identifier, entry in toc.items():
        parts.extend((_wrapped(_opening(identifier)), base[entry["start_byte"]:entry["end_byte"]],
                      _wrapped(_closing(identifier))))
    combined = b"".join(parts)
    marked = combined.decode("utf-8")
    _verify_navigation(marked, combined[len(contents):], base, prefix, toc)
    return marked


def _verify_navigation(marked: str, tagged: bytes, base: bytes, prefix: str, toc: dict) -> None:
    start, end = f"<!--mdfy:toc:{prefix}-->\n", f"<!--/mdfy:toc:{prefix}-->\n\n"
    if not marked.startswith(start) or marked.count(start) != 1 or marked.count(end) != 1:
        raise SectionMapError()
    closing_toc = marked.index(end) + len(end)
    if marked[closing_toc:].encode("utf-8") != tagged:
        raise SectionMapError()
    expected = []
    identifiers = list(toc)
    for ordinal, (identifier, entry) in enumerate(toc.items(), 1):
        if identifier != f"{prefix}{ordinal}" or entry["anchor"] != f"#{identifier}":
            raise SectionMapError()
        expected.extend((_opening(identifier), _closing(identifier)))
    pattern = rb'\n\n(?:<a id="[^"\n]+"></a><!--mdfy:section:|<!--/mdfy:section:)' + (
        re.escape(prefix.encode("ascii")) + rb'[1-9][0-9]*-->\n\n'
    )
    recovered = []
    body_cursor = tagged_cursor = 0
    matches = list(re.finditer(pattern, tagged))
    if len(matches) != len(expected):
        raise SectionMapError()
    for index, (match, token) in enumerate(zip(matches, expected, strict=True)):
        if match.group() != _wrapped(token):
            raise SectionMapError()
        content = tagged[tagged_cursor:match.start()]
        identifier = identifiers[index // 2]
        entry = toc[identifier]
        if index % 2 == 0:
            if content or entry["start_byte"] != body_cursor:
                raise SectionMapError()
        else:
            body_cursor += len(content)
            if entry["end_byte"] != body_cursor or not content:
                raise SectionMapError()
            recovered.append(content)
        tagged_cursor = match.end()
    if tagged_cursor != len(tagged) or b"".join(recovered) != base:
        raise SectionMapError()

    # Generated line locations must be standalone top-level HTML or paragraphs.
    # The opening token is sometimes parsed as inline HTML in a paragraph.
    lines = marked.split("\n")
    active = []
    for block in markdown_blocks(marked):
        first, last = block.map
        if last == first + 1 and block.type in {"html_block", "paragraph_open"}:
            line = lines[first]
            if prefix in line and line.startswith(("<a id=", "<!--/mdfy:section:")):
                active.append(line)
    if active != expected:
        raise SectionMapError()
