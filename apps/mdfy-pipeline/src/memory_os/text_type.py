"""Decide the document type by a request of its own over the source's rows (SPEC-071, Revisions 2 and 3).

The model is shown the document's eligible text as numbered rows, in order, from its start, and answers with
evidence of a meeting (the row and the words of the gathering, the people and the date) and with what type it is.
Code checks only that each piece's words occur in the cited row, normalized, and decides by `decide_doc_type`.
The claim is never published.
"""

import unicodedata
from dataclasses import dataclass, replace

from .description import (
    DOC_TYPE_RULE, MEETING_PARTS, TYPE_CLAIM, TYPE_KIND, TYPE_OPENING, TYPE_READ, TYPE_ROW_LIMIT, TYPE_SCHEMA,
    decide_doc_type,
)
from .model_roles import ModelError
from .section_models import _json_line

# A failure of the request itself after its retries: the type is then decided from the synthesis answer. Every
# other `ModelError` (budget, a changed source, authorization, egress, no model) ends the description as it does
# in any request.
_FALLBACK = frozenset({"section_map_invalid", "model_answer_invalid", "model_answer_truncated", "model_unreachable",
                       "model_timeout"})


@dataclass(frozen=True)
class TypeRows:
    """The rows of the type request: the sent ones, the number of rows not sent and the character counts."""

    rows: tuple          # ((id, text), ...) as sent
    total_rows: int
    sent_characters: int
    total_characters: int
    dropped: int = 0     # pieces of the last answer that failed the evidence check (set after two rejections)

    @property
    def cut(self):
        return self.sent_characters < self.total_characters

    @property
    def rows_cut(self):
        return self.total_rows - len(self.rows)


def type_rows(body, spans, *, limit=TYPE_ROW_LIMIT):
    """One row per non-blank line of the eligible spans' text, trimmed, numbered `L1`, `L2`, … and cut at `limit`.

    The text of the eligible spans is joined in order as written; front matter and any ineligible span are not in
    it. Rows are taken while their text stays within `limit` characters; a first row longer than that is sent as
    its first `limit` characters."""
    raw = body.encode("utf-8")
    text = "".join(raw[span["start_byte"]:span["end_byte"]].decode("utf-8") for span in spans if span["eligible"])
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    sent, size = [], 0
    for ordinal, line in enumerate(lines, 1):
        if size + len(line) > limit:
            if not sent:
                sent.append((f"L{ordinal}", line[:limit]))
                size = limit
            break
        sent.append((f"L{ordinal}", line))
        size += len(line)
    return TypeRows(tuple(sent), len(lines), size, sum(len(line) for line in lines))


def type_system(kind, rows):
    """The system text of the type request, for `kind` `speech` or `text`."""
    text = TYPE_OPENING + TYPE_KIND[kind] + " "
    if rows.cut:
        text += (f"The rows are the opening of a longer document: {rows.sent_characters} of its "
                 f"{rows.total_characters} characters. ")
    return text + TYPE_READ + "\n" + DOC_TYPE_RULE + " " + TYPE_CLAIM


def type_user(rows):
    return "\n".join(_json_line({"id": identifier, "text": text}) for identifier, text in rows.rows)


class EvidenceError(ValueError):
    """A piece of the meeting claim is not a passage of a row that was sent (SPEC-071, Revision 3)."""

    check = "meeting_evidence"


def _normal(text):
    """Unicode NFC, then case folding, then NFC again (folding can leave a sequence that composes), then every run of
    white space made one space, none at either end. Nothing else is normalized: no markup, quotes, dashes or word
    forms."""
    folded = unicodedata.normalize("NFC", unicodedata.normalize("NFC", text).casefold())
    return " ".join(folded.split())


def _mark(character):
    return unicodedata.category(character).startswith("M")


def _occurs(words, text):
    """True when `words` occurs in `text` (both normalized) without cutting a character: the piece may not start
    with a combining mark, and the character just after a match may not be one. Every occurrence is tried."""
    if _mark(words[0]):
        return False
    start = text.find(words)
    while start >= 0:
        end = start + len(words)
        if end == len(text) or not _mark(text[end]):
            return True
        start = text.find(words, start + 1)
    return False


def _accept(answer, rows, state):
    """Check the type answer: its shape, then each piece of the claim, by string comparison only.

    A piece passes when its `row` is an ID of a row sent and its `words`, normalized, are not empty and occur in that
    row's text, normalized, without cutting a character. A failed piece rejects the answer. `state["dropped"]` is set afresh for each answer."""
    from .text_synthesis import _check_shape

    state["dropped"] = 0
    _check_shape(answer, TYPE_SCHEMA)
    claim = answer["meeting_record"]
    texts = {identifier: _normal(text) for identifier, text in rows.rows}
    failed = 0
    for part in MEETING_PARTS:
        for piece in claim[part]:
            words = _normal(piece["words"])
            # `not words` is a guard: the shape check already rejects white-space-only `words` (SPEC-071, open question 29).
            if not words or piece["row"] not in texts or not _occurs(words, texts[piece["row"]]):
                failed += 1
    if failed:
        state["dropped"] = failed
        raise EvidenceError("meeting evidence")
    counts = {part: len(claim[part]) for part in MEETING_PARTS}
    # A claim of date pieces alone passes the check but is no evidence of a meeting.
    refs = sum(counts.values()) if counts["gathering"] or counts["people"] else 0
    decided, reason = decide_doc_type(answer["doc_type"], refs)
    return {"proposed": answer["doc_type"], "decided": decided, "reason": reason, "meeting_refs": refs,
            "meeting_refs_dropped": 0, **{f"evidence_{part}": count for part, count in counts.items()}}


def ask_type(models, trace, body, spans, *, speech):
    """Ask the type request once for a description. Returns `(decision, rows)`, or `(None, rows)` when it failed.

    A failure after the request's retries leaves the decision to the synthesis answer; a budget failure and the
    other `ModelError`s propagate."""
    from .text_synthesis import _answered

    rows = type_rows(body, spans)
    if not rows.rows:
        return None, rows
    system = type_system("speech" if speech else "text", rows)
    state = {"dropped": 0}
    try:
        decision = _answered(models, trace, system, type_user(rows), TYPE_SCHEMA, {"phase": "type"},
                             lambda answer: _accept(answer, rows, state), (ValueError,), phase="type")
    except ModelError as error:
        if str(error) not in _FALLBACK:
            raise
        # The failed pieces of the second answer, when its own check rejected it. A second answer that could not
        # be read (the error carries its rejection) or a transport failure counts 0.
        counted = str(error) == "section_map_invalid" and not hasattr(error, "rejection")
        return None, replace(rows, dropped=state["dropped"] if counted else 0)
    return decision, rows
