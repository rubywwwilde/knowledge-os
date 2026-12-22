"""Invented notes and a stub of the compact reader for the extraction tests (no real model, no network)."""

from __future__ import annotations

import hashlib
import json

from kos_graph import registry
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.run import Params

FRONT = "---\nowner_secret: front-matter-only\n---\n\n"


class StubReader:
    """`read_note(raw)` answers what the pipeline's reader would for a note made by `make_note`."""

    def __init__(self):
        self.notes = {}

    def read_note(self, raw):
        if raw not in self.notes:
            raise ValueError("malformed compact note")
        return self.notes[raw]


def make_note(reader: StubReader, seed: str, body: str, *, doc_type="note", people=(), orgs=(), title=None, date=None,
              parties=(), outcomes=(), front=FRONT):
    """The note's bytes (unique by `seed`) and its registration in the stub reader."""
    raw = f"note:{seed}".encode()
    source = (front + body).encode()
    start = len(front.encode())
    fragments, cursor = [], start
    for n, paragraph in enumerate(body.split("\n\n"), 1):
        size = len(paragraph.encode())
        fragments.append({"id": n, "start": cursor, "end": cursor + size, "source": source[cursor:cursor + size],
                          "anchor": f"f{n}", "annotations": []})
        cursor += size + 2
    fragments[-1]["end"] = len(source)
    spans, guide = {}, []

    def span_for(text):
        at = source.find(text.encode(), start)
        if at < 0:
            return None
        fragment = next(f for f in fragments if f["start"] <= at < f["end"])
        sid = len(spans) + 1
        spans[sid] = {"id": sid, "fragment": fragment["id"], "start": at - fragment["start"],
                      "end": at - fragment["start"] + len(text.encode()), "text": text}
        return sid

    def identity(name, value, extra=None):
        sid = span_for(value)
        fields = {name: value, **(extra or {})}
        guide.append({"id": f"k{len(guide) + 1}", "kind": "identity", "fields": fields, "links": [], "indent": False,
                      "evidence": {name: [sid]} if sid else {}})

    if title:
        identity("title", title)
    if date:
        identity("date", date)
    for name, role in parties:
        identity("party", name, {"role": role} if role else None)
    for outcome in outcomes:
        guide.append({"id": f"o{len(guide) + 1}", "kind": outcome.get("kind", "action"),
                      "fields": {k: v for k, v in outcome.items() if k != "kind"}, "links": [], "indent": False, "evidence": {}})
    header = {"kind": "text", "doc_type": doc_type, "people": list(people), "organizations": list(orgs)}
    reader.notes[raw] = {"source": source, "header": header, "fragments": fragments, "spans": spans, "guide": guide,
                         "credits": [], "graph": {}, "markdown_sha256": hashlib.sha256(raw).hexdigest(),
                         "eligible_start": start}
    return raw


def answer(*items) -> str:
    return json.dumps({"items": list(items)}, ensure_ascii=False)


def obj(ident, type_, name, quote, match="new", aliases=(), **more):
    return {"id": ident, "kind": "object", "type": type_, "name": name, "aliases": list(aliases), "match": match,
            "quote": quote, **more}


def link(ident, type_, a, b, quote, **more):
    return {"id": ident, "kind": "link", "type": type_, "from": a, "to": b, "quote": quote, **more}


def value(ident, about, cls, val, quote, **more):
    return {"id": ident, "kind": "value", "about": about, "class": cls, "value": val, "quote": quote, **more}


def date(ident, about, written, kind, quote, **more):
    return {"id": ident, "kind": "date", "about": about, "as_written": written, "date_kind": kind, "quote": quote, **more}


def registry_base():
    return registry.load_with_base([])


def params(store, source=None, reader=None, **more):
    """The single run's parameters by default (SPEC-069's tests); a staged run names `passes="staged"`."""
    more.setdefault("passes", "single")
    registry_ = more.pop("registry", None) or registry_base()
    return Params(store=store, index=ObjectIndex(store), registry=registry_, run_id="00000000-0000-7000-8000-000000000009",
                  source=source, reader=reader, **more)
