"""Reading the inbox for a note run: the open entries shown to the model, the rejected ones it must not propose again, and the
forms by which a name typed in an answer is taken as an entry or as a registry type (SPEC-074 "One staged run").

The tables come with store step 3; a store below it, or an empty inbox, answers with nothing. Writing the inbox is the next
slices'.
"""

from __future__ import annotations

from kos_graph.extraction.normalize import normalise
from kos_graph.inbox.keys import builtin_of

OPEN = ("pending", "deferred", "accepted")
PENDING_LIMIT = 40
REJECTED_LIMIT = 100
NONE = "(none)"

_LATEST_FULL = ("SELECT r2.run FROM run_runs r2 WHERE r2.source_content_id = r.source_content_id AND r2.result = 'done' "
                "AND COALESCE(r2.mode, 'single') IN ('single', 'staged') ORDER BY r2.started_at DESC, r2.rowid DESC LIMIT 1")


def has_inbox(store) -> bool:
    return store.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='inbox_entries'").fetchone() is not None


def counts(store) -> dict:
    """`{entry_id: (notes, instances)}` counting only the latest `done` full run of each content."""
    if not has_inbox(store):
        return {}
    rows = store.q(f"SELECT i.entry_id AS entry_id, COUNT(DISTINCT i.content_id) AS notes, COUNT(*) AS instances "
                   f"FROM inbox_instances i JOIN run_runs r ON r.run = i.run WHERE r.run = ({_LATEST_FULL}) "
                   f"GROUP BY i.entry_id")
    return {r["entry_id"]: (r["notes"], r["instances"]) for r in rows}


_DONE_FULL = "r.result = 'done' AND COALESCE(r.mode, 'single') IN ('single', 'staged')"


def _ever_runs(store) -> dict:
    """`{(entry_id, content_id): (run, instances)}`: for each content that holds an instance of the entry in any done full run, its latest
    such run (SPEC-101 Amendment (a), A1)."""
    rows = store.q(f"SELECT i.entry_id AS entry_id, i.content_id AS content_id, i.run AS run, COUNT(*) AS n, r.started_at AS started, "
                   f"r.rowid AS row FROM inbox_instances i JOIN run_runs r ON r.run = i.run WHERE {_DONE_FULL} "
                   f"GROUP BY i.entry_id, i.content_id, i.run")
    best: dict = {}
    for r in rows:
        key = (r["entry_id"], r["content_id"])
        order = (r["started"] or "", r["row"])
        if key not in best or order > best[key][0]:
            best[key] = (order, r["run"], r["n"])
    return {k: (v[1], v[2]) for k, v in best.items()}


def counts_ever(store) -> dict:
    """`{entry_id: (notes_ever, instances_ever)}`: the contents holding an instance of the entry in any done full run, and the entry's
    instances in each content's latest such run, summed (SPEC-101 Amendment (a), A1)."""
    if not has_inbox(store):
        return {}
    out: dict = {}
    for (entry, _content), (_run, n) in _ever_runs(store).items():
        notes, total = out.get(entry, (0, 0))
        out[entry] = (notes + 1, total + n)
    return out


def ever_instances(store, entry_id: str) -> list:
    """The instances `counts_ever` counts for an entry, in the order they were entered."""
    if not has_inbox(store):
        return []
    wanted = {(c, run) for (entry, c), (run, _n) in _ever_runs(store).items() if entry == entry_id}
    rows = store.q("SELECT * FROM inbox_instances WHERE entry_id = ? ORDER BY instance_id", (entry_id,))
    return [r for r in rows if (r["content_id"], r["run"]) in wanted]


def entry_builtin(store, row) -> str | None:
    """The built-in type an object-type entry's own name meets, else None (SPEC-101 Amendment (a), A5). No form counts: a form placement
    joined meets the entry's keys already, and one a merge copied in or `inbox add` gave is another name's."""
    return builtin_of(row["name"]) if row["kind"] == "object_type" else None


def _where(level: str, parent: str | None) -> tuple:
    if level == "subtype":
        return "level = ? AND parent = ?", (level, parent)
    return "level = ?", (level,)


def _shown_entry(store, allowance, row):
    """An open entry as a request under `scope: listed` may show it (SPEC-069 amendment 27): the entry itself when its origin is the pack or
    the owner or its first proposal came from an allowed source; else, when another of its proposals did, that proposal's name and
    definition; None when no allowed source proposed it."""
    if row["origin"] in ("pack", "owner"):
        return row
    props = store.q("SELECT content_id, draft_id, item_key FROM inbox_proposals WHERE entry_id=? ORDER BY proposal_id", (row["entry_id"],))
    ok = [p for p in props if allowance.content_ok(p["content_id"])]
    if not ok:
        return None
    if allowance.run_ok(row["created_run"]):
        return row
    for p in ok:
        d = store.one("SELECT draft_json FROM draft_drafts WHERE draft_id=?", (p["draft_id"],))
        if d is None:
            continue
        import json
        for item in json.loads(d["draft_json"]).get("items", []):
            if item.get("key") == p["item_key"]:
                return {**row, "name": item.get("name") or row["name"], "definition": item.get("definition") or row["definition"]}
    return None


def open_entries(store, level: str, parent: str | None = None, allowance=None, skip_builtin: bool = False) -> list:
    """Open entries (`pending`, `deferred`, `accepted`) of a level, most notes first, then entry ID, at most 40. `skip_builtin` leaves out
    the entries that meet a built-in type, before the cut (SPEC-101 Amendment (a), A4)."""
    if not has_inbox(store):
        return []
    where, args = _where(level, parent)
    rows = store.q(f"SELECT * FROM inbox_entries WHERE {where} AND status IN ('pending','deferred','accepted')", args)
    if skip_builtin:
        rows = [r for r in rows if entry_builtin(store, r) is None]
    if allowance is not None:
        shown = [_shown_entry(store, allowance, r) for r in rows]
        allowance.entries_withheld += sum(1 for r in shown if r is None)
        rows = [r for r in shown if r is not None]
    seen = counts(store)
    rows.sort(key=lambda r: (-seen.get(r["entry_id"], (0, 0))[0], r["entry_id"]))
    return rows[:PENDING_LIMIT]


def forms_of(store, entry_id: str) -> list:
    return [r["form"] for r in store.q("SELECT form FROM inbox_forms WHERE entry_id=? ORDER BY rowid", (entry_id,))]


def rejected_entries(store, level: str, parent: str | None = None) -> list:
    """Rejected entries of a level, the latest decision first, at most 100."""
    if not has_inbox(store):
        return []
    where, args = _where(level, parent)
    rows = store.q(f"SELECT e.*, COALESCE((SELECT MAX(d.decision_id) FROM inbox_decisions d WHERE d.entry_id = e.entry_id "
                   f"AND d.action = 'reject'), 0) AS last_decision FROM inbox_entries e WHERE {where} AND status = 'rejected' "
                   f"ORDER BY last_decision DESC, entry_id LIMIT {REJECTED_LIMIT}", args)
    return rows


def pending_block(store, level: str, parent: str | None = None, allowance=None) -> str:
    """`- <name>: <definition>` for each open entry of the level; `(none)` when there are none."""
    lines = [f"- {r['name']}: {r['definition'] or ''}".rstrip(": ").rstrip() for r in open_entries(store, level, parent, allowance, skip_builtin=True)]
    return "\n".join(lines) if lines else NONE


FORMS_SHOWN = 4


def latest_forms(store, entry_id: str, name_key: str, limit: int = FORMS_SHOWN) -> list:
    """The entry's forms other than its name, at most `limit`: the latest first by the run that added them (a run ID is a UUIDv7, so it
    orders by time; a form with no run is the oldest), then by the latest row of `inbox_forms` (SPEC-074 Amendment 1)."""
    rows = store.q("SELECT form, normalised, run, rowid AS row FROM inbox_forms WHERE entry_id=?", (entry_id,))
    rows = [r for r in rows if r["normalised"] != name_key]
    rows.sort(key=lambda r: (r["run"] or "", r["row"]), reverse=True)
    return [r["form"] for r in rows[:limit]]


def builtin_lines() -> list:
    """One line for each of the Lake's built-in types, for the object levels' do-not-propose block (no internal ID is written)."""
    from kos_graph.registry import BUILTIN_TYPES
    return [f"- {b[0]} (built into the app; never propose it)" for b in BUILTIN_TYPES]


def do_not_propose_block(store, level: str, parent: str | None = None, allowance=None) -> str:
    """For an object level, first a line for each built-in type; then `- <name>` and, after `; `, at most 4 other forms (the latest
    first) for each rejected entry of the level; `(none)` when there are none. Under `scope: listed` only forms whose run is allowed (or is no note run) are shown and an entry left with none is dropped."""
    lines = builtin_lines() if level in ("root", "subtype") else []      # SPEC-101 Amendment (a), A4: not counted in the limit, not filtered
    for r in rejected_entries(store, level, parent):
        if allowance is None:
            lines.append("- " + "; ".join([r["name"], *latest_forms(store, r["entry_id"], r["normalised"])]))
            continue
        forms = store.q("SELECT form, normalised, run, rowid AS row FROM inbox_forms WHERE entry_id=?", (r["entry_id"],))
        keep = [f for f in forms if allowance.run_ok(f["run"])]
        allowance.forms_withheld += len(forms) - len(keep)
        if not keep:
            allowance.entries_withheld += 1
            continue
        name = next((f["form"] for f in keep if f["normalised"] == r["normalised"]), None)
        rest = sorted((f for f in keep if f["normalised"] != r["normalised"]), key=lambda f: (f["run"] or "", f["row"]), reverse=True)
        first = [name] if name else ([rest[0]["form"]] if rest else [])
        others = [f["form"] for f in (rest if name else rest[1:])][:FORMS_SHOWN]
        lines.append("- " + "; ".join([*first, *others]))
    return "\n".join(lines) if lines else NONE


def form_index(store, level: str, parent: str | None = None) -> dict:
    """`{normalised form: ("entry", entry ID) | ("type", registry key)}` for the forms an answer may type an item by: the forms of
    the open entries of the level (under the root, for a subtype), and the forms of entries merged into another entry (that
    entry's, when open, else where it leads) or into a registry type (that type)."""
    if not has_inbox(store):
        return {}
    where, args = _where(level, parent)
    entries = {r["entry_id"]: r for r in store.q("SELECT * FROM inbox_entries")}
    out: dict = {}
    for r in store.q(f"SELECT * FROM inbox_entries WHERE {where}", args):
        target = _target(entries, r)
        if target is None:
            continue
        if target[0] == "type" and r["kind"] == "link_type" and entry_inverse(store, r):
            target = ("itype", target[1])       # merged with `--inverse` (SPEC-074 Amendment 4): typed so, the endpoints swap
        # a form that meets a built-in type never types an item (SPEC-101 Amendment (a), A5), whatever entry holds it
        forms = {normalise(f) for f in (*forms_of(store, r["entry_id"]), r["name"]) if builtin_of(f) is None}
        for form in forms:
            if form:
                out.setdefault(form, target)
    return out


def _target(entries: dict, row: dict) -> tuple | None:
    seen = set()
    while row is not None and row["entry_id"] not in seen:
        seen.add(row["entry_id"])
        if row["status"] in OPEN:
            return ("entry", row["entry_id"])
        if row["status"] not in ("merged", "applied") or not row["merged_into"]:     # an applied merge keeps its way (Amendment 4: an
            return None                                                            # inverse merge adds no alias, so its forms still need it)
        into = row["merged_into"]
        if not into.startswith("P-"):
            return ("type", into)
        row = entries.get(into)
    return None


def entry_inverse(store, row) -> bool:
    """Whether the entry is merged (or applied as merged) directly into a registry link class with `--inverse` (SPEC-074 Amendment 4):
    the latest `merge` decision's fields say so. Never for an entry merged into another entry (flags never chain)."""
    if row["status"] not in ("merged", "applied") or not row["merged_into"] or str(row["merged_into"]).startswith("P-"):
        return False
    d = store.one("SELECT fields_json FROM inbox_decisions WHERE entry_id=? AND action='merge' ORDER BY decision_id DESC",
                  (row["entry_id"],))
    if d is None or not d["fields_json"]:
        return False
    import json
    return bool(json.loads(d["fields_json"]).get("inverse"))


def merged_type_forms(store, level: str, parent: str | None = None) -> list:
    """`[((normalised, latin, stem), registry key, inverse)]` for the forms of entries merged into a registry type (through merges between
    entries): a proposal whose keys equal one is that type's, as one that names the type itself."""
    if not has_inbox(store):
        return []
    from kos_graph.inbox.keys import proposal_keys
    where, args = _where(level, parent)
    entries = {r["entry_id"]: r for r in store.q("SELECT * FROM inbox_entries")}
    out = []
    for r in store.q(f"SELECT * FROM inbox_entries WHERE {where} AND status IN ('merged', 'applied')", args):
        target = _target(entries, r)
        if target is not None and target[0] == "type":
            inverse = r["kind"] == "link_type" and target[1] == r["merged_into"] and entry_inverse(store, r)
            for form in {*forms_of(store, r["entry_id"]), r["name"]}:
                if builtin_of(form) is not None:
                    continue
                out.append((proposal_keys(form), target[1], inverse))
    return out


def counted_instances(store, entry_id: str) -> list:
    """The instances of an entry in the latest `done` full run of each content, in the order they were entered."""
    if not has_inbox(store):
        return []
    return store.q(f"SELECT i.* FROM inbox_instances i JOIN run_runs r ON r.run = i.run WHERE i.entry_id = ? "
                   f"AND r.run = ({_LATEST_FULL}) ORDER BY i.instance_id", (entry_id,))
