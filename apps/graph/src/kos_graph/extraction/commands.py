"""The commands of SPEC-069: `prepare`, `owner`, `process`, `show`, `export` (called from `cli.Run.execute`)."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import signal
from pathlib import Path

from kos_graph import log, registry as registry_mod, retype as retype_mod
from kos_graph.errors import GraphError, InputRefused, LakeError, LakeNoteUnavailable, LakeRefused, UsageError
from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, extractor_version, draft as draft_mod, model as model_mod, persist, prompt as prompt_mod
from kos_graph.extraction import endpoint as endpoint_mod, material as material_mod, reference as reference_mod, run as run_mod, source as source_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.note import ReaderRefused, read_note_bytes
from kos_graph.extraction.registry_view import ModelView
from kos_graph.store import Store

COMMANDS = {"prepare", "owner", "process", "show", "export"}
from kos_graph.harness import route as harness_mod, sampling as sampling_mod     # noqa: E402  (the Harness route's reasons, SPEC-089)
MCP_VARIABLE = "KOS_GRAPH_MCP_URL"


def add_parsers(top, common) -> None:
    prepare = top.add_parser("prepare")
    prepare.add_argument("--data", required=True)
    prepare.add_argument("--log-level", type=int, default=4)
    prepare.add_argument("--operation-id")
    owner = top.add_parser("owner")
    owner.add_argument("--data", required=True)
    owner.add_argument("--name", required=True)
    owner.add_argument("--alias", action="append", default=[])
    owner.add_argument("--log-level", type=int, default=4)
    owner.add_argument("--operation-id")
    process = top.add_parser("process")
    common(process, url=False, registry=True, today=True)
    process.add_argument("--mcp")
    process.add_argument("--content-id", action="append", default=[])
    process.add_argument("--all", action="store_true")
    process.add_argument("--scheduled-local", action="store_true")
    process.add_argument("--again", action="store_true")
    process.add_argument("--answer-file", action="append", default=[])
    process.add_argument("--passes", choices=("staged", "single"), default="staged")
    process.add_argument("--live-pass", choices=("second_look",))     # checking only (SPEC-069 amendment 28, revision 2)
    process.add_argument("--route", choices=("direct", "harness"), default="direct")      # SPEC-089: who answers the extraction requests
    process.add_argument("--spend-cap")                                                   # SPEC-089: USD, the Harness passes of the command
    process.add_argument("--bundle-dir")                                                  # SPEC-096: checking only, each pass's input files
    process.add_argument("--harness-probe", action="store_true")                          # SPEC-089 AC-2: checking only
    sampling_mod.add_options(process)                                                     # SPEC-104 C7.2: the Harness route's sampling
    show = top.add_parser("show")
    common(show, url=False, test_lake=False)
    show.add_argument("--mcp")
    show.add_argument("--content-id", required=True)
    show.add_argument("--run")
    export = top.add_parser("export")
    export.add_argument("--data", required=True)
    export.add_argument("--out", required=True)
    export.add_argument("--run", action="append", required=True)
    export.add_argument("--log-level", type=int, default=4)
    export.add_argument("--operation-id")


def _url(args) -> str:
    url = getattr(args, "mcp", None) or os.environ.get(MCP_VARIABLE)
    if not url:
        raise UsageError("mcp_missing")
    return url


def execute(run, command: str) -> int:
    return {"prepare": prepare, "owner": owner, "process": process, "show": show, "export": export}[command](run)


def prepare(run) -> int:
    run.store = Store.open(run.args.data)      # creates or opens and migrates; writes nothing else (no `asrt_runs` row)
    return 0


def owner(run) -> int:
    a = run.args
    run.store = Store.open(a.data)
    run.store.start_run(run.run_id, "owner")
    index = ObjectIndex(run.store)
    with run.store.tx():
        known = index.owner()
        created = known is None
        if created:
            known = index.add_object("person", a.name, a.alias, run=run.run_id, owner=True)
            added = len(a.alias)
        else:
            added = sum(index.add_alias(known.object_id, form, run.run_id, hint=False) for form in [a.name, *a.alias])
    run.result = {"owner_created": int(created), "owner_aliases_added": added}
    log.event(8, "index", "OWNER_RECORDED", aliases_added=added)
    return 0


# ---- process -------------------------------------------------------------------------------------------------------


STAGE_PREFIXES = ("roots", "links", "subtypes")
SECOND_LOOK_PREFIX = "second_look"        # SPEC-069 amendment 28, revision 2: `--answer-file second_look:FILE`, in a staged and in a single run


def parse_answer_file(spec: str) -> tuple:
    """`(stage, path)` of an `--answer-file`: `STAGE:FILE` for a staged run (`roots`, `subtypes:<root key>`, `links`), a bare
    path (stage None) for a single run's. A prefix that is not a pass of `process` is misuse."""
    head, sep, rest = spec.partition(":")
    if sep and head == "subtypes":
        root, sep2, path = rest.partition(":")
        if not sep2 or not root or not path:
            raise UsageError("answer_file_stage_unknown")
        return f"subtypes:{root}", path
    if sep and head in STAGE_PREFIXES:
        return head, rest
    if sep and head == SECOND_LOOK_PREFIX:
        return SECOND_LOOK_PREFIX, rest
    if sep and head == "backfill":
        raise UsageError("answer_file_stage_unknown")
    return None, spec


def parse_pass_answer(spec: str) -> tuple:
    """`(N, path)` of a Harness `--answer-file N:FILE` (N = 1 to 3: the agent's answer to pass N), or `("second_look", path)`. Anything else is misuse."""
    head, sep, rest = spec.partition(":")
    if sep and head == SECOND_LOOK_PREFIX:
        return SECOND_LOOK_PREFIX, rest
    if sep and head in ("1", "2", "3") and rest:
        return int(head), rest
    raise UsageError("answer_file_stage_unknown")


def _configure_harness_answers(a, environ):
    """A Harness checking run (SPEC-096 part 10): `--answer-file N:FILE` is pass N's answer for every note run; several files of one N are its
    parts, in the order given. The second look's file is read as before."""
    given: dict = {}
    second_text = None
    for spec in a.answer_file:
        stage, name = parse_pass_answer(spec)
        try:
            text = Path(name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise UsageError("answer_file_unreadable") from None
        if stage == SECOND_LOOK_PREFIX:
            second_text = text
        else:
            given.setdefault(stage, []).append(text)
    if any(len(parts) > 8 for parts in given.values()):
        raise UsageError("answer_files_too_many")
    a.harness_answers = given
    injected = model_mod.StagedInjectedSource({}, second_look=second_text)
    if getattr(a, "live_pass", None):
        try:
            setup = model_mod.configure(environ)
        except model_mod.ConfigRefused as refused:
            model_mod.log_refused(refused.reason)
            return injected, None, refused.reason, None
        model_mod.log_configured(setup)
        return injected, setup, None, model_mod.ModelSource(setup)
    try:
        setup = model_mod.configure_injected(environ)
    except model_mod.ConfigRefused as refused:
        model_mod.log_refused(refused.reason)
        return injected, None, refused.reason, None
    model_mod.log_configured(setup, injected=True)
    return injected, setup, None, None


def _configure(a, environ):
    """Step 1, once per command: `(source, setup, refusal, live)`. A checking run (`--answer-file`) asks step 1's job question and
    `layer_not_allowed` too, and is refused as a real run is when its models file is missing, invalid or names no `extract_graph` job
    (amendment 28, revision 2); it needs no key, host check or filled prompt. With `--live-pass second_look` step 1 is a real run's and
    `live` is the real source of the second look."""
    if a.answer_file and getattr(a, "route", "direct") == "harness":
        return _configure_harness_answers(a, environ)
    if a.answer_file:
        parsed = [parse_answer_file(name) for name in a.answer_file]
        second = [(stage, name) for stage, name in parsed if stage == SECOND_LOOK_PREFIX]
        parsed = [(stage, name) for stage, name in parsed if stage != SECOND_LOOK_PREFIX]
        if a.passes == "single" and any(stage for stage, _ in parsed):
            raise UsageError("answer_file_stage_in_single")
        if a.passes == "staged" and any(stage is None for stage, _ in parsed):
            raise UsageError("answer_file_stage_missing")
        texts = []
        for _, name in [*parsed, *second]:
            try:
                texts.append(Path(name).read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                raise UsageError("answer_file_unreadable") from None
        second_text = texts[len(parsed):][-1] if second else None
        texts = texts[:len(parsed)]
        if a.passes == "single":
            injected = model_mod.InjectedSource(texts, second_look=second_text)
        else:
            by_stage: dict = {}
            for (stage, _), text in zip(parsed, texts):
                by_stage.setdefault(stage, []).append(text)
            injected = model_mod.StagedInjectedSource(by_stage, second_look=second_text)
        if getattr(a, "live_pass", None):
            try:
                setup = model_mod.configure(environ)
            except model_mod.ConfigRefused as refused:
                model_mod.log_refused(refused.reason)
                return injected, None, refused.reason, None
            model_mod.log_configured(setup)
            return injected, setup, None, model_mod.ModelSource(setup)
        try:
            setup = model_mod.configure_injected(environ)
        except model_mod.ConfigRefused as refused:
            model_mod.log_refused(refused.reason)
            return injected, None, refused.reason, None
        model_mod.log_configured(setup, injected=True)
        return injected, setup, None, None
    try:
        setup = model_mod.configure(environ, scheduled=True) if a.scheduled_local else model_mod.configure(environ)
    except model_mod.ConfigRefused as refused:
        if a.scheduled_local:
            log.event(9, "model", "SCHEDULED_ROUTE_REFUSED", reason=refused.reason)
            raise InputRefused(refused.reason) from None
        model_mod.log_refused(refused.reason)
        return None, None, refused.reason, None
    if a.scheduled_local:
        log.event(8, "model", "SCHEDULED_ROUTE_CONFIRMED", locality="local", route="direct")
    model_mod.log_configured(setup)
    return model_mod.ModelSource(setup), setup, None, None


def _endpoint_down(params, environ, harness, cause) -> str | None:
    """SPEC-324, Amendment 1, C2: the reason a live local model's endpoint does not answer, or None (it answers, or there is none to ask: a
    cloud recipient, the Harness route, a checking run, a private offline run). Sends no content and makes no model call."""
    setup = params.setup
    if (harness or setup is None or not isinstance(params.source, model_mod.ModelSource) or setup.job.get("locality") != "local"
            or not setup.base_url or "MEMORY_OS_KWIZ_OFFLINE" in environ):
        return None
    reason = endpoint_mod.check(setup.base_url)
    log.event(9, "model", "MODEL_ENDPOINT_CHECKED", job="extract_graph", cause=cause, outcome="up" if reason is None else "down", reason=reason or "-")
    return reason


def process(run) -> int:
    before = saved_handlers()
    try:
        return _process(run)
    finally:
        restore_handlers(before)       # an in-process caller (a test) gets its own handlers back


def _process(run) -> int:
    from kos_graph.enter import enter_batches
    from kos_graph.session import Session
    a, environ = run.args, os.environ
    harness = a.route == "harness"
    if a.scheduled_local and (harness or a.again or not a.all or a.content_id or a.answer_file or a.live_pass or a.passes != "staged"):
        raise UsageError("scheduled_local_required")
    if not harness and (a.spend_cap is not None or a.harness_probe or a.bundle_dir or sampling_mod.given(a)):
        raise UsageError("harness_option_on_direct_route")
    if harness and a.passes == "single":            # SPEC-096: the Harness route answers the staged run only
        raise UsageError("harness_staged_only")
    if a.bundle_dir and environ.get(model_mod.CHECKING_VARIABLE) != "1":
        raise UsageError("checking_off")
    if harness and a.harness_probe:                 # SPEC-089 AC-2: checking only; it starts containers but sends no model request
        if environ.get(model_mod.CHECKING_VARIABLE) != "1":
            raise UsageError("checking_off")
        return _probe(run)
    cap = _spend_cap(a.spend_cap) if harness else None
    sampling = sampling_mod.of_args(a) if harness else None       # SPEC-104 C7.2: refused outside the bounds, exit 2
    model_mod.require_live_pass(a.live_pass, a.answer_file, environ)
    # on the Harness route the answer files are one request's attempts: several notes may share them (SPEC-089 "Configuration")
    model_mod.require_checking(a.answer_file, environ, None if harness else a.content_id)
    if not a.all and not a.content_id:
        raise UsageError("content_missing")
    url = _url(a)
    run.store = Store.open(a.data)
    store = run.store
    index = ObjectIndex(store)
    run_mod.require_owner(index)                 # before the guard and any read
    composed = registry_mod.compose_for_store(store, a.registry, a.registry_none, writing=True)
    registry = composed.registry
    store.start_run(run.run_id, "process")       # after the composition: a refused registry leaves no run row
    persist.close_stopped(store)
    from kos_graph.cli import _day
    today = _day(a.today)
    a.url = url
    source, setup, refusal, live = _configure(a, environ)
    harness_route = None
    if harness:
        harness_route, refusal = _harness_route(a, environ, refusal, cap, sampling)
        install_term_handler(harness_route)        # SPEC-089 Amendment 1: the Harness route only; the direct route installs none
    view = ModelView(registry)
    staged = a.passes == "staged"
    direct_digest = prompt_mod.staged_digest() if staged else prompt_mod.digest()
    if harness:
        from kos_graph.harness import passes as harness_passes
        direct_digest = harness_passes.passes_digest(harness_route.sampling)
    log.event(8, "extract", "EXTRACTOR_CONFIGURED", variant="model", extractor_version=extractor_version(staged, a.route),
              registry_version=view.version, prompt_digest=direct_digest,
              checking=bool(a.answer_file), mode=a.passes, live_pass=a.live_pass or "-")
    writer = run.lake(store, a.test_lake)         # the guard: a refusal ends the command before any note is read
    relabelled = material_mod.ensure(store, run.client)       # SPEC-104 A4: right after the guard, when the store's runs are not yet relabelled
    # (it writes the runs' material labels and check rows, derived data that a refusal below leaves in place)
    registry_mod.precheck(registry, store)                     # every refusal the store alone can give, then
    registry_mod.record_files(store, composed, run.run_id)     # the first write of the registry: after the composition passed
    registry_mod.ensure(registry, run.client, writer, store)
    retype_mod.read_back(store, run.client, registry, run.run_id)      # SPEC-122: the owner's type change in the Lake, read once before any note
    run.lake_writer = writer
    session = Session(store, writer, registry, today)
    run.S = session
    client = run.client
    params = run_mod.Params(store=store, index=index, registry=registry, run_id=run.run_id, source=source, setup=setup,
                            config_refusal=refusal, passes=a.passes, live_source=live, harness=harness_route,
                            trigger="scheduled" if a.scheduled_local else "cli")
    files = client.list_objects("system:file")      # The selection and file mentions use one snapshot.
    params.lake_files = [(o["id"], o["name"]) for o in files
                         if not o.get("trashed") and isinstance(o.get("id"), str) and isinstance(o.get("name"), str)]
    totals = {"notes": 0, "done": 0, "unchanged": 0, "skipped": 0, "not_done": 0, "claims_refused": 0}
    cost, cost_unknown = 0.0, 0
    revisit = a.all and not a.again and not a.content_id
    if revisit:
        selected = source_mod.snapshot(client, [o["id"] for o in files if not o.get("trashed")], lambda: _check_stop(params))
        plan = [_read_item(client, params, Planned(cid, file_id=file, gone=gone)) for cid, (gone, file) in selected.items()]
        items = _ready_plan(client, plan, params)
    else:
        plan = items = _plan(client, a, params, registry)
    if params.trigger == "scheduled":
        for item in plan:
            item.late = persist.last_scheduled_unavailable(store, item.content_id)
    stopped, refused_in_a_row = None, 0
    taken: set[int] = set()                    # the planned notes this run has taken (by identity: a content may be asked for twice)
    down = _endpoint_down(params, environ, harness, "start") if plan else None
    if down is not None:
        stopped = {"stopped": "model_endpoint_unavailable", "not_started": _to_take(plan, store, a.again, taken, params)}
        items = ()
    for n, item in enumerate(items, 1):
        outcome = _one(run, params, item, today, enter_batches, a.again)
        taken.add(id(item))
        totals["notes"] += 1
        totals[{"handoff": "done"}.get(outcome.result, outcome.result)] += 1
        totals["claims_refused"] += outcome.counts.get("refused", 0) if outcome.result == "handoff" else 0
        cost += outcome.counts.get("cost", 0.0)
        cost_unknown += outcome.counts.get("cost_unknown", 0)
        if revisit:
            # Retain the completed prefix and its spending on a later failed identity read.
            run.result = {**totals, "cost_usd": round(cost, 6), "cost_unknown": cost_unknown}
            if harness_route is not None:
                run.result["harness_cost_usd"] = round(harness_route.spent, 6)
            if outcome.identity_error is not None:
                raise outcome.identity_error
        refused_in_a_row = refused_in_a_row + 1 if outcome.reason == "provider_refused" else 0
        if outcome.reason == "scheduled_local_required" and n < len(plan):
            stopped = {"stopped": outcome.reason, "not_started": _to_take(plan, store, a.again, taken, params)}
            break
        if harness and outcome.reason in harness_mod.INFRASTRUCTURE and n < len(plan):   # SPEC-089: no further note run starts
            stopped = {"stopped": outcome.reason, "not_started": _to_take(plan, store, a.again, taken, params)}
            break
        if outcome.reason == "model_unavailable" and n < len(plan) and _endpoint_down(params, environ, harness, "failure") is not None:
            stopped = {"stopped": "model_endpoint_unavailable", "not_started": _to_take(plan, store, a.again, taken, params)}
            break
        if outcome.reason == "quota_exhausted":        # no credit: no further note run starts (SPEC-074 Amendment 3)
            stopped = {"stopped": model_mod.stop_reason(outcome.quota), "not_started": _to_take(plan, store, a.again, taken, params)}   # `allowance_exhausted` for a subscription's allowance (SPEC-096 amendment (j), j4)
            if outcome.quota is not None:
                model_mod.log_quota(outcome.quota, stopped["not_started"])
            break
        if refused_in_a_row >= model_mod.PROVIDER_REFUSED_AFTER and n < len(plan):   # SPEC-069 amendment 26: two in a row end the command
            stopped = {"stopped": "provider_refused", "not_started": _to_take(plan, store, a.again, taken, params)}
            model_mod.log_provider_refused(stopped["not_started"], getattr(outcome.refused, "status", 403))
            break
    run.result = {**totals, **(stopped or {}), "cost_usd": round(cost, 6), "cost_unknown": cost_unknown}
    if relabelled is not None:
        run.result["material_relabel"] = relabelled
    if harness_route is not None:
        run.result["harness_cost_usd"] = round(harness_route.spent, 6)
    if a.passes == "staged":
        from kos_graph.inbox import place as inbox_place
        run.result = {**run.result, **inbox_place.command_summary(store, run.run_id)}
    if stopped and stopped["stopped"] in ("quota_exhausted", "allowance_exhausted"):
        return 8
    if totals["not_done"] or stopped:
        return 7
    return 1 if totals["claims_refused"] else 0


STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)     # SPEC-104 C8: Ctrl-C is handled exactly like the server's stop


def install_term_handler(route, handler=None) -> None:
    """The one place that installs the stop handler (SPEC-089 Amendment 1, SPEC-104 C8): for SIGTERM and for SIGINT, a stopped run ends its
    attempt in hand cleanly, then ends by the signal it got. `handler` (with no route) is installed for both. A command that is not the main
    thread of its process (an embedding caller) keeps the default."""
    for number in STOP_SIGNALS:
        try:
            signal.signal(number, handler if route is None else route.on_signal)
        except ValueError:
            pass


def saved_handlers() -> dict:
    """The caller's own handlers of the two stop signals, to give back."""
    return {number: signal.getsignal(number) for number in STOP_SIGNALS}


def restore_handlers(before: dict) -> None:
    for number, handler in before.items():
        try:
            if signal.getsignal(number) != handler and handler is not None:
                signal.signal(number, handler)
        except ValueError:
            pass


def _spend_cap(text) -> float:
    """SPEC-089: `--spend-cap` USD, above 0 and at most 1.00 (`spend_cap_missing`, `spend_cap_invalid`; exit 2)."""
    if text is None:
        raise UsageError("spend_cap_missing")
    try:
        cap = float(text)
    except ValueError:
        raise UsageError("spend_cap_invalid") from None
    if not (0 < cap <= 1.00) or cap != cap:
        raise UsageError("spend_cap_invalid")
    return cap


def _harness_route(a, environ, refusal, cap, sampling=None):
    """The Harness route of a command: `(HarnessRoute, refusal)`. The job's refusals (`model_not_configured`, `harness_route_refused`,
    `harness_profile_refused`, a key's) are recorded on every note run like step 1's; they come before the direct job's own."""
    from kos_graph.harness import config as harness_config, route as harness_mod
    checking = bool(a.answer_file)
    try:
        setup = harness_config.configure(environ, injected=checking)
    except model_mod.ConfigRefused as refused:
        harness_config.log_refused(refused.reason)
        return harness_mod.HarnessRoute(setup=None, cap=cap, checking=checking, answers=getattr(a, "harness_answers", {}),
                                      bundle_dir=a.bundle_dir, sampling=sampling or sampling_mod.Sampling()), refused.reason
    harness_config.log_configured(setup, cap)
    return harness_mod.HarnessRoute(setup=setup, cap=cap, checking=checking, answers=getattr(a, "harness_answers", {}),
                                  bundle_dir=a.bundle_dir, sampling=sampling or sampling_mod.Sampling()), refusal


def _probe(run) -> int:
    """`--harness-probe` (SPEC-089 AC-2): the seal check, its result in the summary line; exit 0 when every try failed as it must, else 1."""
    from kos_graph.harness import config as harness_config, probe, runner as runner_mod
    try:
        result = probe.seal_check()
    except runner_mod.InfraError as error:
        harness_config.log_refused(error.reason, infrastructure=True)
        run.result = {"probe": "not_run", "reason": error.reason}
        return 7
    run.result = {"probe": "passed" if result["ok"] else "failed", "probe_detail": result}
    return 0 if result["ok"] else 1


class Planned:
    def __init__(self, content_id, skip=None, fetched=None, file_id=None, modified=None, file_name=None, gone=False):
        self.content_id, self.skip, self.fetched, self.file_id, self.modified = content_id, skip, fetched, file_id, modified
        self.file_name = file_name          # the file's name as the app shows it: the content object's name (SPEC-069 amendment 35)
        self.gone = gone                    # no file of the content was in a watched folder when it was chosen
        self.sort = reference_mod.day_order(None, None, content_id)
        self.late = False        # SPEC-324, Amendment 1, C2: a scheduled run takes a note whose last scheduled run ended `model_unavailable` last


def _plan(client, a, params, registry) -> list:
    """The contents to run, each read once: by the IDs given, or every final enriched content, ordered by day
    (SPEC-069 amendment 25): the resolved document date or else the UTC date of the weak date, a content with neither last, a document date
    first within a day, then content ID."""
    if a.content_id:
        wanted = [{"content_id": c, "file_id": None, "state": None, "final": None} for c in a.content_id]
    else:
        wanted = source_mod.list_contents(client)
    plan = []
    for entry in wanted:
        cid = entry["content_id"]
        fetched = source_mod.fetch_note(client, cid)
        item = Planned(cid, fetched=fetched)
        if not fetched.found:
            item.skip = "no_note"
        elif entry["state"] == source_mod.NOT_WATCHED:
            item.skip = source_mod.NOT_WATCHED
        elif not fetched.final:
            item.skip = "not_final"
        elif fetched.state != "ready":
            item.skip = "not_enriched"
        else:
            item.file_id, modified, item.file_name = source_mod.file_of(client, cid)
            item.modified = modified
            if a.all:
                try:
                    read = read_note_bytes(fetched.data, params.reader)
                    refs = reference_mod.resolve_references(read.seeds.date.value if read.seeds.date else None,
                                                            read.records_meeting, modified)
                    item.sort = reference_mod.day_order(refs.document_date, refs.modified_at, cid)
                except ReaderRefused:
                    pass
        plan.append(item)
    if a.all:
        plan.sort(key=lambda i: i.sort)
    return plan


# What a skipped note says of the work that waits: a note with no text (`no_note`), a note of a file that is not in a watched folder
# (`not_watched`) and a note a scheduled run gave up on (`attempts_exhausted`, a group of its own with its own button) wait for nothing a
# later run does; a note still being written or enriched (`not_final`, `not_enriched`) and a note whose version changed under the run
# (`version_changed`) are taken by the next run.
NOT_WAITING = frozenset({"no_note", source_mod.NOT_WATCHED, "attempts_exhausted"})


def _to_take(plan, store, again, taken=frozenset(), params=None) -> int:
    """The notes of the plan that a run which stopped has not taken, less (SPEC-324, Amendment 1, C2):

    - a ready note the run's own comparison would leave `unchanged`: the same text, extractor version and prompt digest as its latest
      finished run (`run_mod.same_as_latest`, the function `process_note` uses). The text comes from the plan, the version and digest from the
      run's settings, read once here. A run asked to extract again leaves nothing out;
    - a note a scheduled run would skip as `attempts_exhausted` (a manual run takes it, so it counts it);
    - a note with `no_note`: it waits for the conversion, not for the graph;
    - a note of a file that is not in a watched folder (`not_watched`): no run takes it until the file is back;
    - a recording no consent rule lets through: every run skips it as `transcripts_not_allowed` (`run_mod.transcript_is_blocked`, built on
      the functions `process_note` uses).

    A note that is `not_final`, `not_enriched` or `version_changed` is counted whatever text it has, and so is one the run would refuse only
    after reading it (`reader_not_supported`, `source_content_mismatch`, `note_too_long`). Taken by set, not by position: the run goes by
    (`late`, `sort`), the plan by the Lake."""
    version, digest = run_mod.settings_of(params) if params is not None else (None, None)
    count = 0
    blocked = 0
    for item in plan:
        if id(item) in taken or item.skip in NOT_WAITING:
            continue
        fetched = item.fetched
        # A note a scheduled run gave up on is found by the test the run applies when it takes the note, also for a note it did not reach.
        if params is not None and not item.skip and fetched is not None and run_mod.scheduled_exhausted(params, item.content_id, fetched.note_content_id):
            continue
        data = getattr(fetched, "data", None)
        # A recording no consent rule lets through is skipped by every run (`transcripts_not_allowed`): it waits for nobody.
        if params is not None and not item.skip and data is not None and run_mod.transcript_is_blocked(params, item.content_id, data):
            blocked += 1
            continue
        if not again and version is not None and not item.skip and fetched is not None and fetched.note_content_id is not None \
                and run_mod.same_as_latest(store, item.content_id, fetched.note_content_id, version, digest):
            continue
        count += 1
    if blocked:
        # One line for the whole count: the consent question was asked to count, no run was made and nothing was sent.
        log.event(9, "extract", "EGRESS_COUNTED", blocked_recordings=blocked, run="none")
    return count


def _check_stop(params):
    if params.harness is not None and params.harness.cancelled():
        log.event(9, "extract", "NOTE_DISPATCH_STOPPED", reason="cancelled")
        params.harness.end()
        raise InterruptedError("cancelled")     # An injected terminator may return.


def _trace_item(item, block, stage, reason, run=None):
    holder = log.holder(item.file_id)
    fetched = item.fetched
    log.event(8, "extract", block, stage=stage, content_id=item.content_id, lake_id=holder,
              note_sha256=(fetched.note_content_id or "-").split(":")[-1] if fetched else "-",
              epoch=fetched.epoch if fetched and fetched.epoch is not None else "-", reason=reason,
              **({"run": run} if run else {}))


def _read_item(client, params, item, *, revisit=False):
    """Readiness follows read_note, never a stale processing row."""
    stop = lambda: _check_stop(params)
    previous = item.fetched
    try:
        try:
            fresh = source_mod.fetch_note(client, item.content_id, planning=True, stop=stop)
        except (LakeNoteUnavailable, LakeRefused):      # an answer about this one note: it proves neither absence nor a new version
            item.skip = "identity_unavailable"
            return item
        if fresh.reason == "version_changed" or (revisit and (not fresh.found or fresh.epoch != previous.epoch)):
            item.fetched = previous or fresh
            item.skip = "version_changed"
            return item
        item.fetched = fresh
        if not fresh.found:
            item.skip = "no_note"
        elif item.gone:
            item.skip = source_mod.NOT_WATCHED
        elif not fresh.final:
            item.skip = "not_final"
            if not revisit:
                _trace_item(item, "NOTE_WAITING", "plan", item.skip)
        elif fresh.state != "ready":
            item.skip = "not_enriched"
        else:
            details = source_mod.file_details(client, item.file_id, item.content_id, stop)
            if details is None:
                item.skip = "version_changed"
                return item
            item.modified, item.file_name = details
            item.skip = None
            try:
                note = read_note_bytes(fresh.data, params.reader)
                refs = reference_mod.resolve_references(note.seeds.date.value if note.seeds.date else None,
                                                        note.records_meeting, item.modified)
                item.sort = reference_mod.day_order(refs.document_date, refs.modified_at, item.content_id)
            except ReaderRefused:
                pass     # The note run records the reader's verdict.
        return item
    except LakeError:
        _trace_item(item, "NOTE_IDENTITY", "revisit" if revisit else "plan", "identity_unavailable")
        raise
    finally:
        if item.skip in ("version_changed", "identity_unavailable"):
            _trace_item(item, "NOTE_IDENTITY", "revisit" if revisit else "plan", item.skip)


def _ready_plan(client, plan, params):
    """Two finite groups share one command, including its spend cap and early-stop counters."""
    pending = []
    for item in sorted(plan, key=lambda entry: (entry.late, entry.sort)):
        _check_stop(params)
        if item.skip == "not_final":
            pending.append(item)
        else:
            yield item
    stop = lambda: _check_stop(params)
    for start in range(0, len(pending), source_mod.BATCH):
        group = pending[start:start + source_mod.BATCH]
        try:
            rows = source_mod.holders(client, [entry.file_id for entry in group], stop)
        except LakeError:
            log.event(9, "extract", "NOTE_IDENTITY", stage="revisit", count=len(group), reason="identity_unavailable")
            raise
        for item in group:
            stop()
            row = rows.get(item.file_id)
            if not row or row["contentId"] != item.content_id:
                item.skip = "version_changed"
            else:
                _read_item(client, params, item, revisit=True)
            _trace_item(item, "NOTE_REVISITED", "revisit", item.skip or "ready")
    for item in sorted(pending, key=lambda entry: (entry.late, entry.sort)):
        stop()
        yield item


def _one(run, params, item, today, enter_batches, again):
    def standing(stage, note_run=None):
        try:
            reason = source_mod.standing(run.client, item.fetched, item.file_id, lambda: _check_stop(params))
        except LakeError:
            _trace_item(item, "NOTE_IDENTITY", stage, "identity_unavailable", note_run)
            raise
        _trace_item(item, "NOTE_IDENTITY", stage, reason or "current", note_run)
        return reason

    def current(stage, note_run):
        return standing(stage, note_run) is None

    if not item.skip and item.fetched is not None and run_mod.scheduled_exhausted(params, item.content_id, item.fetched.note_content_id):
        item.skip = "attempts_exhausted"       # SPEC-324, Amendment 1, C2
    checked = run.args.all and not again and not run.args.content_id
    if checked and not item.skip:
        try:
            item.skip = standing("extract")
        except LakeNoteUnavailable:
            item.skip = "identity_unavailable"
    if item.skip:
        f = item.fetched
        return run_mod.record_skip(params, content_id=item.content_id, reason=item.skip, file=item.file_id,
                                   note_content_id=f.note_content_id if f else None, epoch=f.epoch if f else None)
    f = item.fetched
    outcome = run_mod.process_note(params, content_id=item.content_id, note=f.data, epoch=f.epoch if f.epoch is not None else 0, file=item.file_id,
                                   file_name=item.file_name, modified_at=item.modified, again=again, expected_note_content_id=f.note_content_id,
                                   pages=f.pages, state=f.state, final=f.final, current=current if checked else None,
                                   get_object=run.client.get_object)
    if outcome.result != "handoff":
        return outcome
    try:
        result = enter_batches(params.store, run.lake_writer, params.registry, [outcome.batch], today, outcome.run)
    except BaseException:
        with params.store.tx():
            persist.finish_run(params.store, outcome.run, "not_done", "stopped", outcome.counts)
        log.event(9, "extract", "NOTE_RUN_FINISHED", run=outcome.run, result="not_done", reason="stopped", created=0, enriched=0,
                  aliases=0, claims=0, refused=0, possibly_same=0, calls=outcome.counts.get("calls", 0), tokens_in=0,
                  tokens_out=0, ms=0)
        raise
    run_mod.complete_handoff(params, outcome, result)
    for key, value in result["summary"].items():
        if key in run.S.counts and isinstance(value, int):
            run.S.counts[key] += value
    run.S.__dict__["retyped"] = run.S.__dict__.get("retyped", 0) + outcome.counts.get("retyped", 0)
    run.S.contradictions.extend(result["summary"].get("contradictions", []))
    return outcome


# ---- show and export ------------------------------------------------------------------------------------------------


def _draft_row(store, content_id: str, run_id: str | None):
    if run_id:
        return store.one("SELECT * FROM draft_drafts WHERE run=?", (run_id,))
    return store.one("SELECT * FROM draft_drafts WHERE source_content_id=? ORDER BY draft_id DESC", (content_id,))


def show(run) -> int:
    from kos_graph.lake import LakeClient
    a = run.args
    run.store = Store.open(a.data, write=False)
    store = run.store
    row = _draft_row(store, a.content_id, a.run)
    if row is None:
        raise InputRefused("draft_not_found", line=0)
    draft = json.loads(row["draft_json"])
    client = LakeClient(_url(a), run.run_id, transport=run.transport)
    run.client = client
    names = {}
    items = []
    for item in draft["items"]:
        out = dict(item)
        if item["kind"] == "object" and item.get("object_id"):
            known = store.one("SELECT lake_id FROM idx_objects WHERE object_id=?", (item["object_id"],))
            lake = known["lake_id"] if known else None
            out["lake_id"] = lake
            if lake:
                if lake not in names:
                    names[lake] = client.get_object(lake)["object"]["name"]
                out["current_name"] = names[lake]
        items.append(out)
    run.result = {"content_id": a.content_id, "run": draft["run"], "status": row["status"], "items": items,
                  "draft_version": draft["draft_version"], "reference": draft["reference"]}
    if draft["draft_version"] >= draft_mod.DRAFT_VERSION_STAGED:     # SPEC-074: the run's proposals, and what came after it
        later = []
        if store.schema_version >= 3:
            later = [{"run": r["run"], "mode": r["mode"], "result": r["result"], "items": r["items"], "calls": r["calls"]}
                     for r in store.q("SELECT run, mode, result, items, calls FROM run_runs WHERE from_run=? ORDER BY started_at",
                                      (draft["run"],))]
        run.result.update(mode=draft.get("mode", "staged"), registry_release=draft.get("registry_release", 0),
                          proposals=draft.get("proposals", []), later_runs=later)
    return 0


def export(run) -> int:
    a = run.args
    run.store = Store.open(a.data, write=False)
    store = run.store
    registry = registry_mod.compose_for_store(store, [], False, writing=False).registry
    object_names = {k: t.name for k, t in registry.object_types.items()}
    link_names = {k: c.name.casefold() for k, c in registry.classes.items() if c.kind == "link"}
    owner_row = store.one("SELECT object_id FROM idx_objects WHERE owner=1")
    out = Path(a.out)
    (out / "drafts").mkdir(parents=True, exist_ok=True)
    notes, models = [], []
    for run_ref in a.run:
        row = store.one("SELECT * FROM draft_drafts WHERE run=?", (run_ref,))
        if row is None:
            raise InputRefused("draft_not_found", line=0)
        draft = json.loads(row["draft_json"])
        v1 = draft_mod.export_v1(draft, object_names=object_names, link_names=link_names,
                                 owner_id=owner_row["object_id"] if owner_row else None)
        sha = row["note_content_id"].split(":")[-1]
        (out / "drafts" / f"{sha}.json").write_text(json.dumps(v1, ensure_ascii=False, indent=1), encoding="utf-8")
        models.append((store.one("SELECT model FROM run_runs WHERE run=?", (run_ref,)) or {"model": None})["model"] or "none")
        notes.append({"note_sha256": sha, "content_id": row["source_content_id"], "run": run_ref, "epoch": row["epoch"]})
    models = list(dict.fromkeys(models))
    model = "none" if not models or models == ["none"] else (models[0] if len(models) == 1 else models)
    (out / "run.json").write_text(json.dumps({"run": run.run_id, "variant": "build", "model": model,
                                              "status": "complete", "notes": notes}, ensure_ascii=False, indent=1), encoding="utf-8")
    run.result = {"exported": len(notes), "out": "-"}
    return 0
