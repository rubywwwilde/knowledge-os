"""An invented graph store and invented notes for the tests of SPEC-105: the persona Dauren Alzhanov and his team.

The store is made by the graph module's own migrations (`kos_graph.store.Store.open`, with `apps/graph/src` on `sys.path` in
this file only: that module imports the graph's log, errors and extraction schema), set to WAL by `Store.open` itself, and
filled with invented rows. The notes are indexed by the search child's own `Index` from hand-made cuts, so every unit has the
label, range and text the join reads.
"""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
GRAPH_SRC = APP.parent / "graph" / "src"
MARKER = "invented-lake-0001"


def graph_modules():
    """The graph's store module and its name keys, loaded with `apps/graph/src` on the path (tests only)."""
    if str(GRAPH_SRC) not in sys.path:
        sys.path.insert(0, str(GRAPH_SRC))
    from kos_graph import store
    from kos_graph.extraction import normalize

    return store, normalize


def cid(seed: str) -> str:
    return "sha256:" + hashlib.sha256(seed.encode()).hexdigest()


class Fixture:
    """A graph store in `folder` and a way to add objects, links and values to it."""

    def __init__(self, folder: Path, marker: str = MARKER) -> None:
        store, normalize = graph_modules()
        folder.mkdir(parents=True, exist_ok=True)
        self.store = store.Store.open(folder, write=True, lock=False)
        self.folder, self.marker, self.normalize = folder, marker, normalize
        self.conn = self.store.conn
        self.store.set_meta("test_lake_marker", marker)
        self.order = 0
        self.objects: dict[str, str] = {}
        self.members: dict[str, str] = {}
        self.conn.execute("BEGIN IMMEDIATE")

    # -- objects -------------------------------------------------------------------------------------------------------

    def run_row(self, run: str, source: str, material: str | None = None) -> None:
        """A `run_runs` row of the graph: a run of the note `source` (a content ID), read as `material` (`text`, `transcripts` or
        none, as a run written before the graph's migration `0005` has it)."""
        self.conn.execute("INSERT INTO run_runs (run, run_id, trigger, source_content_id, extractor_version, prompt_digest, "
                          "registry_version, model, started_at, material) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (run, run, "test", source, "e1", "p1", "r1", "invented", "2026-12-01T00:00:00Z", material))

    def key(self, lake: str, form: str, run: str | None, kind: str = "alias") -> None:
        """One more `idx_keys` row of an object (a later run storing the same form again, or another)."""
        number = next(o for o, lk in self.by_id().items() if lk == lake)
        norm = self.normalize.normalise(form)
        self.conn.execute("INSERT INTO idx_keys (object_id, form_kind, form, norm_key, latin_key, run) VALUES (?,?,?,?,?,?)",
                          (number, kind, form, norm, self.normalize.latin_key(norm), run))

    def by_id(self) -> dict[str, str]:
        return {object_id: lake for object_id, lake in self.conn.execute("SELECT object_id, lake_id FROM idx_objects")}

    def obj(self, name: str, type_key: str = "person", *, aliases: tuple[str, ...] = (), owner: bool = False, lake: str | None = None,
            ref: str | None = None, run: str | None = "run-1") -> str:
        """An object of the index, made by `run` (its name row and its object row carry it); returns its Lake ID."""
        number = len(self.objects) + 1
        lake = lake or f"lake-{number:04d}"
        object_id = f"obj-{number:04d}"
        self.conn.execute("INSERT INTO idx_objects (object_id, ref, type_key, name, lake_id, run, owner) VALUES (?,?,?,?,?,?,?)",
                          (object_id, ref or f"ref-{number}", type_key, name, lake, run, int(owner)))
        for kind, form in [("name", name), *[("alias", alias) for alias in aliases]]:
            norm = self.normalize.normalise(form)
            self.conn.execute("INSERT INTO idx_keys (object_id, form_kind, form, norm_key, latin_key, run) VALUES (?,?,?,?,?,?)",
                              (object_id, kind, form, norm, self.normalize.latin_key(norm), run))
        self.objects[name + "#" + str(number)] = lake
        self.objects[name] = lake
        return lake

    def member(self, key: str) -> str:
        lake = f"member-{len(self.members) + 1:03d}"
        self.conn.execute("INSERT INTO asrt_registry_ids (lake_marker, kind, key, lake_id, registry_version, mapped, at) "
                          "VALUES (?,?,?,?,?,?,?)", (self.marker, "member", key, lake, "r1", "{}", "2026-12-01T00:00:00Z"))
        self.members[key] = lake
        return lake

    def trash(self, lake: str) -> None:
        self.conn.execute("INSERT INTO asrt_emptied (lake_marker, lake_id, trashed_at) VALUES (?,?,?)",
                          (self.marker, lake, "2026-12-02T00:00:00Z"))

    # -- assertions ----------------------------------------------------------------------------------------------------

    def assertion(self, subject: str, relation: str, relation_kind: str, value_kind: str, value: str, *, content: str | None = None,
                  unit: str | None = None, byte_range: str | None = None, quote: str | None = None, epoch: int = 1,
                  status: str = "current", origin: str = "model", time_kind: str = "holds_at", valid_from: str | None = None,
                  valid_to: str | None = None, state: str = "written") -> str:
        self.order += 1
        key = f"asrt-{self.order:05d}"
        self.conn.execute(
            "INSERT INTO asrt_assertions (key, core, lake_marker, lake_id, state, subject_id, relation_key, relation_kind, "
            "value_kind, value, valid_from, valid_to, time_kind, precision, reference_rule, origin, file, content_id, note_epoch, unit, "
            "byte_range, quote, run, recorded_on, status, entry_order) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (key, key, self.marker, None, state, subject, relation, relation_kind, value_kind, value, valid_from, valid_to, time_kind,
             "day", "none", origin, "file-1", content or "none", epoch, unit, byte_range, quote, "run-1", "2026-12-01", status,
             self.order))
        return key

    def link(self, subject: str, relation: str, target: str, **more) -> str:
        return self.assertion(subject, relation, "link", "object", target, **more)

    def value(self, subject: str, relation: str, kind: str, value: str, **more) -> str:
        return self.assertion(subject, relation, "value", kind, value, **more)

    def commit(self) -> None:
        self.conn.execute("COMMIT")

    def close(self) -> None:
        try:
            self.conn.execute("COMMIT")
        except Exception:
            pass
        self.store.close()


# -- invented notes in the search index -------------------------------------------------------------------------------------


def add_note(index, content_id: str, units: list[dict], *, epoch: int = 1, kind: str = "text", topic: str = "Pilot week",
             file_ids: tuple[str, ...] = ("file-1",), in_trash: bool = False, reader: str = "harness") -> dict[str, dict]:
    """Index a note made of `units` (`id`, `text`, optional `anchor`, `family`, `ranges`: False for a note with no source ranges,
    `segments`: (first, last)). Returns the byte range of each unit's text, by id, for the assertions' `byte_range`."""
    from kos_search.cut import Cut, Meta, Unit

    cut_units, spans, position = [], {}, 0
    for ordinal, item in enumerate(units):
        text = item["text"]
        size = len(text.encode())
        start, end = position, position + size
        ranges = item.get("ranges", True)
        segments = item.get("segments")
        cut_units.append(Unit(unit_id=item["id"], family=item.get("family", "section"), note_start=start, note_end=end,
                              anchor=item.get("anchor"), source_start=start if ranges else None, source_end=end if ranges else None,
                              segment_first=segments[0] if segments else None, segment_last=segments[1] if segments else None,
                              context=item.get("context", "Pilot · Plan"), text=text, ordinal=ordinal))
        spans[item["id"]] = {"start": start, "end": end, "text": text}
        position = end + 2
    cut = Cut(reader, None, Meta(kind=kind, topic=topic), cut_units, [])
    note_id = "sha256:" + hashlib.sha256((content_id + str(epoch)).encode()).hexdigest()
    index.replace_note(content_id, note_id, epoch, position, cut)
    index.put_holders([(content_id, list(file_ids), in_trash)])
    return spans


def range_of(spans: dict, unit_id: str, quote: str) -> str:
    """The `start-end` byte range of `quote` in the unit, in the note's bytes."""
    span = spans[unit_id]
    at = span["text"].index(quote)
    start = span["start"] + len(span["text"][:at].encode())
    return f"{start}-{start + len(quote.encode())}"


def search_result(index, *content_ids: str, only: set[str] | None = None) -> dict:
    """A search answer as `rank` builds it from the index: the notes' units in order, ranked 1, 2, 3 ..."""
    from kos_search.rank import unit_answer

    notes, rank = [], 0
    for content_id in content_ids:
        units = []
        for row in index.note_units(content_id):
            if only is not None and row["unit_id"] not in only:
                continue
            rank += 1
            units.append(unit_answer(row, 1.0, {"words"}, {"unit"}, rank))
        if not units:
            continue
        note = index.note_rows([content_id])[content_id]
        notes.append({"contentId": content_id, "note": {"contentId": note["row"]["note_content_id"], "epoch": note["row"]["epoch"],
                                                        "bytes": 1}, "current": True, "fileIds": note["file_ids"], "kind": "text",
                      "docType": None, "topic": note["row"]["topic"], "score": 1.0, "units": units})
    return {"engines": {"words": "used", "exact": "used", "vectors": "used", "reranker": "used"},
            "index": {"notes": len(notes), "units": rank, "pendingVectors": 0}, "notes": notes}


def read_all(reader, operation_id, query, passages, index, request, transcripts, select=None):
    """The whole read of SPEC-106 in one call, as the tests of the block use it: `read`, the code's selection (or `select`, a
    function of the candidates and the seeds) and `finish`; the outcome."""
    from kos_search.graph import select_by_code

    got = reader.read(operation_id, query, passages, index, request, transcripts)
    if got.done:
        return got.outcome
    return reader.finish(got, (select or select_by_code)(got.candidates, got.seeds))
