"""Validate evidence from a page model and locate it within its rendered answer."""

import re
from unicodedata import category

from .provenance import NativePage, assemble_body
from .section_evidence import credit_role_supported


MAX_PAGE_ANSWER = 32_000
MAX_CLAIMS = 16
MAX_CREDITS = 8
CLAIM_LIMITS = {"subject": 160, "relation": 120, "object": 240, "attribution": 160, "quote": 400}
CREDIT_LIMITS = {"role": 10, "value": 240, "quote": 400}
CREDIT_ROLES = ("title", "author", "date")


def _record_schema(fields: dict[str, int], *, enums: dict | None = None) -> dict:
    properties = {field: {"type": "string", "minLength": 1, "maxLength": limit}
                  for field, limit in fields.items()}
    for field, values in (enums or {}).items():
        properties[field]["enum"] = list(values)
    return {"type": "object", "properties": properties, "required": list(fields),
            "additionalProperties": False}


PAGE_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "maxLength": MAX_PAGE_ANSWER},
        "claims": {"type": "array", "maxItems": MAX_CLAIMS, "items": _record_schema(CLAIM_LIMITS)},
        "credits": {"type": "array", "maxItems": MAX_CREDITS,
                    "items": _record_schema(CREDIT_LIMITS, enums={"role": CREDIT_ROLES})},
    },
    "required": ["text", "claims", "credits"],
    "additionalProperties": False,
}


KINDS = ("diagram", "callouts", "chart", "scene", "text")
DIRECTIONS = ("forward", "both", "none")


def _strings(fields: dict[str, int], *, enums: dict | None = None, booleans=()) -> dict:
    properties = {field: {"type": "string", "maxLength": limit} for field, limit in fields.items()}
    for field, values in (enums or {}).items():
        properties[field] = {"type": "string", "enum": list(values)}
    for field in booleans:
        properties[field] = {"type": "boolean"}
    return {"type": "object", "properties": properties, "required": list(properties),
            "additionalProperties": False}


def _list(item: dict, limit: int) -> dict:
    return {"type": "array", "maxItems": limit, "items": item}


NODE_FIELDS = {"id": 32, "label": 200, "group": 200}
EDGE_FIELDS = {"from": 32, "to": 32, "label": 120}
CALLOUT_FIELDS = {"number": 8, "name": 200}
DESCRIBE_SCHEMA = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": list(KINDS)},
        "summary": {"type": "string", "maxLength": 300},
        "prose": {"type": "string", "maxLength": 4000},
        "nodes": _list(_strings(NODE_FIELDS), 64),
        "edges": _list(_strings(EDGE_FIELDS, enums={"direction": DIRECTIONS}), 128),
        "callouts": _list(_strings(CALLOUT_FIELDS, booleans=("drawn",)), 200),
        "chart": {
            "type": "object",
            "properties": {
                "unit": {"type": "string", "maxLength": 40},
                "categories": _list({"type": "string", "maxLength": 120}, 64),
                "series": _list({"type": "object", "properties": {
                    "name": {"type": "string", "maxLength": 120},
                    "values": _list({"type": "string", "maxLength": 40}, 64)},
                    "required": ["name", "values"], "additionalProperties": False}, 8),
            },
            "required": ["unit", "categories", "series"], "additionalProperties": False,
        },
    },
    "required": ["kind", "summary", "prose", "nodes", "edges", "callouts", "chart"],
    "additionalProperties": False,
}


def _normalize_lines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _valid_text(value, limit: int, *, multiline: bool = False) -> bool:
    return type(value) is str and len(value) <= limit and not any(
        category(char) in {"Cc", "Cs", "Zl", "Zp"} and (not multiline or char not in "\n\r\t")
        for char in value
    )


def _validate_records(records, fields: dict[str, int], limit: int) -> None:
    if type(records) is not list or len(records) > limit:
        raise ValueError("invalid_visual_evidence")
    for record in records:
        if type(record) is not dict or record.keys() != fields.keys():
            raise ValueError("invalid_visual_evidence")
        for field, value in record.items():
            if (not _valid_text(value, fields[field], multiline=field == "quote")
                    or not value or value != value.strip()):
                raise ValueError("invalid_visual_evidence")
        if "role" in record and record["role"] not in CREDIT_ROLES:
            raise ValueError("invalid_visual_evidence")


def validate_visual_shape(answer) -> None:
    """Check the closed response schema before grounding at the PDF boundary."""
    if (type(answer) is not dict or answer.keys() != PAGE_SCHEMA["properties"].keys()
            or not _valid_text(answer["text"], MAX_PAGE_ANSWER, multiline=True)):
        raise ValueError("invalid_visual_evidence")
    _validate_records(answer["claims"], CLAIM_LIMITS, MAX_CLAIMS)
    _validate_records(answer["credits"], CREDIT_LIMITS, MAX_CREDITS)


# Strings that may hold line breaks and tabs; every other string refuses any control character.
MULTILINE_FIELDS = frozenset({"prose"})


def _conforms(value, schema: dict, name: str = "") -> bool:
    """Whether `value` fits the JSON-schema subset DESCRIBE_SCHEMA uses: the one source of every limit."""
    kind = schema["type"]
    if kind not in ("boolean", "string", "array", "object"):
        raise ValueError("unsupported_schema_type")
    if kind == "boolean":
        return type(value) is bool
    if kind == "string":
        return (type(value) is str and ("enum" not in schema or value in schema["enum"])
                and _valid_text(value, schema.get("maxLength", MAX_PAGE_ANSWER), multiline=name in MULTILINE_FIELDS))
    if kind == "array":
        return (type(value) is list and len(value) <= schema["maxItems"]
                and all(_conforms(item, schema["items"], name) for item in value))
    return (type(value) is dict and value.keys() == schema["properties"].keys()
            and all(_conforms(value[key], sub, key) for key, sub in schema["properties"].items()))


def validate_describe_shape(answer) -> None:
    """The closed `describe` schema: every key, types, lengths and counts. Raises ValueError."""
    if not _conforms(answer, DESCRIBE_SCHEMA):
        raise ValueError("invalid_visual_evidence")


def normalize_describe_answer(answer):
    """A copy of a `describe` answer with CR LF and then CR mapped to LF in every string.

    After the shape check only `prose` can hold a CR, because every other string refuses control characters;
    the rule names every string so that it does not rest on that.
    """
    if type(answer) is str:
        return _normalize_lines(answer)
    if type(answer) is list:
        return [normalize_describe_answer(item) for item in answer]
    if type(answer) is dict:
        return {key: normalize_describe_answer(value) for key, value in answer.items()}
    return answer


# The one definition of the three picture lines (`tests/fixtures/trace_samples/image.txt`): block, importance, keys.
PICTURE_EVENTS = {
    "started": ("PAGE_MODEL_STARTED", 8, ("picture", "mode", "language", "transcription")),
    "accepted": ("PAGE_MODEL_ACCEPTED", 9, ("picture", "mode", "kind", "characters", "reused")),
    "refused": ("PAGE_MODEL_REFUSED", 8, ("picture", "mode", "reason", "error_class", "child_end", "transport_error")),
}


def picture_event(event, outcome: str, **facts) -> None:
    """Write the one trace line a picture reading has for `outcome` (`started`, `accepted` or `refused`).

    The only writer of these lines for pictures: callers name an outcome, never a block. Keys come out in the
    definition's order; only counts, the ordinal, the mode and codes are written.
    """
    block, importance, keys = PICTURE_EVENTS[outcome]
    unknown = facts.keys() - set(keys)
    if unknown:
        raise ValueError(f"unknown picture event fact: {sorted(unknown)}")
    event(importance, block, function="read_picture", **{key: facts[key] for key in keys if key in facts})


def _reason_code(error) -> str:
    reason = error.args[0] if error.args else "model_error"
    return reason if isinstance(reason, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason) else "model_error"


def _class_code(error) -> str:
    return type(error).__name__[:30]


def read_picture(read, ordinal: int, png: bytes, event, *, mode: str, accept=None, language=None,
                 use_transcription=True, native_context: str = "", diagram_retry: bool = False):
    """One request of the shared picture reading in any mode, with its trace.

    `event(importance, block, **details)` is the caller's trace. `accept(answer)` is the caller's check of the
    answer: it returns the accepted reading (an object with a `text` and, for `describe`, a `kind`) or raises
    `ModelError` or `PdfReadError` with the reason. Without it the answer is accepted unchanged and returned.
    """
    from .converters.pdf_text import PdfReadError
    from .model_roles import ModelError
    language = getattr(read, "default_language", None) if language is None else language
    if mode == "describe":
        # The branch that changes the request: the reader's own `scan` text attached, withheld by the caller, or none yet.
        transcription = ("withheld" if use_transcription is not True
                         else "attached" if read.transcription_digest(ordinal) else "absent")
    else:
        transcription = "none"
    picture_event(event, "started", picture=ordinal, mode=mode, language=language or "none",
                  transcription=transcription)
    try:
        options = {}
        if native_context:
            options["native_context"] = native_context
        if diagram_retry:
            options["diagram_retry"] = True
        answer = read(ordinal, png, mode, language=language, use_transcription=use_transcription, **options)
        reading = answer if accept is None else accept(answer)
    except (ModelError, PdfReadError) as error:
        # How the transport child ended, when the refusal came from a dispatch: codes only.
        ended = {key: getattr(error, key) for key in ("child_end", "transport_error")
                 if isinstance(getattr(error, key, None), str)}
        picture_event(event, "refused", picture=ordinal, mode=mode, reason=_reason_code(error),
                      error_class=_class_code(error), **ended)
        if isinstance(error, PdfReadError):
            raise ModelError(_reason_code(error)) from error
        raise
    except Exception as error:
        # Unforeseen: name the class once, and refuse this reading only.
        picture_event(event, "refused", picture=ordinal, mode=mode, reason="unexpected_error",
                      error_class=_class_code(error))
        raise ModelError("unexpected_error") from error
    if accept is None:
        text = reading["prose"] if mode == "describe" else reading["text"]
        kind = reading["kind"] if mode == "describe" else None
    else:
        text, kind = reading.text, getattr(reading, "kind", None) if mode == "describe" else None
    facts = {"picture": ordinal, "mode": mode, "characters": len(text), "reused": 0}
    if kind:
        facts["kind"] = kind
    picture_event(event, "accepted", **facts)
    return reading


def read_describe(read, ordinal: int, png: bytes, event, *, accept=None, language=None, use_transcription=True):
    """One `describe` request: `read_picture` with `mode="describe"`."""
    return read_picture(read, ordinal, png, event, mode="describe", accept=accept, language=language,
                        use_transcription=use_transcription)


def _supported_credit(record: dict, text: str, index: int, *, mixed: bool) -> bool:
    role, value, quote = record["role"], record["value"], record["quote"]
    quote_end = index + len(quote)
    line_start = text.rfind("\n", 0, index) + 1
    line_end = text.find("\n", quote_end)
    if line_end < 0:
        line_end = len(text)
    if (value not in quote or "\n" in quote or text[line_start:index].strip()
            or text[quote_end:line_end].strip()):
        return False
    preceding = text[:index]
    opening = not mixed and index <= 1_200 and sum(bool(line.strip()) for line in preceding.splitlines()) <= 6
    return credit_role_supported(role, value, quote, opening=opening, allow_layout_fallback=False)


def _ground_records(records: list[dict], text: str, *, mixed: bool, allow_ungrounded: bool) -> list[dict]:
    accepted = []
    for record in records:
        record = {**record, "quote": _normalize_lines(record["quote"])}
        quote = record["quote"]
        index = text.find(quote)
        if (index < 0 or text.find(quote, index + 1) >= 0 or record in accepted
                or ("role" in record and not _supported_credit(record, text, index, mixed=mixed))):
            if allow_ungrounded:
                continue
            raise ValueError("invalid_visual_evidence")
        accepted.append(record)
    return accepted


def validate_visual_answer(answer, *, mixed: bool = False, allow_ungrounded: bool = False) -> dict:
    """Require an exact anchor in the page model's accepted answer for every record."""
    validate_visual_shape(answer)
    body = _normalize_lines(answer["text"]).strip()
    return {"text": body, **{
        kind: _ground_records(answer[kind], body, mixed=mixed, allow_ungrounded=allow_ungrounded)
        for kind in ("claims", "credits")
    }}


def visual_records(pages: tuple[NativePage, ...], visual_answers: dict[int, str],
                   evidence: dict[int | str, dict]) -> tuple[list[dict], list[dict]]:
    """Reground persisted records against the precise visual placement in the base body."""
    if type(evidence) is not dict:
        raise ValueError("invalid_visual_evidence")
    ranges = {}
    assemble_body(pages, visual_answers, visual_ranges=ranges)
    grounded: dict[str, list[dict]] = {"claims": [], "credits": []}
    normalized_keys = {}
    for key, entry in evidence.items():
        if type(key) not in {int, str}:
            raise ValueError("invalid_visual_evidence")
        page = int(key)
        if str(page) != str(key) or page not in ranges or page in normalized_keys:
            raise ValueError("invalid_visual_evidence")
        if type(entry) is not dict or entry.keys() != grounded.keys():
            raise ValueError("invalid_visual_evidence")
        normalized_keys[page] = entry
    for page in sorted(normalized_keys):
        text = visual_answers[page]
        answer = validate_visual_answer({**normalized_keys[page], "text": text},
                                        mixed=pages[page - 1].route == "mixed")
        if answer["text"] != text:
            raise ValueError("invalid_visual_evidence")
        start, end = ranges[page]
        for kind, records in grounded.items():
            for record in answer[kind]:
                quote = record["quote"]
                offset = start + len(text[:text.index(quote)].encode("utf-8"))
                stop = offset + len(quote.encode("utf-8"))
                if stop > end:
                    raise ValueError("invalid_visual_evidence")
                fields = {key: value for key, value in record.items() if key != "quote"}
                records.append({**fields, "evidence": {"quote": quote, "source": "page_model",
                                                       "page": page, "start_byte": offset, "end_byte": stop}})
    return grounded["claims"], grounded["credits"]


def attach_visual_evidence(toc: dict, claims: list[dict], credits: list[dict], *, scan_pages=None) -> None:
    """Attach each observation to the section covering its exact quote bytes."""
    for field, records in (("claims", claims), ("credits", credits)):
        for record in records:
            evidence = record["evidence"]
            if scan_pages is not None and evidence["page"] not in scan_pages:
                continue
            for section in toc.values():
                if section["start_byte"] <= evidence["start_byte"] < evidence["end_byte"] <= section["end_byte"]:
                    section.setdefault(field, []).append(record)
                    break
            else:
                if scan_pages is None:
                    raise ValueError("invalid_visual_evidence")
