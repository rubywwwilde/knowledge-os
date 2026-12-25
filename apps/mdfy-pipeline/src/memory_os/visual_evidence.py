"""Validate evidence from a page model and locate it within its rendered answer."""

import re
from unicodedata import category, normalize

from .provenance import NativePage, assemble_body
from .section_evidence import credit_role_supported


MAX_PAGE_ANSWER = 32_000
MAX_CLAIMS = 16
MAX_CREDITS = 8
MAX_LINES = 200              # SPEC-108, R1: the most listed printed lines that complete a reading; more are counted left out
MAX_TAIL_CHECKED = 1000      # SPEC-108, D2: distinct listed lines past MAX_LINES compared with the text; more count as left out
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
        "lines": {"type": "array", "maxItems": MAX_LINES, "items": {"type": "string"}},
        "claims": {"type": "array", "maxItems": MAX_CLAIMS, "items": _record_schema(CLAIM_LIMITS)},
        "credits": {"type": "array", "maxItems": MAX_CREDITS,
                    "items": _record_schema(CREDIT_LIMITS, enums={"role": CREDIT_ROLES})},
    },
    "required": ["text", "lines", "claims", "credits"],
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


# An answer stored, or made by a test double, before SPEC-108 has no `lines`: it is valid, and only its quotes complete it.
_UNLISTED_KEYS = PAGE_SCHEMA["properties"].keys() - {"lines"}


def validate_visual_shape(answer) -> None:
    """Check the closed response schema before grounding at the PDF boundary."""
    if (type(answer) is not dict or answer.keys() not in (PAGE_SCHEMA["properties"].keys(), _UNLISTED_KEYS)
            or not _valid_text(answer["text"], MAX_PAGE_ANSWER, multiline=True)):
        raise ValueError("invalid_visual_evidence")
    # SPEC-108, R1: `lines` only helps; any list of strings is accepted, and what cannot complete the text is counted.
    if "lines" in answer and (type(answer["lines"]) is not list
                              or not all(type(line) is str for line in answer["lines"])):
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
    from . import vision_trace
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
        with vision_trace.reading("picture", ordinal, mode, diagram_retry):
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


# SPEC-108, R2: the typographic variants a page model writes for the same printed text.
_FOLD = {**dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-"), ord("\u00ad"): None,
         **dict.fromkeys(map(ord, "\u2018\u2019\u201a\u201b\u2032"), "'"),
         **dict.fromkeys(map(ord, "\u201c\u201d\u201e\u201f\u2033\u00ab\u00bb"), '"')}


def _fold(text: str) -> str:
    """Text as the completion compares it: NFKC, dashes, quotes and soft hyphens folded, case and runs of space ignored."""
    return " ".join(normalize("NFKC", text).translate(_FOLD).casefold().split())


def _holds(folded: str, part: str) -> bool:
    """Whether the folded `part` occurs in `folded` as whole words: "2" is not in "12"."""
    return re.search(r"(?<!\w)" + re.escape(part) + r"(?!\w)", folded) is not None


def _printed_lines(item: str) -> list[str]:
    """An item of `lines` or a quote as the printed lines it holds: split at line breaks, tabs made spaces, empty ones dropped."""
    return [line for line in (part.replace("\t", " ").strip() for part in _normalize_lines(item).split("\n")) if line]


def _unsafe_line(line: str, folded: str, paragraphs: list[str]) -> bool:
    return any(category(char) in {"Cc", "Cs", "Zl", "Zp"} for char in line) or any(par in folded for par in paragraphs)


def _restore_spaced_breaks(text: str, listed: list[str], quotes: list[str]) -> tuple[str, list[str]]:
    """Breaks for a text that is the listed lines with white space between them (a model that writes `lines` apart from
    `text` puts a space or two where the page breaks). Each place between two lines is judged by itself: white space
    becomes one line break; a place with nothing in it (a word or a number the page breaks) and a place inside a quote
    stay as they are. Returns the text and the listed lines that stand alone between white space, which the completion
    treats as present even where a kept place joins them to a neighbour. Changes only white space; never grows the text."""
    body = text.strip()
    if (not 2 <= len(listed) <= MAX_LINES or "\n" in body or "\r" in body
            or not any(char.isalpha() for char in body)):
        return text, []
    found, at = [], 0
    for line in listed:
        start = at
        while start < len(body) and body[start].isspace():
            start += 1
        if not body.startswith(line, start):
            return text, []
        found.append((start, start + len(line)))
        at = start + len(line)
    if at != len(body) or all(end == start for (_, end), (start, _) in zip(found, found[1:])):
        return text, []
    parts, last = [], 0
    for (_, end), (start, _) in zip(found, found[1:]):
        if end == start or any(body.find(quote, max(0, start - len(quote) + 1), end + len(quote) - 1) >= 0
                               for quote in quotes):
            continue
        parts.append(body[last:end])
        last = start
    edges = [(-1, -1), *found, (len(body) + 1, len(body) + 1)]
    alone = [line for line, before, (start, end), after in zip(listed, edges, found, edges[2:])
             if len(re.findall(r"\w", line)) < 3 and before[1] < start and end < after[0]]
    return text.replace(body, "\n".join([*parts, body[last:]]), 1), alone


def _restore_breaks(text: str, listed: list[str], quoted: list[str], quotes: list[str],
                    paragraphs: list[str], limit: int) -> str:
    """SPEC-127: insert breaks only for one exact, complete partition of a single joined reading."""
    body = text.strip()
    if not body or "\n" in body or "\r" in body or not any(char.isalpha() for char in body):
        return text
    partitions = set()
    for lines in (listed, quoted, listed + quoted):
        if 2 <= len(lines) <= MAX_LINES and sum(map(len, lines)) == len(body) and "".join(lines) == body:
            partitions.add(tuple(lines))
    if len(partitions) != 1:
        return text
    lines, = partitions
    if len(text) + len(lines) - 1 > limit:
        return text
    cut = 0
    for line in lines:
        if len(re.findall(r"\w", line)) < 3 or _unsafe_line(line, _fold(line), paragraphs):
            return text
        if cut:
            # Every match in this window crosses the cut. Preserve even repeated or overlapping quotes.
            for quote in quotes:
                width = len(quote) - 1
                if body.find(quote, max(0, cut - width), cut + width) >= 0:
                    return text
        cut += len(line)
    return text.replace(body, "\n".join(lines), 1)


def complete_text(answer: dict, native_text: str = "", limit: int = MAX_PAGE_ANSWER, *, scan: bool = True) -> tuple[dict, int, int]:
    """SPEC-108, R2: the printed lines the answer lists (`lines`), then the lines of the quotes of its claims and its
    credits, that its `text` lacks are text of the picture that `text` left out; each is added as its own line after the
    text, in that order, once. Comparisons fold typographic variants, case and spacing and match whole words; a line of
    fewer than three letters or digits is present only as a whole line. A line in the text or in the native text the
    reading is checked against is not added. Two listed lines merge only when they are the same line; a quote's line
    inside an added line is not added, and an added line inside a later line it merges with is replaced by it, in its
    place. The text comes first: a claim or credit whose quote an added line repeats no longer grounds and is dropped, and
    counted as any dropped record. A line that cannot be added without harm is counted left out: one holding a native
    paragraph of 40 or more characters (the reading would repeat native text), one with control characters, a listed
    line past `MAX_LINES` that neither the text, the native text nor an added line holds (each distinct line once, at most
    `MAX_TAIL_CHECKED` compared), and a line past `limit` characters of completed text. Returns the answer without `lines`
    (the same object when it had none and nothing changed), the number of lines added and the number left out (D2).
    Restored breaks precede recovery and count as neither additions nor losses: breaks where the listed lines join with
    nothing between them, or else, in a text that step leaves as it is, where they have white space between them and
    no quote of a claim or credit crosses the place (`_restore_spaced_breaks`). The caller checks the shape first."""
    paragraphs = [folded for folded in (_fold(part) for part in re.split(r"\n[^\S\n]*\n", _normalize_lines(native_text or "")))
                  if len(folded) >= 40]

    listed = [line for item in answer.get("lines", ()) for line in _printed_lines(item)]
    quotes = [record["quote"] for record in (*answer["claims"], *answer["credits"])]
    quoted = [line for quote in quotes for line in _printed_lines(quote)]
    text, alone = answer["text"], []
    if scan and not native_text and len(listed) <= MAX_LINES:
        text = _restore_breaks(text, listed, quoted, quotes, paragraphs, limit)
        if text == answer["text"]:
            text, alone = _restore_spaced_breaks(text, listed, quotes)
    if text != answer["text"]:
        answer = {**answer, "text": text}
    body, native = _fold(text), _fold(native_text or "")
    whole = {_fold(line) for line in [*text.splitlines(), *(native_text or "").splitlines(), *alone]}

    def short(folded: str) -> bool:
        return len(re.findall(r"\w", folded)) < 3   # a short line ("2", "B4") is present only as a whole line

    def present(folded: str) -> bool:
        if short(folded):
            return folded in whole
        return _holds(body, folded) or bool(native) and _holds(native, folded)

    def inside(part: str, other: str) -> bool:
        return part == other if short(part) else _holds(other, part)

    left_out = 0
    # Two listed lines are two printed lines: they merge only when they are the same line. A quote's line merges with a
    # line it is inside or that is inside it, since a quote repeats printed text.
    added: list[tuple[str, str, bool]] = []         # (line, folded, from a quote)
    for line, quote in [*((line, False) for line in listed[:MAX_LINES]), *((line, True) for line in quoted)]:
        if len(line) > limit:                       # can never fit: counted, not compared
            left_out += 1
            continue
        folded = _fold(line)
        if not folded or present(folded) or any(
                folded == other or (quote or by_quote) and inside(folded, other) for _, other, by_quote in added):
            continue
        if _unsafe_line(line, folded, paragraphs):
            left_out += 1
            continue
        held = [index for index, (_, other, by_quote) in enumerate(added) if (quote or by_quote) and inside(other, folded)]
        if held:                                    # a longer one holds added ones: it takes the first one's place
            added[held[0]] = (line, folded, quote)
            added = [entry for index, entry in enumerate(added) if index not in held[1:]]
        else:
            added.append((line, folded, quote))
    # Past the first 200, each distinct line counts once, and at most MAX_TAIL_CHECKED of them are compared (a model
    # repeating itself can list tens of thousands): one that neither the text, the native text nor an added line holds,
    # one too long to fit, and every distinct line past those is counted left out.
    recovered = {other for _, other, _ in added}
    joined = "\n".join(recovered)                # folded lines hold no line break: a match never spans two of them
    tail = list(dict.fromkeys((_fold(line), False) if len(line) <= limit else (line, True) for line in listed[MAX_LINES:]))
    left_out += len(tail[MAX_TAIL_CHECKED:]) + sum(
        1 for folded, long in tail[:MAX_TAIL_CHECKED]
        if long or folded and not (present(folded) or folded in recovered or not short(folded) and _holds(joined, folded)))
    added = [line for line, _, _ in added]
    answer = {key: value for key, value in answer.items() if key != "lines"} if "lines" in answer else answer
    kept, size = [], len(text.rstrip())
    for line in added:
        if size + 1 + len(line) > limit:
            break
        kept.append(line)
        size += 1 + len(line)
    left_out += len(added) - len(kept)
    if not kept:
        return answer, 0, left_out
    head = text.rstrip()
    return {**answer, "text": "\n".join([head, *kept] if head.strip() else kept)}, len(kept), left_out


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


