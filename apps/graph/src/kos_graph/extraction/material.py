"""The material of the runs already stored, relabelled once from their notes (SPEC-104 part A4). No model call; the Lake is only read.

Until SPEC-104 a recording the Harness described was read as `text` and stored so. A source's current note answers for every run of the
source (the kind belongs to the source's file): each source with no `transcripts` row is read once, whole, by `source.fetch_note`, and
its rows are set by the outcome. The caller has passed the test-Lake guard (`guard.connect_test_lake`) before it calls `relabel`.
"""

from __future__ import annotations

import time

from kos_graph import log
from kos_graph.errors import LakeError, LakeProtocolError, LakeRefused, MaterialCheckFailed
from kos_graph.extraction import note as note_mod, source as source_mod
from kos_graph.store import now_iso

META_KEY = "material_checked"
GONE = ("no_note", "file_trashed")          # the only two reasons for which the app's `read_note` says `found: false` and nothing is wrong


def operation_id() -> str:
    return log._STATE["operation_id"] or log.run_id()


def checked(store) -> bool:
    return store.meta(META_KEY) == "1"


def _sources(store, again: bool) -> list:
    sql = ("SELECT DISTINCT source_content_id FROM run_runs WHERE source_content_id IS NOT NULL AND source_content_id NOT IN "
           "(SELECT source_content_id FROM run_runs WHERE material='transcripts' AND source_content_id IS NOT NULL)")
    if not again:
        sql += " AND source_content_id NOT IN (SELECT source_content_id FROM run_material_checks)"
    return [r["source_content_id"] for r in store.q(sql + " ORDER BY source_content_id")]


def _outcome(client, content_id: str, reader):
    """`(kind, material, error_class)`: `read` (material), `refused`, `gone`, `unsettled` or `failed` (the class that failed, `-` for none)."""
    try:
        fetched = source_mod.fetch_note(client, content_id)
    except LakeRefused:
        return "unsettled", None, "-"                                  # a refusal of the call that does not pass by itself
    except LakeProtocolError as error:
        if getattr(error, "message", "") == "note digest":              # `fetch_note`'s own check of the note's digest
            return "unsettled", None, "-"
        return "failed", None, type(error).__name__
    except LakeError as error:                                          # unreachable, a server fault of the Lake
        return "failed", None, type(error).__name__
    except (KeyError, TypeError, ValueError, AttributeError) as error:  # an answer of the Lake that is not the shape it promises
        return "failed", None, type(error).__name__
    if not fetched.found:
        return ("gone", None, "-") if fetched.reason in GONE else ("failed", None, "-")
    if not fetched.final or fetched.state != "ready":
        return "unsettled", None, "-"
    try:
        return "read", note_mod.read_note_bytes(fetched.data, reader).material, "-"
    except (note_mod.ReaderRefused, KeyError, TypeError, ValueError, AttributeError):   # the reader cannot take this note: refused for good
        return "refused", None, "-"


def _set(store, source: str, to: str, where: str, args=()) -> int:
    """Set the material of the source's runs matching `where` to `to`, one change row each; the count of runs changed."""
    rows = store.q(f"SELECT run, material FROM run_runs WHERE source_content_id=? AND ({where})", (source, *args))
    for row in rows:
        store.conn.execute("INSERT INTO run_material_changes (run, source_content_id, from_material, to_material, at, operation_id) "
                           "VALUES (?,?,?,?,?,?)", (row["run"], source, row["material"], to, now_iso(), operation_id()))
    store.conn.execute(f"UPDATE run_runs SET material=? WHERE source_content_id=? AND ({where})", (to, source, *args))
    return len(rows)


def relabel(store, client, *, again: bool = False, reader=None) -> dict:
    """Read each source's note once and relabel its runs; returns the counts of `MATERIAL_RELABEL_FINISHED` (`checked(store)` says whether the flag is set).
    A source that failed for a reason that passes by itself raises `MaterialCheckFailed` (nothing of it written; earlier sources stay)."""
    started = time.perf_counter()
    sources = _sources(store, again)
    log.event(8, "store", "MATERIAL_RELABEL_STARTED", sources=len(sources), again=int(again))
    counts = {"sources_read": 0, "sources_transcripts": 0, "sources_text": 0, "sources_unknown": 0, "sources_unsettled": 0, "runs_relabelled": 0}
    for source in sources:
        kind, material, error_class = _outcome(client, source, reader)
        if kind == "failed":
            log.event(10, "store", "MATERIAL_RELABEL_FAILED", sources_read=counts["sources_read"], reason="material_check_failed",
                      error_class=error_class)
            raise MaterialCheckFailed()
        with store.tx():
            if kind == "read" and material == "transcripts":
                counts["runs_relabelled"] += _set(store, source, "transcripts", "material IS NULL OR material != 'transcripts'")
                counts["sources_transcripts"] += 1
            elif kind == "read":
                counts["runs_relabelled"] += _set(store, source, "text", "material = 'unknown'")
                counts["sources_text"] += 1
            else:                                                       # refused, gone or not settled: the rows are `unknown` meanwhile
                counts["runs_relabelled"] += _set(store, source, "unknown", "material IS NULL OR material = 'text'")
                counts["sources_unsettled" if kind == "unsettled" else "sources_unknown"] += 1
            if kind == "unsettled":                                     # not checked: a later command reads the source again (A4)
                store.conn.execute("DELETE FROM run_material_checks WHERE source_content_id=?", (source,))
            else:
                store.conn.execute("INSERT OR REPLACE INTO run_material_checks (source_content_id, outcome, material, checked_at, operation_id) "
                                   "VALUES (?,?,?,?,?)", (source, kind, material if kind == "read" else None, now_iso(), operation_id()))
        counts["sources_read"] += 1
    if counts["sources_unsettled"] == 0:
        with store.tx():
            store.set_meta(META_KEY, "1")
    elif checked(store):                                                # a source is unsettled again: the store is not checked
        with store.tx():
            store.set_meta(META_KEY, "0")
    log.event(8, "store", "MATERIAL_RELABEL_FINISHED", **counts, seconds=round(time.perf_counter() - started, 3))
    return counts


def ensure(store, client) -> dict | None:
    """`process` and `types apply` relabel once, first, when the store's flag is not set; None when it is (nothing is read)."""
    if checked(store):
        return None
    return relabel(store, client)
