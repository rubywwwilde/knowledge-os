"""Source-byte evidence for the opt-in Docling text comparison."""

import re


MODES = frozenset({"literal", "markdown"})
CODECS = {
    "utf-8": ("utf-8", 0),
    "utf-8-bom": ("utf-8", 3),
    "utf-16-le": ("utf-16-le", 2),
    "utf-16-be": ("utf-16-be", 2),
    "windows-1251": ("cp1251", 0),
    "windows-1252": ("cp1252", 0),
}
LINE_END = re.compile(r"\r\n|\r|\n")
BLOCK_KINDS = frozenset({
    "heading", "paragraph", "list", "code", "table", "picture", "quote", "html", "delimiter",
})


class OwnershipError(ValueError):
    """Docling's references could not be attributed to source block occurrences."""


def facts(raw, converted, mode):
    return {
        "mode": mode,
        "raw_bytes": len(raw),
        "encoding": converted.encoding,
        "basis": converted.basis,
        "bom_bytes": CODECS[converted.encoding][1],
        "markdown_bytes": len(converted.body.encode("utf-8")),
        "eligible_start_byte": converted.eligible_start_byte,
        "frontmatter_unclosed": converted.frontmatter_unclosed,
        "local_only": bool(converted.eligible_start_byte or converted.frontmatter_unclosed),
    }


def raw_boundaries(raw, encoding, boundaries):
    """Resolve only requested UTF-8 byte positions to original codec boundaries."""
    codec, bom = CODECS[encoding]
    decoded = raw[bom:].decode(codec)
    canonical, original = 0, bom
    offsets = {}
    previous_line = 0
    line_ends = iter(LINE_END.finditer(decoded))
    line_end = next(line_ends, None)
    for index, char in enumerate(decoded):
        if index < previous_line:
            continue
        if canonical in boundaries:
            offsets[canonical] = original
        if line_end is not None and index == line_end.start():
            original += len(line_end[0].encode(codec))
            canonical += 1
            previous_line = line_end.end()
            line_end = next(line_ends, None)
        else:
            original += len(char.encode(codec))
            canonical += len(char.encode("utf-8"))
    if canonical in boundaries:
        offsets[canonical] = original
    if offsets.keys() != boundaries:
        raise OwnershipError
    return offsets


def _headings(records):
    """Give equal heading titles independent occurrences under the same parent."""
    reserved = {record["title"] for record in records if record["kind"] == "heading"}
    stack, paths = [], set()
    for record in records:
        if record["kind"] == "heading":
            label = record.pop("title")
            level = record.pop("level")
            while stack and stack[-1][0] >= level:
                stack.pop()
            parents = tuple(title for _, title in stack)
            unique, number = label, 1
            while parents + (unique,) in paths:
                number += 1
                unique = f"{label} [{number}]"
                while unique in reserved:
                    number += 1
                    unique = f"{label} [{number}]"
            stack.append((level, unique))
            paths.add(parents + (unique,))
        record["headings"] = [title for _, title in stack]


def _block_records(body, eligible, items):
    records, owners, optional_refs = [], {}, set()
    previous = eligible
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            raise OwnershipError
        start, end, kind, refs = (item.get(key) for key in ("start_byte", "end_byte", "kind", "docling_refs"))
        if (type(start) is not int or type(end) is not int or not previous <= start < end <= len(body)
                or body[previous:start].strip() or not isinstance(kind, str) or kind not in BLOCK_KINDS
                or not isinstance(refs, list)):
            raise OwnershipError
        block_id = f"block-{index + 1}"
        for ref in refs:
            if not isinstance(ref, str) or not ref.startswith("#/") or ref in owners:
                raise OwnershipError
            owners[ref] = block_id
        optional = item.get("docling_optional_refs")
        if not isinstance(optional, list) or any(not isinstance(ref, str) or ref not in refs for ref in optional):
            raise OwnershipError
        optional_refs.update(optional)
        supplement = item.get("supplement")
        if type(supplement) is not bool or (not refs and not supplement):
            raise OwnershipError
        record = {"id": block_id, "kind": kind, "start_byte": start, "end_byte": end,
                  "docling_refs": refs, "docling_optional_refs": optional, "supplement": supplement}
        if kind == "heading":
            title, level = item.get("title"), item.get("level")
            if not isinstance(title, str) or not title.strip() or type(level) is not int or not 1 <= level <= 6:
                raise OwnershipError
            record.update(title=" ".join(title.split()), level=level)
        records.append(record)
        previous = end
    if body[previous:].strip():
        raise OwnershipError
    return records, owners, optional_refs


def _literal_interval(kind, start, end):
    return {"id": kind, "kind": kind, "start_byte": start, "end_byte": end,
            "docling_refs": [], "docling_optional_refs": [], "supplement": True}


def records_for(raw, converted, mode, items):
    body = converted.body.encode("utf-8")
    eligible = converted.eligible_start_byte
    records = [_literal_interval("frontmatter", 0, eligible)] if eligible else []
    owners, optional_refs = {}, set()
    if mode == "markdown" and not converted.frontmatter_unclosed:
        blocks, owners, optional_refs = _block_records(body, eligible, items)
        if not records and blocks and blocks[0]["start_byte"] > 0:
            records.append(_literal_interval("separator", 0, blocks[0]["start_byte"]))
        records.extend(blocks)
    elif eligible < len(body):
        records.append(_literal_interval("literal", eligible, len(body)))
    _headings(records)
    if len(records) > 1 and records[0]["kind"] == "separator":
        records[0]["headings"] = records[1]["headings"]
    positions = {record[key] for record in records for key in ("start_byte", "end_byte")}
    raw_at = raw_boundaries(raw, converted.encoding, positions)
    codec = CODECS[converted.encoding][0]
    for record in records:
        start, end = record["start_byte"], record["end_byte"]
        raw_start, raw_end = raw_at[start], raw_at[end]
        decoded = raw[raw_start:raw_end].decode(codec).replace("\r\n", "\n").replace("\r", "\n")
        if body[start:end] != decoded.encode("utf-8"):
            raise OwnershipError
        record.update(raw_start_byte=raw_start, raw_end_byte=raw_end)
    return records, owners, optional_refs
