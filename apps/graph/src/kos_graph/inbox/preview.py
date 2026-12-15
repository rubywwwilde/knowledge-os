"""`types preview` (SPEC-074 "The preview and the apply"): what applying the open release would do, computed from the store alone.

The release is composed in memory as if applied (so every composition refusal shows here too); the fills are simulated in order
against an in-memory copy of the index; the backfill is planned from the missing types. The digest covers the files' version F, the
recorded file set, the release entries, the fill plan and the backfill plan: any change of them between the preview and the apply
makes the apply refuse (`preview_stale`).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from kos_graph import log, registry as registry_mod
from kos_graph.extraction import extractor_version, persist
from kos_graph.inbox import backfill as backfill_mod, fill as fill_mod, read, release as release_mod
from kos_graph.inbox.memindex import MemIndex


@dataclass
class State:
    registry: object
    release: dict | None
    entries: list
    plans: list
    backfills: list
    digest: str
    preview: dict
    entry_ids: list = field(default_factory=list)


def narrowing_counts(store, registry) -> tuple:
    """SPEC-074 Amendment 6, item 10: `(narrowing pairs, retype pool)`: the pool is the index's objects whose own type is narrowed (SPEC-104 B2), without the
    owner and without objects whose retype was undone. Neither predicts how many objects retype: the claims decide that."""
    pairs = sum(len(v) for v in registry.narrowing.values())
    narrowed = {k for v in registry.narrowing.values() for k in v}
    if not narrowed:
        return pairs, 0
    from kos_graph import retype
    undone = {oid for oid, st in retype.states_by_object(store).items() if st[2]}
    pool = sum(1 for r in store.q("SELECT object_id, type_key, owner FROM idx_objects")
               if not r["owner"] and r["object_id"] not in undone and r["type_key"] in narrowed
               and retype.retypable(registry, r["type_key"], False))
    return pairs, pool


def _entry_view(e: dict) -> dict:
    body = e["entry"]
    out = {"kind": e["kind"], "key": e["key"], "decision": e["decision"]}
    if e["kind"] == "object_type":
        out.update(name=body["name"], parent=body["parent"])
        if body.get("narrows"):
            out["narrows"] = list(body["narrows"])       # SPEC-074 Amendment 6
    elif e["kind"] == "link_class":
        out.update(name=body["name"], domain=body["subject_types"], range=body["object_types"])
    elif e["kind"] == "widen":
        out.update(domain=body["subject_types"], range=body["object_types"])
    else:
        out.update(alias=body["alias"])
    return out


SPEND_SAMPLE = 20
ROUTES = ("direct", "harness")
ROUTE_CHOICES = (*ROUTES, "auto")


def _has_columns(store, table: str, *names: str) -> bool:
    have = {r["name"] for r in store.q(f"PRAGMA table_info({table})")}
    return all(n in have for n in names)


def _recorded_cost(store, row, route: str) -> float | None:
    """What a done run cost, as the store recorded it: on the Harness route the sum of the run's Harness attempts (each attempt's `cost` is what
    was charged, the reservation when the cost was not given; a pass that made no request adds nothing), with no `cost_unknown` filter; on the
    direct route `stages_json` `total.cost`, and a run with a call of unknown cost (`cost_unknown` above 0 in its total) is not drawn from.
    None when the run recorded no cost."""
    if route == "harness":
        found = store.one("SELECT COUNT(*) AS n, COALESCE(SUM(cost), 0) AS c FROM run_harness_attempts WHERE run=?", (row["run"],))
        return float(found["c"]) if found and found["n"] else None
    total = ((persist.read_stages(row["stages_json"]) or {}).get("total")) or {}
    if (total.get("cost_unknown") or 0) > 0:
        return None
    cost = total.get("cost")
    return float(cost) if isinstance(cost, (int, float)) else None


def resolve_route(store, route: str | None) -> str:
    """`direct` or `harness`. `auto` (or none) is the route of the store's latest done full run (`run_runs.route`), `direct` when there is none:
    a caller that does not know the route (the server while the pipeline is not ready) gets prices from runs of the route the graph really used."""
    if route in ROUTES:
        return route
    if store.schema_version < 3 or not _has_columns(store, "run_runs", "mode", "route", "injected"):
        return "direct"
    latest = store.one("SELECT COALESCE(route, 'direct') AS route FROM run_runs WHERE result = 'done' AND injected = 0 "
                       "AND COALESCE(mode, 'single') IN ('single', 'staged') ORDER BY started_at DESC, rowid DESC LIMIT 1")
    return latest["route"] if latest and latest["route"] in ROUTES else "direct"


def _sample(store, route: str, backfill: bool) -> list:
    """The last 20 done runs on the route, of one kind, that are not checking runs (`injected = 0`: such a run records a cost of 0) and
    that recorded their cost; each as `(cost, seconds)`. Read only."""
    if store.schema_version < 3 or not _has_columns(store, "run_runs", "stages_json", "mode", "route", "injected"):
        return []
    kind = "mode = 'backfill'" if backfill else "COALESCE(mode, 'single') IN ('single', 'staged')"
    rows = store.q(f"SELECT run, stages_json, seconds FROM run_runs WHERE result = 'done' AND injected = 0 AND {kind} "
                   f"AND COALESCE(route, 'direct') = ? ORDER BY started_at DESC, rowid DESC LIMIT {SPEND_SAMPLE}", (route,))
    out = []
    for r in rows:
        cost = _recorded_cost(store, r, route)
        if cost is not None:
            out.append((cost, r["seconds"] or 0.0))
    return out


def _mean_cost(notes: int, sample: list) -> float | None:
    return None if not sample else round(notes * sum(c for c, _ in sample) / len(sample), 6)


def _press_contents(store, route: str) -> set:
    """The contents the next "Update graph" press reads again although they are unchanged (SPEC-101): their latest done full run was made under
    another extractor version or prompt digest than `process --passes staged` on the route would use now."""
    if store.schema_version < 3:
        return set()
    if route == "harness":
        from kos_graph.harness import passes
        digest = passes.passes_digest()
    else:
        from kos_graph.extraction import prompt
        digest = prompt.staged_digest()
    version = extractor_version(True, route)
    out = set()
    for r in store.q("SELECT DISTINCT source_content_id FROM run_runs WHERE result='done' AND COALESCE(mode,'single') IN ('single','staged')"):
        latest = persist.latest_done(store, r["source_content_id"])
        if latest and (latest["extractor_version"] != version or latest["prompt_digest"] != digest):
            out.add(r["source_content_id"])
    return out


def min_left_usd(route: str) -> float | None:
    if route != "harness":
        return None
    from kos_graph.harness import pins
    return round(pins.MIN_PASS_USD + pins.BUDGET_MARGIN_USD, 6)


def spend_block(store, backfills: list, est: dict, route: str) -> dict:
    """The price of re-reading, from what this store already spent (SPEC-101 part 1): no price table, no model call, not part of the digest."""
    full = _sample(store, route, False)
    back = _sample(store, route, True)
    if back:
        sample, source = back, "last_backfill_runs"
    elif full:
        sample, source = full, "last_full_runs"
    else:
        sample, source = [], "none"
    press = _press_contents(store, route)
    covers = len(press & {b.content_id for b in backfills})
    mean_seconds = sum(s for _, s in full) / len(full) if full else 0.0
    return {"route": route,
            # The least that must be left of the apply's cap for a Harness pass to start (`route.py` starts a pass only while the cap's budget, less
            # the margin, is at least `MIN_PASS_USD`); the caller words the cap warning from it. Not a price: None on the direct route.
            "min_left_usd": min_left_usd(route),
            "backfill": {"notes": est["notes"], "calls": est["calls"], "cost_usd": _mean_cost(est["notes"], sample), "from": source,
                         "sample": len(sample), "minutes": est["minutes"]},
            "press": {"notes": len(press), "covers": covers, "cost_usd": _mean_cost(len(press), full),
                      "from": "last_full_runs" if full else "none", "sample": len(full),
                      "minutes": round(len(press) * mean_seconds / 60, 2)}}


def compute(store, composed, price_in=None, price_out=None, route: str | None = "direct") -> State:
    route = resolve_route(store, route)
    base = composed.registry
    entries = release_mod.release_entries(store, base)
    rel = release_mod.hypothetical(base, entries)
    registry = base
    if rel is not None:
        paths = [registry_mod.BASE_PATH, *(f["path"] for f in composed.files)]
        registry = registry_mod.compose(paths, registry_mod.stored_releases(store) + [rel], file_set=base.file_set)
    mem = MemIndex(store, registry)
    plans = fill_mod.plan_fills(store, registry, mem)
    totals = fill_mod.simulate(store, plans, mem)
    covered = {p.content_id: p.coverage(p.wrote) for p in plans}      # a link class only when the fill writes a link of it (the hold leaves some out) and leaves none out of range
    types_after = {oid: obj["type"] for oid, obj in mem.objs.items()}      # the types the fills leave (their retypes, lifts and holds): the apply plans the backfill on them
    backfills = backfill_mod.plan_backfill(store, registry, covered, types_after, {p.content_id: p.written_ids for p in plans})
    est = backfill_mod.estimate(store, backfills, price_in, price_out)
    plan_part = fill_mod.plan_digest_part(plans)
    back_part = {b.content_id: {b.note_content_id: b.types()} for b in backfills}
    merges = [{"entry": r["entry_id"], "into": r["merged_into"], "inverse": read.entry_inverse(store, r)}
              for r in (store.q("SELECT * FROM inbox_entries WHERE status='merged' AND release IS NULL ORDER BY entry_id")
                        if read.has_inbox(store) else [])
              if not str(r["merged_into"]).startswith("P-")]
    digest = fill_mod.sha({"files_version": registry.files_version,
                           "files": [{"file_id": f["file_id"], "sha256": f["sha256"]} for f in base.file_set],
                           "release": [{"kind": e["kind"], "key": e["key"], "entry": e["entry"]} for e in entries],
                           "merges": merges,       # each merge with its `inverse` flag (Amendment 4): a reopen and a plain merge change the digest
                           "fills": plan_part, "backfill": back_part})
    counts = release_mod.counts(entries)
    narrowing, pool = narrowing_counts(store, registry)
    preview = {
        "store_version": store.schema_version, "files_version": registry.files_version, "version": registry.version,
        "release": None if rel is None else {"number": rel["number"], "version": rel["version"],
                                              "entries": [_entry_view(e) for e in entries], **counts},
        "from_draft": {
            "contents": [{"content_id": p.content_id, "objects": len(p.objects), "links": p.link_count if p.link_count is not None else len(p.links), "dates": len(p.dates),
                          "coverage_only": p.coverage_only, "types": sorted(p.types), "items": p.keys()} for p in plans],
            "objects_new": totals["new"], "objects_unsure": totals["unsure"], "objects_matched": totals["enriched"], "objects_retyped": totals["retyped"],
            "aliases_not_added": totals["aliases_not_added"], "merges_unquoted": totals["merges_unquoted"],
            "merges_hint_only": totals["merges_hint_only"], "links": totals["links"],
            "links_inverse": totals["links_inverse"], "dates": totals["dates"], "model_calls": 0},
        "inverse_merges": [{"entry": m["entry"], "into": m["into"]} for m in merges if m["inverse"]],
        "backfill": {"contents": [{"content_id": b.content_id, "note_content_id": b.note_content_id, "types": b.types()}
                                  for b in backfills], **est},
        "narrows": narrowing, "retype_pool": pool,
        "spend": spend_block(store, backfills, est, route),
        "digest": digest,
        "registry_files": [{"file_id": f["file_id"], "sha256": f["sha256"]} for f in base.file_set],
    }
    log.event(8, "types", "RELEASE_PREVIEWED", release=None if rel is None else rel["number"],
              object_types=counts["object_types"], link_classes=counts["link_classes"], widens=counts["widens"],
              aliases=counts["aliases"], objects_new=totals["new"], objects_unsure=totals["unsure"],
              objects_matched=totals["enriched"], backfill_notes=est["notes"], calls=est["calls"], minutes=est["minutes"],
              digest=digest[:16], narrows=narrowing, retype_pool=pool,
              press_notes=preview["spend"]["press"]["notes"], press_covers=preview["spend"]["press"]["covers"])
    return State(registry, rel, entries, plans, backfills, digest, preview)


def words(p: dict) -> str:
    rel = p["release"]
    lines = [f"Registry {p['version']}" + (f", release {rel['number']} to {rel['version']}: {rel['object_types']} object types, "
                                          f"{rel['link_classes']} link classes, {rel['widens']} widenings ({rel['by_code']} by code), "
                                          f"{rel['aliases']} aliases" if rel else ", no open release")]
    f, b = p["from_draft"], p["backfill"]
    lines.append(f"Fill from the draft: {len(f['contents'])} contents, {f['objects_new']} new, {f['objects_unsure']} unsure, "
                 f"{f['objects_matched']} matched, {f['links']} links ({f.get('links_inverse', 0)} inverse), {f['dates']} dates, 0 model calls")
    lines.append(f"Backfill: {b['notes']} notes, {b['calls']} calls, {b['minutes']} minutes ({b['minutes_method']}), "
                 f"{b['tokens_in']} tokens in, {b['tokens_out']} out" + (" (an upper bound)" if b.get("tokens_out_upper_bound") else "") + (f", cost {b['cost']}" if "cost" in b else ""))
    sl = b.get("second_look")
    if sl:
        lines.append(f"Second look: up to {sl['calls_max']} calls, {sl['tokens_in']} tokens in, {sl['tokens_out']} out"
                     + (" (an upper bound)" if sl.get("tokens_out_upper_bound") else "") + (f", cost {sl['cost']}" if "cost" in sl else ""))
    sp = p.get("spend")
    if sp:
        def money(x):
            return "unknown" if x["cost_usd"] is None else f"${x['cost_usd']} (from {x['from']}, {x['sample']} runs)"
        lines.append(f"Spend, re-reading the backfill on the {sp['route']} route: {sp['backfill']['notes']} notes, {money(sp['backfill'])}, "
                     f"{sp['backfill']['minutes']} minutes")
        lines.append(f"Spend, the next press: {sp['press']['notes']} notes read again ({sp['press']['covers']} of them among the backfill's), "
                     f"{money(sp['press'])}, {sp['press']['minutes']} minutes")
    lines.append(f"Digest: {p['digest']}")
    return "\n".join(lines)
