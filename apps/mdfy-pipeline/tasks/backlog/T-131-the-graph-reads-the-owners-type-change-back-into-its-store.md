---
id: T-131
title: The graph reads the owner's type change back into its store
status: backlog
roadmap: R-07
created: 2026-12-15
updated: 2026-12-15
---

## Goal

When the owner changes an object's type in the app, the graph's later runs use the owner's type: the model, matching, joining, link checks, fill and retype all see it. Today the Lake is right but the graph's own store keeps the old type. This holds for every type, not only Publication.

**Order (the orchestrator's record):** this task comes before any graph run on the owner's real workspace, so that corrections made there hold.

## Acceptance criteria

- [ ] A spec, read by a Verifier before code, chooses where the store learns the Lake's type: at the start of a run, at the owner's edit, or both. It covers the index, refs, matching, joining and the retype ledger, and what happens to a pending retype or inbox entry whose object the owner retyped.
- [ ] After the owner changes an object's type in the Lake, the next run's known-object block, matching, joining, link range checks (by ref and by Lake ID alike), fill and retype all use the owner's type. Tests that fail on today's code show this.
- [ ] A type the owner sets is never undone by a later run, and the change is logged once.
- [ ] Checked in the running app on an invented store: retype a Publication to Work on the object's page, run a note that names it, and see the graph treat it as Work.

## Evidence

Found while answering whether the owner can correct a book the middle rule types wrongly (T-117, SPEC-104's middle Publication rule, DEC-091): a planned book whose publisher is named becomes a Publication, and the owner's correction must hold in the graph's later reasoning too.

The owner changes a type with the type select on the object's page (`object:setType`) or the app's MCP tool `set_type`; both call the Lake's `Objects.setType`. The object keeps its ID, its values and its links, and the event log records the change. The graph never overwrites it: a retype runs only while the Lake's types are exactly the old type (`enter.py`, `RETYPE_SKIPPED reason=type_changed`). But on the next run that names the object, the graph tells the model the old type in the known-object blocks, matches, joins, fills and retypes from it, and judges a link that names the object by ref against the old type's range, while a link that names it by Lake ID is judged against the corrected type.

Code read at no spend and confirmed by a Sonnet verifier with file:line evidence, and by the Opus docs reviewer:

- `idx_objects.type_key` is written only by `add_object`, `retype.py`, `run.py` and `ledger_commands.py`;
- `reconcile_index` follows the retype ledger, not the Lake;
- `asrt_refs.type_key` is written by `put_ref`, then changed only by the retype ledger (`retype.record`, `reconcile_index`, `retype undo`), never from the Lake;
- the known-object blocks read the store's type (`matching.py`, `stage_blocks.py`, `batch.py`, `secondlook.py`);
- `enter.py` judges a by-ref link with the ref's stored type, and a by-Lake-ID link with the Lake's current type (`session.py` `object_info`).

## Work log

- 2026-12-15, Orchestrator: opened from T-117 (DEC-091's known limit). Number given by the orchestrating session.
