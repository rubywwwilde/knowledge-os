"""The passes of a staged note run (SPEC-074 "One staged run"): roots, code's subtype decisions, subtypes, links; then the range
check of links. Quotes and the policy follow in `run.py`, on the items these passes return.

Items are stored under `<stage>.<id>`: `r.<id>` (roots), `s.<root key>.<id>` (a subtypes pass), `l.<id>` (links); the draft
keeps the `id` as given beside the stored `key`, and a later pass's reference to an earlier pass's item beside it as
`<name>_key`.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from kos_graph import log
from kos_graph.extraction import model as model_mod, persist, prompt as prompt_mod
from kos_graph.extraction import stage_blocks
from kos_graph.extraction import draft as draft_mod
from kos_graph.extraction.draft import C_NOTE, M_REC, StageContext
from kos_graph.inbox import read as inbox_read


@dataclass
class StagedResult:
    items: list | None                      # None when a pass failed twice (the run ends `schema_failed`)
    calls: list = field(default_factory=list)
    failures: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)     # per pass: requests, items, tokens, seconds
    failed: str | None = None
    reason: str = "schema_failed"           # the note run's reason when `items` is None


def stage_key(stage: str, ident: str) -> str:
    """The stored ID of an item answered by a pass: `r.<id>`, `s.<root key>.<id>`, `l.<id>`, `b.<id>`."""
    kind, _, root = stage.partition(":")
    prefix = {"roots": "r", "links": "l", "backfill": "b"}.get(kind)
    return f"{prefix}.{ident}" if prefix else f"s.{root}.{ident}"


def _quote_tokens(items: list) -> dict:
    return {item["id"]: item["quote"] for item in items if "quote" in item}


class _Passes:
    def __init__(self, params, run, read, block, view, recorded_name, clock=time.monotonic):
        self.params, self.run, self.read, self.block, self.view = params, run, read, block, view
        self.store, self.registry = params.store, params.registry
        self.index = params.index
        self.recorded_name, self.clock = recorded_name, clock
        self.calls, self.failures, self.stats = [], [], {}
        self.made = 0                         # requests made so far: attempts are numbered across the run
        self.reason = "schema_failed"         # why a pass gave no checked answer

    def render(self, kind: str, blocks: dict, version: str, root_name: str | None = None) -> str:
        return prompt_mod.render_stage(kind, blocks, version, root_name=root_name)

    # ---- one request, with its events and its stored blocks
    def ask(self, kind: str, name: str, ctx, rendered: str, blocks_count: int, place=None, known_cut=None) -> model_mod.Obtained:
        started = self.clock()
        root = place if place is not None else "-"
        extra = {} if known_cut is None else {"known_cut": known_cut}      # a backfill's `known` block: the objects past the limit (Amendment 4)
        log.event(6, "stage", "STAGE_STARTED", run=self.run, stage=kind, root=root, blocks=blocks_count, attempt=1, **extra)
        try:
            got = model_mod.obtain(self.params.source, ctx, rendered, run=self.run, stage=name,
                                   system_line=prompt_mod.SYSTEM_LINES[kind], number_from=self.made + 1, root_place=place)
        except model_mod.ModelUnavailable as error:
            self.calls.extend(error.calls)
            self.failures.extend(error.failures)
            error.calls, error.failures = self.calls, self.failures
            raise
        self.made += len(got.calls)
        self.calls.extend(got.calls)
        self.failures.extend(got.failures)
        stat = self.stats.setdefault(name, {"requests": 0, "tokens_in": 0, "tokens_out": 0, "tokens_reasoning": 0, "seconds": 0.0,
                                            "cost": 0.0, "cost_unknown": 0, "items": 0, "dropped": 0, "by_name": 0})
        stat["requests"] += sum(1 for c in got.calls if not c.injected)
        stat["tokens_in"] += sum(c.tokens_in for c in got.calls)
        stat["tokens_out"] += sum(c.tokens_out for c in got.calls)
        stat["tokens_reasoning"] += sum(c.tokens_reasoning for c in got.calls)
        made = model_mod.totals(got.calls)
        stat["cost"] = round(stat["cost"] + made["cost"], 8)
        stat["cost_unknown"] += made["cost_unknown"]
        seconds = self.clock() - started
        stat["seconds"] = round(stat["seconds"] + seconds, 3)
        stat["items"] += len(got.items or [])
        dropped = sum(1 for i in got.items or [] if i.get("dropped"))
        by_name = sum(1 for i in got.items or [] if i.get("ref_by") == "name")
        stat["dropped"] += dropped
        stat["by_name"] += by_name
        log.event(7, "stage", "STAGE_FINISHED", run=self.run, stage=kind, root=root, requests=len(got.calls),
                  items=len(got.items or []), dropped=dropped, by_name=by_name, tokens_in=sum(c.tokens_in for c in got.calls),
                  tokens_out=sum(c.tokens_out for c in got.calls), ms=int(seconds * 1000))
        return got

    def put(self, stage: str, blocks: dict) -> None:
        with self.store.tx():
            persist.put_stage_blocks(self.store, self.run, stage, blocks)


def roots_blocks(store, view, seeds_text, recorded_text, candidates_text, eligible_text, allowance=None) -> tuple:
    """`(blocks for draft_blocks, blocks for draft_stage_blocks)` of the roots pass."""
    blocks = prompt_mod.assemble(registry_text=stage_blocks.roots_registry(view), seeds_text=seeds_text,
                                 recorded_meeting_text=recorded_text, candidates_text=candidates_text,
                                 eligible_text=eligible_text)
    extra = {"pending": prompt_mod.stage_block(inbox_read.pending_block(store, "root", None, allowance)),
             "do_not_propose": prompt_mod.stage_block(inbox_read.do_not_propose_block(store, "root", None, allowance))}
    return blocks, extra


def run_passes(params, *, run, read, block, view, roots, recorded_name, records_meeting, clock=time.monotonic) -> StagedResult:
    """The passes after the roots blocks are stored; `roots` is `(blocks, extra)` from `roots_blocks`."""
    p = _Passes(params, run, read, block, view, recorded_name, clock)
    store, reg, index = p.store, p.registry, p.index
    blocks, extra = roots
    eligible = read.eligible.text

    # ---- 8R
    ctx = StageContext("roots", view, frozenset(block.labels), records_meeting, forms=inbox_read.form_index(store, "root"),
                       merged=inbox_read.merged_type_forms(store, "root"))
    rendered = p.render("roots", {**blocks, **extra}, view.version)
    got = p.ask("roots", "roots", ctx, rendered, len(blocks) + len(extra))
    if got.items is None:
        return StagedResult(None, p.calls, p.failures, p.stats, "roots", getattr(got, "reason", "schema_failed"))
    roots_items = got.items
    for item in roots_items:
        item["stage"], item["key"] = "roots", stage_key("roots", item["id"])
    objects = [i for i in roots_items if i["kind"] == "object"]

    # ---- code's subtype decisions, then 8S
    failed = _subtypes(p, objects, roots_items, block, records_meeting, eligible, view)
    if failed:
        return StagedResult(None, p.calls, p.failures, p.stats, failed, p.reason)
    sub_items = [i for i in p.sub_items]

    # ---- 8L
    links = _links(p, roots_items, objects, block, records_meeting, recorded_name, eligible, view)
    if links is None:
        return StagedResult(None, p.calls, p.failures, p.stats, "links", p.reason)
    items = roots_items + sub_items + links
    _resolve_references(roots_items, links, sub_items)
    _link_proposal_keys(items)
    return StagedResult(items, p.calls, p.failures, p.stats)


# ---- subtypes ---------------------------------------------------------------------------------------------------------


def _code_subtype(item, root_key, subtree, block, index, records_meeting):
    """`(type, by)` decided without a model, in the order of the specification, or None."""
    match = item["match"]
    if match == M_REC and "meeting" in subtree:
        return "meeting", "meeting"
    if match in block.labels:
        known = index.get(block.labels[match])
        if known is not None and known.type_key in subtree:
            return known.type_key, "match"
    if item.get("hint"):
        return item["hint"], "hint"
    hits = {oid for t in subtree for oid in index.rule_hits(t, item["name"])}
    if len(hits) == 1:
        known = index.get(next(iter(hits)))
        if known is not None:
            return known.type_key, "rule"
    return None


def _subtypes(p: _Passes, objects: list, roots_items: list, block, records_meeting, eligible, view) -> str | None:
    """Code's subtype decisions and the subtypes pass, for each pass root with hidden subtypes (SPEC-074 8S); with the base registry
    and the first release none runs. An object the pass leaves without a `subtype` item keeps its pass root's type (`kept`)."""
    reg, store, index = p.registry, p.store, p.index
    p.sub_items = []
    live = [i for i in objects if not i.get("dropped") and not i.get("instance") and not i.get("reserved")]
    refined = set()
    for place, root in enumerate(reg.roots(), 1):
        subs = reg.hidden_subtypes(root.key)
        if not subs:
            continue
        refined.add(root.key)
        group = [i for i in live if i.get("root") == root.key]
        if not group:
            continue
        subtree = reg.staged_subtree(root.key)
        undecided, counts = [], {"meeting": 0, "match": 0, "hint": 0, "rule": 0}
        for item in group:
            decided = _code_subtype(item, root.key, subtree, block, index, records_meeting)
            if decided is None:
                undecided.append(item)
            else:
                item["type"], item["type_by"] = decided
                counts[decided[1]] += 1
        proposed = kept = by_model = 0
        if undecided:
            name = f"subtypes:{root.key}"
            rows = [(i["id"], i["name"], i["quote"]) for i in undecided]
            blocks = {"subtree": prompt_mod.stage_block(stage_blocks.subtree_text(view, root.key)),
                      "objects": prompt_mod.stage_block(stage_blocks.subtype_objects(rows)),
                      "pending": prompt_mod.stage_block(inbox_read.pending_block(store, "subtype", root.key, p.params.allowance)),
                      "do_not_propose": prompt_mod.stage_block(inbox_read.do_not_propose_block(store, "subtype", root.key, p.params.allowance)),
                      "eligible_text": prompt_mod.stage_block(eligible)}
            p.put(name, blocks)
            ctx = StageContext("subtypes", view, frozenset(block.labels), records_meeting, root=root.key,
                               objects=tuple(r[0] for r in rows), forms=inbox_read.form_index(store, "subtype", root.key),
                               merged=inbox_read.merged_type_forms(store, "subtype", root.key),
                               names=draft_mod.name_index([(r[0], r[1], None) for r in rows]))
            rendered = p.render("subtypes", blocks, view.version, root_name=root.name)
            got = p.ask("subtypes", name, ctx, rendered, len(blocks), place)
            if got.items is None:
                p.reason = getattr(got, "reason", "schema_failed")
                return "subtypes"
            by_object = {}
            for sub in got.items:
                sub["stage"], sub["key"] = name, stage_key(name, sub["id"])
                if sub["kind"] == "subtype" and not sub.get("dropped"):
                    sub["object_key"] = stage_key("roots", sub["object"])
                    by_object[sub["object"]] = sub
                p.sub_items.append(sub)
            for item in undecided:
                sub = by_object.get(item["id"])
                if sub is None:                          # no `subtype` item: the object keeps its pass root's type
                    item["type_by"] = "kept"
                    kept += 1
                    continue
                item["type_by"] = "model"
                by_model += 1
                if sub.get("instance"):                  # written as the root; a subtype-level instance
                    item["type"] = root.key
                    item["instance"] = dict(sub["instance"])
                    proposed += 1
                else:
                    item["type"] = sub["type"]
        log.event(8, "stage", "SUBTYPES_DECIDED", run=p.run, root=place, by_meeting=counts["meeting"], by_match=counts["match"],
                  by_hint=counts["hint"], by_rule=counts["rule"], by_model=by_model, kept=kept, proposed=proposed)
    for item in live:
        if item.get("root") not in refined:
            item["type_by"] = "root"
    return None


# ---- links ------------------------------------------------------------------------------------------------------------


def listed_objects(roots_objects: list, proposals_by_id: dict, block, records_meeting: bool, meeting_name: str, entry_name) -> tuple:
    """`(text of the objects block, labels listed, registry types of the listed objects)`."""
    lines, labels, types = [], [], set()
    for item in roots_objects:
        if item.get("reserved") or item.get("dropped"):
            continue
        instance = item.get("instance")
        if instance and instance["level"] == "root":
            proposal = proposals_by_id.get(instance.get("proposal"))
            name = proposal["name"] if proposal else entry_name(instance.get("entry"))
            type_text = f"proposed: {name}"
        else:
            type_text = item["type"]
            types.add(item["type"])
        line = f"{item['id']} | {type_text} | {item['name']}"
        match = item["match"]
        if not (instance and instance["level"] == "root") and (match == M_REC or match in block.labels):
            line += f" | same as {match}"        # an instance's `match` is kept as given and not used
        lines.append(line)
        labels.append(item["id"])
    for label, known in block.entries:
        lines.append(f"{label} | {known.type_key} | {known.name}")
        types.add(known.type_key)
    if records_meeting:
        lines.append(f"M-REC | meeting | {meeting_name}")
        types.add("meeting")
    lines.append(f"{C_NOTE} | content | this note")
    types.add("content")
    return "\n".join(lines), labels, types


def _links(p: _Passes, roots_items, objects, block, records_meeting, recorded_name, eligible, view):
    store = p.store
    proposals = {i["id"]: i for i in roots_items if i["kind"] == "type_proposal"}

    def entry_name(entry_id):
        row = store.one("SELECT name FROM inbox_entries WHERE entry_id=?", (entry_id,)) if entry_id else None
        return row["name"] if row else "?"

    text, labels, types = listed_objects(objects, proposals, block, records_meeting, recorded_name, entry_name)
    blocks = {"objects": prompt_mod.stage_block(text),
              "link_types": prompt_mod.stage_block(stage_blocks.link_types_text(view, types)),
              "pending": prompt_mod.stage_block(inbox_read.pending_block(store, "link", None, p.params.allowance)),
              "do_not_propose": prompt_mod.stage_block(inbox_read.do_not_propose_block(store, "link", None, p.params.allowance)),
              "eligible_text": prompt_mod.stage_block(eligible)}
    p.put("links", blocks)
    ctx = StageContext("links", view, frozenset([*block.labels, *labels, C_NOTE]), records_meeting,
                       forms=inbox_read.form_index(store, "link"), merged=inbox_read.merged_type_forms(store, "link"),
                       names=draft_mod.name_index(_name_rows(objects, block, records_meeting, recorded_name)))
    rendered = p.render("links", blocks, view.version)
    got = p.ask("links", "links", ctx, rendered, len(blocks))
    if got.items is None:
        p.reason = getattr(got, "reason", "schema_failed")
        return None
    for item in got.items:
        item["stage"], item["key"] = "links", stage_key("links", item["id"])
    return got.items


def _name_rows(objects: list, block, records_meeting: bool, meeting_name: str) -> list:
    """`(label, name, same-as label)` of the objects the links pass lists, for references by name (an instance's `match` is not used)."""
    rows = []
    for item in objects:
        if item.get("reserved") or item.get("dropped"):
            continue
        instance = item.get("instance")
        match = item["match"]
        same = match if (not (instance and instance["level"] == "root") and (match == M_REC or match in block.labels)) else None
        rows.append((item["id"], item["name"], same))
    rows += [(label, known.name, None) for label, known in block.entries]
    if records_meeting:
        rows.append((M_REC, meeting_name, None))
    return rows


def _resolve_references(roots_items: list, links: list, sub_items: list) -> None:
    """A later pass names an earlier pass's item by its `id`; code resolves it to the stored ID (`<name>_key`)."""
    roots_ids = {i["id"] for i in roots_items}
    own = {i["id"] for i in links}
    for item in links:
        for name in ("from", "to", "about"):
            if name not in item:
                continue
            token = item[name]
            if token in own and item["kind"] == "date":
                item[name + "_key"] = stage_key("links", token)
            elif token in roots_ids:
                item[name + "_key"] = stage_key("roots", token)


def _link_proposal_keys(items: list) -> None:
    """An instance names its proposal by the `id` its pass gave it; the stored ID of that proposal item is kept beside."""
    by_stage = {(i["stage"], i["id"]): i["key"] for i in items if i["kind"] == "type_proposal"}
    for item in items:
        instance = item.get("instance")
        if instance and instance.get("proposal"):
            level = instance["level"]
            if level == "root":
                stage = "roots"
            elif level == "link":
                stage = "links"
            else:                                   # a subtype-level instance: the proposal came from its root's pass
                stage = f"subtypes:{item['root']}" if item["kind"] == "object" else item["stage"]
            instance["proposal_key"] = by_stage.get((stage, instance["proposal"]))


# ---- the range check --------------------------------------------------------------------------------------------------


def check_ranges(items: list, *, block, index, registry, records_meeting: bool) -> dict:
    """After the quotes: each `link` gets `range` (SPEC-074 "The range check"); returns the counts for `LINKS_CHECKED`."""
    roots = {i["id"]: i for i in items if i["stage"] == "roots" and i["kind"] == "object"}
    counts = {"links": 0, "ok": 0, "out_of_range": 0, "proposed": 0, "endpoint_unknown": 0, "outside_backfill": 0}

    def endpoint(token):
        if token in roots:
            item = roots[token]
            instance = item.get("instance")
            if instance and instance["level"] == "root":
                return "instance", None
            if item.get("reserved") or item.get("dropped") or not item.get("quote_found"):
                return "unknown", None
            return "type", item["type"]
        if token in block.labels:
            known = index.get(block.labels[token])
            return ("type", known.type_key) if known else ("unknown", None)
        if token == M_REC:
            return ("type", "meeting") if records_meeting else ("unknown", None)
        if token == C_NOTE:
            return "type", "meeting_recording" if records_meeting else "content"
        return "unknown", None

    for item in items:
        if item["kind"] != "link" or item.get("dropped"):
            continue
        counts["links"] += 1
        if item.get("instance"):
            verdict = "proposed"
        elif item["type"] in ("records", "same_as"):
            verdict = "ok"
        else:
            a, b = endpoint(item["from"]), endpoint(item["to"])
            cls = registry.classes[item["type"]]
            if "instance" in (a[0], b[0]):
                verdict = "out_of_range"
            elif "unknown" in (a[0], b[0]):
                verdict = "endpoint_unknown"
            elif (not any(registry.compatible(a[1], s) for s in cls.subject_types)
                  or (cls.object_types and not any(registry.compatible(b[1], o) for o in cls.object_types))):
                verdict = "out_of_range"
            else:
                verdict = "ok"
        item["range"] = verdict
        counts[verdict] += 1
    return counts
