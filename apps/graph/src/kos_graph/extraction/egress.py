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


def other_sources(store) -> list:
    """Every source a form or an entry of this store may have come from, to be judged in one call: `(digest raw hex, material)` pairs, a
    source being `transcripts` when any run of it was (amendment 34; an earlier row and a fill run read as `text`)."""
    found: dict = {}
    for r in store.q("SELECT source_content_id, material FROM run_runs"):
        if not r["source_content_id"]:
            continue
        digest = r["source_content_id"].split(":", 1)[-1]
        found[digest] = "transcripts" if "transcripts" in (r["material"], found.get(digest)) else "text"
    return sorted(found.items())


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
