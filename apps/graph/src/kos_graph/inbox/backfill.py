"""The targeted backfill (SPEC-074 "The targeted backfill", "Types added by files"): which notes are read again and for which types,
the narrow request, the drop of what lies outside it, and the backfill run.

A type is *new for a note* when its `since` is above the registry version of the note's latest `done` full run; it is *missing*
when it is also not covered (a fill or a backfill of the same note recorded it). A new type is *unread* for a note while no backfill
has read for it: it is missing, or it was born in the release the run belongs to and has only a coverage row of how `draft`
(SPEC-074 Amendments 1 and 2). A note with a missing type is read once more with a request that asks for those types only. The run adds only: it never makes an object of a type that was not missing, never
renames, retypes or adds an alias to an object that existed before, and withdraws nothing.
"""

from __future__ import annotations

import functools
import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from kos_graph import widening as widening_mod
from kos_graph import retype as retype_mod
from kos_graph import fault, log
from kos_graph.extraction import STAGED_EXTRACTOR_VERSION, extractor_version, batch as batch_mod, draft as draft_mod, model as model_mod, persist
from kos_graph.extraction import conceptbar, egress as egress_mod, note as note_mod, prompt as prompt_mod, quotes, reference as reference_mod, repeats as repeats_mod, secondlook, source as source_mod
from kos_graph.extraction.draft import C_NOTE, M_REC, OWNER_LABEL, StageContext, ikey
from kos_graph.extraction.normalize import beside, keys_of, latin_key, normalise, sentences, stems
from kos_graph.extraction.stages import _Passes, stage_key
from kos_graph.extraction import matching as matching_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import fill as fill_mod, fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.registry import CODE_LINKS, _version

IN_ALL = 60
PER_SENTENCE = 5
DEFAULT_SECONDS = 30.0
DEFAULT_TOKENS_OUT = 1500
SAMPLE = 20
SECOND_LOOK_TOKENS_IN = 1000          # SPEC-069 amendment 28, revision 2: the prompt and the pairs of one second-look request
SECOND_LOOK_TOKENS_OUT = 600          # the default output of one, an upper bound, until this store holds a second-look answer
WRITTEN_NEW = ("new", "unsure", "enriched", "retyped")        # SPEC-074 Amendment 6: a retyped item is written as an enriched one


@dataclass
class BackfillItem:
    content_id: str
    note_content_id: str
    epoch: int
    run: str                           # the full run
    draft: dict
    registry_version: str
    sort: tuple
    missing_objects: list = field(default_factory=list)
    missing_links: list = field(default_factory=list)
    unread_objects: frozenset = frozenset()   # object types unread for this note (Amendments 1 and 2): they bring their link classes in
    release: int = 0                          # the release the run belongs to: the newest birth among the types missing for the note
    prefetched: object = None                 # the note as read when the backfill was selected (its run reads it once)

    def types(self) -> list:
        return [*self.missing_objects, *self.missing_links]


def birth_release(registry, since: str) -> int:
    """The number of the release a type was born in (its `since` is that release's version); 0 for a type of a file."""
    for r in registry.releases:
        if r["version"] == since:
            return r["number"]
    return 0


def plan_backfill(store, registry, covered_extra: dict | None = None, types_after: dict | None = None, written: dict | None = None) -> list:
    """The contents with a missing type, in the order of `--all`. `covered_extra` (the preview) names types a simulated fill will
    cover, as a fill covers them (how `draft`): `{content ID: set of type keys}`. `types_after` (the preview) is `{object ID: type}` of the
    objects as the simulated fills leave them: the apply plans after its fills, on the types they wrote. `written` is `{content ID: object IDs}`
    the simulated fills write or match, which the stored drafts do not hold yet: the apply's pool counts them from the fills' drafts."""
    if store.schema_version < 3:
        return []
    covered_extra = covered_extra or {}
    all_objects = [t.key for t in registry.ordered_types() if registry.staged_extractable(t)]
    all_links = [k for k, c in registry.classes.items() if c.kind == "link" and k not in CODE_LINKS]
    narrowing = [k for k in all_objects if registry.narrows(k)]
    index = ObjectIndex(store) if narrowing else None
    out = []
    for run in fill_mod.latest_full_runs(store):
        version = _version(run["registry_version"])
        new_o = {k for k in all_objects if _version(registry.object_types[k].since) > version}
        new_l = [k for k in all_links if _version(registry.classes[k].since) > version]
        if not (new_o or new_l):
            continue
        cid = run["source_content_id"]
        how = {**{k: "draft" for k in covered_extra.get(cid, set())}, **fill_mod.coverage_how(store, cid, run["note_content_id"])}
        miss_o = [k for k in all_objects if k in new_o and k not in how]
        miss_l = [k for k in new_l if k not in how]
        again = [k for k in narrowing if k in new_o and how.get(k) == "draft" and k not in miss_o]
        if again:                                  # SPEC-104 B12.1: a fill reads nothing, so a type only a fill covered is offered again to a known object it narrows
            row, draft = fill_mod.load_draft(store, run["run"])
            pool = _retypable(store, index, registry, run["run"], draft, types_after, (written or {}).get(cid, ())) if draft is not None else []
            again = [k for k in again if any(registry.narrowing_pair(k, t) for t in pool)]
            miss_o = [k for k in all_objects if k in new_o and (k not in how or k in again)]      # the registry's order, as `may_be_marks` reads it
        if not (miss_o or miss_l):
            continue
        births = [birth_release(registry, registry.object_types[k].since) for k in miss_o] \
            + [birth_release(registry, registry.classes[k].since) for k in miss_l]
        release = max(births)                      # the release this run belongs to (Amendment 2, "Words")
        unread = {k for k in new_o if k in miss_o or (how.get(k) == "draft" and birth_release(registry, registry.object_types[k].since) == release)}
        row, draft = fill_mod.load_draft(store, run["run"])
        if draft is None:
            continue
        out.append(BackfillItem(cid, run["note_content_id"], run["epoch"], run["run"], draft, run["registry_version"],
                                fill_mod.sort_key(draft, cid), miss_o, miss_l, frozenset(unread), release))
    out.sort(key=lambda b: b.sort)
    return out


def skipped_contents(store) -> int:
    """Contents that have runs but no latest `done` full run: they get a full run next, not a backfill."""
    if store.schema_version < 3:
        return 0
    every = {r["source_content_id"] for r in store.q("SELECT DISTINCT source_content_id FROM run_runs "
                                                       "WHERE COALESCE(mode,'single') IN ('single','staged')")}
    return len(every - {r["source_content_id"] for r in fill_mod.latest_full_runs(store)})


def shown_classes(registry, item: BackfillItem) -> list:
    """Every missing link class, and every link class not made by code whose subject or object types hold an object type unread for the
    note (Amendment 1's link rule, as Amendment 2 narrows "unread")."""
    keys = []
    for k, c in registry.classes.items():
        if c.kind != "link" or k in CODE_LINKS:
            continue
        if k in item.missing_links or any(t in item.unread_objects for t in (*c.subject_types, *c.object_types)):
            keys.append(k)
    return keys


# ---- the preview's estimate ----------------------------------------------------------------------------------------------


def estimate(store, items: list, price_in=None, price_out=None) -> dict:
    """Calls (one per note), minutes (the mean seconds of this store's last 20 backfill requests, else its last 20 real requests
    of any pass, else 30 s), tokens in (per note its eligible characters over 3, plus 1,500) and out (the mean of the same sample,
    else 1,500) and, only when both prices are given (US dollars per million tokens), the cost."""
    calls = len(items)
    sample, method = [], "default"
    if store.schema_version >= 3:
        sql = ("SELECT c.seconds AS seconds, c.tokens_out AS tokens_out FROM draft_calls c JOIN run_runs r ON r.run = c.run "
               "WHERE c.injected = 0 AND COALESCE(c.stage, '') != 'second_look' {} ORDER BY r.started_at DESC, c.rowid DESC LIMIT %d" % SAMPLE)
        sample = store.q(sql.format("AND c.stage = 'backfill'"))
        method = "last_backfill_requests"
        if not sample:
            sample = store.q(sql.format(""))
            method = "last_real_requests"
        if not sample:
            method = "default"
    seconds = sum(s["seconds"] or 0 for s in sample) / len(sample) if sample else DEFAULT_SECONDS
    out_mean = round(sum(s["tokens_out"] or 0 for s in sample) / len(sample)) if sample else DEFAULT_TOKENS_OUT
    tokens_in = 0
    for item in items:
        block = store.one("SELECT text FROM draft_blocks WHERE run=? AND block='eligible_text'", (item.run,))
        tokens_in += (len(block["text"]) // 3 if block else 0) + 1500
    out = {"notes": calls, "calls": calls, "minutes": round(calls * seconds / 60, 2), "minutes_method": method,
           "tokens_in": tokens_in, "tokens_out": calls * out_mean}
    out["second_look"] = _second_look_estimate(store, items, price_in, price_out)
    if method != "last_backfill_requests":       # no backfill answer of this store to draw from: a full pass answers at more length (Amendment 4)
        out["tokens_out_upper_bound"] = True
    if price_in is not None and price_out is not None:
        out["cost"] = round(tokens_in * price_in / 1e6 + out["tokens_out"] * price_out / 1e6, 6)
    return out


def _second_look_estimate(store, items: list, price_in=None, price_out=None) -> dict:
    """SPEC-069 amendment 28, revision 2: the second look's upper bound beside the extraction's. `calls_max` is one per note; `tokens_in`
    per note its eligible characters over 3 plus 1,000; `tokens_out` per note the mean output of this store's last 20 second-look answers,
    else 600 (then `tokens_out_upper_bound`); `cost` only when both prices are given."""
    calls = len(items)
    sample = []
    if store.schema_version >= 3:
        sample = store.q("SELECT c.tokens_out AS tokens_out FROM draft_calls c JOIN run_runs r ON r.run = c.run "
                         "WHERE c.injected = 0 AND c.stage = 'second_look' ORDER BY r.started_at DESC, c.rowid DESC LIMIT %d" % SAMPLE)
    out_mean = round(sum(s["tokens_out"] or 0 for s in sample) / len(sample)) if sample else SECOND_LOOK_TOKENS_OUT
    tokens_in = 0
    for item in items:
        block = store.one("SELECT text FROM draft_blocks WHERE run=? AND block='eligible_text'", (item.run,))
        tokens_in += (len(block["text"]) // 3 if block else 0) + SECOND_LOOK_TOKENS_IN
    out = {"calls_max": calls, "tokens_in": tokens_in, "tokens_out": calls * out_mean}
    if not sample:
        out["tokens_out_upper_bound"] = True
    if price_in is not None and price_out is not None:
        out["cost"] = round(tokens_in * price_in / 1e6 + out["tokens_out"] * price_out / 1e6, 6)
    return out


# ---- the request ---------------------------------------------------------------------------------------------------------


def new_types_text(registry, view, item: BackfillItem, shown: list) -> str:
    lines = ["Object types:"]
    for k in item.missing_objects:
        t = registry.object_types[k]
        under = f" [under {registry.object_types[t.parent].name}]" if t.parent != "thing" else ""
        lines.append(f"- {t.name}{under}: {view.definition(k)}".rstrip(": ").rstrip())
    if not item.missing_objects:
        lines.append("(none)")
    lines += ["", "Link types:"]
    for k in shown:
        c = registry.classes[k]
        sub = ", ".join(registry.object_types[s].name for s in c.subject_types if s in registry.object_types)
        obj = ", ".join(registry.object_types[s].name for s in c.object_types if s in registry.object_types)
        lines.append(f"- {c.name} ({sub or 'any'} -> {obj or 'any'}): {view.definition(k)}".rstrip(": ").rstrip())
    if not shown:
        lines.append("(none)")
    return "\n".join(lines)


def _note_object_ids(store, run: str, draft: dict) -> list:
    found = []
    drafts = [draft]
    for row in store.q("SELECT d.draft_json FROM draft_drafts d JOIN run_runs r ON r.run = d.run WHERE r.from_run = ? "
                       "AND d.status = 'complete' ORDER BY r.started_at, r.rowid", (run,)):
        drafts.append(json.loads(row["draft_json"]))
    for d in drafts:
        for i in d["items"]:
            if i["kind"] == "object" and i.get("decision") in WRITTEN_NEW and i.get("object_id"):
                found.append(i["object_id"])
    return list(dict.fromkeys(found))


def note_objects(store, item: BackfillItem) -> list:
    """The objects the note's full run and its fills and backfills wrote or matched, each once, in draft order."""
    return _note_object_ids(store, item.run, item.draft)


def _retypable(store, index, registry, run: str, draft: dict, types_after: dict | None = None, written=()) -> list:
    """SPEC-104 B12.1: the current types of the note's known objects that a narrowing type could retype (not the owner, none made by code)."""
    out = []
    types_after = types_after or {}
    for object_id in dict.fromkeys([*_note_object_ids(store, run, draft), *written]):
        known = index.get(object_id)
        type_key = types_after.get(object_id, known.type_key if known is not None else None)
        if type_key is not None and retype_mod.retypable(registry, type_key, known.owner if known is not None else False):
            out.append(type_key)
    return out


def known_block(store, index, registry, item: BackfillItem, eligible_text: str, meeting_id, shown=(), allowance=None) -> tuple:
    """`(lines, labels, cut)` (SPEC-074 Amendment 4): the owner `K-0000`, the note's objects, then **every** index object of a type compatible
    with a missing object type (those whose keys or stems occur in the text first, the rest newest first) and then every object of a type
    that a shown link class's subject or object types hold (in the same order), at most 60 lines in all; `cut` counts the objects past the
    limit. `M-REC` (when the note records a meeting) and `C-NOTE` are added by the caller."""
    owner = index.owner()
    marks = may_be_marks(registry, item.missing_objects)
    ordered = [o for o in note_objects(store, item)]
    skip = {owner.object_id if owner else None, meeting_id}
    first = set(ordered)
    missing = list(item.missing_objects)
    touched = []
    for k in shown:
        c = registry.classes[k]
        touched += [t for t in (*c.subject_types, *c.object_types) if t in registry.object_types and t not in missing]
    touched = list(dict.fromkeys(touched))
    pools = [missing, touched]
    if any(pools):
        hits = set(index.in_text(normalise(beside(eligible_text))))
        forms = index.stem_forms()
        for sentence in sentences(eligible_text):
            hits |= {o for o, _, _ in index.by_stems(stems(normalise(beside(sentence))), forms)}
        order = index.creation_order()
        everything = [k for k in index.all() if k.object_id not in skip]
        taken = set(first)
        for types in pools:
            # SPEC-074 Amendment 6, SPEC-104 B2: an object that enters only by a narrowing (not by compatibility) is admitted only when the
            # note's text names it, so the bare Work objects of a store do not crowd out the persons the shown link classes need
            mine = [k.object_id for k in everything if k.object_id not in taken
                    and (any(registry.compatible(k.type_key, t) for t in types)
                         or (k.object_id in hits and any(registry.narrowing_pair(t, k.type_key) for t in types)))]
            mine.sort(key=lambda o: (o not in hits, -order.get(o, 0)))       # hits first, then newest first
            ordered += mine
            taken |= set(mine)
    unique = [o for o in dict.fromkeys(ordered) if o not in skip]
    chosen, cut = unique[:IN_ALL - 1], max(0, len(unique) - (IN_ALL - 1))
    labels, lines = {}, []
    if owner is not None:
        labels[OWNER_LABEL] = owner.object_id
        lines.append(_line(OWNER_LABEL, owner))
    n = 0
    for object_id in chosen:
        known = index.get(object_id)
        if known is None:
            continue
        if allowance is not None:                         # SPEC-069 amendment 27: only what came from an allowed source is shown
            known = allowance.known(known)
            if known is None:
                continue
        n += 1
        label = f"K-{n:04d}"
        labels[label] = object_id
        lines.append(_line(label, known) + may_be_mark(registry, marks, known))
    return lines, labels, cut


def may_be_marks(registry, requested) -> dict:
    """SPEC-074 Amendment 6, item 5: `{narrowed root: [names of the requested types that narrow it]}`."""
    out: dict = {}
    for t in requested:
        if t in registry.object_types:
            for root in registry.narrows(t):
                out.setdefault(root, []).append(registry.object_types[t].name)
    return out


def may_be_mark(registry, marks: dict, known) -> str:
    """` | may be: <names>` on the line of a known object whose own type a requested type narrows (not the owner, not one made by code)."""
    if not marks or known is None or known.owner:
        return ""
    names = marks.get(known.type_key) if retype_mod.retypable(registry, known.type_key, known.owner) else None   # SPEC-104 B2: its own type
    return f" | may be: {', '.join(names)}" if names else ""


def selection_cuts(ctx, items: list, client, reader=None) -> int:
    """The sum of `known_cut` over the notes of a backfill, computed when it is selected by building each note's block then (SPEC-074
    Amendment 4). The notes read here are kept for their runs. A note that cannot be read now counts 0."""
    total = 0
    for item in items:
        fetched = source_mod.fetch_note(client, item.content_id)
        item.prefetched = fetched
        if not (fetched.found and fetched.final and fetched.state == "ready" and fetched.note_content_id == item.note_content_id):
            continue
        try:
            read = note_mod.read_note_bytes(fetched.data, reader)
        except note_mod.ReaderRefused:
            continue
        content = ctx.index.content(item.content_id)
        meeting_id = content["meeting_object_id"] if content and read.records_meeting else None
        total += known_block(ctx.store, ctx.index, ctx.registry, item, read.eligible.for_names, meeting_id,
                             shown_classes(ctx.registry, item))[2]
    return total


def _line(label: str, known) -> str:
    aliases = f" | aliases: {'; '.join(known.aliases)}" if known.aliases else ""
    return f"{label} | {known.type_key} | {known.name}{aliases}"


class AnswerDirSource:
    """Checking only: `<content hex>.backfill.<attempt>.json` in a folder stand in for the model's answers to a backfill run's
    attempts; a file not there is an empty answer (`not_json`)."""

    injected = True

    def __init__(self, folder: str):
        self.folder, self.run, self.content_id = Path(folder), None, None

    @property
    def second_look_text(self):
        """`<content hex>.second_look.json` of the folder (SPEC-069 amendment 28, revision 2), or None when it is not there: no request."""
        name = f"{(self.content_id or '').split(':')[-1]}.second_look.json"
        try:
            return (self.folder / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return None

    def get(self, attempt, prompt_text, *, stage=None, stage_attempt=None, system_line=None, root_place=None, retry_hint=None):
        name = f"{(self.content_id or '').split(':')[-1]}.backfill.{stage_attempt or attempt}.json"
        try:
            text = (self.folder / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            text = ""
        log.event(9, "model", "ANSWER_INJECTED", run=self.run, attempt=attempt, stage="backfill",
                  answer_sha256=hashlib.sha256(text.encode()).hexdigest())
        return model_mod.CallRecord(attempt, None, None, text, text, None, injected=True, stage=stage)


# ---- the run -------------------------------------------------------------------------------------------------------------


def backfill_digest() -> str:
    return prompt_mod.stage_digest("backfill")


def _model(setup, harness, injected: bool) -> str:
    """The note run's model: the Harness job's on its route, else the direct job's; `none` for a checking run."""
    if harness is not None and harness.setup is not None:
        return harness.setup.model
    return setup.model if setup is not None and not injected else "none"


def run_backfill(ctx: fill_mod.Context, item: BackfillItem, mem: MemIndex, *, source, setup, refusal, client, reader=None,
                 harness=None) -> dict:
    """One backfill note run. `harness` (SPEC-096 part 8) is the command's `HarnessRoute`: its passes answer the request instead of one
    direct call, and the 48,000-character refusal does not apply."""
    from kos_graph.enter import enter_batches
    from kos_graph.extraction import run as run_mod
    store, index, registry, view = ctx.store, ctx.index, ctx.registry, ctx.view
    injected = bool(source is not None and getattr(source, "injected", False))
    params = run_mod.Params(store=store, index=index, registry=registry, run_id=ctx.command_run, source=source, setup=setup,
                            config_refusal=refusal, trigger="backfill", passes="staged", reader=reader, harness=harness)
    started = ctx.clock()
    run = str(uuid.uuid7())
    if harness is not None:
        from kos_graph.harness import passes as harness_passes
        digest, version = harness_passes.passes_digest(harness.sampling), extractor_version(True, "harness")
    else:
        digest, version = backfill_digest(), STAGED_EXTRACTOR_VERSION
    result = {"result": "done", "requests": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0, "claims": 0, "refused": 0}
    with store.tx():
        persist.start_run(store, run=run, run_id=ctx.command_run, trigger="backfill", content_id=item.content_id,
                          note_content_id=item.note_content_id, epoch=item.epoch, extractor_version=version,
                          prompt_digest=digest, registry_version=view.version,
                          model=_model(setup, harness, injected), injected=injected,
                          mode="backfill", registry_release=registry.release_count, from_run=item.run,
                          route="harness" if harness is not None else "direct")
    log.event(6, "extract", "NOTE_RUN_STARTED", run=run, trigger="backfill", content_id=item.content_id,
              note_sha256=item.note_content_id.split(":")[-1], epoch=item.epoch,
              model="none" if injected and harness is None else _model(setup, harness, injected), mode="backfill",
              route="harness" if harness is not None else "direct")
    fault.new_note_run()

    def end(kind, reason, counts=None):
        if kind == "skipped":
            log.event(9, "extract", "NOTE_RUN_SKIPPED", run=run, reason=reason)
        run_mod._finish(params, run, kind, reason, counts or {}, started)
        result.update(result=kind, reason=reason)
        return result

    if refusal:
        return end("not_done", refusal)
    if source is None:
        return end("not_done", "model_not_configured")
    fetched = item.prefetched or source_mod.fetch_note(client, item.content_id)
    item.prefetched = None
    if not fetched.found:
        return end("skipped", "no_note")
    if not fetched.final:
        return end("skipped", "not_final")
    if fetched.state != "ready":
        return end("skipped", "not_enriched")
    if fetched.note_content_id != item.note_content_id:
        return end("skipped", "note_changed")
    try:
        read = note_mod.read_note_bytes(fetched.data, reader)
    except note_mod.ReaderRefused:
        return end("skipped", "reader_not_supported")
    with store.tx():                                       # amendment 34: the material the run read, for the next runs' `also`
        persist.set_material(store, run, read.material)
    if read.eligible.chars > note_mod.MAX_ELIGIBLE_CHARS and harness is None:      # SPEC-096: no length limit in code on the Harness route
        return end("not_done", "note_too_long")
    if harness is not None and read.material not in ("text", "transcripts"):        # SPEC-104 A3: a transcript is asked, as text is
        from kos_graph.harness import config as harness_config
        harness_config.log_refused("harness_material_refused")
        return end("not_done", "harness_material_refused")
    content = index.content(item.content_id)
    meeting_id = content["meeting_object_id"] if content and read.records_meeting else None
    allowance, judged, listed = None, None, False
    sl_judged, sl_listed, sl_apart = None, False, False       # the second look's own answer when its job is not the Harness job's
    if setup is not None:                                  # amendment 27: the egress rule is honoured per note, before the request (a checking run's too)
        sources, unknown = egress_mod.other_sources(store), egress_mod.unknown_sources(store)    # SPEC-104 A4
        if harness is not None and harness.setup is not None:
            from kos_graph.harness import config as harness_config
            egress, answered = harness_config.egress_check(harness.setup, item.content_id, sources, run, injected, read.material)
            if egress is None and not harness_config.same_jobs(harness.setup, setup):
                egress, second = model_mod.egress_check(setup, item.content_id, sources, run, injected, read.material)
                if egress is None:
                    sl_judged, sl_listed, sl_apart = egress_mod.judge(second.get("also"), unknown), second.get("scope") == "listed", True
                else:
                    answered = second                  # SPEC-104 A3: the answer that refused decides how the run ends
        else:
            egress, answered = model_mod.egress_check(setup, item.content_id, sources, run, injected, read.material)
        if egress is not None:
            if read.material == "transcripts" and not answered.get("refused"):     # amendment 34: as a note run
                return end("skipped", "transcripts_not_allowed")
            return end("not_done", egress)
        judged, listed = egress_mod.judge(answered.get("also"), unknown), answered.get("scope") == "listed"
        if egress_mod.filtering(listed, judged):
            allowance = egress_mod.Allowance(store, item.content_id, judged, answered.get("scope") or "listed")
    elif read.material == "transcripts":                   # fail closed: a transcript never passes without an allowed answer
        return end("skipped", "transcripts_not_allowed")
    if sl_apart:
        sl_listed = egress_mod.filtering(sl_listed, sl_judged)
    else:
        sl_judged, sl_listed = judged, allowance is not None
    shown = shown_classes(registry, item)
    lines, label_map, known_cut = known_block(store, index, registry, item, read.eligible.for_names, meeting_id, shown, allowance)
    if allowance is not None and harness is None:
        allowance.log(run)                                  # the Harness route logs it once its label map has asked the allowance too
    if read.records_meeting and meeting_id:
        lines.append("M-REC | meeting | " + (index.get(meeting_id).name if index.get(meeting_id) else "-"))
    lines.append(f"{C_NOTE} | content | this note")
    blocks = {"new_types": prompt_mod.stage_block(new_types_text(registry, view, item, shown)),
              "known": prompt_mod.stage_block("\n".join(lines)),
              "eligible_text": prompt_mod.stage_block(read.eligible.text)}
    with store.tx():
        persist.put_stage_blocks(store, run, "backfill", blocks)
    if hasattr(source, "eligible_sha256"):
        source.run, source.eligible_sha256 = run, read.eligible.sha256
    elif hasattr(source, "run"):
        source.run = run
    if hasattr(source, "content_id"):
        source.content_id = item.content_id
    passes = _Passes(params, run, read, None, view, "", ctx.clock)
    try:
        if harness is not None:
            from kos_graph.harness import assemble as assemble_mod, inputs as harness_inputs
            harness.content_hex = (item.content_id or "").split(":")[-1]
            index_name = (index.get(meeting_id).name if meeting_id and index.get(meeting_id) else None)
            try:
                task = assemble_mod.backfill_task(params, run=run, read=read, note=fetched.data, view=view, label_map=label_map,
                                                  shown_known={}, new_types_text=new_types_text(registry, view, item, shown),
                                                  known_text="\n".join(lines), records_meeting=read.records_meeting,
                                                  meeting_name=index_name, allowance=allowance, meeting_id=meeting_id,
                                                  may_be=may_be_marks(registry, item.missing_objects))
            except harness_inputs.InputLimit:
                if allowance is not None:
                    allowance.log(run)
                return end("not_done", "harness_input_limit")
            if allowance is not None:
                allowance.log(run)
            try:
                made = harness.run_passes(params, run=run, task=task)
            except model_mod.ModelUnavailable as error:
                passes.calls.extend(getattr(error, "calls", []))
                passes.failures.extend(getattr(error, "failures", []))
                raise
            passes.calls.extend(made.calls)
            passes.failures.extend(made.failures)
            passes.stats.update(made.stats)
            got = model_mod.Obtained(made.items, made.calls, made.failures)
            got.reason = made.reason
            if made.items is not None:
                label_map = made.block                      # the published pass's copy is the `label_map` from here on (part 8)
        else:
            names = draft_mod.name_index([(label, index.get(oid).name, None) for label, oid in label_map.items() if index.get(oid) is not None]
                                         + ([(M_REC, index.get(meeting_id).name, None)] if meeting_id and index.get(meeting_id) else []))
            ctx_stage = StageContext("backfill", view, frozenset([*label_map, C_NOTE]), read.records_meeting, names=names)
            rendered = prompt_mod.render_stage("backfill", blocks, view.version)
            got = passes.ask("backfill", "backfill", ctx_stage, rendered, len(blocks), known_cut=known_cut)
    except model_mod.ModelUnavailable as error:
        with store.tx():
            persist.put_calls(store, run, passes.calls)
        spent = _totals(passes.calls)
        result.update(tokens_in=spent["tokens_in"], tokens_out=spent["tokens_out"], cost=spent["cost"], cost_unknown=spent["cost_unknown"],
                      requests=spent["calls"])
        done = end("not_done", error.reason, {**spent, "stages": passes.stats})
        if isinstance(error, model_mod.QuotaExhausted):
            done["quota"] = error
        if isinstance(error, model_mod.ProviderRefused):
            done["provider_refused"] = error
        return done
    result.update(_totals(passes.calls), requests=_totals(passes.calls)["calls"],
                  seconds=round(sum(v["seconds"] for v in passes.stats.values()), 3))
    digests = {"backfill": digest}
    if harness is not None:
        from kos_graph.harness import passes as harness_passes
        digests = {"harness_passes": digest, "harness_runtime": harness_passes.runtime_pin_digest()}
    looked = None

    def make_draft(items, failures):
        if looked is not None:                        # amendment 28, revision 2: kept beside, not part of `prompt_digest`
            digests["second_look"] = looked.digest
        draft = draft_mod.build_draft_staged(
            run=run, extractor_version=version, registry_version=view.version,
            registry_release=registry.release_count, prompt_digest=digest, prompt_digests=digests, content_id=item.content_id,
            note_content_id=item.note_content_id, epoch=item.epoch, eligible_sha256=read.eligible.sha256,
            reference=reference_mod.of_draft(item.draft).as_draft(), labels=label_map, recorded_meeting=item.draft["given"].get("recorded_meeting"),
            items=items, failures=failures, proposals=[], mode="backfill")
        draft["from_run"] = item.run
        return draft
    stats = {"stages": passes.stats}
    if got.items is None:
        draft = make_draft([], passes.failures)
        with store.tx():
            persist.put_calls(store, run, passes.calls)
            draft_id = persist.put_draft(store, draft, "schema_failed")
        log.event(8, "draft", "DRAFT_STORED", run=run, draft_id=draft_id, failures=len(passes.failures))
        return end("not_done", getattr(got, "reason", "schema_failed"), {**_totals(passes.calls), **stats})
    items = got.items
    for i in items:
        i["stage"], i["key"] = "backfill", stage_key("backfill", i["id"])
        if "quote" in i:
            q = quotes.find(read.eligible, read.fragments, i["quote"])
            i["quote_found"], i["unit"] = q.found, q.unit
            i["byte_range"] = list(q.byte_range) if q.byte_range else None
            i["anchor"] = q.anchor if q.found else None
            quotes.record(i, q)                       # amendment 39
            if q.found and q.text != i["quote"]:
                i["quote_at_range"] = q.text
    log.event(6, "extract", "QUOTES_FOUND", run=run, items=len(items), found=sum(1 for i in items if i.get("quote_found")),
              not_found=sum(1 for i in items if not i.get("quote_found")), **quotes.counts(items))
    dropped = _classify(items, item, shown, registry)
    label_ids = dict(label_map)
    if meeting_id:
        label_ids[M_REC] = meeting_id
    dropped["type_conflict"] = _type_conflicts(items, registry, mem, label_ids)     # SPEC-096 Amendment (c): on both routes, before the repeats and the policy
    if conceptbar.ROOT in registry.object_types:      # SPEC-074 Amendment 5: a Concept below the bar stays a candidate, on both routes
        conceptbar.log_counts(log, run, conceptbar.apply(items, conceptbar.unit_texts(read.eligible, read.fragments), registry))
    repeated = repeats_mod.apply(items, run=run, stage="backfill")      # amendment 29
    kept = [i for i in items if i["kind"] == "object" and not i.get("dropped") and not repeats_mod.is_repeat(i)]
    retype_mod.reconcile_index(store)               # SPEC-074 Amendment 6, reading S-3
    hint_forms, hint_objects = index.read_hints()    # revision 4: the hint rows, once per backfill note run (the command's MemIndex holds the same)
    log.event(6, "match", "HINT_FORMS_READ", run=run, forms=hint_forms, objects=hint_objects)
    owner = index.owner()
    # amendment 28, revision 2: round 1 on a copy of the index finds the refused picks; round 2 decides again with the confirmed ones
    fork = mem.fork()
    out = fillpolicy.decide(kept, fork, labels=label_ids, shown=frozenset(label_ids.values()), model=True, owner=owner,
                           text=read.eligible.for_names, content_id=item.content_id)
    sl_counts, sl_stat = {}, None
    if not out.refusals:
        mem.adopt(fork)                               # nothing was refused: round 1's decisions are the run's
    else:
        by_key = {ikey(i): i for i in kept}
        try:
            looked = secondlook.look(params, run=run, read=read, content_id=item.content_id, refusals=out.refusals, items=by_key,
                                     index=index, judged=sl_judged, listed=sl_listed,
                                     number=max((c.attempt for c in passes.calls), default=0) + 1, labels=label_ids,
                                     causes=out.causes)
        except model_mod.QuotaExhausted as error:
            passes.calls.extend(getattr(error, "calls", []))
            with store.tx():
                persist.put_calls(store, run, passes.calls)
            spent = _totals(passes.calls)
            result.update(tokens_in=spent["tokens_in"], tokens_out=spent["tokens_out"], cost=spent["cost"],
                          cost_unknown=spent["cost_unknown"], requests=spent["calls"])
            done = end("not_done", error.reason, {**spent, "stages": passes.stats})
            done["quota"] = error
            return done
        passes.calls.extend(looked.calls)
        out = fillpolicy.decide(kept, mem, labels=label_ids, shown=frozenset(label_ids.values()), model=True, owner=owner,
                                confirmed=looked.confirmed, text=read.eligible.for_names, content_id=item.content_id)
        sl_counts, sl_stat = secondlook.finish(looked, by_key, out.decisions, out.refusals, run=run)
        if sl_stat is not None:
            passes.stats[secondlook.STAGE] = sl_stat
        result.update(_totals(passes.calls), requests=_totals(passes.calls)["calls"],
                      seconds=round(sum(v["seconds"] for v in passes.stats.values()), 3))
    owner_dropped = matching_mod.strip_owner_aliases(items, out.decisions, index)
    for i in kept:
        d = out.decisions[ikey(i)]
        i["decision"], i["layer"] = d.decision, d.layer
        i.pop("narrow_hit", None)
        if d.retyped_from:                            # SPEC-074 Amendment 6
            i["retyped_from"] = d.retyped_from
        if d.retype_held:
            i["retype_held"] = d.retype_held
        if d.decision in WRITTEN_NEW:
            i["object_id"] = d.object_id
        if d.pairs:
            i["pairs"] = list(d.pairs)
        if d.merge_refused:                          # amendment 28
            i["merge_refused"] = {"object_id": d.merge_refused, "reason": d.cause or "merge_unquoted"}
        i["alias_forms"] = out.alias_forms.get(ikey(i), [])
        if out.refused.get(ikey(i)):
            i["alias_refused"] = out.refused[ikey(i)]
    repeats_mod.resolve(items)
    checked = _check_links(items, item, registry, mem, label_ids, read.records_meeting, dropped)
    ranges_before = {id(i): i.get("range") for i in items if i["kind"] == "link"}
    held, held_counts = batch_mod.hold_publications(items, index, registry, mem=mem, labels=label_ids)      # SPEC-104 B9
    flipped = sum(1 for i in items if i["kind"] == "link" and ranges_before.get(id(i)) == "out_of_range" and i.get("range") == "ok")
    checked["ok"] += flipped                      # the check's count, as the hold leaves the ranges
    checked["out_of_range"] -= flipped
    log.event(7, "stage", "LINKS_CHECKED", run=run, **checked)
    batch_mod.log_held(run, "extract", held)
    kept_links = widening_mod.keep_links(items, labels=label_ids, index=index, registry=registry, store=store,
                                         records_meeting=read.records_meeting)       # SPEC-074 Amendment 6, item 8 (B-1)
    log.event(8, "backfill", "BACKFILL_DROPPED", run=run, **dropped)
    draft = make_draft(items, passes.failures)
    with store.tx():
        persist.put_calls(store, run, passes.calls)
        for i in kept:
            if i.get("decision") in ("new", "unsure") and index.get(i["object_id"]) is None:
                index.add_object(i["type"], i["name"], i.get("alias_forms", []), run=run, object_id=i["object_id"])
            for target in i.get("pairs", []):
                index.add_pair(i["object_id"], meeting_id if target == M_REC else target, run)
        draft_id = persist.put_draft(store, draft, "complete")
        if kept_links:
            widening_mod.propose_kept(store, run, registry, kept_links, item.content_id, item.note_content_id, draft_id)
    log.event(8, "draft", "DRAFT_STORED", run=run, draft_id=draft_id, object=sum(1 for i in items if i["kind"] == "object"),
              link=sum(1 for i in items if i["kind"] == "link"), value=0, date=sum(1 for i in items if i["kind"] == "date"),
              type_proposal=0, failures=len(passes.failures))
    facts = batch_mod.NoteFacts(fill_mod.full_file(store, item.run, item.content_id), item.content_id, item.epoch,
                                item.note_content_id, reference_mod.of_draft(item.draft), read.seeds, read.records_meeting,
                                meeting_id, file_name=fill_mod.lake_file_name(client or fill_mod.ctx_client(ctx), item.content_id))
    built = batch_mod.build(facts, draft, index, view, complete=False, header=False)
    s = built.stats
    log.event(7, "handoff", "BATCH_BUILT", run=run, objects=s["objects"], claims=s["claims"], by_model=s["by_model"],
              by_code=s["by_code"], dates_kept=s["dates_kept"], parties_unresolved=s["parties_unresolved"], complete=False,
              links_self=s["links_self"])
    counts = {"items": len(items), "created": out.new + out.unsure, "enriched": out.enriched, "retyped": out.retyped - sum(1 for h in held if h.kind == "retype"),
              **held_counts, "claims": s["claims"], "aliases": built.aliases_added, "aliases_kept": out.aliases_kept,
              "aliases_script_refused": out.aliases_script_refused, "merges_unquoted": out.merges_unquoted,
              "merges_hint_only": out.merges_hint_only, "form_weak": out.form_weak, "repeats": len(repeated), "key_ungrounded": out.key_ungrounded,
              "second_look_asked": sl_counts.get("second_look_asked", 0), "second_look_same": sl_counts.get("second_look_same", 0),
              "second_look_refused": sl_counts.get("second_look_refused", 0),
              "possibly_same": len(built.pair_claims), "owner_aliases_dropped": owner_dropped, **_totals(passes.calls), **stats}
    outcome = run_mod.Outcome(run, "handoff", None, built, draft, draft_id, counts, file=facts.file, started=started)
    try:
        answer = enter_batches(store, ctx.writer, registry, [built.batch], ctx.today, run)
    except BaseException:
        with store.tx():
            persist.finish_run(store, run, "not_done", "stopped", counts)
        log.event(9, "extract", "NOTE_RUN_FINISHED", run=run, result="not_done", reason="stopped", created=0, enriched=0, aliases=0,
                  claims=0, refused=0, possibly_same=0, calls=counts["calls"], tokens_in=0, tokens_out=0, ms=0)
        raise
    run_mod.complete_handoff(params, outcome, answer)
    for key, value in answer["summary"].items():
        if key in ctx.session.counts and isinstance(value, int):
            ctx.session.counts[key] += value
    ctx.session.contradictions.extend(answer["summary"].get("contradictions", []))
    fill_mod.record_coverage(store, item.content_id, item.note_content_id, item.types(), "backfill", run, registry.release_count)
    _convert_draft_rows(store, item, shown, registry, run)
    result.update(claims=outcome.counts.get("claims", 0), refused=outcome.counts.get("refused", 0), result="done")
    return result


def _convert_draft_rows(store, item: BackfillItem, shown: list, registry, run: str) -> None:
    """At `done`, every unread object type whose link classes the run showed has its `draft` row set to `backfill`, with this run and
    the release it read at (Amendment 1, item 1): a type that no shown class touches stays unread."""
    touched = set()
    for k in shown:
        c = registry.classes[k]
        touched.update(t for t in (*c.subject_types, *c.object_types) if t in item.unread_objects)
    touched |= set(item.missing_objects)            # SPEC-104 B12.1: a type offered again is read now, whether or not a shown class touches it
    with store.tx():
        for t in sorted(touched):
            store.conn.execute("UPDATE reg_coverage SET how='backfill', run=?, release=? WHERE content_id=? AND note_content_id=? "
                               "AND type_key=? AND how='draft'", (run, registry.release_count, item.content_id,
                                                                  item.note_content_id, t))


def _totals(calls: list) -> dict:
    t = model_mod.totals(calls)
    del t["seconds"]
    return t


def _classify(items: list, item: BackfillItem, shown: list, registry) -> dict:
    """Items outside the request are dropped one by one and kept in the draft with their reason (nothing is refused)."""
    dropped = {"type_not_new": 0, "link_type_not_shown": 0, "endpoint_unknown": 0, "type_conflict": 0,
               "endpoint_via_label": 0, "endpoint_of_conflict": 0}          # SPEC-104 B5
    missing = set(item.missing_objects)
    for i in items:
        if i.get("dropped"):                         # already dropped by the schema check (`unknown_type`, `unknown_reference`)
            continue
        if i["kind"] == "object":
            final = i.get("hint") or i["type"]
            if i.get("reserved") or final not in missing:
                i["dropped"] = "type_not_new"
                dropped["type_not_new"] += 1
            else:
                i["type"] = final
        elif i["kind"] == "link" and i["type"] not in shown:
            i["dropped"], i["range"] = "link_type_not_shown", "outside_backfill"
            dropped["link_type_not_shown"] += 1
    return dropped


ARTICLES = ("the", "a", "an")                       # SPEC-096 Amendment (e), D5: the closed list of English articles (judged on the normalised key)


@functools.lru_cache(maxsize=None)
def _bare(normalised: str) -> tuple:
    """`(normalised key, Latin key)` of a name with one leading English article dropped, when at least one word follows it; else of the name as it
    is. The article is judged on the normalised key in its own script, so a Cyrillic `а` is never dropped."""
    words = normalised.split(" ")
    if len(words) > 1 and words[0] in ARTICLES:
        normalised = " ".join(words[1:])
    return normalised, latin_key(normalised)


def bare_keys(name: str) -> tuple:
    return _bare(keys_of(name)[0])


def _strong_hit_types(mem: MemIndex, name: str) -> list:
    return [t for _, t in _strong_hit_objects(mem, name)]


def _strong_hit_objects(mem: MemIndex, name: str) -> list:
    """The types of the known objects whose strong form (not a hint form) a name equals, whatever their root: `strong_hits` without its type pool.
    Two names are the same when their keys are equal exactly or in the bare form (Amendment (e), D5)."""
    n, latin = keys_of(name)
    if not n:
        return []
    bare, bare_latin = _bare(n)
    found = []
    for oid, obj in mem.objs.items():
        for f in obj["forms"]:
            if f[4]:
                continue
            other, other_latin = _bare(f[1])
            if f[1] == n or f[2] == latin or (bare and bare == other) or (bare_latin and bare_latin == other_latin):
                found.append((oid, obj["type"]))
                break
    return found


def _type_conflicts(items: list, registry, mem: MemIndex, label_ids: dict) -> int:
    """SPEC-096 Amendment (c), D3: an object item of a new type that names a known object of another root is dropped `type_conflict` and kept in the
    draft: it makes no object and no pair. Named is by a `match` label the policy resolves (the meeting and the note are no known object here) or, for
    `match: new`, by a strong rule hit on the item's name. A type made by code has no root and counts as another one. Returns how many were dropped."""
    count = 0
    for i in items:
        if i["kind"] != "object" or i.get("dropped"):
            continue
        root = registry.root_of(i["type"])
        match = i.get("match", "new")
        if match == "new":
            others = _strong_hit_objects(mem, i["name"])
        elif match in (M_REC, C_NOTE) or match not in label_ids:
            continue
        else:
            known = mem.type_of(label_ids[match])
            others = [] if known is None else [(label_ids[match], known)]
        # SPEC-074 Amendment 6, item 4: a pick or a strong hit on a known object of a root the item's type narrows is no conflict; it goes on
        # to the policy (a `match: new` item's hit, found in the bare form, is handed to it as a strong rule hit: `narrow_hit`)
        narrowed = [(o, t) for o, t in others if registry.root_of(t) != root and registry.narrowing_pair(i["type"], t)
                    and mem.joins(o, i["type"])]
        if any(registry.root_of(t) != root for o, t in others if (o, t) not in narrowed):
            i["dropped"] = "type_conflict"
            count += 1
        elif narrowed and match == "new":
            i["narrow_hit"] = [o for o, _ in narrowed]
    return count


def _check_links(items: list, item: BackfillItem, registry, mem: MemIndex, label_ids: dict, records_meeting: bool,
                 dropped: dict) -> dict:
    by_id = {i["id"]: i for i in items if i["kind"] == "object"}
    by_key = {i["key"]: i for i in items if i["kind"] == "object"}
    counts = {"links": 0, "ok": 0, "out_of_range": 0, "proposed": 0, "endpoint_unknown": 0, "outside_backfill": 0}

    def endpoint(token):
        if token in by_id:
            o = by_id[token]
            if o.get("decision") == "repeat":         # amendment 29: a repeat stands for its kept item
                o = by_key.get(o["repeat_of"], o)
            if o.get("dropped") or o.get("decision") not in WRITTEN_NEW:
                return None
            return o["type"]
        if token in label_ids:
            return mem.type_of(label_ids[token])
        if token == C_NOTE:
            return "meeting_recording" if records_meeting else "content"
        return None
    for d in items:                                  # a date names the stored ID of its link
        if d["kind"] == "date":
            link = next((x for x in items if x["kind"] == "link" and x["id"] == d["about"]), None)
            if link is not None:
                d["about_key"] = link["key"]
    def via_label(token):
        """SPEC-104 B3: an item dropped `type_not_new` whose `match` is a label of the run, of a known type its own type is compatible with,
        stands for that label. Returns the label or None."""
        o = by_id.get(token)
        if o is None or o.get("dropped") != "type_not_new":
            return None
        match = o.get("match", "new")
        if match in (M_REC, C_NOTE) or match not in label_ids:
            return None
        known = mem.type_of(label_ids[match])
        if known is None or not registry.compatible(o["type"], known):
            return None
        return match
    for i in items:
        if i["kind"] != "link" or i.get("dropped"):
            continue
        counts["links"] += 1
        via = {}
        for name in ("from", "to"):
            label = via_label(i[name])
            if label is not None:
                via[name] = i[name]
                i[name] = label
                i.pop(name + "_key", None)             # the batch prefers the key: a label is what it must read
            elif i[name] in by_id:
                i[name + "_key"] = by_id[i[name]]["key"]
        if via:
            i["via_item"] = via
        a, b = endpoint(i["from"]), endpoint(i["to"])
        cls = registry.classes[i["type"]]
        if a is None or b is None:
            verdict = "endpoint_unknown"
            dropped["endpoint_unknown"] += 1
            if any(by_id.get(i[n], {}).get("dropped") == "type_conflict" for n in ("from", "to")):
                dropped["endpoint_of_conflict"] = dropped.get("endpoint_of_conflict", 0) + 1
        elif (not any(registry.compatible(a, s) for s in cls.subject_types)
              or (cls.object_types and not any(registry.compatible(b, o) for o in cls.object_types))):
            verdict = "out_of_range"
        elif i["type"] in item.missing_links or a in item.unread_objects or b in item.unread_objects:
            verdict = "ok"
        else:
            verdict = "outside_backfill"
        i["range"] = verdict
        counts[verdict] += 1
        if via:                                      # every link B3 resolved, whatever its verdict (the other end may stay unknown)
            dropped["endpoint_via_label"] = dropped.get("endpoint_via_label", 0) + 1
    return counts
