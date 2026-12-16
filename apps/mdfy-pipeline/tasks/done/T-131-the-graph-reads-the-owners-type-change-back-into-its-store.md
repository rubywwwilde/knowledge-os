---
id: T-131
title: The graph reads the owner's type change back into its store
status: done
roadmap: R-07
spec: SPEC-122
created: 2026-12-15
updated: 2026-12-16
---

## Goal

When the owner changes an object's type in the app, the graph's later runs use the owner's type: the model, matching, joining, link checks, fill and retype all see it. Today the Lake is right but the graph's own store keeps the old type. This holds for every type, not only Publication.

**Order (the orchestrator's record):** this task comes before any graph run on the owner's real workspace, so that corrections made there hold.

## Acceptance criteria

- [x] A spec, read by a Verifier before code, chooses where the store learns the Lake's type: at the start of a run, at the owner's edit, or both. It covers the index, refs, matching, joining and the retype ledger, and what happens to a pending retype or inbox entry whose object the owner retyped. · passed: SPEC-122 is `ready` after two Verifier readings (Opus) before any code; it chooses the read-back at the start of each command that reads the Lake, and covers the index, refs, matching, joining, the ledger, pending retypes and inbox entries
- [x] After the owner changes an object's type in the Lake, the next run's known-object block, matching, joining, link range checks (by ref and by Lake ID alike), fill and retype all use the owner's type. Tests that fail on today's code show this. · passed: on the earlier source 31 of the new module's 33 tests fail (the two that pass are controls that hold there by design) and the changed AC-25 viii fails; all pass on the built source; live, AC-12
- [x] A type the owner sets is never undone by a later run, and the change is logged once. · passed: an owner row holds the type (AC-5, AC-6, AC-10); on the live stand the second command logged no `OWNER_RETYPE_READ`, and the owner's change is logged once
- [x] Checked in the running app on an invented store: retype a Publication to Work on the object's page, run a note that names it, and see the graph treat it as Work. · passed: live check AC-12 on an invented store, see Evidence

The specification ([SPEC-122](../../docs/specs/SPEC-122-the-graph-reads-the-owners-type-change-back-into-its-store.md), ready) refines the three criteria after the first into these.

- [x] AC-1 · passed: `test_ac1_the_first_command_after_the_owners_change_records_it_once` (for `process`, `types apply` and `enter`), the first command records one owner row and the index and refs follow it
- [x] AC-2 · passed: `test_ac2_the_blocks_say_the_owners_type_and_items_join_by_it`, the known-object block and joins use the owner's type
- [x] AC-3 · passed: `test_ac3_links_are_judged_by_the_owners_type_on_the_run` and `test_ac3_the_entry_judges_the_by_ref_and_the_by_lake_id_end_alike`, a link is judged by the owner's type, by ref and by Lake ID
- [x] AC-4 · passed: `test_ac4_the_fill_claims_the_link_the_owners_type_puts_in_range`, the fill judges a stored item by the owner's type
- [x] AC-5 · passed: `test_ac5_a_release_and_a_later_run_never_retype_what_the_owner_set`, a rule or release never undoes an owner's type
- [x] AC-6 · passed: `test_ac6_the_former_type_is_not_claimed_again_and_the_undo_is_refused`, the owner reverses a graph retype, the former type is not claimed again, and `retype undo` is refused `owner_set`
- [x] AC-7 · passed: `test_ac7_a_type_the_store_cannot_name_is_left_as_it_is` (5 cases), a change the store cannot name is left as it is
- [x] AC-8 · passed: `test_ac8_a_change_after_the_read_back_is_skipped_by_the_entry_and_read_by_the_next_command`, a change made while a command runs is skipped, then read back
- [x] AC-9 · passed: `test_ac9_an_owner_row_ends_a_held_candidate`, `test_ac9_the_inverse_fit_judges_the_endpoint_as_the_owners_type`, `test_ac9_a_link_naming_the_object_by_its_label_does_not_lift_a_publication_after_the_owner_set_its_type` and `test_ac9_the_open_widening_entry_of_a_retyped_object_stays_open`, held candidates, the inverse fit, a link by label and an open widening entry follow the owner's type
- [x] AC-10 · passed: `test_ac10_a`, `_b` (the control), `_c` and `_d` (`test_ac10_*`), the empty-object trash keeps an owner-retyped object, on the real trash path
- [x] AC-11 · passed: `test_ac11_without_a_change_no_row_and_only_the_list_objects_reads_more` (for `process`, `types apply` and `enter`) and the existing graph suite, where the owner changed nothing, nothing else changes; the final full suite run on the final tree had no failure (an earlier run's one failure, in the graph broker, is T-127's; see Evidence)
- [x] AC-12 · passed: live on an invented store, see Evidence

## Evidence

Code: the working tree of the `search-graph` branch on top of `c9ec306`, uncommitted when these records were written.
Specification: [SPEC-122](../../docs/specs/SPEC-122-the-graph-reads-the-owners-type-change-back-into-its-store.md), `ready`
after two Verifier readings before any code. It changes in part SPEC-069, SPEC-074 Amendment 6 and SPEC-104 B2 and B4, each
with a dated pointer to it. The review notes, the live check's logs, screenshots and `RESULT.md` are outside the repository
(the session's review notes; the T-131 stand's `checks/ac12/`). All data invented.

- **Delivered.** At the start of each graph command that reads the Lake (`process`, `types apply`, `enter`) the graph reads
  the types of the registry's root types back, and writes one owner row (`decided_by: owner`) into the retype ledger for each
  change; the index and the refs follow the ledger, and an owner row holds the type as an undone row does, so no rule or
  release retypes it again. Eight code files in `apps/graph/src/kos_graph/` (`retype.py`, `extraction/commands.py`,
  `inbox/types_commands.py`, `cli.py`, `extraction/batch.py`, `inbox/fill.py`, `emptied.py`, `ledger_commands.py`); nothing
  under `harness/`. `types apply` refuses `preview_stale` when the read-back changes its plan. New events
  `OWNER_RETYPE_READ` and `LAKE_TYPES_READ`; `apps/graph/AGENTS.md` carries the rules. Tests: the new module
  `apps/graph/tests/test_spec122_owner_type_read_back.py` (33 tests, AC-1 to AC-11); AC-25 viii in
  `test_amendment6_retype.py` changed as AC-11 says; stale test doubles fixed in `test_amendment29.py`,
  `test_spec104_publications_lift.py` and `test_spec104_publications_middle.py`; `unlisted` added to
  `test_graph_run_lines.py`; `test_backfill_amendment2.py`'s fixture corrected, because it set a type in the store only, a
  state no code makes.
- **Verification.**
  - Failing first, remeasured at closing in a throwaway full checkout of `c9ec306` with the new module copied in: 31 of the
    33 tests of the new module fail there; the two that pass are controls that hold on the old code by design (AC-10 (b), and
    a rule-retyped object that empties is still trashed). The changed AC-25 viii fails there, and the other 30 tests of
    `test_amendment6_retype.py` pass. All 33 pass on the built source.
  - The Implementer's own count, 30 of 32 at the time (the module then had 32 tests), agrees with this one.
  - Mutations: each guard removed in a scratch copy killed its test (the held-candidates filter, the `by_note` cleanup in
    `held_candidates`, `_retyped_by_file`'s filter, `kept_type_of`, the no-Lake-ID guard, the first `reconcile_index`,
    `_touched`'s owner check and its `decided_by='owner'` filter).
  - Full graph suite, final run (2026-12-16, on the final tree, nothing else running): 2264 passed, 3 skipped, 0 failed.
  - Graph suite, an earlier full run: 2263 passed, 3 skipped, 1 failed. The failure is `test_harness_cancel.py`, a
    `sigterm_or_sigint` case (parameter 2): the graph broker left containers after a stop. That module run alone passed 37 of
    37 (the orchestrator's own rerun after the `[2]` failure, 2026-12-16). It is the known defect [T-127](../backlog/T-127-the-graph-broker-names-a-refused-key-and-leaves-no-container.md),
    which another line is fixing; this change touches nothing under `harness/`.
  - `gm.py check` 0 errors.
- **Reviews** (Opus and Sonnet, three rounds each, all pass). Opus: round 1 two should-fix test gaps (the held-candidate
  filter and the same-file membership filter) and nits; round 2, 13 mutations, 12 caught, nit: the `by_note` half was
  untested; round 3 caught it. Sonnet: round 1 two should-fix (the `owner_set` line in the docs, the `state` docstring);
  rounds 2 and 3 clean. The reviews also checked that no order of events loses data, that no spurious owner row appears on a
  normal path, and that the server relays both new events unchanged.
- **Live check, AC-12 (Verifier, Sonnet): passed on every point.** On an invented store in the running app and a real browser:
  the book's page type select set from Publication to Work, a second object given Product through the MCP `set_type`, then
  one real `process` of `book-club.md` and `process` again. The book is Work in the Lake; the known-object line gives Work;
  the book's item is `enriched`, never `new` or `retyped`; no `set_type`; no `published_by` claim of the real run names it;
  one owner row per object; the first command logged `OWNER_RETYPE_READ` twice and `LAKE_TYPES_READ changed=2`, the second
  none and `changed=0`, ending `unchanged`. Spend about USD 0.0213 of the USD 0.50 cap. The console's 404s were the browser's
  own `GET /favicon.ico`.
- **Known limits.** Kept in SPEC-122's "Known limits"; the ones that bite: commands that never open the Lake see a change
  only after a command that reads it; the Inbox page's Apply may end `preview_stale` once, and a second Apply goes ahead; a
  type the registry cannot name is not read back; an owner's type is held for good.

### Findings

1. **The Lake was right all along; the store now follows it.** After the owner's retype no later run retyped the object or
   claimed the former type, in the checked run or in the tests. This holds for every type, not only Publication.
2. **The setup's links stay until their note runs again.** On the stand the setup's `authored_by` and `published_by` links of
   the book stayed on it in the Lake after the retype and both commands, because `reading-list.md`, their note, was not run
   again and SPEC-122 Part 2 withdraws them only at the next complete run of that note. Expected, not a defect.
3. **A stop between two writes is caught by the next command.** The spec records two such windows. Between the rule's
   `set_type` and its ledger row (`enter._retype`) a test pins it
   (`test_known_limit_a_stop_between_the_rules_set_type_and_its_ledger_row_is_read_back_as_an_owner_row_and_held`). Between
   `retype undo`'s `set_type` and its store write the Lake is at the former type and the rule row is not undone; the next
   command reads the former type as an owner row, so it holds. The orchestrator found this one while building, from the code
   only; no test covers it. The two windows are deferred to
   [T-169](../backlog/T-169-a-stop-between-a-lake-retype-and-its-ledger-row-is-not-read-as-the-owners.md) (backlog).

### Why the task was opened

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
- 2026-12-16, Architect: read the graph's store, ledger, matching, blocks, entry, fill, trash and ledger commands and the Lake's `list_objects` and `set_type` at `be131c1`; drafted SPEC-122 (status draft, number to be reserved by the product session). Chosen: each graph command that reads the Lake (`process`, `types apply`, `enter`) reads the types of the registry's root types back after the guard, one `list_objects` per root, and writes an owner row (`decided_by: owner`) once per change into the retype ledger; the index and refs follow the ledger; an owner row holds the type as an undone row does, so no rule or release retypes it again. Found beyond the task's evidence: `_retyped_by_file` would claim the rule's membership again, the fill judges a stored item by its draft type, the empty-object trash would see an owner-retyped object as untouched once the refs follow, and `types apply` must refuse `preview_stale` when the read-back changes its plan. Code files the build touches: `retype.py`, `extraction/commands.py`, `inbox/types_commands.py`, `cli.py`, `extraction/batch.py`, `inbox/fill.py`, `emptied.py`, `ledger_commands.py` (all under `apps/graph/src/kos_graph/`); nothing under `harness/`. Next: a Verifier reads the draft.
- 2026-12-16, Implementer (Sonnet): built SPEC-122's "Scope of change" at `c9ec306`: `retype.read_back` (the owner row, `state`, `settle` hold `owner`, `held_candidates` leaves owner-held objects out), its calls in `process`, `types apply` (recomputes the preview, refuses `preview_stale` on a changed digest) and `enter`; `batch.kept_type_of` and `_retyped_by_file`; `fill._endpoint`; `emptied._touched`; `retype undo` refused `owner_set` before `_session`; `retype list` words; events `OWNER_RETYPE_READ` and `LAKE_TYPES_READ`; `apps/graph/AGENTS.md`. New `tests/test_spec122_owner_type_read_back.py` (26 tests, AC-1 to AC-11, AC-10 on the real trash path with nothing in `emptied` stubbed); AC-25 viii in `tests/test_amendment6_retype.py` changed as AC-11 says. Failing first: run against `HEAD`'s source in a scratch copy, 25 of the 26 new tests fail (AC-10 (b), the control, passes) and the changed AC-25 viii fails. Mutation: in a scratch copy of `emptied.py` with `_touched`'s owner-row check removed, AC-10 (a) and (d) fail (the object is trashed); (b) and (c) are unaffected, as the spec says. Suite: all green after the changes below. `gm check`: 0 errors. AC-12 (live) not run; no AC ticked. Deviations: the source was written before the tests, so failing-first was measured on a scratch copy of HEAD: 25 of 26; the stale test doubles (`test_amendment29.py`, `test_spec104_publications_lift.py`, `test_spec104_publications_middle.py`, `test_graph_run_lines.py`) were fixed; the backfill fixture (`test_backfill_amendment2.py`) was corrected so the Lake carries the type too; `LAKE_TYPES_READ` names its keys explicitly so the relay test sees them; a test (`test_known_limit_...`) pins the documented stop between `set_type` and the rule row.
- 2026-12-16, Implementer (Sonnet), correction after both reviews: the counts above are stale. `tests/test_spec122_owner_type_read_back.py` now has 32 tests; on a scratch copy of HEAD 30 fail (the two that pass are AC-10 (b), the control, and the guard that a rule-retyped object that empties is still trashed). With `test_amendment6_retype.py`'s changed AC-25 viii, 31 tests fail on HEAD. Added from the reviews: AC-9 (2) away and back, AC-6 rerun with a Work item, and tests for `kept_type_of`'s `"owner"`, the no-Lake-ID guard, the first `reconcile_index`, and `_touched`'s `decided_by='owner'` filter; `test_backfill_amendment2.py` also sets the ref's type. Each guard was removed in its own scratch copy and its test died (held-candidates filter, `_retyped_by_file` filter, `kept_type_of`, no-Lake-ID guard, first `reconcile_index`, `_touched` filter; plus the earlier `_touched` owner check). `AGENTS.md` lists `owner_set`; `state` and `states_by_object` docstrings name the `"owner"` third value. Suite: 2263 passed, 3 skipped. Deviations: none beyond those listed in the entry above.
- 2026-12-16, Implementer (Sonnet), round 2 nits from the Opus review: added `test_ac9_a_link_naming_the_object_by_its_label_does_not_lift_a_publication_after_the_owner_set_its_type` (the module now has 33 tests; removing only the `by_note` cleanup in `held_candidates` fails it and nothing else, shown in a scratch copy that was deleted); the module docstring and `settle`'s docstring in `retype.py` now name owner rows; the parametrized AC-9 inverse-fit test again checks that the refused merge writes no ledger row. Deviations: none.
- 2026-12-16, Verifier (Sonnet), live check AC-12: ran the running app on a new data directory and watched folder with the two invented notes: the pipeline described both; the graph store marked on that Lake (`--test-lake`) and the Concept and Publication pack released; *The Salt Road Almanac* made a Publication by a checking run on injected answers; in Chrome through the web app's Playwright, the book's page type select set from Publication to Work (screenshots before and after); a second object (an Organization) given Product through the app's MCP `set_type`; then one real `process` of `book-club.md` (direct route, staged), then `process` again with no `--again`. Passes on each point: the book is Work in the Lake after both commands; the known-object line for it gives Work; the model named it as a Publication "same as" the known object and its item is `enriched`, never `new` or `retyped` (`MATCHES_DECIDED retyped=0`, no `OBJECT_RETYPED`); no `set_type` written in either command; no `published_by` claim of the real run names the book; the ledger holds one `owner` row for each of the two objects; the first command logs `OWNER_RETYPE_READ` twice and `LAKE_TYPES_READ changed=2`, the second none and `changed=0` (it ends `unchanged`, no model call). Spend about USD 0.0213 of the USD 0.50 cap (descriptions 0.0205, the real graph run 0.0008). The browser console showed one 404 per page load: all are the browser's own `GET /favicon.ico`, which the app does not serve (the server log's only 404s); no API route or graph call, and not from this change. Seen, not part of the change: the setup run's `authored_by` and `published_by` links of the book stay on it in the Lake after the owner's retype and both commands, the known limit "Links withdrawn by the owner's type come back only if the owner sets a type their class admits, or widens the class". Evidence: outside the repository, the T-131 stand's `checks/ac12/` (logs, SQL readouts, screenshots, `RESULT.md`). No acceptance criterion ticked here.
- 2026-12-16, Orchestrator, close: the criteria are ticked on the Verifier's live check, the reviewers' three rounds with their mutation runs, and the Implementer's suite run; `gm.py check` 0 errors. Code and records stay uncommitted until the owner approves the commit. Deviations:
  - The source was written before the tests, so failing-first was measured on a scratch copy of the source at `c9ec306`, and remeasured at closing: 31 of the 33 tests of the new module fail there, the two that pass being controls that hold on the old code by design (AC-10 (b), the rule-retyped object that still empties), and the changed AC-25 viii fails.
  - The spec grew while building by one known limit (the stop between `retype undo`'s `set_type` and its store write); its reading 2 had found it `ready` with two notes, both applied (a wording fix in "The code today" and the candidate fix in `held_candidates`); reading 1 had found 2 blocking and 9 non-blocking points, all applied.
  - Test doubles and one fixture were stale or built a state no code makes, and were corrected (`test_amendment29.py`, `test_spec104_publications_lift.py`, `test_spec104_publications_middle.py`, `test_graph_run_lines.py`, `test_backfill_amendment2.py`).
  - The graph suite's one failure, `test_harness_cancel.py` (graph broker, containers left after a stop), is T-127's and passes run alone, 37 of 37; this change touches nothing under `harness/`.
  - The Implementer's counts in its first entry (26 tests, 25 failing first) were stale after the reviews; the correction entry and this one give the final figures.
  - The Verifier's live-check entry above was written before this closing entry.
  - Agents shared one scratch folder: the Implementer's mutation script overwrote the Opus reviewer's script of the same name, and the reviewer once ran the Implementer's script by mistake (it ran pytest from the worktree). Its result was not used. The lesson is in `docs/LESSONS.md` (2026-12-16, scratch scripts).
  - The closing records first carried a false failing-first figure, measured in a copy of the source folder alone; the close review caught it. The lesson is in `docs/LESSONS.md` (2026-12-16, failing first).
- 2026-12-16, Orchestrator, correction: the figure "29 fail, 4 error in their setup" (and "none passes") in the first closing records came from a copy of `apps/graph/src` alone, which makes the graph refuse its setup run, so tests broke before their assertions. It is withdrawn; the figure above (31 of 33) was measured in a full checkout of `c9ec306`.
