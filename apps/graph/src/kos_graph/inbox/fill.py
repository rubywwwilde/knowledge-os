"""Filling from the draft (SPEC-074 "Filling from the draft"): which contents have something to fill, the simulation the preview
runs, and the fill run of the apply.

A fill run reads no note and calls no model. From a content's latest full draft it makes objects from the root-level instances of
entries that became types, and enters the links that the release brought into range, as a batch that only adds
(`complete: false`). It records coverage at its end: every type the draft held instances of is covered for that content and note.
A content whose draft holds only subtype-level instances gets a coverage-only fill: no object, no claim, no batch.
"""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field

from kos_graph import fault, log, retype as retype_mod
from kos_graph.extraction import STAGED_EXTRACTOR_VERSION, batch as batch_mod, conceptbar, draft as draft_mod, givenname, persist, reference as reference_mod
from kos_graph.extraction.draft import C_NOTE, M_REC, OWNER_LABEL, ikey
from kos_graph.extraction.note import Seeds
from kos_graph.inbox import fillpolicy, read, service
from kos_graph.inbox.memindex import MemIndex

WRITTEN = batch_mod.WRITTEN
FULL = f"SELECT r.* FROM run_runs r WHERE r.run = ({read._LATEST_FULL})"


# ---- reading the store ---------------------------------------------------------------------------------------------------


def latest_full_runs(store) -> list:
    """The latest `done` full run of each content (a fill or a backfill run is never one)."""
    if store.schema_version < 3:
        return []
    return store.q(f"SELECT r.* FROM run_runs r WHERE r.result = 'done' AND COALESCE(r.mode, 'single') IN ('single', 'staged') "
                   f"AND r.run = ({read._LATEST_FULL}) ORDER BY r.source_content_id")


def load_draft(store, run: str):
    row = store.one("SELECT * FROM draft_drafts WHERE run=? AND status='complete'", (run,))
    return (row, json.loads(row["draft_json"])) if row else (None, None)


def sort_key(draft: dict, content_id: str) -> tuple:
    """The order of `--all` (SPEC-069 amendment 25): by day, the resolved document date or else the date of the resolved weak date, then a
    document date first, then content ID."""
    ref = draft.get("reference") or {}
    return reference_mod.day_order((ref.get("document_date") or {}).get("resolved"),
                                   (ref.get("modified_at") or {}).get("resolved"), content_id)


def coverage_of(store, content_id: str, note_content_id: str) -> set:
    return {r["type_key"] for r in store.q("SELECT type_key FROM reg_coverage WHERE content_id=? AND note_content_id=?",
                                           (content_id, note_content_id))}


def coverage_how(store, content_id: str, note_content_id: str) -> dict:
    """`{type key: how}` (`draft` or `backfill`) of the coverage rows of a note."""
    return {r["type_key"]: r["how"] for r in store.q("SELECT type_key, how FROM reg_coverage WHERE content_id=? AND note_content_id=?",
                                                     (content_id, note_content_id))}


def _fill_drafts(store, full_run: str, done: bool) -> list:
    where = "r.result = 'done'" if done else "(r.result IS NULL OR r.result = 'not_done')"
    rows = store.q(f"SELECT d.draft_json FROM draft_drafts d JOIN run_runs r ON r.run = d.run WHERE r.from_run = ? "
                   f"AND r.mode = 'fill' AND {where} ORDER BY r.started_at DESC, r.rowid DESC", (full_run,))
    return [json.loads(r["draft_json"]) for r in rows]


def done_items(store, full_run: str) -> dict:
    """`{full item key: object ID or None}` of every item a `done` fill run of this full run took."""
    out: dict = {}
    for draft in _fill_drafts(store, full_run, True):
        for item in draft["items"]:
            if item.get("from_item"):
                out.setdefault(item["from_item"], item.get("object_id"))
    return out


def earlier_items(store, full_run: str) -> dict:
    """`{from_item: item}` of the objects of the latest fill run of this full run that did not finish (its draft was stored, its
    hand-off was not): a fill done again takes their decisions and refs as they were."""
    for draft in _fill_drafts(store, full_run, False):
        return {i["from_item"]: i for i in draft["items"] if i["kind"] == "object" and i.get("from_item")
                and i.get("decision") in ("new", "unsure", "enriched", "retyped")}
    return {}


def eligible_text(store, run: str):
    """The `eligible_text` block stored with a full run (amendment 29: the note's words a fill grounds names in), or None when the run has none."""
    row = store.one("SELECT text FROM draft_blocks WHERE run=? AND block='eligible_text'", (run,))
    return row["text"] if row else None


def entry_target(store, entry_id: str, cache: dict):
    """The registry key an entry has become (or will, in the open release), following merges; None when it is no type."""
    if entry_id in cache:
        return cache[entry_id]
    seen, current, found = set(), entry_id, None
    while current and current not in seen:
        seen.add(current)
        row = store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (current,))
        if row is None:
            break
        into = row["merged_into"]
        if row["status"] in ("merged", "applied") and into:
            if str(into).startswith("P-"):
                current = into
                continue
            found = into
            break
        if row["status"] in ("accepted", "applied"):
            if row["widens"]:                     # the class of an entry with `widens` is the widened class (also by a merge into it)
                found = row["widens"]
            else:
                fields = service.accepted_fields(store, current)
                found = fields["key"] if fields else None
        break
    cache[entry_id] = found
    return found


# ---- the plan ------------------------------------------------------------------------------------------------------------


@dataclass
class FillPlan:
    content_id: str
    note_content_id: str
    epoch: int
    run: str                         # the full run
    draft: dict
    registry_version: str
    sort: tuple
    objects: list = field(default_factory=list)      # [(full item, type key, entry ID)]
    links: list = field(default_factory=list)        # [(full item, class key, from endpoint, to endpoint)]
    dates: list = field(default_factory=list)        # full date items
    types: set = field(default_factory=set)          # every type the draft held instances of: the coverage to record
    done_objects: dict = field(default_factory=dict)  # full item key -> object ID of an instance an earlier fill made
    inverse: set = field(default_factory=set)        # item keys of links filled with their endpoints swapped (an entry merged `--inverse`)
    open_classes: set = field(default_factory=set)   # link classes of which an instance of the full draft is left out of range (Amendment 4)
    cands: dict = field(default_factory=dict)        # SPEC-104 B11.1: the held objects whose latest held item stands in a draft of this note (the fill lifts only these)
    registry: object = None
    wrote: set | None = None            # the preview's simulation: the classes of the links the fill writes (the hold leaves some out); None before it
    written_links: list = field(default_factory=list)   # ... the plan's link items it writes
    link_count: int | None = None                       # ... the links it writes in all (`tally`: the plan's, and the lifted copies of those the hold had dropped)
    written_ids: set = field(default_factory=set)       # ... the objects its items write or match, which the backfill's pool counts

    def link_classes(self) -> set:
        return {t for t in self.types if self.registry is not None and t in self.registry.classes}

    def coverage(self, wrote=None) -> set:
        """The types the fill covers (SPEC-074 Amendment 4): every object type, and a link class only when the fill wrote a link of it in
        range (`wrote`: the classes whose claim was recorded or unchanged; None in the preview: the classes it plans a link of) and left
        none of the draft's instances of it out of range."""
        classes = self.link_classes()
        planned = {c for _, c, *_ in self.links} if wrote is None else set(wrote)
        return (self.types - classes) | {c for c in classes if c in planned and c not in self.open_classes}

    @property
    def coverage_only(self) -> bool:
        return not self.objects and not self.links

    def keys(self) -> list:
        if self.coverage_only:
            return []
        return [i["key"] for i, *_ in self.objects] + [i["key"] for i, *_ in self.links] + [d["key"] for d in self.dates]


def _endpoint(token, key, plan_ctx) -> dict | None:
    draft, by_key, inst_type, filled, planned, mem, registry, cands = plan_ctx
    labels = draft["given"]["labels"]
    recorded = draft["given"].get("recorded_meeting") is not None
    if key is None:
        if token == M_REC:
            return {"tok": M_REC, "type": "meeting"} if recorded else None
        if token == C_NOTE:
            return {"tok": C_NOTE, "type": "meeting_recording" if recorded else "content"}
        if token in labels:
            t = mem.type_of(labels[token])
            held = retype_mod.candidate_type(cands, labels[token], t)          # SPEC-104 B11.3: a held object is read as the type it was held from
            if held:
                return {"tok": token, "type": held, "label": (token, labels[token])}      # and is recorded as an endpoint, so the fill judges it again
            return {"tok": token, "type": t} if t else None
        return None
    item = by_key.get(key)
    if item is not None and item.get("decision") == "repeat":      # amendment 29: a repeat stands for its kept item
        key = item["repeat_of"]
        item = by_key.get(key)
    if item is None or item["kind"] != "object":
        return None
    instance = item.get("instance")
    if instance and instance.get("level") == "root":
        k = inst_type.get(key)
        if k is None:
            return None
        if filled.get(key):
            return {"tok": key, "type": k, "label": (key, filled[key])}
        if key in planned:
            return {"tok": None, "type": k, "fill": key}
        return None
    if item.get("reserved") or not item.get("quote_found"):
        return None
    if item.get("decision") == "recorded_meeting":
        return {"tok": M_REC, "type": "meeting"} if recorded else None
    if item.get("decision") in WRITTEN and item.get("object_id") and item["object_id"] in mem.objs:
        oid = item["object_id"]
        st = mem.retypes.get(oid)
        if st is not None and st[2] == "owner":                          # SPEC-122: the owner set its type; the item stands for it, not for the draft's type
            return {"tok": key, "type": mem.type_of(oid), "label": (key, oid)}
        held = retype_mod.candidate_type(cands, oid, mem.type_of(oid)) if oid in cands else None      # SPEC-104 B11.3: only a held object is looked up
        return {"tok": key, "type": held or item["type"], "label": (key, item["object_id"])}
    return None


def _in_range(cls, a: dict, b: dict, registry) -> bool:
    if not any(registry.compatible(a["type"], s) for s in cls.subject_types):
        return False
    return not cls.object_types or any(registry.compatible(b["type"], o) for o in cls.object_types)


def plan_fills(store, registry, mem: MemIndex) -> list:
    """The contents with something to fill, in the order of `--all`. A content is in the plan when a type that an entry became is
    uncovered for its note, or when a link of its latest full draft that was `proposed` or `out_of_range` is now in range."""
    if store.schema_version < 3 or not read.has_inbox(store):
        return []
    rows = store.q(f"SELECT i.* FROM inbox_instances i JOIN run_runs r ON r.run = i.run WHERE r.run = ({read._LATEST_FULL}) "
                   f"ORDER BY i.instance_id")
    by_content: dict = {}
    for r in rows:
        by_content.setdefault(r["content_id"], []).append(r)
    cache: dict = {}
    plans = []
    candidates = retype_mod.held_candidates(store)           # one scan of the drafts for the whole plan
    for run in latest_full_runs(store):
        cid = run["source_content_id"]
        row, draft = load_draft(store, run["run"])
        if draft is None or draft.get("draft_version") != draft_mod.DRAFT_VERSION_STAGED:
            continue
        by_key = {ikey(i): i for i in draft["items"]}
        covered = coverage_of(store, cid, run["note_content_id"])
        done = done_items(store, run["run"])
        plan = FillPlan(cid, run["note_content_id"], run["epoch"], run["run"], draft, run["registry_version"], sort_key(draft, cid),
                        done_objects={k: v for k, v in done.items() if v}, registry=registry, cands=candidates.of_note(run["note_content_id"]))
        inst_type, link_class, objects = {}, {}, []
        for r in by_content.get(cid, []):
            target = entry_target(store, r["entry_id"], cache)
            entry = store.one("SELECT kind FROM inbox_entries WHERE entry_id=?", (r["entry_id"],))
            if target is None or entry is None:
                continue
            exists = (target in registry.object_types) if entry["kind"] == "object_type" else (
                target in registry.classes and registry.classes[target].kind == "link")
            if not exists:
                continue
            plan.types.add(target)
            if r["kind"] == "object":
                if r["level"] == "root":
                    inst_type[r["item_key"]] = target
                    objects.append((r, target))
            else:
                link_class[r["item_key"]] = target
                if read.entry_inverse(store, store.one("SELECT * FROM inbox_entries WHERE entry_id=?", (r["entry_id"],))):
                    plan.inverse.add(r["item_key"])
        uncovered = plan.types - covered
        for r, target in objects:
            item = by_key.get(r["item_key"])
            if item is not None and target in uncovered and r["item_key"] not in done and item.get("decision") != "repeat":
                plan.objects.append((item, target, r["entry_id"]))
        planned = {i["key"] for i, *_ in plan.objects}
        filled = dict(plan.done_objects)
        ctx = (draft, by_key, inst_type, filled, planned, mem, registry, plan.cands)
        link_keys = set()
        for item in draft["items"]:
            if item["kind"] != "link" or not item.get("quote_found") or item.get("range") not in ("proposed", "out_of_range") \
                    or item.get("suppressed") or ikey(item) in done:
                continue
            cls_key = link_class.get(ikey(item)) if item.get("instance") else item.get("type")
            cls = registry.classes.get(cls_key) if cls_key else None
            if cls is None or cls.kind != "link":
                continue
            lctx = ctx if cls_key in batch_mod.SUPPORTING else (*ctx[:-1], {})       # a held object is read as its candidate only by a link that can support it
            a = _endpoint(item["from"], item.get("from_key"), lctx)
            b = _endpoint(item["to"], item.get("to_key"), lctx)
            if ikey(item) in plan.inverse:                     # an entry merged `--inverse`: the swap goes through the usual range check
                a, b = b, a
            if a is None or b is None or not _in_range(cls, a, b, registry):
                if item.get("instance"):
                    plan.open_classes.add(cls_key)             # an instance left out of range: the class covers nothing for this note
                continue
            plan.links.append((item, cls_key, a, b))
            link_keys.add(ikey(item))
        for item in draft["items"]:
            if item["kind"] == "date" and item.get("quote_found") and item.get("about_key", item["about"]) in link_keys:
                plan.dates.append(item)
        if plan.coverage_only and not (plan.coverage() - covered):
            continue
        plans.append(plan)
    plans.sort(key=lambda p: p.sort)
    return plans


# ---- fill items ----------------------------------------------------------------------------------------------------------


def object_items(plan: FillPlan) -> list:
    out = []
    for n, (item, type_key, entry) in enumerate(plan.objects, 1):
        fill = {"id": f"f{n}", "key": f"f.{n}", "kind": "object", "stage": "fill", "from_item": ikey(item), "type": type_key,
                "name": item["name"], "aliases": list(item.get("aliases", [])), "match": "new", "quote": item["quote"],
                "quote_found": True, "unit": item.get("unit"), "byte_range": item.get("byte_range"), "anchor": item.get("anchor"),
                "entry": entry}
        if item.get("quote_at_range"):
            fill["quote_at_range"] = item["quote_at_range"]
        if item.get("quote_match"):
            fill["quote_match"] = item["quote_match"]          # amendment 39: the checks read the plain view of a marks quote
        out.append(fill)
    return out


def link_items(plan: FillPlan, fill_objects: list, start: int) -> tuple:
    """`(link items, date items, labels added)` of the plan; endpoints are labels, the fill's own objects or objects of the draft."""
    key_of = {i["from_item"]: i["key"] for i in fill_objects}
    extra: dict = {}
    links, dates, n = [], [], start

    def tok(endpoint):
        if endpoint.get("fill"):
            return key_of[endpoint["fill"]]
        if endpoint.get("label"):
            extra[endpoint["label"][0]] = endpoint["label"][1]
        return endpoint["tok"]
    made = {}
    for item, cls_key, a, b in plan.links:
        n += 1
        fa, fb = tok(a), tok(b)
        swapped = ikey(item) in plan.inverse
        link = {"id": f"f{n}", "key": f"f.{n}", "kind": "link", "stage": "fill", "from_item": ikey(item), "type": cls_key,
                "from": item["to"] if swapped else item["from"], "to": item["from"] if swapped else item["to"],
                "from_key": fa, "to_key": fb, "quote": item["quote"], "quote_found": True,
                "unit": item.get("unit"), "byte_range": item.get("byte_range"), "anchor": item.get("anchor"), "range": "ok"}
        if swapped:
            link["inverse"] = True
        if item.get("quote_at_range"):
            link["quote_at_range"] = item["quote_at_range"]
        if item.get("quote_match"):
            link["quote_match"] = item["quote_match"]
        links.append(link)
        made[ikey(item)] = link["key"]
    for d in plan.dates:
        n += 1
        about = made[d.get("about_key", d["about"])]
        date = {"id": f"f{n}", "key": f"f.{n}", "kind": "date", "stage": "fill", "from_item": ikey(d), "about": d["about"],
                "about_key": about, "as_written": d["as_written"], "date_kind": d["date_kind"], "quote": d["quote"],
                "quote_found": True, "unit": d.get("unit"), "byte_range": d.get("byte_range"), "anchor": d.get("anchor")}
        if d.get("quote_at_range"):
            date["quote_at_range"] = d["quote_at_range"]
        if d.get("quote_match"):
            date["quote_match"] = d["quote_match"]
        dates.append(date)
    return links, dates, extra


def concept_bar(store, plan, objects: list, registry) -> dict:
    """SPEC-074 Amendment 5: a fill holds its Concept items to the bar; a fill has the stored eligible text only, so the note's units are
    its paragraphs. An item below the bar stays in the fill's draft as a `candidate` and is not decided or written."""
    if registry is None or conceptbar.ROOT not in registry.object_types:
        return {"concepts": 0, "explained": 0, "used": 0, "candidates": 0}
    return conceptbar.apply(objects, conceptbar.paragraph_units(eligible_text(store, plan.run)), registry)


# ---- SPEC-104 B11.3: a held object whose supporting link the fill writes is judged again


def lifts(plan: FillPlan, links: list, extra: dict, mem: MemIndex, registry, start: int) -> tuple:
    """`(items, links, labels added)`: for each held object (B11.1's candidate among the drafts of this note, `plan.cands`, still of the type its
    hold gave it) that is an endpoint of a supporting link (`authored_by`, `published_by`, `cites`) this fill writes, the latest held item of the object as a fill item decided `retyped` to its `held_type` (`retype.settle` admits it: the
    candidate type narrows the holding type; an object whose retype the owner undid stays `enriched`, `retype_held: undone`), and the item's
    own links its run dropped only for the hold (`dropped: publication_held`), which `hold_publications` judges with the rest. The links stay
    in the draft as the hold leaves them: written when the object is retyped, left out when it is held again. A held item of another note's
    draft is never lifted: its quote and byte range are that note's, so the object stays held and the fill's links to it are out of range."""
    cands = plan.cands
    touched = {extra[tok] for link in links if link["type"] in batch_mod.SUPPORTING for tok in (link["from_key"], link["to_key"]) if tok in extra}
    seen = [oid for oid in dict.fromkeys(extra.values()) if oid in cands and oid in touched]
    ids: dict = {}                                    # a token of this fill -> the object it stands for (the lifted items' keys, the labels added)

    def ident(tok):
        return extra.get(tok) or ids.get(tok) or tok
    written = {(link["type"], ident(link["from_key"]), ident(link["to_key"])) for link in links}      # what the fill already writes: a lifted copy would repeat it
    items, extra_links, labels, n = [], [], {}, start
    for oid in seen:
        known_type = mem.type_of(oid)
        held_type = retype_mod.candidate_type(cands, oid, known_type)
        if held_type is None:
            continue
        src, src_draft = cands[oid]["item"], cands[oid]["draft"]
        n += 1
        item = {"id": f"f{n}", "key": f"f.{n}", "kind": "object", "stage": "fill", "lifted_from": ikey(src), "type": held_type,
                "name": src["name"], "aliases": list(src.get("aliases", [])), "match": "new", "quote": src["quote"], "quote_found": True,
                "unit": src.get("unit"), "byte_range": src.get("byte_range"), "anchor": src.get("anchor"), "object_id": oid,
                "alias_forms": []}
        for field_ in ("quote_at_range", "quote_match"):
            if src.get(field_):
                item[field_] = src[field_]
        from kos_graph.extraction.matching import Decision
        d = retype_mod.settle(Decision(item["key"], "enriched", "rule", oid), registry, held_type, known_type, mem.retypes.get(oid),
                              oid == mem.owner_id)
        item["decision"], item["layer"] = d.decision, "rule"
        if d.retyped_from:
            item["retyped_from"] = d.retyped_from
            mem.retype(oid, held_type, (known_type, held_type, False))
        if d.retype_held:
            item["retype_held"] = d.retype_held
        items.append(item)
        ids[item["key"]] = oid
        by_key = {ikey(i): i for i in src_draft["items"]}
        by_key.update({i["id"]: i for i in src_draft["items"] if i["kind"] == "object"})
        src_labels = src_draft["given"]["labels"]

        def token(t, key_):
            nonlocal labels
            if t in (ikey(src), src["id"]) or key_ in (ikey(src), src["id"]):
                return item["key"]
            if t in (OWNER_LABEL, C_NOTE, M_REC):
                return t
            other = by_key.get(key_) or by_key.get(t)
            object_id = src_labels.get(t) or (other.get("object_id") if other is not None else None)
            if not object_id:
                return None
            tok = f"L:{object_id}"
            labels[tok] = object_id
            ids[tok] = object_id
            return tok
        if d.decision != "retyped":
            continue
        for link in src_draft["items"]:
            if link["kind"] != "link" or link.get("dropped") != "publication_held":
                continue
            mine = {ikey(src), src["id"]}
            if not ({link.get("from_key"), link["from"], link.get("to_key"), link["to"]} & mine):
                continue
            a, b = token(link["from"], link.get("from_key")), token(link["to"], link.get("to_key"))
            if a is None or b is None:
                continue
            signature = (link["type"], ident(a), ident(b))
            if signature in written:                           # the fill (or an earlier copy) already writes this link
                continue
            written.add(signature)
            n += 1
            copy = {"id": f"f{n}", "key": f"f.{n}", "kind": "link", "stage": "fill", "lifted_from": ikey(link), "type": link["type"],
                    "from": a, "to": b, "from_key": a, "to_key": b, "quote": link["quote"], "quote_found": True, "unit": link.get("unit"),
                    "byte_range": link.get("byte_range"), "anchor": link.get("anchor"), "range": "ok"}
            for field_ in ("quote_at_range", "quote_match", "inverse"):
                if link.get(field_):
                    copy[field_] = link[field_]
            extra_links.append(copy)
    return items, extra_links, labels


# ---- the preview's simulation --------------------------------------------------------------------------------------------


def tally(out, lifted_retyped: int, links: list, lifted_links: list, held: list) -> dict:
    """What a fill counts, from the policy's counts and the hold's result (SPEC-104 B9.5, B11.5): a held retype counts `enriched` (the object is
    only matched), not `retyped`; `links` counts the links written, which the hold's `dropped` ones are not. The fill and the preview's simulation count alike."""
    held_retypes = sum(1 for h in held if h.kind == "retype")
    return {"enriched": out.enriched + held_retypes, "retyped": out.retyped + lifted_retyped - held_retypes,
            "links": sum(1 for link in links + lifted_links if not link.get("dropped")),
            "links_inverse": sum(1 for link in links + lifted_links if not link.get("dropped") and link.get("inverse"))}


def simulate(store, plans: list, mem: MemIndex) -> dict:
    """Each fill's policy, content after content, against `mem` to which each simulated fill's new objects are added and in which its retypes
    are made (with B9's hold and B11.3's lift, as the fill makes them), so that `mem` ends with the types the fills leave."""
    totals = {"new": 0, "unsure": 0, "enriched": 0, "retyped": 0, "aliases_not_added": 0, "links": 0, "links_inverse": 0, "dates": 0,
              "merges_unquoted": 0, "merges_hint_only": 0}
    for plan in plans:
        items = object_items(plan)
        concept_bar(store, plan, items, mem.registry)
        out = fillpolicy.decide([i for i in items if not i.get("dropped")], mem, reuse=earlier_items(store, plan.run),
                                text=eligible_text(store, plan.run), content_id=plan.content_id)
        for name in ("new", "unsure", "aliases_not_added", "merges_unquoted", "merges_hint_only"):
            totals[name] += getattr(out, name)
        enriched, retyped = out.enriched, out.retyped
        counted = {"links": 0, "links_inverse": 0}
        written = list(plan.links)
        if not plan.coverage_only:                  # what the fill will do, with B9's hold and B11.3's lift, so that the preview counts what the apply counts
            apply_decisions(items, out)
            links, _, extra = link_items(plan, items, len(items))
            lifted, lifted_links, lifted_labels = lifts(plan, links, extra, mem, mem.registry, len(items) + len(links) + len(plan.dates))
            lifted_retyped = sum(1 for i in lifted if i["decision"] == "retyped")
            held, _ = batch_mod.hold_publications(items + lifted + links + lifted_links, None, mem.registry, mem=mem,
                                                  labels={**plan.draft["given"]["labels"], **extra, **lifted_labels})
            counted = tally(out, lifted_retyped, links, lifted_links, held)
            enriched, retyped = counted["enriched"], counted["retyped"]
            kept = {link["from_item"] for link in links if not link.get("dropped")}
            written = [entry for entry in plan.links if ikey(entry[0]) in kept]
            plan.link_count = counted["links"]
            plan.wrote = {cls for _, cls, *_ in written}
            plan.written_links = written
            plan.written_ids = {i["object_id"] for i in items + lifted
                                if i["kind"] == "object" and not i.get("dropped") and i.get("object_id")
                                and i.get("decision") in ("new", "unsure", "enriched", "retyped")}
        totals["enriched"] += enriched
        totals["retyped"] += retyped
        totals["links"] += counted["links"] if not plan.coverage_only else len(written)
        totals["links_inverse"] += counted["links_inverse"] if not plan.coverage_only else 0
        totals["dates"] += len(plan.dates)
    return totals


# ---- the fill run --------------------------------------------------------------------------------------------------------


@dataclass
class Context:
    store: object
    index: object                    # ObjectIndex
    registry: object
    view: object                     # ModelView
    command_run: str
    writer: object
    today: object
    session: object
    clock: object = time.monotonic


def ctx_client(ctx):
    """The Lake client at hand in a fill's context: the writer's, else the session's; None when there is none."""
    return getattr(getattr(ctx, "writer", None), "client", None) or getattr(getattr(ctx, "session", None), "client", None)


def lake_file_name(client, content_id: str) -> str | None:
    """SPEC-103 C: the name of the Lake file whose current version is the content, when a Lake client is at hand; else None, and a content the
    fill or backfill makes is named by its content ID as before."""
    if client is None:
        return None
    from kos_graph.errors import LakeRefused
    from kos_graph.extraction import source as source_mod
    try:
        return source_mod.file_of(client, content_id)[2]
    except LakeRefused:        # a refusal on a name only does not fail a fill; a server fault still stops the command (SPEC-100)
        log.event(7, "fill", "FILE_NAME_UNKNOWN", reason="lake_refused", content_id=content_id)
        return None


def _references(draft: dict):
    ref = draft.get("reference") or {}

    def pick(name, key):
        return (ref.get(name) or {}).get(key)
    return reference_mod.References(pick("modified_at", "resolved"), pick("document_date", "as_written"),
                                    pick("document_date", "resolved"), pick("meeting_date", "as_written"),
                                    pick("meeting_date", "resolved"))


def full_file(store, full_run: str, content_id: str) -> str:
    row = store.one("SELECT batch_json FROM run_writes WHERE run=?", (full_run,))
    if row:
        try:
            return json.loads(row["batch_json"])["source"]["file"]
        except (ValueError, KeyError):
            pass
    return f"content:{content_id}"


def record_coverage(store, plan_content: str, note_content_id: str, types, how: str, run: str, release: int) -> None:
    with store.tx():
        for t in sorted(types):
            store.conn.execute("INSERT OR IGNORE INTO reg_coverage (content_id, note_content_id, type_key, how, run, release) "
                               "VALUES (?,?,?,?,?,?)", (plan_content, note_content_id, t, how, run, release))


def apply_decisions(objects: list, out) -> None:
    """Writes the policy's decisions (`fillpolicy.decide`'s `out`) onto the fill's object items; a run and the preview's simulation do it alike."""
    for item in objects:
        if item.get("dropped"):                      # a Concept below the bar (SPEC-074 Amendment 5)
            continue
        d = out.decisions[item["key"]]
        item["decision"], item["layer"] = d.decision, d.layer
        item["object_id"] = d.object_id
        if d.pairs:
            item["pairs"] = list(d.pairs)
        if d.merge_refused:                          # amendment 28, revision 4: a shape-2 item is refused at once (a fill has no second look)
            item["merge_refused"] = {"object_id": d.merge_refused, "reason": d.cause or "merge_unquoted"}
        if d.given_refused:                          # SPEC-069 amendment 38
            item["given_name_refused"] = d.given_refused
        if d.retyped_from:                           # SPEC-074 Amendment 6
            item["retyped_from"] = d.retyped_from
        if d.retype_held:
            item["retype_held"] = d.retype_held
        item["alias_forms"] = out.alias_forms.get(item["key"], [])
        if out.kept.get(item["key"]):
            item["aliases_kept"] = out.kept[item["key"]]
        if out.refused.get(item["key"]):
            item["alias_refused"] = out.refused[item["key"]]



def run_fill(ctx: Context, plan: FillPlan, mem: MemIndex) -> dict:
    """One fill run for one content; returns `{result, new, unsure, enriched, links, claims, refused, aliases_not_added}`."""
    from kos_graph.enter import enter_batches
    from kos_graph.extraction import run as run_mod
    store, index, registry, view = ctx.store, ctx.index, ctx.registry, ctx.view
    started = ctx.clock()
    run = str(uuid.uuid7())
    draft0 = plan.draft
    with store.tx():
        persist.start_run(store, run=run, run_id=ctx.command_run, trigger="fill", content_id=plan.content_id,
                          note_content_id=plan.note_content_id, epoch=plan.epoch, extractor_version=STAGED_EXTRACTOR_VERSION,
                          prompt_digest="-", registry_version=view.version, model="none", injected=False, mode="fill",
                          registry_release=registry.release_count, from_run=plan.run)
    log.event(6, "extract", "NOTE_RUN_STARTED", run=run, trigger="fill", content_id=plan.content_id,
              note_sha256=plan.note_content_id.split(":")[-1], epoch=plan.epoch, model="none", mode="fill")
    objects = object_items(plan)
    conceptbar.log_counts(log, run, concept_bar(store, plan, objects, registry))
    out = fillpolicy.decide([o for o in objects if not o.get("dropped")], mem, reuse=earlier_items(store, plan.run),
                            text=eligible_text(store, plan.run), content_id=plan.content_id)
    links, dates, extra = ([], [], {}) if plan.coverage_only else link_items(plan, objects, len(objects))
    apply_decisions(objects, out)
    lifted, lifted_links, lifted_labels = ([], [], {}) if plan.coverage_only else lifts(plan, links, extra, mem, registry,
                                                                                         len(objects) + len(links) + len(plan.dates))
    lifted_retyped = sum(1 for i in lifted if i["decision"] == "retyped")      # before the hold changes a held one back
    items = objects + lifted + links + lifted_links + dates
    labels = {**draft0["given"]["labels"], **extra, **lifted_labels}
    held, held_counts = batch_mod.hold_publications(items, index, registry, mem=mem, labels=labels)      # SPEC-104 B9
    batch_mod.log_held(run, "fill", held)
    counted = tally(out, lifted_retyped, links, lifted_links, held)      # B11.3: the lifted holds count; a held retype is `enriched`
    written_retypes, written_links, enriched = counted["retyped"], counted["links"], counted["enriched"]
    draft = draft_mod.build_draft_staged(
        run=run, extractor_version=STAGED_EXTRACTOR_VERSION, registry_version=view.version,
        registry_release=registry.release_count, prompt_digest="-", prompt_digests={}, content_id=plan.content_id,
        note_content_id=plan.note_content_id, epoch=plan.epoch, eligible_sha256=draft0["source"]["eligible_sha256"],
        reference=draft0["reference"], labels=labels, recorded_meeting=draft0["given"].get("recorded_meeting"), items=items,
        failures=[], proposals=[], mode="fill")
    draft["from_run"] = plan.run
    with store.tx():                                   # the draft and the new objects' index rows, in one transaction
        for item in objects:
            if item["decision"] in ("new", "unsure") and index.get(item["object_id"]) is None:
                index.add_object(item["type"], item["name"], item.get("alias_forms", []), run=run, object_id=item["object_id"])
                index.set_given(item["object_id"], givenname.given_key_of(item))          # SPEC-069 amendment 38
            elif item["decision"] in ("enriched", "retyped") and index.set_given(item["object_id"], givenname.given_key_of(item)) == "differs":
                item["given_differs"] = True
            for target in item.get("pairs", []):
                index.add_pair(item["object_id"], target, run)
        draft_id = persist.put_draft(store, draft, "complete")
    log.event(8, "draft", "DRAFT_STORED", run=run, draft_id=draft_id, object=len(objects), link=len(links), value=0,
              date=len(dates), type_proposal=0, failures=0)
    fault.after_fill()                                 # exit:after_fill:<n>, before the hand-off
    log.event(8, "fill", "FILL_DECIDED", run=run, objects=len(objects), new=out.new, enriched=enriched, unsure=out.unsure,
              aliases_not_added=out.aliases_not_added, aliases_script_refused=out.aliases_script_refused, links=written_links,
              dates=len(dates), retyped=written_retypes, by_given_name=out.by_given_name, given_name_refused=out.given_name_refused,
              **held_counts)
    result = {"new": out.new, "unsure": out.unsure, "enriched": enriched, "retyped": written_retypes, "links": written_links, "claims": 0, "refused": 0,
              "aliases_not_added": out.aliases_not_added}
    params = run_mod.Params(store=store, index=index, registry=registry, run_id=ctx.command_run, trigger="fill")
    counts = {"items": len(items), "created": out.new + out.unsure, "enriched": enriched, "retyped": written_retypes, "claims": 0, "aliases": 0,
              "aliases_kept": out.aliases_kept, "aliases_script_refused": out.aliases_script_refused, "merges_unquoted": out.merges_unquoted,
              "merges_hint_only": out.merges_hint_only, "form_weak": out.form_weak, "repeats": 0, "key_ungrounded": out.key_ungrounded, "by_given_name": out.by_given_name,
              "given_name_refused": out.given_name_refused, "retyped": written_retypes, **held_counts, "second_look_asked": 0, "second_look_same": 0, "second_look_refused": 0, "possibly_same": 0, "calls": 0,
              "tokens_in": 0, "tokens_out": 0}
    if plan.coverage_only:
        run_mod._finish(params, run, "done", None, counts, started)
        record_coverage(store, plan.content_id, plan.note_content_id, plan.coverage(), "draft", run, registry.release_count)
        result["result"] = "done"
        return result
    content = index.content(plan.content_id)
    meeting = content["meeting_object_id"] if content else None
    recorded = draft0["given"].get("recorded_meeting") is not None
    facts = batch_mod.NoteFacts(full_file(store, plan.run, plan.content_id), plan.content_id, plan.epoch, plan.note_content_id,
                                _references(draft0), Seeds(), recorded, meeting, file_name=lake_file_name(ctx_client(ctx), plan.content_id))
    built = batch_mod.build(facts, draft, index, view, complete=False, header=False)
    s = built.stats
    log.event(7, "handoff", "BATCH_BUILT", run=run, objects=s["objects"], claims=s["claims"], by_model=s["by_model"],
              by_code=s["by_code"], dates_kept=s["dates_kept"], parties_unresolved=s["parties_unresolved"], complete=False,
              links_self=s["links_self"])
    counts.update(claims=s["claims"], aliases=built.aliases_added, possibly_same=len(built.pair_claims))
    outcome = run_mod.Outcome(run, "handoff", None, built, draft, draft_id, counts, file=facts.file, started=started)
    try:
        answer = enter_batches(store, ctx.writer, registry, [built.batch], ctx.today, run)
    except BaseException:
        with store.tx():
            persist.finish_run(store, run, "not_done", "stopped", counts)
        log.event(9, "extract", "NOTE_RUN_FINISHED", run=run, result="not_done", reason="stopped", created=0, enriched=0, aliases=0,
                  claims=0, refused=0, possibly_same=0, calls=0, tokens_in=0, tokens_out=0, ms=0)
        raise
    run_mod.complete_handoff(params, outcome, answer)
    for key, value in answer["summary"].items():
        if key in ctx.session.counts and isinstance(value, int):
            ctx.session.counts[key] += value
    ctx.session.contradictions.extend(answer["summary"].get("contradictions", []))
    wrote = {link["type"] for link in links
             if (built.link_claims.get(link["key"]) is not None
                 and answer["batches"][0]["claims"][built.link_claims[link["key"]]].get("outcome") in ("recorded", "unchanged"))}
    record_coverage(store, plan.content_id, plan.note_content_id, plan.coverage(wrote), "draft", run, registry.release_count)
    result.update(claims=outcome.counts.get("claims", 0), refused=outcome.counts.get("refused", 0), result="done")
    return result


def plan_digest_part(plans: list) -> dict:
    return {p.content_id: p.keys() for p in plans}


def sha(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
