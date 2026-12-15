"""Placing the proposals and instances of a staged run in the inbox (SPEC-074 "Proposals reach the inbox").

Called at step 12, inside the transaction that stores the draft: every proposal of the run that an item uses, and every instance, is placed, in item order.
A proposal resolved to a registry type is only recorded (`existing_type`). For each other proposal: a form of a `rejected`
entry of its kind suppresses it; a form of an open entry of its kind and level (and, for a subtype, parent) joins it (the
lowest entry ID when several share a key), following an entry merged into another entry; a suppressed proposal's form is added to the rejected entry; otherwise a new `pending` entry of origin `model` is made. A proposal no item of the run uses (SPEC-104 C10.3) is placed nowhere: it is counted `no_instance`. A run that ends `not_done` places
nothing, because it never reaches step 12.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kos_graph.inbox.keys import builtin_lake_id, proposal_keys, same_keys
from kos_graph.inbox.read import OPEN
from kos_graph.store import now_iso

KIND_OF_LEVEL = {"root": "object_type", "subtype": "object_type", "link": "link_type"}


def next_entry_id(store) -> str:
    row = store.conn.execute("SELECT COALESCE(MAX(CAST(SUBSTR(entry_id, 3) AS INTEGER)), 0) FROM inbox_entries").fetchone()
    return f"P-{row[0] + 1:04d}"


def add_form(store, entry_id: str, form: str, run: str | None) -> bool:
    """A form is added to its entry when its normalised key is new to it."""
    n, latin, stem = proposal_keys(form)
    if not n:
        return False
    cur = store.conn.execute("INSERT OR IGNORE INTO inbox_forms (entry_id, form, normalised, latin_key, stem_key, run) "
                             "VALUES (?,?,?,?,?,?)", (entry_id, form, n, latin, stem, run))
    return cur.rowcount == 1


@dataclass
class Placed:
    """What placing did, and the rows that need the stored draft's ID."""
    counts: dict = field(default_factory=lambda: {"proposals": 0, "instances": 0, "new": 0, "joined": 0, "suppressed": 0,
                                                  "existing_type": 0, "builtin": 0, "builtin_items": 0,
                                                  "no_instance": 0})
    proposal_rows: list = field(default_factory=list)
    instance_rows: list = field(default_factory=list)

    def record(self, store, draft_id: int, run: str, content_id: str, note_content_id: str) -> None:
        for key, entry, outcome, resolved in self.proposal_rows:
            store.conn.execute("INSERT INTO inbox_proposals (entry_id, run, draft_id, item_key, content_id, outcome, resolved_to) "
                               "VALUES (?,?,?,?,?,?,?)", (entry, run, draft_id, key, content_id, outcome, resolved))
        for r in self.instance_rows:
            store.conn.execute(
                "INSERT INTO inbox_instances (entry_id, run, draft_id, item_key, content_id, note_content_id, kind, level, written, "
                "name, quote, quote_found, unit, byte_start, byte_end, anchor) VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?,?,?)",
                (r["entry"], run, draft_id, r["key"], content_id, note_content_id, r["kind"], r["level"], r["written"], r["name"],
                 r["quote"], r["unit"], r["start"], r["end"], r["anchor"]))


def _entries(store) -> tuple:
    entries = {r["entry_id"]: r for r in store.q("SELECT * FROM inbox_entries ORDER BY entry_id")}   # lowest entry ID first (Amendment 1)
    forms: dict = {}
    for r in store.q("SELECT entry_id, normalised, latin_key, stem_key FROM inbox_forms"):
        forms.setdefault(r["entry_id"], []).append((r["normalised"], r["latin_key"], r["stem_key"]))
    return entries, forms


def _follow(entries: dict, row: dict) -> tuple:
    """Where a form of `row` leads: `("entry", row)` for an open entry (following merges), `("type", key)`, or None."""
    seen = set()
    while row is not None and row["entry_id"] not in seen:
        seen.add(row["entry_id"])
        if row["status"] in OPEN:
            return "entry", row
        if row["status"] != "merged" or not row["merged_into"]:
            return None
        if not row["merged_into"].startswith("P-"):
            return "type", row["merged_into"]
        row = entries.get(row["merged_into"])
    return None


def place(store, run: str, items: list, proposals: list) -> Placed:
    """Place the proposals of `items` (mutating them and the rows in `proposals` with `entry` and `outcome`) and collect the
    instance rows. The caller holds the store's transaction and records the rows once the draft has its ID."""
    entries, forms = _entries(store)
    placed = Placed()
    by_key = {p["key"]: p for p in proposals}
    entry_of: dict = {}          # proposal key -> (entry ID, outcome)
    used = {i["instance"].get("proposal_key") for i in items            # SPEC-104 C10.3: a proposal is used only by its instances
            if i["kind"] in ("object", "link") and i.get("instance") and i["instance"].get("proposal")}
    for item in items:
        if item["kind"] != "type_proposal":
            continue
        placed.counts["proposals"] += 1
        row = by_key[item["key"]]
        if item.get("builtin"):                  # SPEC-101 Amendment (a), A5: no entry, no form, no instance; the table has no outcome for it
            placed.counts["builtin"] += 1
            row["entry"], row["outcome"] = None, "builtin"
            item["entry"], item["outcome"] = None, "builtin"
            placed.proposal_rows.append((item["key"], None, "existing_type", builtin_lake_id(item["builtin"])))
            continue
        if item.get("existing"):
            placed.counts["existing_type"] += 1
            placed.proposal_rows.append((item["key"], None, "existing_type", item["existing"]))
            continue
        if item["key"] not in used:              # SPEC-104 C10.3: no entry, no form, no row; it joins and suppresses nothing
            placed.counts["no_instance"] += 1
            row["entry"], row["outcome"] = None, "no_instance"
            item["entry"], item["outcome"] = None, "no_instance"
            continue
        kind = KIND_OF_LEVEL[item["level"]]
        keys = proposal_keys(item["name"])
        parent = item.get("parent") if item["level"] == "subtype" else None
        outcome = entry_id = None
        for eid, e in entries.items():
            if e["kind"] == kind and e["status"] == "rejected" and any(same_keys(keys, k) for k in forms.get(eid, [])):
                outcome, entry_id = "suppressed", eid
                break
        if outcome is None:
            for eid, e in entries.items():
                if e["kind"] != kind or not any(same_keys(keys, k) for k in forms.get(eid, [])):
                    continue
                led = _follow(entries, e)
                if led is None:
                    continue
                if led[0] == "type":
                    outcome, entry_id = "existing_type", None
                    row["resolved_type"] = led[1]
                    break
                target = led[1]
                if target["level"] == item["level"] and (item["level"] != "subtype" or target["parent"] == parent):
                    outcome, entry_id = "joined", target["entry_id"]
                    break
        if outcome is None:
            entry_id = next_entry_id(store)
            n, latin, stem = keys
            store.conn.execute(
                "INSERT INTO inbox_entries (entry_id, kind, level, parent, name, normalised, latin_key, stem_key, definition, "
                "origin, status, created_run, created_at) VALUES (?,?,?,?,?,?,?,?,?,'model','pending',?,?)",
                (entry_id, kind, item["level"], parent, item["name"], n, latin, stem, item.get("definition"), run, now_iso()))
            entries[entry_id] = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (entry_id,))
            forms[entry_id] = []
            outcome = "new"
        if outcome in ("new", "joined", "suppressed") and add_form(store, entry_id, item["name"], run):
            forms.setdefault(entry_id, []).append(keys)
        if outcome == "existing_type":
            placed.counts["existing_type"] += 1
        else:
            placed.counts[outcome] += 1
        item["entry"], item["outcome"] = entry_id, outcome
        row["entry"], row["outcome"] = entry_id, outcome
        entry_of[item["key"]] = (entry_id, outcome)
        placed.proposal_rows.append((item["key"], entry_id, outcome, row.get("resolved_type")))
    placed.counts["builtin_items"] = sum(1 for i in items if i.get("builtin") and i["kind"] != "type_proposal")
    for item in items:
        instance = item.get("instance")
        if not instance or item["kind"] not in ("object", "link"):
            continue
        if instance.get("proposal"):
            entry_id, outcome = entry_of.get(instance.get("proposal_key"), (None, None))
            if outcome == "suppressed":
                item["entry"], item["suppressed"] = entry_id, True
                continue
            item["entry"] = entry_id
        else:
            entry_id = instance.get("entry")
        if not entry_id or not item.get("quote_found"):
            continue
        rng = item.get("byte_range") or (None, None)
        placed.counts["instances"] += 1
        placed.instance_rows.append({
            "entry": entry_id, "key": item.get("key", item["id"]), "kind": item["kind"], "level": instance["level"],
            "written": int(instance["level"] == "subtype"),
            "name": item.get("name") if item["kind"] == "object" else item.get("type_as_given"), "quote": item.get("quote"),
            "unit": item.get("unit"), "start": rng[0], "end": rng[1], "anchor": item.get("anchor")})
    return placed


def command_summary(store, command_run_id: str) -> dict:
    """The entries a `process` command touched, for its output line: for each, `entry`, `name`, `kind`, `level`, `parent`,
    `status`, `new` (made by this command), `instances` and `notes` of this command and `notes_total`; and the counts of
    proposals suppressed and resolved to an existing type."""
    from kos_graph.inbox import read
    runs = [r["run"] for r in store.q("SELECT run FROM run_runs WHERE run_id=? AND result='done'", (command_run_id,))]
    if not runs:
        return {"proposals": [], "proposals_suppressed": 0, "proposals_existing_type": 0, "proposals_builtin": 0}
    marks = ",".join("?" * len(runs))
    proposals = store.q(f"SELECT entry_id, outcome, resolved_to FROM inbox_proposals WHERE run IN ({marks})", runs)
    instances = store.q(f"SELECT entry_id, content_id FROM inbox_instances WHERE run IN ({marks})", runs)
    touched = sorted({p["entry_id"] for p in proposals if p["entry_id"]} | {i["entry_id"] for i in instances})
    totals = read.counts(store)
    rows = []
    for entry_id in touched:
        e = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (entry_id,))
        mine = [i for i in instances if i["entry_id"] == entry_id]
        rows.append({"entry": entry_id, "name": e["name"], "kind": e["kind"], "level": e["level"], "parent": e["parent"],
                     "status": e["status"], "new": e["created_run"] in runs, "instances": len(mine),
                     "notes": len({i["content_id"] for i in mine}), "notes_total": totals.get(entry_id, (0, 0))[0]})
    built = sum(1 for p in proposals if p["outcome"] == "existing_type" and str(p["resolved_to"] or "").startswith("system:"))
    return {"proposals": rows, "proposals_suppressed": sum(1 for p in proposals if p["outcome"] == "suppressed"),
            "proposals_existing_type": sum(1 for p in proposals if p["outcome"] == "existing_type") - built,
            "proposals_builtin": built}
