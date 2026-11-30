"""The speech-only Brief of guide version 2: a kind on a statement and caps by transcript size.

The shared synthesis, editorial and source-review code takes an optional `SpeechBrief`; with it
absent their prompts, schemas and results are the native ones. Everything specific to speech
(the kind vocabulary, the caps, the added instructions, the schemas derived from the native
ones) lives here; the caps and the kind check are in `brief_rules`.
"""

from copy import deepcopy
from dataclasses import dataclass
from functools import cached_property

from ..text_source_review import SCHEMA as REVIEW_SCHEMA
from ..text_source_review import row_selector_schema
from ..text_synthesis import EDITORIAL_SCHEMA, FINAL_SCHEMA, OUTCOME_KINDS
from .brief_rules import caps, matched_kinds  # noqa: F401  (re-exported)

# Above this many transcript bytes (B) review cites evidence by row only. Its own constant: it
# equals the request limit's number today, but counts bytes of the transcript, not characters.
ROW_SELECTOR_BYTES = 60_000

_KIND = {"anyOf": [{"type": "null"}, {"type": "string", "enum": list(OUTCOME_KINDS)}]}


def _typed(item):
    properties = {**item["properties"], "kind": _KIND}
    return {**item, "properties": properties, "required": list(properties)}


def _capped(schema, brief, contents):
    schema = deepcopy(schema)
    schema["properties"]["chapters"]["maxItems"] = contents
    node = schema["properties"]["synthesis"]["properties"]
    node["overview"]["maxItems"] = brief
    node["overview"]["items"] = _typed(node["overview"]["items"])
    return schema


def _reviewed(row_selectors):
    schema = row_selector_schema() if row_selectors else deepcopy(REVIEW_SCHEMA)
    changes = schema["properties"]["overview"]["items"]["properties"]["row"]["anyOf"]
    changes[1] = _typed(changes[1])
    return schema


# What counts as a task in speech (DEC-012). It reaches every request of a description: the final,
# editorial and review ones through `_KIND_RULE`, the discovery and intermediate ones through the
# dispatcher's speech prompt, because outcomes are born there.
ACTION_RULE = (
    "An instruction spoken to others that nobody accepts and that names no person or role is not "
    "a task: describe it in the Brief or Contents as an instruction and never publish it as an "
    "action outcome. An action is for work someone accepts, including a first-person promise, "
    "conditional or not, whose actor is null, or work assigned to a named person or role after "
    "the moment. Assigned means the wording gives that person or role the work (an imperative "
    "addressed to them, \"X will\", \"X must\"); a possibility about a named person or role "
    "(\"X can\", \"X could\") is not an assignment and is at most a proposal. "
)

_KIND_RULE = (
    "\nGive each Brief statement a kind: agreement, proposal, goal, action or open_question, "
    "or null when it states none of these. State in the Brief every decision, every accepted or "
    "assigned follow-up, every proposal and every open choice that changes a next step, with its "
    "kind, and cite the evidence of the outcome it restates. Use the kind of that outcome. A typed "
    "statement restates outcomes of that one kind only: outcomes of different kinds go in separate "
    "statements. A statement of any other content has kind null. An actor is a name or role spoken in the source; otherwise "
    "its value is null. A first-person promise gives no actor, and a generic actor such as "
    "the speaker is never valid. " + ACTION_RULE
)


@dataclass(frozen=True)
class SpeechBrief:
    brief_cap: int
    contents_cap: int
    review_row_selectors: bool = False

    @classmethod
    def for_transcript(cls, transcript_bytes):
        return cls(*caps(transcript_bytes), review_row_selectors=transcript_bytes > ROW_SELECTOR_BYTES)

    @property
    def limits(self):
        return (f"The guide may hold at most {self.brief_cap} Brief statements and "
                f"{self.contents_cap} Contents chapters. ")

    @cached_property
    def final_schema(self):
        return _capped(FINAL_SCHEMA, self.brief_cap, self.contents_cap)

    @cached_property
    def editorial_schema(self):
        return _capped(EDITORIAL_SCHEMA, self.brief_cap, self.contents_cap)

    @cached_property
    def review_schema(self):
        return _reviewed(self.review_row_selectors)

    @property
    def final_prompt(self):
        return _KIND_RULE + self.limits

    editorial_prompt = final_prompt

    @property
    def review_prompt(self):
        return (_KIND_RULE + self.limits
                + "In a revision of a Brief statement set its kind; use null to keep the earlier "
                  "kind of a row you extend. Never add a statement or chapter beyond these counts.")
