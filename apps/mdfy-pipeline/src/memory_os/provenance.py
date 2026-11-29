"""Assemble the PDF body and retain the origin of every normalized UTF-8 byte."""

from dataclasses import dataclass


@dataclass(frozen=True)
class NativePage:
    route: str
    fragments: tuple[tuple[str, bool, bool], ...]

    @property
    def text(self) -> str:
        return "".join(text for text, _, _ in self.fragments)


def assemble_body(pages: tuple[NativePage, ...], visual_answers: dict[int, str], *,
                  visual_ranges: dict[int, tuple[int, int]] | None = None) -> tuple[str, list[dict]]:
    """Replay the renderer without invoking a visual role."""
    parts = []
    spans = []
    offset = 0

    def append(text: str, page: int, eligible: bool, gap_before: bool = False) -> None:
        nonlocal offset
        if not text:
            return
        end = offset + len(text.encode("utf-8"))
        if not gap_before and spans and spans[-1]["page"] == page and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            span = {"start_byte": offset, "end_byte": end, "page": page, "eligible": eligible}
            if gap_before:
                span["gap_before"] = True
            spans.append(span)
        parts.append(text)
        offset = end

    last_page = 0
    for page, native in enumerate(pages, 1):
        visual = visual_answers.get(page)
        if visual is not None and native.route not in {"mixed", "scan"}:
            raise ValueError("unexpected visual content")
        if not native.fragments and visual is None:
            continue
        if last_page:
            append("\n\n", last_page, False)
        last_page = page
        for fragment, eligible, gap_before in native.fragments:
            append(fragment, page, eligible, gap_before)
        if visual is not None:
            if native.route == "mixed":
                append(f"\n\n### Visual content (page {page})\n\n", page, False)
            start = offset
            append(visual, page, False)
            if visual_ranges is not None:
                visual_ranges[page] = (start, offset)

    if last_page:
        append("\n", last_page, False)
    return "".join(parts), spans


def scan_ocr_spans(spans: list[dict], ranges: dict[int, tuple[int, int]]) -> list[dict]:
    """Keep the verified page coverage and make only the selected OCR answers eligible."""
    eligible_spans = []
    uncovered = set(ranges)
    for span in spans:
        page = span["page"]
        start, end = span["start_byte"], span["end_byte"]
        ocr = ranges.get(page)
        if ocr is None or ocr[0] >= end or ocr[1] <= start:
            eligible_spans.append(span)
            continue
        first, last = ocr
        if not start <= first < last <= end or span["eligible"]:
            raise ValueError("invalid scan transcription range")
        uncovered.remove(page)
        if start < first:
            eligible_spans.append(dict(span, end_byte=first))
        eligible_spans.append({"start_byte": first, "end_byte": last, "page": page, "eligible": True})
        if last < end:
            eligible_spans.append({"start_byte": last, "end_byte": end, "page": page, "eligible": False})
    if uncovered:
        raise ValueError("missing scan transcription range")
    return eligible_spans


def native_fragments(body: str, inspected: list[tuple[str, bool, bool]]) -> tuple[tuple[str, bool, bool], ...]:
    """Match bounded rendering against inspected glyphs without treating layout spaces as glyphs."""
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if not body:
        return ()
    lexical = [(char, eligible, gap) for char, eligible, gap in inspected if not char.isspace()]
    if "".join(char for char, _, _ in lexical) != "".join(char for char in body if not char.isspace()):
        # Keep the original rendering, but an unaligned glyph cannot attest to a body offset.
        return ((body, False, False),)

    runs = []
    start = glyph = 0
    previous = current = gap_before = False
    for offset, char in enumerate(body):
        if char.isspace():
            # Native extraction supplies layout whitespace between attested neighbors.
            # A removed glyph breaks that provenance even when it occupied no body bytes.
            eligible = previous and glyph < len(lexical) and lexical[glyph][1] and not lexical[glyph][2]
            gap = False
        else:
            _, eligible, gap = lexical[glyph]
            glyph += 1
            previous = eligible
        if eligible != current or (eligible and gap and offset > start):
            if offset > start:
                runs.append((body[start:offset], current, gap_before))
            start, current, gap_before = offset, eligible, eligible and gap and offset > 0
    runs.append((body[start:], current, gap_before))
    return tuple(runs)
