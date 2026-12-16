"""The commands `types preview` and `types apply` (SPEC-074 "The preview and the apply"): arguments, the apply's order of checks and
steps. The work is in `preview.py`, `release.py`, `fill.py` and `backfill.py`."""

from __future__ import annotations

import json
import os
import time

from kos_graph import retype as retype_mod
from kos_graph import log, registry as registry_mod
from kos_graph.errors import TypesRefused, UsageError
from kos_graph.extraction import material as material_mod, model as model_mod, persist
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.registry_view import ModelView
from kos_graph.harness import route as harness_route_mod, sampling as sampling_mod
from kos_graph.inbox import backfill as backfill_mod, fill as fill_mod, preview as preview_mod, release as release_mod, service
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store


def add_parsers(top) -> None:
    from kos_graph.cli import Parser
    types = top.add_parser("types")
    sub = types.add_subparsers(dest="sub", required=True, parser_class=Parser)
    pv = sub.add_parser("preview")
    pv.add_argument("--data", required=True)
    pv.add_argument("--json", action="store_true")
    pv.add_argument("--price-in", type=float)
    pv.add_argument("--price-out", type=float)
    pv.add_argument("--route", choices=("direct", "harness", "auto"), default="auto")      # SPEC-101: which route the spend block prices; auto: the latest done full run's
    pv.add_argument("--registry", action="append", default=[])
    pv.add_argument("--registry-none", action="store_true")
    ap = sub.add_parser("apply")
    ap.add_argument("--data", required=True)
    ap.add_argument("--mcp")
    ap.add_argument("--test-lake", action="store_true")
    ap.add_argument("--preview", required=True)
    ap.add_argument("--by")
    ap.add_argument("--basis")
    ap.add_argument("--no-backfill", action="store_true")
    ap.add_argument("--max-calls", type=int)
    ap.add_argument("--today")
    ap.add_argument("--registry", action="append", default=[])
    ap.add_argument("--registry-none", action="store_true")
    ap.add_argument("--answer-dir")
    ap.add_argument("--route", choices=("direct", "harness"), default="direct")      # SPEC-096 part 8: who answers the backfill's request
    ap.add_argument("--spend-cap")                                                   # USD, the Harness passes of the command
    ap.add_argument("--bundle-dir")                                                  # checking only: each pass's input files
    sampling_mod.add_options(ap)                                                     # SPEC-104 C7.2: the Harness route's sampling
    for sp in (pv, ap):
        sp.add_argument("--log-level", type=int, default=4)
        sp.add_argument("--operation-id")


def refuse(reason: str):
    log.event(9, "types", "TYPES_REFUSED", reason=reason)
    raise TypesRefused(reason)


def execute(run, command: str) -> int:
    return preview(run) if command == "types preview" else apply(run)


def read_preview(store, option, price_in=None, price_out=None, none=False, route="auto") -> dict:
    """The preview object of a store opened read-only (the command's and the tool's answer, without `run_id`). With `--registry FILE...` or
    `--registry-none` the preview is computed with that set, composed as a writing command composes it and recorded by nothing, and the
    set is part of the digest, so a `types apply` given the same set matches (SPEC-074 Amendment 3). The MCP tool gives neither: the
    recorded set."""
    if (price_in is None) != (price_out is None):
        raise UsageError("prices_incomplete")
    composed = registry_mod.compose_for_store(store, option, none, writing=bool(option or none))
    return preview_mod.compute(store, composed, price_in, price_out, route).preview


def preview(run) -> int:
    a = run.args
    store = Store.open(a.data, write=False)
    try:
        answer = read_preview(store, a.registry, a.price_in, a.price_out, a.registry_none, a.route)
    finally:
        store.close()
    print(json.dumps({"run_id": run.run_id, **answer}, ensure_ascii=False) if a.json else preview_mod.words(answer))
    return 0


def _configure(answer_dir):
    """`(source, setup, refusal)` of the backfill requests. A checking run (`--answer-dir`) asks step 1's job question and
    `layer_not_allowed` and is refused as a real run is without a models file that names the `extract_graph` job; it needs no key,
    host check or filled prompt (SPEC-069 amendment 28, revision 2)."""
    if answer_dir:
        try:
            setup = model_mod.configure_injected(os.environ)
        except model_mod.ConfigRefused as refused:
            model_mod.log_refused(refused.reason)
            return None, None, refused.reason
        model_mod.log_configured(setup, injected=True)
        return backfill_mod.AnswerDirSource(answer_dir), setup, None
    try:
        setup = model_mod.configure(os.environ)
    except model_mod.ConfigRefused as refused:
        model_mod.log_refused(refused.reason)
        return None, None, refused.reason
    model_mod.log_configured(setup)
    return model_mod.ModelSource(setup), setup, None


def _harness_route(a, refusal, cap, sampling=None):
    """The Harness route of `types apply --route harness`: `(HarnessRoute, refusal)`. A checking run (`--answer-dir`) reads pass N's answer from
    `<content hex>.backfill.<N>.json`; the job's refusals are recorded on every backfill note run as a step 1 refusal is."""
    from kos_graph.harness import config as harness_config, route as route_mod
    checking = bool(a.answer_dir)
    try:
        setup = harness_config.configure(os.environ, injected=checking)
    except model_mod.ConfigRefused as refused:
        harness_config.log_refused(refused.reason)
        return route_mod.HarnessRoute(setup=None, cap=cap, checking=checking, answer_dir=a.answer_dir, bundle_dir=a.bundle_dir,
                                      sampling=sampling or sampling_mod.Sampling()), refusal or refused.reason
    harness_config.log_configured(setup, cap)
    return route_mod.HarnessRoute(setup=setup, cap=cap, checking=checking, answer_dir=a.answer_dir, bundle_dir=a.bundle_dir,
                                  sampling=sampling or sampling_mod.Sampling()), refusal


def apply(run) -> int:
    from kos_graph.extraction import commands as commands_mod
    before = commands_mod.saved_handlers()
    try:
        return _apply(run)
    finally:
        commands_mod.restore_handlers(before)       # SPEC-104 C8: an in-process caller gets its own SIGINT and SIGTERM handlers back


def _apply(run) -> int:
    from kos_graph.cli import _day
    from kos_graph.extraction import run as run_mod
    from kos_graph.extraction.commands import _url
    from kos_graph.session import Session
    a = run.args
    harness = a.route == "harness"
    if harness:
        from kos_graph.extraction.commands import install_term_handler
        install_term_handler(None, harness_route_mod.end_at_once)   # SPEC-104 C8: from the command's start; the route's own handler replaces it before the backfill
    if not harness and (a.spend_cap is not None or a.bundle_dir or sampling_mod.given(a)):
        raise UsageError("harness_option_on_direct_route")
    if (a.answer_dir or a.bundle_dir) and os.environ.get(model_mod.CHECKING_VARIABLE) != "1":
        raise UsageError("checking_off")
    cap = sampling = None
    if harness:
        from kos_graph.extraction.commands import _spend_cap
        cap = _spend_cap(a.spend_cap)
        sampling = sampling_mod.of_args(a)
    run.store = Store.open(a.data)
    store = run.store
    run_mod.require_owner(ObjectIndex(store))
    if a.by is None or not str(a.by).strip():
        refuse("by_missing")
    if a.basis is None or not str(a.basis).strip():
        refuse("basis_missing")
    composed = registry_mod.compose_for_store(store, a.registry, a.registry_none, writing=True)
    state = preview_mod.compute(store, composed, route=a.route)
    if a.preview.strip().lower() != state.digest:
        refuse("preview_stale")
    if not a.no_backfill and a.max_calls is not None and len(state.backfills) > a.max_calls:
        refuse("backfill_over_limit")
    a.url = _url(a)
    today = _day(a.today)
    writer = run.lake(store, a.test_lake)                 # the guard: a refusal ends the command before any write
    store.start_run(run.run_id, "types apply")
    relabelled = material_mod.ensure(store, run.client)    # SPEC-104 A4: right after the guard, when the store's runs are not yet relabelled
    # (it writes the runs' material labels and check rows, derived data that a refusal below leaves in place)
    if retype_mod.read_back(store, run.client, composed.registry, run.run_id)["changed"]:      # SPEC-122: the owner's type change, read before the release is written
        if preview_mod.compute(store, composed, route=a.route).digest != a.preview.strip().lower():
            refuse("preview_stale")                       # the plan changed with it: the owner previews again (the owner rows stay)
    registry_mod.precheck(composed.registry, store)       # every refusal the store alone can give, then the first write of the registry:
    registry_mod.record_files(store, composed, run.run_id)
    persist.close_stopped(store)
    started = time.perf_counter()
    if state.release is not None:
        release_mod.write_release(store, state.release, service.open_release(store), "types apply", state.digest)
    registry = registry_mod.compose_for_store(store, [], False, writing=False).registry
    registry_mod.ensure(registry, run.client, writer, store)
    if state.release is not None:
        log.event(9, "types", "RELEASE_APPLIED", release=state.release["number"], version=registry.version,
                  entries=len(state.release["entries"]), ms=int((time.perf_counter() - started) * 1000))
    index = ObjectIndex(store)
    session = Session(store, writer, registry, today)
    run.S = session
    ctx = fill_mod.Context(store, index, registry, ModelView(registry), run.run_id, writer, today, session)
    fills = {"runs": 0, "new": 0, "unsure": 0, "enriched": 0, "links": 0, "claims": 0, "retyped": 0}
    backfills = {"done": 0, "skipped": 0, "not_done": 0, "requests": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0,
                 "cost_usd": 0.0, "cost_unknown": 0}
    refused_claims, not_done, stopped, refused_in_a_row = 0, 0, None, 0
    retype_mod.reconcile_index(store)                 # SPEC-074 Amendment 6, reading S-3: the index follows the ledger before the first match
    mem = MemIndex(store, registry)
    log.event(6, "match", "HINT_FORMS_READ", run="-", forms=mem.hint_forms, objects=mem.hint_objects)
    for plan in fill_mod.plan_fills(store, registry, mem):
        res = fill_mod.run_fill(ctx, plan, mem)
        fills["runs"] += 1
        for key in ("new", "unsure", "enriched", "links", "claims", "retyped"):
            fills[key] += res.get(key, 0)
        refused_claims += res["refused"]
        not_done += res["result"] == "not_done"
    if not a.no_backfill:
        items = backfill_mod.plan_backfill(store, registry)
        if items:
            source, setup, refusal = _configure(a.answer_dir)
            route = None
            if harness:
                route, refusal = _harness_route(a, refusal, cap, sampling)
                from kos_graph.extraction.commands import install_term_handler
                install_term_handler(route)        # SPEC-089 Amendment 1: a stopped command ends its pass in hand cleanly
            known_cut = backfill_mod.selection_cuts(ctx, items, run.client) if source is not None else 0
            log.event(8, "backfill", "BACKFILL_SELECTED", notes=len(items),
                      object_types=len({t for i in items for t in i.missing_objects}),
                      link_classes=len({t for i in items for t in i.missing_links}), skipped=backfill_mod.skipped_contents(store),
                      known_cut=known_cut)
            mem = MemIndex(store, registry)
            for n, item in enumerate(items, 1):
                res = backfill_mod.run_backfill(ctx, item, mem, source=source, setup=setup, refusal=refusal, client=run.client, harness=route)
                backfills[res["result"] if res["result"] in ("done", "skipped", "not_done") else "not_done"] += 1
                for key in ("requests", "tokens_in", "tokens_out", "seconds", "cost_unknown"):
                    backfills[key] += res.get(key, 0)
                backfills["cost_usd"] += res.get("cost", 0.0)
                refused_in_a_row = refused_in_a_row + 1 if res.get("reason") == "provider_refused" else 0
                refused_claims += res.get("refused", 0)
                not_done += res["result"] == "not_done"
                if route is not None and res.get("reason") in harness_route_mod.INFRASTRUCTURE and n < len(items):    # SPEC-096: no further backfill starts
                    stopped = {"stopped": res["reason"], "not_started": len(items) - n}
                    break
                if res.get("reason") == "quota_exhausted":      # no credit: no further backfill starts; the release and fills stand
                    stopped = {"stopped": model_mod.stop_reason(res.get("quota")), "not_started": len(items) - n}
                    if res.get("quota") is not None:
                        model_mod.log_quota(res["quota"], stopped["not_started"])
                    break
                if refused_in_a_row >= model_mod.PROVIDER_REFUSED_AFTER and n < len(items):    # SPEC-069 amendment 26
                    stopped = {"stopped": "provider_refused", "not_started": len(items) - n}
                    model_mod.log_provider_refused(stopped["not_started"], getattr(res.get("provider_refused"), "status", 403))
                    break
    backfills["seconds"] = round(backfills["seconds"], 3)
    backfills["cost_usd"] = round(backfills["cost_usd"], 6)
    run.result = {"release": None if state.release is None else state.release["number"], "version": registry.version,
                  "fills": fills, "backfills": backfills, "claims_refused": refused_claims, **(stopped or {})}
    if relabelled is not None:
        run.result["material_relabel"] = relabelled
    if stopped and stopped["stopped"] in ("quota_exhausted", "allowance_exhausted"):
        return 8
    if not_done:
        return 7
    return 1 if refused_claims else 0
