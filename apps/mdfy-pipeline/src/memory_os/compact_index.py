"""Serialize a compact v3 evidence index with canonical, byte-bounded records."""

import json

from .section_windows import SectionMapError


LINE_LIMIT = 2048
SECTIONS = ("spans", "cues", "claims", "concepts", "mentions")
FIELDS = ("statement", "title", "description", "keywords", "attribution", "actor",
          "due", "condition", "scope", "modality", "certainty",
          "force", "target", "value", "amount", "date", "author", "period", "party", "role", "summary")
KINDS = ("agreement", "proposal", "goal", "action", "open_question")
FACT_KINDS = ("identity", "event", "quantity", "requirement", "target")
# The outcome qualifiers and the fact fields are separate sets: an outcome row admits only qualifiers and a
# fact row only the fields of its kind, so extending the order widens nothing an earlier version accepts.
# `summary` (SPEC-076) is the field of a part record only: it is appended at the end of `FIELDS`, and both sets
# stay pinned to their present names.
QUALIFIERS = FIELDS[4:11]
FACT_FIELDS = FIELDS[11:20]

# The encoder emits JSON punctuation itself; these characters occur only in
# strings, or in negative numbers (which the index does not use).
_COMMENT_ESCAPES = str.maketrans({char: f"\\u{ord(char):04x}" for char in "-<>&"})


def encode_record(record):
    return json.dumps(record, ensure_ascii=False, separators=(",", ":"),
                      allow_nan=False).translate(_COMMENT_ESCAPES).encode("utf-8")


def checked_record(record):
    line = encode_record(record)
    if len(line) > LINE_LIMIT:
        raise SectionMapError("section_map_limit")
    return line


def fragment_records(number, start, end, sections):
    """Pack whole annotation tuples in section order."""
    if sections.keys() - set(SECTIONS):
        raise SectionMapError()
    head = ["fragment", number, start, end]
    pending = {}
    for section in SECTIONS:
        for row in sections.get(section, ()):
            rows = pending.setdefault(section, [])
            rows.append(row)
            if len(encode_record([*head, pending])) <= LINE_LIMIT:
                continue
            rows.pop()
            if not rows:
                del pending[section]
            yield checked_record([*head, pending])
            head = ["more", number]
            pending = {section: [row]}
            # A tuple can fit a continuation even when it cannot fit the
            # initial record's longer coordinates.
            if len(encode_record([*head, pending])) > LINE_LIMIT:
                raise SectionMapError("section_map_limit")
    yield checked_record([*head, pending])


def guide_records(row_id, kind, fields):
    if not fields or fields.keys() - set(FIELDS):
        raise SectionMapError()
    fields = {field: fields[field] for field in FIELDS if field in fields}
    line = encode_record(["guide", row_id, kind, fields])
    if len(line) <= LINE_LIMIT:
        yield line
        return
    yield checked_record(["guide", row_id, kind, {}])
    for field, value in fields.items():
        reference_lists = enumerate(value, 1) if field == "keywords" else ((None, value),)
        for ordinal, refs in reference_lists:
            head = ["guide-more", row_id, field, ordinal]
            overhead = len(encode_record([*head, []]))
            start = 0
            while start < len(refs):
                end = start
                size = overhead
                while end < len(refs):
                    size += len(str(refs[end])) + int(end > start)
                    if size > LINE_LIMIT:
                        break
                    end += 1
                # One reference longer than a line cannot be packed: take it alone, and the record check refuses it.
                if end == start:
                    end = start + 1
                yield checked_record([*head, refs[start:end]])
                start = end
