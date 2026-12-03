"""Render the compact Markdown guide and verify reversible source placement."""

import re
from string import punctuation

from .compact_index import FACT_FIELDS, QUALIFIERS
from .section_windows import SectionMapError, markdown_blocks


_NONCES = re.compile(r"mdfy-v3-(0|[1-9][0-9]*)-")
_ESCAPES = str.maketrans({char: f"&#{ord(char)};" for char in punctuation + "·"})


def prefix_for(body):
    used = set(_NONCES.findall(body))
    nonce = 0
    while str(nonce) in used:
        nonce += 1
    return f"mdfy-v3-{nonce}-"


def value(text):
    if type(text) is not str:
        raise SectionMapError()
    flat = " ".join(text.split())
    if not flat or any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in flat):
        raise SectionMapError()
    return flat


def _literal(text):
    return text.translate(_ESCAPES)


literal = _literal  # the public name for modules that render or check visible text


def fact_parts(kind, fields):
    """The visible parts of a fact row, before its links: `**K** statement` or `**identity** Label=Value`."""
    labelled = [f"{field.title()}={_literal(fields[field])}" for field in ("title", *FACT_FIELDS) if field in fields]
    if kind == "identity":
        labelled[0] = f"**identity** {labelled[0]}"
        return labelled
    return [f"**{kind}** {_literal(fields['statement'])}", *labelled]


def _guide_row(prefix, row_id, kind, fields, fragments, nested=False):
    if row_id.startswith("k"):
        display = fact_parts(kind, fields)
    elif row_id.startswith("t"):
        display = [_literal(fields["title"]), _literal(fields["description"])]
        if "keywords" in fields:
            display.append("; ".join(map(_literal, fields["keywords"])))
    else:
        statement = _literal(fields["statement"])
        display = [f"**{kind}** {statement}" if kind else statement]
        display.extend(f"{field.title()}={_literal(fields[field])}" for field in QUALIFIERS if field in fields)
    links = " ".join(f"[§{number}](#{prefix}f{number})" for number in fragments)
    return f"{'  ' if nested else ''}- {' · '.join(display)} {links} <!--{prefix}{row_id}-->\n".encode("utf-8")


def _topic_row(prefix, row_id, fields, fragments, nested=False):
    """A Contents row of version 6: the title and the links of the item's anchors, nothing else. A part row
    (`pN`, SPEC-076) is unindented and its links are its first and last fragment; with part rows present a
    topic row is indented by two spaces."""
    links = " ".join(f"[§{number}](#{prefix}f{number})" for number in fragments)
    return f"{'  ' if nested else ''}- {_literal(fields['title'])} {links} <!--{prefix}{row_id}-->\n".encode("utf-8")


def _guide(prefix, groups, topics_only=False):
    yield f"<!--{prefix}guide-->\n\n".encode("ascii")
    if topics_only:
        yield b"## Contents\n\n"
        tree = any(row_id.startswith("p") for row_id, *_ in groups)
        for row_id, _, fields, fragments in groups:
            yield _topic_row(prefix, row_id, fields, fragments, nested=tree and row_id.startswith("t"))
        yield b"\n"
        yield f"<!--{prefix}guide-end-->\n".encode("ascii")
        return
    for heading, rows in zip(("Brief", "Contents", "Outcomes"), groups, strict=True):
        if rows:
            yield f"## {heading}\n\n".encode("ascii")
            for row in rows:
                yield _guide_row(prefix, *row)
            yield b"\n"
    yield f"<!--{prefix}guide-end-->\n".encode("ascii")


def render_wire(prefix, raw, ranges, groups, records, *, topics_only=False):
    """Check Markdown placement against the supported block parser and recover all source bytes.

    With `topics_only` (version 6) `groups` is the list of topic rows `(id, None, fields, fragments)` and the
    guide holds only `## Contents`. With parts (SPEC-076) `groups` also holds the part rows `(pN, None, fields,
    fragments)` before their topics, and the topic rows are indented."""
    chunks = list(_guide(prefix, groups, topics_only))
    expected = []
    offset = sum(map(len, chunks))
    line_number = sum(chunk.count(b"\n") for chunk in chunks)
    for number, (start, end) in enumerate(ranges, 1):
        opening = f'<!--{prefix}open-f{number}--><a id="{prefix}f{number}"></a>\n'.encode("ascii")
        closing = f'<!--{prefix}close-f{number}-->\n'.encode("ascii")
        part = raw[start:end]
        expected.append((line_number, line_number + 1, opening))
        close_line = line_number + 3 + part.count(b"\n")
        expected.append((close_line, close_line + 1, closing))
        chunks.extend((opening, part, b"\n\n", closing))
        offset += len(opening) + len(part) + 2 + len(closing)
        line_number = close_line + 1
    appendix_start = f"<!--{prefix}index\n".encode("ascii")
    appendix_end = f"{prefix}index-end-->\n".encode("ascii")
    appendix = b"".join((appendix_start, *(line + b"\n" for line in records), appendix_end))
    expected.append((line_number, line_number + appendix.count(b"\n"), appendix))
    rendered = b"".join(chunks) + appendix
    _verify_wrappers(prefix.encode("ascii"), rendered, raw, ranges, offset)
    marked = rendered.decode("utf-8")
    markers = tuple(_prefix_markers(prefix))
    active = []
    for token in markdown_blocks(marked):
        if token.type == "html_block":
            content = token.content.encode("utf-8")
            if content.startswith(markers):
                active.append((*token.map, content))
    if active != expected:
        raise SectionMapError()
    return marked


def _prefix_markers(prefix):
    for marker in ("open-f", "close-f", "index\n"):
        yield f"<!--{prefix}{marker}".encode("ascii")


def _verify_wrappers(prefix, rendered, raw, ranges, appendix_at):
    pattern = re.compile(rb'<!--' + re.escape(prefix) + rb'(open-f|close-f)([1-9][0-9]*)-->[^\n]*\n')
    markers = list(pattern.finditer(rendered, 0, appendix_at))
    if len(markers) != 2 * len(ranges):
        raise SectionMapError()
    for number, ((start, end), opening, closing) in enumerate(
        zip(ranges, markers[::2], markers[1::2], strict=True), 1,
    ):
        token = str(number).encode("ascii")
        if (opening.groups() != (b"open-f", token) or closing.groups() != (b"close-f", token)
                or rendered[opening.end():closing.start()] != raw[start:end] + b"\n\n"
                or closing.end() != (markers[2 * number].start() if number < len(ranges) else appendix_at)):
            raise SectionMapError()
