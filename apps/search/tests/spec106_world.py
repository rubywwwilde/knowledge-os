"""Small invented graph worlds for the tests of SPEC-106: a list of objects and a list of assertions whose quotes are sentences of
one invented note, so a test states only what it is about."""

from __future__ import annotations

from types import SimpleNamespace

from graph_fixture import Fixture, add_note, cid, range_of, search_result
from kos_search.graph import GraphReader


def world(tmp_path, index, objects, assertions, *, text: str | None = None, note_kind: str = "text", name: str = "w"):
    """`objects`: `(name, type, flags)` with flags `owner` and `aliases`. `assertions`: dicts with `kind` (`link` or `value`),
    `subject`, `relation`, `target` (an object name) or `value` (a text/date), `quote`, and any of the Fixture's keywords
    (`status`, `valid_from`, `time_kind`, ...); `range_quote`: the text the byte range is taken from when the quote is not in
    the note. The note is one unit made of the quotes (or `text`). Returns a namespace of the reader, the content ID, the lakes by
    name, the assertion keys in order and the spans."""
    quotes = [item["quote"] for item in assertions if item.get("quote") and not item.get("range_quote")]
    body = text if text is not None else " ".join(dict.fromkeys(q + "." for q in quotes))
    content = cid(f"{name}-{tmp_path}")
    spans = add_note(index, content, [{"id": "u1", "anchor": f"{name}-f1", "text": body}], kind=note_kind)
    g = Fixture(tmp_path / "graph")
    lakes = {}
    for entry in objects:
        label, kind, *flags = entry
        options = flags[0] if flags else {}
        lakes[label] = g.obj(label, kind, aliases=tuple(options.get("aliases", ())), owner=bool(options.get("owner")))
    keys = []
    for item in assertions:
        extra = {k: v for k, v in item.items() if k not in ("kind", "subject", "relation", "target", "value", "quote", "range_quote",
                                                              "value_kind")}
        anchor = item.get("range_quote") or item["quote"]
        common = dict(content=content, unit="fragment:1", byte_range=range_of(spans, "u1", anchor), quote=item["quote"], epoch=1)
        common.update(extra)
        if item["kind"] == "link":
            keys.append(g.link(lakes[item["subject"]], item["relation"], lakes[item["target"]], **common))
        else:
            keys.append(g.value(lakes[item["subject"]], item["relation"], item.get("value_kind", "text"), item["value"], **common))
    g.close()
    return SimpleNamespace(reader=GraphReader(str(tmp_path / "graph")), content=content, lakes=lakes, keys=keys, spans=spans,
                           index=index, folder=tmp_path / "graph")


REQUEST = {"versions": "all", "filters": {}}


def passages_of_note(index, content, transcripts=True):
    from kos_search.answer import budget, passages_of

    passages, _ = passages_of(search_result(index, content), transcripts)
    passages, _ = budget(passages, index)
    return passages
