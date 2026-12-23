"""One fact's line for a model, built from parts that each name where their text is read from (SPEC-105; SPEC-327, B5).

A fact's line goes to the answer's model, to its check and to the reranker, and each of the three has its own consent for recordings. So the
line is never written from the store's fields directly. `graph.py` gives every text as a `Part` with its source and with what that source
needs of a consent; `FactLine.line` is the only place that puts text into a line, and it asks `Part.goes` for each part. A part that a job may
not have is left out and the fact stays; without its ends or its value there is no fact to say, and then the job gets no line.

A new field is a new `Field` of parts. A part without a source cannot be made.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Where the text of a part is read from.
FIXED = "fixed"              # a word of `VOCABULARY`, which the graph's code writes; any other word is looked up like a name
REGISTRY = "registry"        # a type, relation or member of the registry, which the owner approved
OWN = "own"                  # the fact's own note
NOTE = "note"                # another note of the graph
NAME = "name"                # the name of an object, from every note that gave it
NAMED = "named"              # a text that names somebody and whose object is not known: it is looked up among the names of the store
SOURCES = frozenset({FIXED, REGISTRY, OWN, NOTE, NAME, NAMED})

# What the graph's extraction writes about a fact by its own code (`kos_graph.extraction.evidence`, `draft`, `kos_graph.dates`): the kinds, the
# bases, the modalities, the marks and the rules of a reference date. `tests/test_a2_fact_line.py` compares it with that code.
KINDS = frozenset({"statement", "report", "proposal", "decision", "quotation"})
BASES = frozenset({"explicit", "derived", "hypothetical"})
MODALITIES = frozenset({"asserted", "reported", "proposed", "decided", "hypothesis", "uncertain", "conditional", "negated", "planned", "completed"})
MARKS = frozenset({"date_conflict", "date_unresolved", "doer_not_named", "end_not_named", "identity_unresolved", "number_unmatched",
                   "speaker_unconfirmed", "year_inferred"})
DATE_RULES = frozenset({"document_date", "meeting_date", "modified_time_weak", "none", "time_mention"})
VOCABULARY = KINDS | BASES | MODALITIES | MARKS | DATE_RULES

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")


def one_line(text: str) -> str:
    """A name or value as one line: line breaks and control characters become one space."""
    return _CONTROL.sub(" ", text).strip()


def goes(needs: tuple, consent) -> bool:
    """Whether a text with these `needs` may go to a job: for each of them a recording this consent names. A need with no digest is a text of
    unknown origin and goes only to a job that may receive every recording."""
    return consent.everything or all(any(consent.goes(digest) for digest in need) for need in needs)


@dataclass(frozen=True)
class Part:
    """A piece of text and its origin. `needs`: sets of the digests of recordings; a job's consent must name one of each set."""
    text: str
    source: str
    needs: tuple
    limit: int | None = None      # characters shown; None: all of them. Only a `NAME` is shortened to make a line fit

    def __post_init__(self) -> None:
        if self.source not in SOURCES or not isinstance(self.needs, tuple) or not isinstance(self.text, str):
            raise ValueError("a part of a fact's line names where its text is read from")

    def goes(self, consent) -> bool:
        return goes(self.needs, consent)

    def shown(self, cut: int) -> str:
        return one_line(self.text)[:cut if self.source == NAME else self.limit]


@dataclass(frozen=True)
class Field:
    """One of the line's fields after the statement: its label, a word of this code, and its parts."""
    label: str
    parts: tuple[Part, ...]
    joiner: str = ", "
    most: int | None = None       # at most so many of the parts a job may have
    counted: bool = False         # says how many are shown

    def __post_init__(self) -> None:
        if not all(isinstance(part, Part) for part in self.parts):
            raise ValueError("a field of a fact's line is made of parts")

    def shown(self, consent) -> str:
        texts = [part.shown(0) for part in self.parts if part.goes(consent)][:self.most]
        return f"{self.label} {self.joiner.join(texts)}" + (f" ({len(texts)})" if self.counted else "") if texts else ""


@dataclass(frozen=True)
class FactLine:
    """`task "x" — due date: D | from D | no longer current`, with the evidence's kind and fields around it when the fact has evidence."""
    fact: tuple                             # what the fact itself needs: its own note, when that is a recording
    subject: tuple[Part, Part]              # the type and the name
    relation: Part
    target: tuple[Part, Part] | None        # the other end of a link
    value: Part | None
    moment: Part
    current: bool
    head: tuple[Part, ...] = ()             # the kind and the basis
    fields: tuple[Field, ...] = ()
    room: int = 0                           # bytes
    longest: int = 0                        # characters of a name

    def refused(self, consent) -> str | None:
        """Which part without which there is no fact this consent does not cover: `fact`, `name` or `value`."""
        if not goes(self.fact, consent):
            return "fact"
        ends = [*self.subject, self.relation, *(self.target or ())]
        if not all(part.goes(consent) for part in ends) or self.value is not None and self.value.source == NAME and not self.value.goes(consent):
            return "name"
        return "value" if self.value is not None and not self.value.goes(consent) else None

    def line(self, consent) -> str | None:
        """The line for a job with this consent, within `room` bytes, or None when the fact cannot be said to it."""
        if self.refused(consent):
            return None

        def end(kind: Part, name: Part, cut: int) -> str:
            return f'{kind.shown(cut).replace("_", " ")} "{name.shown(cut)}"'

        head = [part.shown(0) for part in self.head if part.goes(consent)]
        fields = [text for text in (field.shown(consent) for field in self.fields) if text]
        cut = self.longest
        while True:
            body = f"{end(*self.subject, cut)} — {self.relation.shown(cut).replace('_', ' ')}"
            body += f" → {end(*self.target, cut)}" if self.target else f": {self.value.shown(cut)}"
            pieces = [f"{head[0]} ({head[1]})" if len(head) == 2 else head[0]] if head else []
            pieces += [body, *([self.moment.shown(0)] if self.moment.goes(consent) else []), "current" if self.current else "no longer current"]
            pieces += ["; ".join(fields)] if fields else []
            line = " | ".join(pieces)
            if len(line.encode("utf-8")) <= self.room or cut <= 8:
                return line
            cut -= 8
