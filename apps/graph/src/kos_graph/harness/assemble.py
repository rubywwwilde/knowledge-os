"""What a note run (or a backfill) hands the Harness passes, and what it takes back (SPEC-096 parts 4 and 8): the pass files built from the
run's own blocks, and the checked answer split into the roots answer and the links answer that today's staged run holds.

The checks are the unchanged ones: `draft.validate_stage` on each answer with the context the staged run builds from the pass's own block, then
`stages._resolve_references` and `_link_proposal_keys`. Subtypes are code's decisions only (`stages._code_subtype`); no request is made.
"""

from __future__ import annotations

from kos_graph import log
from kos_graph.extraction import draft as draft_mod, matching, stage_blocks, stages as stages_mod
from kos_graph.extraction.draft import C_NOTE, M_REC, StageContext
from kos_graph.harness import inputs, passes as passes_mod
from kos_graph.harness.route import PassTask, Validated
from kos_graph.inbox import read as inbox_read


# ---- a note run ---------------------------------------------------------------------------------------------------------------------


def _candidate_types(block) -> set:
    return {known.type_key for _, known in block.entries}


def note_task(params, *, run, read, note: bytes, block, view, recorded, recorded_text, records_meeting, recorded_name, allowance) -> PassTask:
    """The task of one note run: its files (part 2) and its two checks."""
    store, index, registry = params.store, params.index, params.registry
    shown = {label: known for label, known in block.entries}
    label_map = inputs.build_label_map(index, dict(block.labels), shown, allowance)
    draft, _ = inputs.header_draft(read, note, params.reader, recorded, run=run)
    registry_text = inputs.registry_text(view, store, allowance, records_meeting, _candidate_types(block))
    base = inputs.build_base(read, header=draft, registry=registry_text, candidates=inputs.candidates_text(block.text, recorded_text),
                             label_map=label_map, view=view, candidate_count=block.count)

    def with_labels(current, extra: dict):
        return inputs.copy_block(current, extra, label_map.shown)

    def validate(survivors: list, pass_block) -> Validated:
        roots_answer, links_answer = passes_mod.split_roots_links(survivors)
        ctx = StageContext("roots", view, frozenset(pass_block.labels), records_meeting, forms=inbox_read.form_index(store, "root"),
                           merged=inbox_read.merged_type_forms(store, "root"))
        roots = draft_mod.validate_stage({"items": roots_answer}, ctx)["items"] if roots_answer else []
        for item in roots:
            item["stage"], item["key"] = "roots", stages_mod.stage_key("roots", item["id"])
        objects = [i for i in roots if i["kind"] == "object"]
        info = decide_subtypes(registry, index, objects, pass_block, records_meeting)
        proposals = {i["id"]: i for i in roots if i["kind"] == "type_proposal"}

        def entry_name(entry_id):
            row = store.one("SELECT name FROM inbox_entries WHERE entry_id=?", (entry_id,)) if entry_id else None
            return row["name"] if row else "?"
        _, labels, _ = stages_mod.listed_objects(objects, proposals, pass_block, records_meeting, recorded_name, entry_name)
        ctx = StageContext("links", view, frozenset([*pass_block.labels, *labels, C_NOTE]), records_meeting,
                           forms=inbox_read.form_index(store, "link"), merged=inbox_read.merged_type_forms(store, "link"),
                           names=draft_mod.name_index(stages_mod._name_rows(objects, pass_block, records_meeting, recorded_name)))
        links = draft_mod.validate_stage({"items": links_answer}, ctx)["items"] if links_answer else []
        for item in links:
            item["stage"], item["key"] = "links", stages_mod.stage_key("links", item["id"])
        items = roots + links
        stages_mod._resolve_references(roots, links, [])
        stages_mod._link_proposal_keys(items)
        return Validated(items, info)

    return PassTask("extract", base, label_map, view, read, records_meeting, block, lambda b: b.labels, with_labels, validate,
                    passes_mod.KINDS, index=index)


def decide_subtypes(registry, index, objects: list, block, records_meeting: bool) -> list:
    """Code's subtype decisions of part 4 (`stages._code_subtype`), for each pass root with hidden subtypes: an object it leaves undecided
    keeps its pass root (`type_by: kept`); an object of a root with none is `type_by: root`. Returns the rows `SUBTYPES_DECIDED` logs."""
    live = [i for i in objects if not i.get("dropped") and not i.get("instance") and not i.get("reserved")]
    refined, rows = set(), []
    for place, root in enumerate(registry.roots(), 1):
        if not registry.hidden_subtypes(root.key):
            continue
        refined.add(root.key)
        group = [i for i in live if i.get("root") == root.key]
        if not group:
            continue
        subtree = registry.staged_subtree(root.key)
        counts = {"meeting": 0, "match": 0, "hint": 0, "rule": 0}
        kept = 0
        for item in group:
            decided = stages_mod._code_subtype(item, root.key, subtree, block, index, records_meeting)
            if decided is None:
                item["type_by"] = "kept"
                kept += 1
            else:
                item["type"], item["type_by"] = decided
                counts[decided[1]] += 1
        rows.append(dict(root=place, by_meeting=counts["meeting"], by_match=counts["match"], by_hint=counts["hint"],
                         by_rule=counts["rule"], by_model=0, kept=kept, proposed=0))
    for item in live:
        if item.get("root") not in refined:
            item["type_by"] = "root"
    return rows


def log_subtypes(run: str, info: list) -> None:
    for row in info:
        log.event(8, "stage", "SUBTYPES_DECIDED", run=run, **row)


# ---- a backfill ---------------------------------------------------------------------------------------------------------------------


def backfill_task(params, *, run, read, note: bytes, view, label_map: dict, shown_known: dict, new_types_text: str, known_text: str,
                  records_meeting: bool, meeting_name: str | None, allowance, meeting_id: str | None = None,
                  may_be: dict | None = None) -> PassTask:
    """The task of one backfill note run (part 8): the files of part 2 with the backfill's own `new_types` and `known` blocks, and the
    `validate_stage` check with `StageContext("backfill", ...)`. `label_map` is the backfill's own (label to object ID) and is copied for each pass."""
    index = params.index
    run_labels = inputs.build_label_map(index, dict(label_map), dict(shown_known), allowance, skip={meeting_id} if meeting_id else ())
    draft, _ = inputs.header_draft(read, note, params.reader, None, run=run)
    base = inputs.build_base(read, header=draft, registry=new_types_text, candidates=known_text, label_map=run_labels, view=view,
                             candidate_count=len(label_map), may_be=may_be)

    def with_labels(current: dict, extra: dict) -> dict:
        return {**current, **extra}

    def validate(survivors: list, pass_labels: dict) -> Validated:
        rows = [(label, index.get(oid).name, None) for label, oid in pass_labels.items() if index.get(oid) is not None]
        if records_meeting and meeting_name:
            rows.append((M_REC, meeting_name, None))
        ctx = StageContext("backfill", view, frozenset([*pass_labels, C_NOTE]), records_meeting, names=draft_mod.name_index(rows))
        items = draft_mod.validate_stage({"items": survivors}, ctx)["items"] if survivors else []
        for item in items:
            item["stage"], item["key"] = "backfill", stages_mod.stage_key("backfill", item["id"])
        return Validated(items)

    task = PassTask("backfill", base, run_labels, view, read, records_meeting, dict(label_map), lambda b: b, with_labels, validate,
                    passes_mod.BACKFILL_KINDS, review_backfill=True)
    return task
