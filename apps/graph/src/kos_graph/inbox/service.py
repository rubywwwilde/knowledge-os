"""The inbox's functions (SPEC-074 "The inbox"): list, show, accept, merge, defer, reject, reopen and add, with the status table
and every refusal. The commands and the MCP tools call exactly these, so they give the same answers.

A function takes the store (read-only for `list` and `show`) and returns the command's answer object without `run_id`; a refusal
is `InboxRefused` (exit 6), raised before anything is written. No function opens the Lake or calls a model.
"""

from __future__ import annotations

import json
import re
import tomllib
import unicodedata

from kos_graph import log
from kos_graph.errors import InboxRefused
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import TABLE, normalise, similarity
from kos_graph.inbox import place, read
from kos_graph.inbox.keys import proposal_keys, same_keys
from kos_graph.registry import CODE_LINKS, KEY, RESERVED, compose_for_store, narrows_problem
from kos_graph.store import now_iso

STATUSES = ("pending", "deferred", "accepted", "merged", "rejected", "applied")
DEFAULT_STATUSES = ("pending", "accepted")
ENTRY_ID = re.compile(r"^P-\d{4,}$")
MAX_TEXT = 200
MAX_DEFINITION = 400
MAX_EXAMPLES = 10
PACK_FORMAT = "kos-graph.inbox-pack/1"
# The status table: the statuses an action may start from (any other cell is `entry_not_open`).
FROM = {"accept": ("pending", "deferred"), "merge": ("pending", "deferred"), "defer": ("pending",),
        "reject": ("pending", "deferred")}
KINDS = ("object_type", "link_type")
LEVELS = ("root", "subtype", "link")


def refuse(reason: str, entry: str = "-", **fields):
    log.event(9, "inbox", "INBOX_REFUSED", entry=entry, reason=reason)
    raise InboxRefused(reason, entry, **fields)


# ---- reading ----------------------------------------------------------------------------------------------------------


def _entry(store, entry_id) -> dict:
    row = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (entry_id,)) if read.has_inbox(store) and \
        isinstance(entry_id, str) else None
    if row is None:
        refuse("entry_unknown", str(entry_id))
    return row


def _last_run(store, row, instances) -> str | None:
    runs = [i["run"] for i in instances]
    if not runs:
        return row["created_run"]
    marks = ",".join("?" * len(runs))
    found = store.one(f"SELECT run FROM run_runs WHERE run IN ({marks}) ORDER BY started_at DESC, rowid DESC", runs)
    return found["run"] if found else row["created_run"]


def public(store, row, totals=None, ever=None) -> dict:
    instances = read.counted_instances(store, row["entry_id"])
    totals = totals if totals is not None else read.counts(store)
    ever = ever if ever is not None else read.counts_ever(store)
    notes, count = totals.get(row["entry_id"], (0, 0))
    notes_ever, instances_ever = ever.get(row["entry_id"], (0, 0))
    return {"entry": row["entry_id"], "kind": row["kind"], "level": row["level"], "parent": row["parent"], "name": row["name"],
            "forms": read.forms_of(store, row["entry_id"]), "definition": row["definition"], "origin": row["origin"],
            "status": row["status"], "notes": notes, "instances": count, "notes_ever": notes_ever,
            "instances_ever": instances_ever, "builtin": read.entry_builtin(store, row), "first_run": row["created_run"],
            "last_run": _last_run(store, row, instances), "release": row["release"], "merged_into": row["merged_into"],
            **({"narrows": entry_narrows(row)} if entry_narrows(row) is not None else {})}


def inbox_list(store, status=None) -> dict:
    wanted = list(status) if status else list(DEFAULT_STATUSES)
    rows = []
    if read.has_inbox(store):
        marks = ",".join("?" * len(wanted))
        rows = store.q(f"SELECT * FROM inbox_entries WHERE status IN ({marks}) ORDER BY entry_id", wanted)
    totals, ever = read.counts(store), read.counts_ever(store)
    return {"store_version": store.schema_version, "entries": [public(store, r, totals, ever) for r in rows]}


def _draft_item(store, cache, draft_id, key):
    if draft_id not in cache:
        row = store.one("SELECT draft_json FROM draft_drafts WHERE draft_id=?", (draft_id,))
        cache[draft_id] = json.loads(row["draft_json"]) if row else {"items": [], "given": {"labels": {}}}
    draft = cache[draft_id]
    return draft, next((i for i in draft["items"] if i.get("key", i["id"]) == key), None)


def _endpoint(store, index, draft, token) -> dict:
    roots = {i["id"]: i for i in draft["items"] if i.get("stage") == "roots" and i["kind"] == "object"}
    if token in roots:
        item = roots[token]
        instance = item.get("instance")
        return {"name": item.get("name"), "type": item.get("type") or (f"proposed:{instance['entry']}" if instance and
                                                                          instance.get("entry") else "proposed")}
    label = draft["given"]["labels"].get(token)
    if label:
        known = index.get(label)
        if known:
            return {"name": known.name, "type": known.type_key}
    if token == "M-REC":
        return {"name": None, "type": "meeting"}
    if token == "C-NOTE":
        return {"name": None, "type": "content"}
    return {"name": None, "type": None}


def _similar(store, row, reg, instances) -> list:
    index = ObjectIndex(store)
    pool = ([t for t in reg.object_types.values() if reg.staged_extractable(t)] if row["kind"] == "object_type"
            else [c for c in reg.classes.values() if c.kind == "link" and c.key not in CODE_LINKS])   # no system or made-by-code type
    forms = read.forms_of(store, row["entry_id"]) or [row["name"]]
    latins = [proposal_keys(f)[1] for f in forms]
    names = [i["name"] for i in instances if i["name"]]
    found = []
    for t in pool:
        hits = 0
        if row["kind"] == "object_type":
            hits = sum(1 for n in names if index.rule_hits(t.key, n))
        best = max((similarity(a, proposal_keys(b)[1]) for a in latins for b in (t.name, *t.aliases)), default=0.0)
        found.append({"key": t.key, "rule_hits": hits, "similarity": round(best, 3)})
    found.sort(key=lambda r: (-r["rule_hits"], -r["similarity"], r["key"]))
    return found[:3]


def inbox_show(store, entry, examples=5) -> dict:
    row = _entry(store, entry)
    n = 5 if examples is None else max(1, min(int(examples), MAX_EXAMPLES))
    instances = read.counted_instances(store, row["entry_id"])
    earlier = not instances                   # SPEC-101 Amendment (a), A1: an entry at zero shows its earlier readings' instances, marked
    if earlier:
        instances = read.ever_instances(store, row["entry_id"])
    notes = list(dict.fromkeys(i["content_id"] for i in instances))      # the contents `notes_ever` counts, when the examples are earlier
    ordered, seen = [], set()
    for i in instances:                       # one per note first, then by note order
        if i["content_id"] not in seen:
            seen.add(i["content_id"])
            ordered.append(i)
    ordered += [i for i in instances if i not in ordered]
    cache: dict = {}
    index = ObjectIndex(store)
    out = []
    for i in ordered[:n]:
        example = {"name": i["name"], "quote": i["quote"], "content_id": i["content_id"], "note_content_id": i["note_content_id"],
                   "unit": i["unit"], "byte_range": [i["byte_start"], i["byte_end"]], "anchor": i["anchor"], "earlier": earlier}
        if i["kind"] == "link":
            draft, item = _draft_item(store, cache, i["draft_id"], i["item_key"])
            if item is not None:
                example["endpoints"] = {"from": _endpoint(store, index, draft, item["from"]),
                                        "to": _endpoint(store, index, draft, item["to"])}
        out.append(example)
    definitions = [row["definition"]] if row["definition"] else []
    for p in store.q("SELECT draft_id, item_key FROM inbox_proposals WHERE entry_id=? ORDER BY proposal_id", (row["entry_id"],)):
        _, item = _draft_item(store, cache, p["draft_id"], p["item_key"])
        if item and item.get("definition") and item["definition"] not in definitions:
            definitions.append(item["definition"])
    reg = compose_for_store(store, [], False, writing=False).registry
    return {"store_version": store.schema_version, "entry": public(store, row), "definitions": definitions[:5], "notes": notes,
            "examples": out, "similar": _similar(store, row, reg, instances)}


def words_list(answer: dict) -> str:
    lines = [f"{e['entry']} {e['status']} {e['kind']} {e['level']} {e['name']} ({e['notes']} notes, {e['instances']} instances)"
             for e in answer["entries"]]
    return "\n".join(lines) if lines else "(no entries)"


def words_show(answer: dict) -> str:
    e = answer["entry"]
    lines = [f"{e['entry']} {e['status']} {e['kind']} {e['level']} {e['name']}: {e['definition'] or ''}",
             "Forms: " + "; ".join(e["forms"]),
             (f"Notes (earlier readings): {len(answer['notes'])}" if e["instances"] == 0 and answer["notes"] else f"Notes: {len(answer['notes'])}")]
    lines += [f"Example: {x['name']} | {x['quote']}" + (" (earlier reading)" if x.get("earlier") else "") for x in answer["examples"]]
    lines += [f"Similar: {s['key']} (rule hits {s['rule_hits']}, similarity {s['similarity']})" for s in answer["similar"]]
    return "\n".join(lines)


# ---- the open release -------------------------------------------------------------------------------------------------


def accepted_fields(store, entry_id: str) -> dict | None:
    row = store.one("SELECT fields_json FROM inbox_decisions WHERE entry_id=? AND action='accept' ORDER BY decision_id DESC",
                    (entry_id,))
    return json.loads(row["fields_json"]) if row and row["fields_json"] else None


def open_release(store) -> list:
    """The entries of the open release: `accepted`, or `merged` into a registry type, and not yet applied."""
    if not read.has_inbox(store):
        return []
    rows = store.q("SELECT entry_id, status, merged_into FROM inbox_entries WHERE release IS NULL AND status IN "
                   "('accepted','merged') ORDER BY entry_id")
    return [r["entry_id"] for r in rows if r["status"] == "accepted" or not str(r["merged_into"]).startswith("P-")]


def _release_types(store, exclude=None) -> dict:
    """What the accepted entries bring: `{kind: {key: {name, aliases, parent, domain, range}}}` for `object_type`, `link_class`
    and the widens as `widen`."""
    out = {"object_type": {}, "link_class": {}, "widen": {}}
    for r in store.q("SELECT entry_id FROM inbox_entries WHERE status='accepted' AND release IS NULL"):
        if r["entry_id"] == exclude:
            continue
        f = accepted_fields(store, r["entry_id"])
        if f:
            out[f["kind"]][f["key"]] = f
    return out


def _check_by_basis(by, basis, entry: str = "-") -> tuple:
    if by is None or not str(by).strip():
        refuse("by_missing", entry)
    if basis is None or not str(basis).strip():
        refuse("basis_missing", entry)
    if len(by) > MAX_TEXT:
        refuse("by_invalid", entry)
    if len(basis) > MAX_TEXT:
        refuse("basis_invalid", entry)
    return by, basis


def _norm(text: str) -> str:
    return " ".join(str(text).casefold().split())


def _taken(reg, release, kind: str, exclude_key=None) -> dict:
    """`{normalised name or alias: key}` of the types (or link classes) of a kind in the registry and the open release."""
    out: dict = {}
    if kind == "object_type":
        pool = [(t.key, t.name, t.aliases) for t in reg.object_types.values()]
        extra = release["object_type"]
    else:
        pool = [(c.key, c.name, c.aliases) for c in reg.classes.values() if c.kind == "link"]
        extra = release["link_class"]
    pool += [(k, f["name"], f.get("aliases", [])) for k, f in extra.items()]
    for key, name, aliases in pool:
        if key == exclude_key:
            continue
        for form in (name, *aliases):
            out.setdefault(_norm(form), key)
    return out


def _known_keys(reg, release) -> set:
    return {*reg.object_types, *release["object_type"]}


def _write_decision(store, entry_id, action, by, basis, fields, run_id) -> None:
    store.conn.execute("INSERT INTO inbox_decisions (entry_id, action, decided_by, basis, fields_json, decided_at, run_id) "
                       "VALUES (?,?,?,?,?,?,?)", (entry_id, action, by, basis, json.dumps(fields, sort_keys=True, ensure_ascii=False),
                                                  now_iso(), run_id))


def _decided(store, entry_id, action) -> int:
    status = store.one("SELECT status FROM inbox_entries WHERE entry_id=?", (entry_id,))["status"]
    n = len(open_release(store))
    log.event(9, "inbox", "INBOX_DECIDED", entry=entry_id, action=action, status=status, open_release=n)
    return n


def _need_from(row, action) -> None:
    if row["status"] not in FROM[action]:
        refuse("entry_not_open", row["entry_id"])


# ---- accept -----------------------------------------------------------------------------------------------------------


def _default_key(name: str, kind: str = "object_type") -> str:
    """SPEC-103 D(c): the name, normalised, each letter transliterated by `normalize.TABLE` with no loosening, NFKD with the combining marks
    dropped, every character outside `[a-z0-9]` made `_`, runs of `_` made one and the ends stripped, cut to 64; a key that starts with a digit
    takes the prefix `type_` (an object type) or `link_` (a link class). An empty key stays empty (the caller refuses it `bad_key`)."""
    text = "".join(TABLE.get(ch, ch) for ch in normalise(name))
    text = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    key = re.sub(r"_+", "_", re.sub(r"[^a-z0-9]", "_", text)).strip("_")[:64].strip("_")
    if key[:1].isdigit():
        key = (("link_" if kind == "link_type" else "type_") + key)[:64].strip("_")
    return key


def _merged_type(store, entry_id: str) -> str | None:
    """The registry type an entry merged (or applied as merged) leads to, following merges between entries; None when it leads to none."""
    seen, current = set(), entry_id
    while current and current not in seen:
        seen.add(current)
        e = store.one("SELECT status, merged_into FROM inbox_entries WHERE entry_id=?", (current,))
        if e is None or e["status"] not in ("merged", "applied") or not e["merged_into"]:
            return None
        if not str(e["merged_into"]).startswith("P-"):
            return e["merged_into"]
        current = e["merged_into"]
    return None


def _instance_endpoint_types(store, row, reg, merged_counts: bool = False) -> tuple:
    """The types of the endpoints of a link entry's instances in the latest drafts: `(domain, range)`; an endpoint that is a
    root-level instance counts as its entry's key when that entry is accepted or applied (with `merged_counts`, also as the type it was
    merged into, SPEC-074 Amendment 4's fit rule). Each instance's pair is also left in `pairs` of the answer's third member."""
    index = ObjectIndex(store)
    cache: dict = {}
    domain, rng, pairs = [], [], []

    def typed(draft, token):
        roots = {i["id"]: i for i in draft["items"] if i.get("stage") == "roots" and i["kind"] == "object"}
        if token in roots:
            item = roots[token]
            instance = item.get("instance")
            if instance and instance["level"] == "root":
                entry = instance.get("entry") or (store.one("SELECT entry FROM draft_items WHERE draft_id=? AND item_id=?",
                                                            (draft_id, item["key"])) or {}).get("entry")
                e = store.one("SELECT status FROM inbox_entries WHERE entry_id=?", (entry,)) if entry else None
                if e and merged_counts and e["status"] in ("merged", "applied"):
                    into = _merged_type(store, entry)
                    if into is not None:
                        return into
                if e and e["status"] in ("accepted", "applied"):
                    f = accepted_fields(store, entry)
                    return f["key"] if f else None
                return None
            return item.get("type")
        label = draft["given"]["labels"].get(token)
        if label:
            known = index.get(label)
            return known.type_key if known else None
        return {"M-REC": "meeting", "C-NOTE": "content"}.get(token)

    for i in read.counted_instances(store, row["entry_id"]):
        draft_id = i["draft_id"]
        draft, item = _draft_item(store, cache, draft_id, i["item_key"])
        if item is None or item["kind"] != "link":
            continue
        a, b = typed(draft, item["from"]), typed(draft, item["to"])
        pairs.append((i["item_key"], a, b))
        if a and a not in domain:
            domain.append(a)
        if b and b not in rng:
            rng.append(b)
    return (domain, rng, pairs) if merged_counts else (domain, rng)


def inbox_accept(store, run_id, entry, by=None, basis=None, name=None, key=None, parent=None, definition=None,
                 aliases=None, domain=None, range=None) -> dict:           # noqa: A002 - `range` is the tool's property
    row = _entry(store, entry)
    by, basis = _check_by_basis(by, basis, row["entry_id"])
    _need_from(row, "accept")
    suggested = json.loads(row["suggested_json"] or "{}")
    reg = compose_for_store(store, [], False, writing=False).registry
    release = _release_types(store, exclude=row["entry_id"])
    known = _known_keys(reg, release)
    forms = read.forms_of(store, row["entry_id"])
    entry_def = definition if definition is not None else suggested.get("definition") or row["definition"]
    if entry_def is not None and len(entry_def) > MAX_DEFINITION:
        refuse("definition_too_long", entry)
    if row["widens"]:
        fields = _accept_widen(store, row, reg, release, known, suggested, entry_def, domain, range)
    elif row["kind"] == "object_type":
        fields = _accept_object(store, row, reg, release, suggested, forms, entry_def, name, key, parent, aliases)
    else:
        fields = _accept_link(store, row, reg, release, known, suggested, forms, entry_def, name, key, aliases, domain, range)
    with store.tx():
        store.conn.execute("UPDATE inbox_entries SET status='accepted' WHERE entry_id=?", (row["entry_id"],))
        _write_decision(store, row["entry_id"], "accept", by, basis, fields, run_id)
    _decided(store, row["entry_id"], "accept")
    return {"entry": row["entry_id"], "status": "accepted", "fields": fields, "open_release": open_release(store)}


def _check_name_key(entry, reg, release, kind, name, key) -> tuple:
    if not name or not str(name).strip():
        refuse("name_missing", entry)
    key = key or _default_key(name, kind)
    if not KEY.match(key) or key in RESERVED:
        refuse("bad_key", entry)
    taken_keys = {*reg.object_types, *reg.classes, *reg.members, *release["object_type"], *release["link_class"],
                  *release["widen"]}
    if key in taken_keys:
        refuse("key_taken", entry)
    if _norm(name) in _taken(reg, release, kind):
        refuse("name_taken", entry)
    return name, key


def _accept_object(store, row, reg, release, suggested, forms, definition, name, key, parent, aliases) -> dict:
    entry = row["entry_id"]
    name = name or suggested.get("name") or row["name"]
    name, key = _check_name_key(entry, reg, release, "object_type", name, key or suggested.get("key"))
    parent = parent or suggested.get("parent") or ("root" if row["level"] == "root" else row["parent"])
    if parent == "root":
        parent_key = "thing"
    else:
        known_parent = reg.object_types.get(parent)
        rel = release["object_type"].get(parent)
        if known_parent is None and rel is None:
            refuse("parent_unknown", entry)
        is_root = (known_parent.parent == "thing" and reg.extractable(known_parent)) if known_parent else rel["parent"] == "thing"
        if not is_root:
            refuse("parent_not_root", entry)
        parent_key = parent
    if not definition or not str(definition).strip():
        refuse("definition_missing", entry)
    taken = _taken(reg, release, "object_type")
    if aliases is None:
        aliases = aliases if aliases is not None else suggested.get("aliases")
    if aliases is None:
        aliases = [f for f in forms if _norm(f) != _norm(name) and _norm(f) not in taken]
    out = {"kind": "object_type", "name": name, "key": key, "parent": parent_key, "definition": definition.strip(),
           "aliases": list(dict.fromkeys(aliases))}
    narrows = entry_narrows(row)
    if narrows is not None and parent_key == "thing":            # SPEC-074 Amendment 6: accepted as it stands
        out["narrows"] = narrows
    return out


def entry_narrows(row) -> list | None:
    value = row["narrows"] if "narrows" in row.keys() else None
    return json.loads(value) if value else None


def _check_types(entry, known, values, reason) -> list:
    out = list(dict.fromkeys(values))
    if any(v not in known for v in out):
        refuse(reason, entry)
    return out


def _accept_link(store, row, reg, release, known, suggested, forms, definition, name, key, aliases, domain, range) -> dict:  # noqa: A002
    entry = row["entry_id"]
    name = name or suggested.get("name") or row["name"]
    name, key = _check_name_key(entry, reg, release, "link_type", name, key or suggested.get("key"))
    if not definition or not str(definition).strip():
        refuse("definition_missing", entry)
    dom = domain if domain is not None else suggested.get("domain")
    rng = range if range is not None else suggested.get("range")
    if dom is None or rng is None:
        found_d, found_r = _instance_endpoint_types(store, row, reg)
        dom = found_d if dom is None else dom
        rng = found_r if rng is None else rng
    dom = _check_types(entry, known, dom, "domain_unknown")
    if not dom:
        refuse("domain_unknown", entry)
    rng = _check_types(entry, known, rng, "range_unknown")
    taken = _taken(reg, release, "link_type")
    if aliases is None:
        aliases = suggested.get("aliases")
    if aliases is None:
        aliases = [f for f in forms if _norm(f) != _norm(name) and _norm(f) not in taken]
    return {"kind": "link_class", "name": name, "key": key, "definition": definition.strip(), "aliases": list(dict.fromkeys(aliases)),
            "domain": dom, "range": rng}


def _accept_widen(store, row, reg, release, known, suggested, definition, domain, range) -> dict:      # noqa: A002
    entry, key = row["entry_id"], row["widens"]
    cls = reg.classes.get(key)
    if cls is None or cls.kind != "link":
        refuse("widens_unknown", entry)
    dom = _check_types(entry, known, domain if domain is not None else suggested.get("domain") or [], "domain_unknown")
    rng = _check_types(entry, known, range if range is not None else suggested.get("range") or [], "range_unknown")
    if all(d in cls.subject_types for d in dom) and all(r in cls.object_types for r in rng):
        refuse("widen_adds_nothing", entry)
    return {"kind": "widen", "key": key, "name": row["name"], "domain": dom, "range": rng,
            "definition": definition.strip() if definition and definition.strip() else None}


# ---- merge, defer, reject, reopen -------------------------------------------------------------------------------------


def _check_inverse_fit(store, row, reg, into: str) -> None:
    """SPEC-074 Amendment 4: the types of the instances' `to` endpoints must all fall in the target's subject types and those of their
    `from` endpoints in its object types (by compatibility, with the domain and range the composed registry with the open release gives);
    an endpoint whose entry is neither accepted, applied nor merged into a type does not fit. Refuses `inverse_does_not_fit`."""
    from kos_graph.inbox import release as release_mod
    entries = release_mod.release_entries(store, reg)
    rel = release_mod.hypothetical(reg, entries)
    composed = compose_for_store(store, [], False, writing=False, extra_releases=[rel] if rel else []).registry
    cls = composed.classes[into]
    _, _, pairs = _instance_endpoint_types(store, row, composed, merged_counts=True)
    for item_key, a, b in pairs:
        fits = a is not None and b is not None \
            and any(composed.compatible(b, s) for s in cls.subject_types) \
            and (not cls.object_types or any(composed.compatible(a, o) for o in cls.object_types))
        if not fits:
            refuse("inverse_does_not_fit", row["entry_id"], instance=item_key)


def inbox_merge(store, run_id, entry, into, by=None, basis=None, inverse=False) -> dict:
    row = _entry(store, entry)
    by, basis = _check_by_basis(by, basis, row["entry_id"])
    _need_from(row, "merge")
    reg = compose_for_store(store, [], False, writing=False).registry
    inverse = bool(inverse)
    if inverse and (row["kind"] != "link_type" or ENTRY_ID.match(str(into))):
        refuse("inverse_not_link", entry)       # a link entry into a registry link class only; flags never chain
    if ENTRY_ID.match(str(into)):
        if into == row["entry_id"]:
            refuse("merge_into_itself", entry)
        target = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (into,))
        if target is None or target["status"] not in read.OPEN:
            refuse("merge_target_unknown", entry)
        if target["kind"] != row["kind"]:
            refuse("merge_kind_mismatch", entry)
    else:
        target = None
        types = reg.object_types if row["kind"] == "object_type" else {k: c for k, c in reg.classes.items() if c.kind == "link"}
        others = reg.object_types if row["kind"] == "link_type" else {k: c for k, c in reg.classes.items() if c.kind == "link"}
        if into not in types:
            refuse("merge_kind_mismatch" if into in others else "merge_target_unknown", entry)
        if row["kind"] == "object_type" and reg.object_types[into].system:
            refuse("merge_target_unknown", entry)
        if inverse:
            if into not in reg.classes or reg.classes[into].kind != "link":
                refuse("inverse_not_link", entry)
            _check_inverse_fit(store, row, reg, into)
    with store.tx():
        if target is not None:                      # its forms and instances join that entry for good
            for f in read.forms_of(store, row["entry_id"]):
                place.add_form(store, target["entry_id"], f, row["created_run"])
            store.conn.execute("UPDATE inbox_instances SET entry_id=? WHERE entry_id=?", (target["entry_id"], row["entry_id"]))
        store.conn.execute("UPDATE inbox_entries SET status='merged', merged_into=? WHERE entry_id=?", (into, row["entry_id"]))
        _write_decision(store, row["entry_id"], "merge", by, basis, {"into": into, "inverse": inverse}, run_id)
    _decided(store, row["entry_id"], "merge")
    return {"entry": row["entry_id"], "status": "merged", "merged_into": into, "inverse": inverse,
            "open_release": open_release(store)}


def _simple(store, run_id, entry, by, basis, action, status) -> dict:
    row = _entry(store, entry)
    by, basis = _check_by_basis(by, basis, row["entry_id"])
    _need_from(row, action)
    with store.tx():
        store.conn.execute("UPDATE inbox_entries SET status=? WHERE entry_id=?", (status, row["entry_id"]))
        _write_decision(store, row["entry_id"], action, by, basis, {}, run_id)
    _decided(store, row["entry_id"], action)
    return {"entry": row["entry_id"], "status": status}


def inbox_defer(store, run_id, entry, by=None, basis=None) -> dict:
    return _simple(store, run_id, entry, by, basis, "defer", "deferred")


REJECT_WITH_LAKE = "kos-graph inbox reject --entry P --mcp URL --test-lake --by WHO --basis TEXT"


def inbox_reject(store, run_id, entry, by=None, basis=None, lake=None) -> dict:
    """SPEC-074 Amendment 6, item 8 (R2-B1): an entry of `origin: code` (a widening a retype proposed) is rejected only with the Lake
    (`lake`, the guarded session): its links are withdrawn in the same run. Without it, `lake_needed`, and nothing is written."""
    row = _entry(store, entry)
    if row["origin"] == "code" and lake is None:
        _check_by_basis(by, basis, row["entry_id"])
        refuse("lake_needed", row["entry_id"], command=REJECT_WITH_LAKE)
    out = _simple(store, run_id, entry, by, basis, "reject", "rejected")
    if row["origin"] == "code":
        from kos_graph import widening
        rows = widening.entry_assertions(lake, row["entry_id"])
        out["links_withdrawn"] = widening.withdraw(lake, rows, "widening_rejected", row["entry_id"], basis)
    return out


def inbox_reopen(store, run_id, entry, by=None, basis=None) -> dict:
    row = _entry(store, entry)
    by, basis = _check_by_basis(by, basis, row["entry_id"])
    status = row["status"]
    ok = status in ("deferred", "accepted", "rejected") or (status == "merged" and not str(row["merged_into"]).startswith("P-")
                                                            and row["release"] is None)
    if not ok:
        refuse("entry_not_open", row["entry_id"])
    if status == "accepted":
        mine = accepted_fields(store, row["entry_id"]) or {}
        for other in store.q("SELECT entry_id FROM inbox_entries WHERE status IN ('accepted','applied') AND kind='link_type' "
                             "AND entry_id<>?", (row["entry_id"],)):
            f = accepted_fields(store, other["entry_id"]) or {}
            if mine.get("key") in [*f.get("domain", []), *f.get("range", [])]:
                refuse("entry_in_use", row["entry_id"], used_by=other["entry_id"])
    with store.tx():
        store.conn.execute("UPDATE inbox_entries SET status='pending', merged_into=NULL WHERE entry_id=?", (row["entry_id"],))
        _write_decision(store, row["entry_id"], "reopen", by, basis, {"from": status}, run_id)
    _decided(store, row["entry_id"], "reopen")
    return {"entry": row["entry_id"], "status": "pending"}


# ---- add --------------------------------------------------------------------------------------------------------------

PACK_FIELDS = {"kind", "level", "name", "key", "definition", "parent", "aliases", "domain", "range", "widens", "narrows"}


def _clean_list(value, place, what="aliases") -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        refuse("bad_pack", place=place, field=what)
    return list(value)


def _pack_entries(text: str) -> list:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        refuse("bad_pack", place=0)
    if doc.get("format") != PACK_FORMAT or set(doc) - {"format", "entry"} or not isinstance(doc.get("entry", []), list):
        refuse("bad_pack", place=0)
    out = []
    for place_no, e in enumerate(doc.get("entry", []), 1):
        if not isinstance(e, dict) or set(e) - PACK_FIELDS or e.get("kind") not in KINDS:
            refuse("bad_pack", place=place_no)
        level = e.get("level") or ("link" if e["kind"] == "link_type" else "root")
        if level not in LEVELS or (e["kind"] == "link_type") != (level == "link"):
            refuse("bad_pack", place=place_no)
        for f in ("name", "definition"):
            if not isinstance(e.get(f), str) or not e[f].strip():
                refuse("bad_pack", place=place_no, field=f)
        for f in ("key", "parent", "widens"):
            if f in e and not isinstance(e[f], str):
                refuse("bad_pack", place=place_no, field=f)
        if level == "subtype" and not e.get("parent"):
            refuse("bad_pack", place=place_no, field="parent")
        out.append({"kind": e["kind"], "level": level, "name": e["name"], "definition": e["definition"].strip(),
                    "key": e.get("key"), "parent": e.get("parent"), "widens": e.get("widens"),
                    "aliases": _clean_list(e.get("aliases"), place_no), "domain": _clean_list(e.get("domain"), place_no, "domain"),
                    "range": _clean_list(e.get("range"), place_no, "range"), "place": place_no,
                    "narrows": _clean_list(e.get("narrows"), place_no, "narrows") if "narrows" in e else None})
    return out


def _suggested(e) -> dict:
    return {k: v for k, v in {"name": e["name"], "key": e.get("key"), "aliases": e.get("aliases") or None,
                              "domain": e.get("domain") or None, "range": e.get("range") or None,
                              "definition": e["definition"], "parent": e.get("parent")}.items() if v is not None}


def _check_add(store, reg, release, e) -> None:
    entry = "-"
    if e.get("narrows") is not None:              # SPEC-074 Amendment 6: only on a root object type, naming roots the model extracts
        if e["kind"] != "object_type" or e["level"] != "root" or narrows_problem(reg, e.get("key") or _default_key(e["name"], "object_type"), e["narrows"]):
            refuse("narrows_invalid", entry)
    if len(e["definition"]) > MAX_DEFINITION:
        refuse("definition_too_long", entry)
    if e.get("widens"):
        cls = reg.classes.get(e["widens"])
        if cls is None or cls.kind != "link":
            refuse("widens_unknown", entry)
        return
    if e.get("key"):
        taken_keys = {*reg.object_types, *reg.classes, *reg.members, *release["object_type"], *release["link_class"]}
        if not KEY.match(e["key"]) or e["key"] in RESERVED:
            refuse("bad_key", entry)
        if e["key"] in taken_keys:
            refuse("key_taken", entry)
    kind = e["kind"]
    names = _taken(reg, release, kind)
    if any(_norm(f) in names for f in [e["name"]]):
        refuse("name_taken", entry)
    if e["level"] == "subtype" or e.get("parent"):
        parent = e.get("parent")
        known = reg.object_types.get(parent)
        rel = release["object_type"].get(parent)
        if parent and parent != "root" and known is None and rel is None:
            refuse("parent_unknown", entry)
        if parent and parent != "root" and known is not None and not (known.parent == "thing" and reg.extractable(known)):
            refuse("parent_not_root", entry)


def _open_with_form(store, kind, e) -> dict | None:
    keys = [proposal_keys(f) for f in [e["name"], *e.get("aliases", [])]]
    for row in store.q("SELECT * FROM inbox_entries WHERE kind=? AND status IN ('pending','deferred','accepted') ORDER BY entry_id",
                       (kind,)):
        forms = [proposal_keys(f) for f in read.forms_of(store, row["entry_id"])] + [(row["normalised"], row["latin_key"], row["stem_key"])]
        if any(same_keys(k, f) for k in keys for f in forms):
            return row
    return None


def inbox_add(store, run_id, by=None, basis=None, pack=None, kind=None, level=None, name=None, definition=None, parent=None,
              widens=None, key=None, aliases=None, domain=None, range=None) -> dict:      # noqa: A002
    by, basis = _check_by_basis(by, basis)
    if pack is not None:
        entries = _pack_entries(pack)
    else:
        if not name or not str(name).strip():
            refuse("name_missing")
        if kind not in KINDS:
            refuse("kind_missing")
        if not definition or not str(definition).strip():
            refuse("definition_missing")
        lvl = level or ("link" if kind == "link_type" else "root")
        if lvl not in LEVELS or (kind == "link_type") != (lvl == "link"):
            refuse("bad_pack", place=1)
        if lvl == "subtype" and not parent:
            refuse("parent_unknown")
        entries = [{"kind": kind, "level": lvl, "name": name, "definition": definition.strip(), "key": key, "parent": parent,
                    "widens": widens, "aliases": list(aliases or []), "domain": list(domain or []), "range": list(range or []),
                    "place": 1}]
    reg = compose_for_store(store, [], False, writing=False).registry
    release = _release_types(store)
    for e in entries:
        _check_add(store, reg, release, e)
    added = []
    with store.tx():
        for e in entries:
            existing = _open_with_form(store, e["kind"], e)         # an open entry with the name or a form: options join it as a pack does
            origin = "pack" if pack is not None else "owner"
            if existing is not None:
                merged = {**json.loads(existing["suggested_json"] or "{}"), **_suggested(e)}
                if e.get("narrows") is not None:
                    store.conn.execute("UPDATE inbox_entries SET narrows=? WHERE entry_id=?", (json.dumps(e["narrows"]), existing["entry_id"]))
                store.conn.execute("UPDATE inbox_entries SET suggested_json=?, origin=? WHERE entry_id=?",
                                   (json.dumps(merged, sort_keys=True, ensure_ascii=False), origin, existing["entry_id"]))
                for f in [e["name"], *e["aliases"]]:
                    place.add_form(store, existing["entry_id"], f, run_id)
                entry_id, outcome = existing["entry_id"], "joined"
            else:
                entry_id, outcome = place.next_entry_id(store), "new"
                n, latin, stem = proposal_keys(e["name"])
                parent_value = e.get("parent") if e["level"] == "subtype" else None
                store.conn.execute(
                    "INSERT INTO inbox_entries (entry_id, kind, level, parent, name, normalised, latin_key, stem_key, definition, "
                    "origin, suggested_json, widens, status, created_run, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,?)",
                    (entry_id, e["kind"], e["level"], parent_value, e["name"], n, latin, stem, e["definition"], origin,
                     json.dumps(_suggested(e), sort_keys=True, ensure_ascii=False), e.get("widens"), run_id, now_iso()))
                if e.get("narrows") is not None:
                    store.conn.execute("UPDATE inbox_entries SET narrows=? WHERE entry_id=?", (json.dumps(e["narrows"]), entry_id))
                for f in [e["name"], *e["aliases"]]:
                    place.add_form(store, entry_id, f, run_id)
            _write_decision(store, entry_id, "add", by, basis, {"outcome": outcome, "origin": origin}, run_id)
            added.append({"place": e["place"], "outcome": outcome, "entry": entry_id})
    for a in added:
        _decided(store, a["entry"], "add")
    return {"added": added}
