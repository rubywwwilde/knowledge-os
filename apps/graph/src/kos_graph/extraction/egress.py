"""What a request may carry of other notes when the egress rule consents to listed sources only (SPEC-069 amendment 27).

A request carries, besides its note, names and aliases of index objects that came from other notes, and the inbox's entries. When the
note's allowance has `scope: listed`, every such block shows only what came from a source the same job may receive: a form of
`idx_keys` is allowed when the source of the run that added it is allowed, or when its run is not a note run (no `run_runs` row, as the
owner's). Code's matching after the call still uses the whole index, since it sends nothing.
"""

from __future__ import annotations

import dataclasses

from kos_graph import log
from kos_graph.extraction.normalize import normalise


def source_labels(store) -> dict:
    """The label of every source a form or an entry of this store may have come from, by raw digest (SPEC-104 A4, "Order of the labels"):
    `transcripts` when any row of the source is; else `text` when any row is `text`; else `unknown` when any row is (the source's note
    could not be read, or is gone); else (NULL rows only: earlier rows and fill runs) `text`."""
    seen: dict = {}
    for r in store.q("SELECT source_content_id, material FROM run_runs"):
        if r["source_content_id"]:
            seen.setdefault(r["source_content_id"].split(":", 1)[-1], set()).add(r["material"])
    return {digest: ("transcripts" if "transcripts" in rows else "text" if "text" in rows else "unknown" if "unknown" in rows else "text")
            for digest, rows in seen.items()}


def other_sources(store) -> list:
    """The sources to be judged in one call: `(digest raw hex, material)` pairs of the sources that are `text` or `transcripts`
    (amendment 34). A source of unknown material is never sent in `also`: `unknown_sources` names it, `judge` adds it as not allowed."""
    return sorted((digest, label) for digest, label in source_labels(store).items() if label != "unknown")


def unknown_sources(store) -> list:
    """The sources whose material is `unknown` (SPEC-104 A4): judged not allowed, whatever the rule says, without asking."""
    return sorted(digest for digest, label in source_labels(store).items() if label == "unknown")


def judge(also: dict | None, unknown) -> dict:
    """An answer's `also` (digest -> allowed) with each `unknown` source added as not allowed."""
    judged = dict(also or {})
    judged.update({digest: False for digest in unknown})
    return judged


def filtering(listed: bool, judged: dict | None) -> bool:
    """Amendment 34: the blocks are filtered when the scope is `listed` or any other source is judged not allowed (a text rule with
    `sources = "all"` says nothing of a transcript)."""
    return bool(listed or any(not allowed for allowed in (judged or {}).values()))


class Allowance:
    """The note's allowance under `scope: listed`, read fresh for each note run: which sources its blocks may show."""

    def __init__(self, store, own_content_id: str, judged: dict, scope: str = "listed"):
        self.store = store
        self.scope = scope
        self.own = own_content_id.split(":", 1)[-1]
        self.judged = dict(judged)
        self.forms_withheld = self.objects_withheld = self.entries_withheld = 0
        self._runs: dict = {}

    def content_ok(self, content_id) -> bool:
        digest = str(content_id).split(":", 1)[-1]
        return digest == self.own or bool(self.judged.get(digest))

    def run_ok(self, run) -> bool:
        if run is None:
            return True
        if run not in self._runs:
            row = self.store.one("SELECT source_content_id FROM run_runs WHERE run=?", (run,))
            self._runs[run] = row["source_content_id"] if row else None
        source = self._runs[run]
        return True if source is None else self.content_ok(source)

    def known(self, known):
        """The object as a block may show it: None when its name came from a source not allowed (left out entirely, with its label),
        else with only its allowed aliases. An alias is listed once by its normalised key, in the form of the first allowed row by
        `rowid`, and withheld (`forms_withheld`, per key) only when every row of its key is withheld (SPEC-069 amendment 28, revision 4)."""
        rows = self.store.q("SELECT form_kind, form, norm_key, run FROM idx_keys WHERE object_id=? ORDER BY rowid", (known.object_id,))
        names = [r for r in rows if r["form_kind"] == "name"]
        if names and not all(self.run_ok(r["run"]) for r in names):
            self.objects_withheld += 1
            self.forms_withheld += len({r["norm_key"] for r in rows if r["form_kind"] == "alias"}) + len(names)
            return None
        name_keys = {r["norm_key"] for r in names}
        keys, keep = [], {}                           # every alias key, and the form of its first allowed row
        for r in rows:
            if r["form_kind"] != "alias" or r["norm_key"] in name_keys:
                continue
            if r["norm_key"] not in keys:
                keys.append(r["norm_key"])
            if r["norm_key"] not in keep and self.run_ok(r["run"]):
                keep[r["norm_key"]] = r["form"]
        self.forms_withheld += len(keys) - len(keep)
        kept = [keep[k] for k in keys if k in keep]
        if kept == list(known.aliases):
            return known
        hint_keys = {normalise(h) for h in known.hints}
        return dataclasses.replace(known, aliases=kept, hints=[f for f in kept if normalise(f) in hint_keys])

    def log(self, run=None) -> None:
        log.event(7, "match", "BLOCKS_FILTERED", run=run, scope=self.scope, forms_withheld=self.forms_withheld,
                  objects_withheld=self.objects_withheld, entries_withheld=self.entries_withheld)
