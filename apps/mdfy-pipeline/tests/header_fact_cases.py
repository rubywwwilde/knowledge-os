"""Invented sources, scripted model answers and the golden notes of SPEC-020 for text and PDF.

`python -B tests/header_fact_cases.py` (from the module directory) rewrites `tests/fixtures/text_v6/*.md` and
`tests/fixtures/pdf_facts_v2/*.md` (`text_v4/` and `pdf_facts/` are the earlier writer's bytes: read, never written); `tests/test_header_facts.py` pins the writer to those bytes and reads them back.
"""

import json
from pathlib import Path
from time import monotonic

import pytest

from memory_os import door_steps
from memory_os.description import TYPE_SCHEMA
from memory_os.facts import IDENTITY, LIST_FIELDS, READ_ORDER
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.section_models import SECTION_SCHEMA
from memory_os.text_fragments import FRAGMENT_SCHEMA
from memory_os.text_synthesis import FINAL_SCHEMA

FIXTURES = Path(__file__).parent / "fixtures"
ROLE = ModelRoles(text_role=Role("text-fixture", "http://127.0.0.1", ""))
CATALOG = dict(doc_type="article", topic="Harbour works", summary="A fictional agreement.",
               tags=["harbour"], people=[], organizations=[], places=[])
FILLER = " ".join(f"The harbour keeps quay {n} open for visiting boats." for n in range(1, 201))

TEXT = (
    "# Harbour Works Agreement\nBy Wen Okafor\n15 January 2027\n\n"
    "This agreement is made on 14 January 2027 between Kestrel Shelving Ltd (the \"Supplier\") and "
    "Brightwater Ltd (the \"Client\"). It covers the period Q1 2027.\n\n"
    "The Client shall give the Supplier read-only access to the ledger by 1 March 2027. The Supplier should "
    "answer within 15 days of receiving it. The Supplier may not resell the data.\n\n"
    "The fee is EUR 14,200.50, payable in two parts. Requests are limited to 500 requests per minute.\n\n"
    "The default timeout is 30 s, set in section 4. The parameter `radius_m` has the default 500. "
    "See https://example.invalid/a?b=1 for the schedule.\n\n"
    "The council voted on 18 March.\n\n" + FILLER + "\n"
)


class Fact(dict):
    """A per-kind discovery record (SPEC-020); `kind` names the list it belongs to and is not part of the record."""

    kind = None


def fact(kind, statement, quotes, **fields):
    """A discovery record of its kind's list: only that kind's fields, an empty string where a value is absent.
    An identity record names its `field` by the value keyword (`title`, `author`, `date`, `period` or `party`)."""
    assert len(quotes) == 1, "a fact has exactly one quote"
    if kind == "identity":
        (name,) = [key for key in fields if key in IDENTITY]
        record = Fact({"field": name, "value": fields[name], "role": fields.get("role", ""), "quote": quotes[0]})
    else:
        record = Fact({"statement": statement, "quote": quotes[0],
                       **{name: fields.get(name, "") for name in LIST_FIELDS[kind][2:]}})
        assert set(fields) <= set(LIST_FIELDS[kind][2:]), "a field of another kind"
    record.kind = kind
    return record


def facts_object(records):
    """The `facts` object of an answer: the five lists. Records written as `fact(...)` go to their kind's list."""
    if isinstance(records, dict):
        return records
    lists = {kind: [] for kind in READ_ORDER}
    for record in records:
        lists[record.kind].append(dict(record))
    return lists


FACTS = [
    # Disagrees with the printed date, so code drops it (`identity_conflict`).
    fact("identity", "", ["This agreement is made on 14 January 2027"], date="14 January 2027"),
    fact("identity", "", ["Kestrel Shelving Ltd (the \"Supplier\")"], party="Kestrel Shelving Ltd", role="Supplier"),
    fact("identity", "", ["Brightwater Ltd (the \"Client\")"], party="Brightwater Ltd", role="Client"),
    fact("identity", "", ["It covers the period Q1 2027."], period="Q1 2027"),
    fact("requirement", "The Client gives read-only access to the ledger",
         ["The Client shall give the Supplier read-only access to the ledger by 1 March 2027"],
         force="shall", date="by 1 March 2027"),
    fact("requirement", "The Supplier answers in time", ["The Supplier should answer within 15 days of receiving it"],
         force="should", date="within 15 days of receiving it"),
    fact("requirement", "The Supplier does not resell the data", ["The Supplier may not resell the data"],
         force="may not"),
    fact("quantity", "The fee", ["The fee is EUR 14,200.50, payable in two parts"], amount="EUR 14,200.50"),
    fact("quantity", "The request limit", ["Requests are limited to 500 requests per minute"],
         amount="500 requests per minute"),
    fact("target", "The default timeout", ["The default timeout is 30 s, set in section 4"],
         target="section 4", value="30 s"),
    fact("target", "The radius parameter", ["The parameter `radius_m` has the default 500"],
         target="radius_m", value="500"),
    fact("target", "The schedule", ["See https://example.invalid/a?b=1 for the schedule"],
         target="https://example.invalid/a?b=1"),
    fact("event", "The council voted", ["The council voted on 18 March"], date="18 March"),
]


def roles_patch(monkeypatch, script):
    """Answer every request of the description through `script(kind, system, user, schema)`."""
    sent = []

    def ask(role, system, user, schema, timeout, **_):
        if schema == FRAGMENT_SCHEMA or schema == SECTION_SCHEMA:
            kind = "discovery"
        elif schema == FINAL_SCHEMA:
            kind = "final"
        elif schema == TYPE_SCHEMA:
            kind = "type"
        elif "catalog" in schema["properties"]:
            kind = "review"
        else:
            kind = "synthesis"
        sent.append((kind, system, user))
        if kind == "type":  # the type request (SPEC-071): the type the fixtures carry, and no meeting claim
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": CATALOG["doc_type"]}
        return script(kind, user)

    monkeypatch.setattr(Role, "ask", ask)
    return sent


def rows_of(user):
    return [json.loads(line) for line in user.splitlines()]


def text_script(facts=FACTS, split_at="The default timeout"):
    def answer(kind, user):
        rows = rows_of(user)
        if kind == "discovery":
            second = next(row["candidate"] for row in rows if row["text"].startswith(split_at))
            title = {"role": "title", "value": "Harbour Works Agreement", "quote": "# Harbour Works Agreement"}

            def entry(start, title_text, quote):
                return {"start": start, "title": title_text, "summary": "A fictional part.",
                        "credits": [title] if start == 1 else [],
                        "claims": [], "concepts": [], "mentions": [], "time_cues": [], "signals": [],
                        "passages": [{"quote": quote}]}
            return {"fragments": [entry(1, "Terms", "This agreement is made on 14 January 2027"),
                                  entry(second, "Limits", "The default timeout is 30 s")],
                    "facts": facts_object(facts)}
        if kind == "final":
            chapters = []
            for number, row in enumerate(rows, 1):
                refs = list(row["quotes"])[:1]
                chapters.append({"title": f"Part {number}", "summary": "A fictional chapter.", "evidence": refs,
                                 "fragment_ids": [row["fragment_id"]], "concepts": [],
                                 "facts": [item["id"] for item in row.get("facts", ())]})
            refs = [next(iter(row["quotes"])) for row in rows]
            return {**CATALOG, "chapters": chapters,
                    "synthesis": {"overview": [{"statement": "A fictional agreement.", "evidence": refs}],
                                  "outcomes": []}}
        return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}

    return answer


def text_item(tmp_path, source=TEXT):
    from test_text_route import source_item
    return source_item(tmp_path, source.encode())[0]


def describe_text(tmp_path, monkeypatch, source=TEXT, script=None, trace=None):
    item = text_item(tmp_path, source)
    sent = roles_patch(monkeypatch, script or text_script())
    events = [] if trace is None else trace
    result = door_steps.describe(item, ROLE, lambda importance, block, **facts: events.append((block, facts)),
                                 monotonic() + 60)
    return result, events, sent


def pdf_source(lines):
    from test_pdf_routes import fixture_pdf, text
    return fixture_pdf([b" ".join(text(line.encode(), y=380 - 14 * n) for n, line in enumerate(lines))])


PDF_LINES = [
    "Harbour Works Agreement",
    "By Wen Okafor",
    "Date: 14 January 2027",
    "Supplier: Kestrel Shelving Ltd",
    "The Client shall give access by 1 March 2027.",
    "The fee is EUR 14,200.50.",
    "Limit: 500 requests per minute.",
]
PDF_FACTS = [
    fact("identity", "", ["Supplier: Kestrel Shelving Ltd"], party="Kestrel Shelving Ltd", role="Supplier"),
    fact("requirement", "The Client gives access", ["The Client shall give access by 1 March 2027."],
         force="shall", date="by 1 March 2027"),
    fact("quantity", "The fee", ["The fee is EUR 14,200.50."], amount="EUR 14,200.50"),
    fact("quantity", "The request limit", ["Limit: 500 requests per minute."], amount="500 requests per minute"),
]
PDF_CREDITS = [
    {"role": "title", "value": "Harbour Works Agreement", "quote": "Harbour Works Agreement"},
    {"role": "author", "value": "Wen Okafor", "quote": "By Wen Okafor"},
    {"role": "date", "value": "14 January 2027", "quote": "Date: 14 January 2027"},
]


def describe_pdf(tmp_path, monkeypatch, lines=PDF_LINES, facts=PDF_FACTS, credits=PDF_CREDITS, trace=None,
                synthesis=None, keyword="Agreement"):
    path = tmp_path / "host_blob.pdf"
    data = pdf_source(lines)
    path.write_bytes(data)
    import hashlib
    digest = hashlib.sha256(data).hexdigest()
    item = {"kind": "pdf", "source": str(path), "sha256": digest, "epoch": 4}
    step = door_steps.convert(item, ROLE, lambda *args, **kwargs: None)
    assert step.outcome == "done", step
    item.update(note=json.dumps(step.note), provenance=json.dumps(step.provenance))

    def answer(kind, user):
        rows = rows_of(user)
        if kind == "discovery":
            return {"sections": [{"start": 1, "title": "The agreement", "summary": "A fictional agreement.",
                                  "keywords": [keyword], "credits": credits or [], "claims": []}],
                    "facts": facts_object(facts)}
        return {**CATALOG} if synthesis is None else synthesis

    sent = roles_patch(monkeypatch, answer)
    events = [] if trace is None else trace
    result = door_steps.describe(item, ROLE, lambda importance, block, **fields: events.append((block, fields)),
                                 monotonic() + 60)
    return result, events, sent


CASES = {"text_v6": ("text_v6", lambda tmp, patch: describe_text(tmp, patch)[0]),
         "pdf_facts_v2": ("pdf_facts_v2", lambda tmp, patch: describe_pdf(tmp, patch)[0])}

if __name__ == "__main__":
    import sys
    import tempfile
    sys.path.insert(0, str(Path(__file__).parent.parent / "scenarios"))
    for name, (folder, build) in CASES.items():
        with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
            result = build(Path(directory), patch)
            assert result.outcome == "done", result
            (FIXTURES / folder / "facts.md").write_text(result.note["markdown"], encoding="utf-8")
            print("wrote", folder)
