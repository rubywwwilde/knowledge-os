---
id: SPEC-122
title: The graph reads the owner's type change back from the Lake at the start of each command, records it once and holds it
roadmap: R-07
status: ready
created: 2026-12-16
updated: 2026-12-16
---

Changes in part, by reference, [SPEC-074](SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md) Amendment 6
(the retype ledger, its reading S-3 "the index follows the ledger", item 3 "who is never retyped" and item 9 "the undo") and
[SPEC-104](SPEC-104-publications-take-effect-and-a-harness-pass-without-progress-stops.md) B2 (an item of the former type joins)
and B4 (the inverse fit by the type an object has now). Both stay `ready`; what this specification changes is said here, and each
gets a one-line pointer to it once its number is given. Task: [T-131](../../tasks/done/T-131-the-graph-reads-the-owners-type-change-back-into-its-store.md).

## What we build

**Why.** A reading-list note names *The Salt Road Almanac* with its publisher, and the graph makes the book a Publication. The
owner knows it is a planned book of his own, so he opens the object's page and sets its type to Work (the type select,
`object:setType`; an agent does the same with the app's MCP tool `set_type`; both call the Lake's `Objects.setType`). The Lake
is right from then on. The next day a book-club note names the book again. Today the graph's own store still says Publication:
the model is told "Publication" in the known-object block, matching joins and the range checks judge the book as a Publication,
`published_by` is claimed again, and the run's own membership claim says it is a Publication. Only the Lake's type itself is safe,
because the entry retypes an object only while its Lake types are exactly the ones it expects (`RETYPE_SKIPPED type_changed`).

After this change the first graph command after the owner's edit reads the book's type from the Lake, writes the change into
its retype ledger once, and from then on every part of the graph reasons from Work, and no rule, release or run sets the type
again.

### The code today (read at `be131c1`)

- The store keeps an object's type in two places: `idx_objects.type_key` (the index) and `asrt_refs.type_key` (the ref an object
  was made under). The index is written only by `ObjectIndex.add_object`, `retype.reconcile_index`, `retype.record`, `run.retype_handed` and
  `retype undo` (`ledger_commands._undo`); the refs by `Store.put_ref`, then only by `reconcile_index`, `record` and the undo
  (`retype_handed` writes the index only). Nothing reads the Lake's type into either.
- `retype.reconcile_index` sets both from the latest `asrt_retypes` row of each object (`to_type`, or `from_type` of an undone row).
  It runs before matching in a note run (`run.py`), a backfill and `types apply`. A ledger row written by a rule therefore puts
  the rule's type back into the index on every run, even after the owner changed it in the app.
- Every known-object block reads the index: the direct route's candidates and roots blocks (`matching.build_candidates`,
  `stage_blocks.candidate_line`), the second look (`secondlook.py`), the backfill's known block (`backfill.known_block`) and the
  Harness route's `KNOWN.tsv` (`harness/inputs.py`, through `stage_blocks.type_label` and `backfill.may_be_mark`).
- Matching and joining read the index's type and the ledger's state (`ObjectIndex.joins`, `MemIndex.joins`, `retype.may_join`,
  `Registry.match_compatible`, `retype.settle`).
- The staged range check judges a known endpoint by the index's type (`stages.check_ranges`); `widening.keep_links` by the index
  and the ledger.
- The entry (`enter.py`) judges a claim's end named by ref with the ref's stored type (`_resolve_object`), and an end named by
  Lake ID with the Lake's current type (`Session.object_info`). The two disagree after an owner's change.
- The fill judges a stored object item by the type it had in its draft (`fill._endpoint`, `item["type"]`).
- `batch._retyped_by_file` makes a run claim again the membership that an earlier run of the same file retyped, by the rule row.
- The empty-object trash keeps an object "touched in the app" when its Lake types differ from its ref's type (`emptied._touched`).
- `asrt_retypes.decided_by` exists (`TEXT NOT NULL DEFAULT 'rule'`, store step 7) and only `rule` is ever written.
- The Lake's MCP tool `list_objects` lists, in one call, the objects of a type and its subtypes with their `typeIds`, the trash
  left out (`apps/server/src/Mcp.ts`). The graph commands that read the Lake (`process`, `types apply`, `enter`) connect to it after the test-Lake guard;
  the inbox commands write the store and never open the Lake.

### Where the store learns the Lake's type

**At the start of each graph command that reads the Lake, not at the owner's edit.** Compared:

| | At the start of a command (chosen) | At the owner's edit (the server tells the graph) | Both |
|---|---|---|---|
| What it needs | a few `list_objects` reads per command, in code the graph already has | a new channel from the server to the graph's store: the store has one writer under a lock and the graph runs as a command, so the server would need a queue or a call into the module; a new function under the freeze | both |
| Changes it sees | every way a type changes: the page, `set_type`, an agent, a Lake restored from a copy, changes made while no graph command ran | only the paths that send the message | every way |
| Sources of truth | one: the Lake; the ledger records what was read | two writers of the store | two |
| Cost per command | one read per root type of the registry, no read per object, no model call | none at the command, a write at each edit | both |

The store is read for reasoning only by graph commands; the ones that only read it without the Lake are a stated limit. A
message at the edit would add nothing a command start does not already do, so "both" costs more for no further effect.

### 1. The read-back

**When.** In each of these commands, once, after the test-Lake guard and before any note is read or any decision is made:

- `kos-graph process` (both routes, every note of `--all` or `--content-id`): after `registry.ensure`, before the plan.
- `kos-graph types apply`: right after the guard and the material relabel (`material.ensure`), before the release is written.
  When the read-back recorded at least one change, the command computes the preview state again; when its digest differs from
  `--preview`, it refuses `preview_stale` as today, before the release or any fill is written. The ledger rows the read-back
  wrote stay (derived data, as the material relabel's rows stay after a later refusal).
- `kos-graph enter` (a claims file): after `registry.ensure`, before the first batch.

**What is read.** One `list_objects` call per root object type of the composed registry that the store has a Lake ID for
(`Registry.roots()`: under `thing`, not `system`, not made by code). Each call returns that root's objects and its subtypes'.
In the base registry that is four calls (Person, Organization, Product, Work); with the Concept and Publication pack, six; each
root a release adds, the owner's own types included, adds one call. When no index object has a Lake ID (a store fed only by
`enter`), no call is made. The mapping from Lake type IDs to type keys is the store's `asrt_registry_ids` (kind `object_type`).

**The rule, per index object with a Lake ID.** First `reconcile_index` runs as today (the index follows the ledger). Then:

1. The object is in no list (trashed, or with no type under a listed root): nothing is written. Counted `unlisted`.
2. Its Lake `typeIds` are exactly one ID, and that ID maps to a type key K that the composed registry holds and the model
   extracts (`Registry.staged_extractable`: not `system`, not made by code, not `system_work`):
   - K equals the index's type: nothing is written.
   - K differs: an **owner row** is appended to `asrt_retypes`: `lake_marker` the store's, `lake_id`, `from_type` the index's
     type, `to_type` K, `decided_by = 'owner'`, `run` the command's run ID, `at` now; `release`, `entry`, `content_id` and
     `assertion_key` null. Counted `changed`.
3. Any other listed object (an ID the registry does not map, as a type the owner made in the app under a listed root; two or
   more IDs; an ID mapping to a type made by code, such as `system_work` under Work, or to a type `asrt_registry_ids` still holds
   but the composed registry no longer has): nothing is written and the index keeps its type. Counted `kept`. (A type the owner
   made directly under `thing`, and `system:thing` itself, are under no listed root: rule 1.)

All owner rows of one read-back are written in one transaction, then `reconcile_index` runs again, so the index and the refs
take the owner's type before the command goes on. Nothing is written to the Lake. A failed `list_objects` call ends the command
as a failed Lake read does today, before any ledger row is written.

An owner row is written once: a later read-back finds the index equal to the Lake and writes nothing. When the owner changes
the type twice between two commands, the store records the net change in one row.

### 2. What an owner row means

The latest ledger row of an object is its state. An owner row not undone reads as **held at the owner's type**, exactly as an
undone row reads as held at the type the undo kept (SPEC-074 Amendment 6, item 9):

- **The index and refs** take `to_type` (`reconcile_index`, unchanged: a row not undone gives `to_type`).
- **Matching and joining** (`Registry.match_compatible`): the object's kept type is the owner's type, and its other type is the
  former type (`from_type`). An item of a type compatible with the owner's type joins; an item whose type narrows the owner's
  type joins (the narrowing pair, as today); an item of a type compatible with the former type joins (as an item of the undone
  type joins an undone object today).
- **Settling** (`retype.settle`): a decision on the object that is not compatible with the owner's type stays `enriched` with
  `retype_held: owner`; it is never `retyped`. Wherever the code treats an item with `retype_held: undone` (the batch's
  `kept_type_of`, `widening.keep_links`, the fill and the backfill copying the field), it treats `retype_held: owner` alike.
- **Links** through the object are judged by the owner's type on every route: the staged range check and `keep_links` (through
  the index), the entry by ref (through the refs, for an object the index holds) and by Lake ID (through the Lake, as today), and `keep_links` judges a held
  item's links against the owner's type in both directions. A link the owner's type does not admit is not claimed; an earlier
  assertion of it is withdrawn by the next complete run of its note, as any claim not made again is. No widening is proposed for
  an owner's change (`keep_links` keeps links by the former type only for a rule row not undone).
- **The same-file membership** (`batch._retyped_by_file`): an object whose latest row is an owner row is not in the set, so no
  run claims again the membership a rule gave it.
- **The fill** (`fill._endpoint`): a stored object item whose object's latest row is an owner row stands for the owner's type
  (the index's), not for the type it had in its draft.
- **A held Publication candidate** (SPEC-104 B11): an owner row ends it. `retype.candidate_type` gives None for an object whose
  latest ledger row is an owner row, whatever type the owner set, so neither the fill (its plan and its lifts) nor the inverse
  fit (SPEC-104 B4, `service._candidate`) reads the object as a Publication. A recommended way that keeps the change inside
  `retype.py`: `held_candidates` leaves such objects out, so no caller changes. An undone row keeps SPEC-104's behaviour.
- **The empty-object trash** (`emptied._touched`): an object with any owner row in the ledger is touched (`EMPTY_KEPT
  reason=touched`), as it is today while its refs keep the old type.
- **Who is retyped** (SPEC-074 Amendment 6, item 3, extended): besides the owner, code-made types and a ref-declared object
  without a Lake ID, an object whose latest ledger row is an owner row is never retyped by code. The owner changes it again in
  the app; the next command reads that change back as another owner row.

The 3-value state `(from_type, to_type, undone)` that `Registry.match_compatible` takes is kept. A recommended reading: for an
owner row not undone, `retype.state` gives `(to_type, from_type, "owner")`, so every truth test of the third value treats it as
held and `settle` names the hold `owner`. The Implementer may carry the owner mark another way if the state keeps its shape.

### 3. Pending retypes and inbox entries

- **A retype in a batch not yet entered** (the owner changes the type while a command runs, after its read-back): the entry's
  existing check refuses it (`RETYPE_SKIPPED reason=type_changed`, the claims entered), and the next command reads the change
  back. Nothing new is built for it.
- **A held Publication candidate** (SPEC-104 B11): it is kept only while the object has the type its hold gave it
  (`retype.candidate_type`), and an owner row ends it (Part 2), even when the owner sets the object away from that type and
  back: the candidate is no longer lifted, counted, or read by the inverse fit.
- **A link entry** whose instance names the object (`inbox accept`, `inbox merge`, the inverse fit of SPEC-104 B4): judged by
  the index's type, which is the owner's once a command read it back.
- **A widening entry** (origin `code`) proposed for the object when a rule retyped it: left as it is, open, with its instances.
  Its accept widens the class as today; its reject withdraws what it kept as today. The next runs no longer keep links for it.
- **The preview** (`types preview`): reads no Lake, so it reflects an owner's change once a command has read it back; its
  `retype_pool` leaves out objects held by an owner row, as it leaves out undone ones.

### 4. The ledger commands and history

- `kos-graph retype list` lists an owner row with `decided_by: owner` (JSON), and its line in words says the owner made the
  change; its quote is `-`.
- `kos-graph retype undo` of an object whose latest row is an owner row is refused `owner_set` (exit 6, `INPUT_REFUSED
  reason=owner_set`), with no Lake write and no store write: the owner changes the type in the app. The refusal is made where
  `already_undone` is, before `_session`, so no run row is started and `registry.ensure` does not run.
- `kos-graph history --json` gives the owner row in `type_changes` with `decided_by: owner`; it already gives `decided_by`
  (`retype.type_changes`), so no code changes there.

### 5. Log

Both events have the function `retype` (`log.event(importance, "retype", ...)`, as `RETYPE_UNDONE` has).

- `OWNER_RETYPE_READ lake_id` (importance 8): once per owner row, when the read-back writes it.
- `LAKE_TYPES_READ calls objects changed kept unlisted ms` (importance 6): once per command that reads back; `calls` the
  `list_objects` calls (0 when no index object has a Lake ID), `objects` the index objects with a Lake ID.
- No event holds a name, a quote or a type key (the module's rule).

## Acceptance criteria

The fixture is the module's invented agreement (`tests/test_amendment6_retype.py`'s `stand`: the Product "Harbour Works
Agreement", the Person "Wen Okafor", the Work "period Q1 2027" `about` the agreement, the Organization "Kestrel Shelving Ltd")
on the fake Lake, with checking runs and injected answers; "the owner sets T" means the fake Lake's `set_type` to the Lake ID
of T, as the app's tool does. New tests go in a new test module named after this specification. Each criterion says whether
its test fails on the code at `be131c1`.

### AC-1 · The first command after the owner's change records it once, and the index and refs take the owner's type

- **Verified by:** the owner sets Work on the agreement; then `process` on the note (no `--again`: the shortcut ends it
  `unchanged`, after the read-back); then a second `process`; read `idx_objects`, `asrt_refs`, `asrt_retypes` and the log of each.
  The same with `types apply` and with `enter` as the first command.
- **Passes when:** after the first command the agreement's `idx_objects.type_key` and `asrt_refs.type_key` are `work`;
  `asrt_retypes` holds exactly one row for it, `decided_by` `owner`, `from_type` `product`, `to_type` `work`, `run` the
  command's, `release`, `entry`, `content_id`, `assertion_key` null. The second command writes no row and logs no
  `OWNER_RETYPE_READ`. No command writes to the Lake for it. Fails today (the index keeps `product`; no row).
- **Trace:** `OWNER_RETYPE_READ lake_id=<the agreement>` once in the first command; `LAKE_TYPES_READ calls=4 changed=1` there and
  `changed=0` in the second.

### AC-2 · The next run shows the object with the owner's type, and items join it by that type

- **Verified by:** after the owner sets Work on the agreement: (1) `process --again --passes staged` with injected answers in
  which a Work item named "Harbour Works Agreement" has `match` the agreement's label; read the run's stored candidates and
  roots blocks (`draft_blocks`) and the draft's decision. (2) The same on the Harness route with `--bundle-dir`: read
  `KNOWN.tsv`. (3) A backfill (`types apply` with the pack released, `--answer-dir`): read its known block.
- **Passes when:** each block's line for the agreement gives the type Work, never Product; the Work item is `enriched` onto
  the agreement (one object of that name in the index, no `OBJECT_CREATED` for it); a Product item of the same name, in a
  separate run, is also `enriched` onto it with `retype_held: owner`, and nothing sets its type. Fails today (the blocks say
  Product; the Work item's pick is refused and a second object is made).
- **Trace:** no `OBJECT_RETYPED`, no `LAKE_WRITE tool=set_type`.

### AC-3 · A link through the object is judged by the owner's type, by ref and by Lake ID alike

- **Verified by:** after the owner sets Work on the agreement: (1) `process --again` with injected links `participant_of` from
  Wen Okafor to the agreement's label and `about` from the period's item to the agreement's label; (2) `enter` with a claims file
  that names the agreement once by its ref (read from `asrt_refs`) and once by its Lake ID in each of: `participant_of` (Person
  to Work) with the agreement as object, and `about` (Work to Product) with the agreement as object.
- **Passes when:** (1) `participant_of` is `range: ok` and claimed; `about` is `out_of_range`, makes no claim, and the `about`
  assertion the first run made is withdrawn by this complete run, with a status change. (2) The two `participant_of` claims log
  no `TYPE_UNEXPECTED`; the two `about` claims each log `TYPE_UNEXPECTED role=object`: the by-ref end and the by-Lake-ID end are
  judged alike. Fails today ((1) the reverse; (2) the by-ref ends are judged as Product, the by-Lake-ID ends as Work).
- **Trace:** `CLAIM_*` and `WITHDRAWN` as today; `TYPE_UNEXPECTED batch claim role` only where the class does not admit Work.

### AC-4 · The fill judges a stored item of the object by the owner's type

- **Verified by:** the first run's draft holds `participant_of` from Wen Okafor to the agreement's item, `out_of_range` (the
  agreement is a Product). The owner sets Work. `types preview` (no entries pending), `types apply` with that digest, then
  `types preview` and `types apply` again.
- **Passes when:** the first apply reads the change back, finds its plan changed and refuses `preview_stale` before any fill,
  with the owner row kept; the second preview plans a fill of that note's link; the second apply writes `participant_of` from
  Wen Okafor to the agreement (one new assertion) and no other claim. Fails today (the link stays out of range; no fill).
- **Trace:** `OWNER_RETYPE_READ` in the first apply only; `INPUT_REFUSED reason=preview_stale`; `FILL_DECIDED` with the link.

### AC-5 · A type the owner set is never undone by a later run or release

- **Verified by:** after the owner sets Work on the agreement and a command read it back: release the Concept and Publication
  pack (`inbox add`, the eight accepts, `types apply` with a backfill whose Publication item names the agreement by its label,
  with a publisher and an author so SPEC-104 B9 supports it); then `process --again` with a supported Publication item of the
  same name.
- **Passes when:** in both, the item is `enriched` onto the agreement with `retype_held: owner`; there is no `set_type` call on
  the fake Lake, the Lake's types stay `[Work]`, the index stays `work`, and `asrt_retypes` holds only the owner row for it.
  Holds today in the Lake (by the entry's exact-type check) but not in the store; the test guards both.
- **Trace:** no `OBJECT_RETYPED`, no `RETYPE_SKIPPED` for it (the decision never asks for a retype).

### AC-6 · The owner reverses a retype the graph made, and the former type is not claimed again

- **Verified by:** the `retyped` fixture (the backfill's Publication item retyped the agreement from Product, with
  `authored_by` and `published_by`); the owner sets Work; `process --again` on the note with its full answers; `retype list
  --json`; `retype undo` on the agreement.
- **Passes when:** the index says `work`; the ledger holds the rule row and then the owner row; the run claims no `publication`
  membership for the agreement and withdraws the one the retype made; `authored_by` and `published_by` with the agreement as
  subject are not claimed and their assertions are withdrawn; the agreement is not trashed; `retype list` shows both rows, the
  second with `decided_by: owner`; `retype undo` is refused `owner_set` with no Lake write. Fails today (the index goes back to
  `publication` at every run and the membership and links are claimed again; the undo is refused `type_changed`).
- **Trace:** `OWNER_RETYPE_READ` once; `WITHDRAWN` for the membership and the two links; `INPUT_REFUSED reason=owner_set`.

### AC-7 · A change the store cannot name is left as it is and never overwritten

- **Verified by:** five stands: (1) the owner adds a type made in the app beside Product (two type IDs); (2) the owner sets,
  alone, a type made in the app whose supertype is Product's Lake type; (3) the owner sets, alone, a type made in the app directly
  under `system:thing`; (4) the owner sets `system:thing`; (5) the owner sets `system_work`'s Lake type (under Work). Then
  `process`, and a backfill whose supported Publication item names the agreement.
- **Passes when:** no ledger row is written, the index keeps `product`, the Lake's types are untouched, and the entry's retype
  is refused `type_changed` as today. The existing test of a type the owner added in the app passes unchanged.
- **Trace:** `LAKE_TYPES_READ ... kept=1` (stands 1, 2 and 5), `unlisted=1` (stands 3 and 4); no `OWNER_RETYPE_READ`;
  `RETYPE_SKIPPED reason=type_changed`.

### AC-8 · A change made while a command runs is skipped by the entry and read back by the next command

- **Verified by:** a backfill whose supported Publication item retypes the agreement, with the fake Lake's types set to Work
  after the command's read-back and before its entry (the test wraps the read-back); then a second command.
- **Passes when:** the first command calls no `set_type`, enters the claims, and writes no ledger row; the second writes one
  owner row (`product` to `work`) and logs it once.
- **Trace:** `RETYPE_SKIPPED reason=type_changed` in the first; `OWNER_RETYPE_READ` in the second.

### AC-9 · Inbox entries and held candidates follow the owner's type

- **Verified by:** (1) SPEC-104 B11's held fixture: an object held as Product with a Publication candidate, and a stored
  `published_by` from it that only the candidate puts in range. (1a) The owner sets Work; `types preview` after a command read it
  back, then `types apply`. (1b) Away and back: the owner sets Work, a command reads it, the owner sets Product again, a command
  reads that (a second owner row, so the index equals the type the hold gave); then `types preview` and `types apply`. (2) A link entry whose instance's endpoint is the
  agreement, after the owner sets Work and a command read it back: `inbox accept` (the inverse fit of SPEC-104 B4). (3) The
  `retyped` fixture's open widening entry, after the owner sets Work and `process --again`: `inbox show`.
- **Passes when:** (1a) and (1b) the preview counts no lift for the object, the apply lifts nothing for it and claims no
  `published_by` from it, and the object's Lake type stays the owner's; (2) the endpoint is judged
  as Work; (3) the widening entry is unchanged (status, instances, suggested types) and the run keeps no link for it. (1a), (1b)
  and (2) fail today.

### AC-10 · An object whose type the owner set is kept from the empty-object trash, by its owner row

- **Verified by:** the agreement stand, through the real path: `process --again` on the note with injected answers that no
  longer name the agreement (no item for it, no link to it), so this complete batch withdraws every assertion that names it and
  the entry reaches `emptied.after_withdrawal` and `_judge`. Nothing in `emptied` is stubbed: not `after_withdrawal`, `_judge`,
  `_touched`, nor the writer's `trash`. Four runs on fresh copies of the stand:
  - (a) the owner sets Work before the run (the run's read-back writes the owner row);
  - (b) a control: the same run without the owner's change;
  - (c) the owner sets Work after the run's read-back and before its entry (the read-back wrapped as in AC-8);
  - (d) away and back: the owner sets Work and a command reads it, then sets Product again and the run's read-back writes a second
    owner row (Work to Product), so the ref's type equals the Lake's.
- **Passes when:**
  - (a): after the run `asrt_refs.type_key` is `work`, an owner row exists, the fake Lake's agreement is not trashed and no `trash`
    call was made;
  - (b): the agreement is trashed (`OBJECT_TRASHED`, one `trash` call, an `asrt_emptied` row), which shows the run reaches the trash
    and the hold does not apply;
  - (c) and (d): the agreement is not trashed and no `trash` call was made;
  - with the owner-row check removed from `_touched`, the test fails: (d) trashes the agreement. The Verifier makes that change
    in a scratch copy and runs the test.
  - On today's code (a) fails on the ref's type and the owner row (the agreement is kept, by the ref's old type), and (b) passes.
- **Trace:** `EMPTY_KEPT lake_id reason=touched` in (a), (c) and (d); `OBJECT_TRASHED lake_id assertions` in (b).

### AC-11 · Where the owner changed nothing, nothing else changes

- **Verified by:** the module's whole suite (`PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m pytest
  apps/graph/tests`); a stand where no type changed, run through `process`, `types apply` and `enter`.
- **Passes when:** every existing test passes, except the test of an object the app retyped to Organization before a backfill
  (SPEC-074 AC-25 viii), whose expectations change as this specification says (an owner row Product to Organization; the
  Publication item does not join the Organization; no `set_type`); the Implementer names every other test whose expectation
  changes and why. With no change in the Lake no ledger row and no `OWNER_RETYPE_READ` is written, and each command's Lake calls
  differ from today's only by its `list_objects` reads (one per root; none when no index object has a Lake ID).
- **Trace:** `LAKE_TYPES_READ ... changed=0`.

### AC-12 · Live: the owner retypes a Publication to Work on its page, and the next run treats it as Work

- **Verified by:** the running app on a new data directory (`docs/development.md`, "Checking a change in the running app"):
  free ports, a watched folder holding the invented notes `apps/graph/scenarios/publications/reading-list.md` and
  `book-club.md` (both name *The Salt Road Almanac*), a real browser (the web app's Playwright on Chrome). The pipeline describes
  both notes. A graph store marked on that Lake (`--test-lake`); the Concept and Publication pack released; *The Salt Road
  Almanac* made a Publication from the reading list by checking runs with injected answers (no model spend for the setup). In the
  browser, the owner opens the book's page and sets its type to Work with the type select. A second object of the store is given
  another registry type through the app's MCP tool `set_type`. Then one real `kos-graph process` (direct route, staged) of
  `book-club.md`, then `process` again with no `--again`. Read the store, the log and the Lake (`get_object`).
- **Passes when:** the book is Work in the Lake after both commands; in the real run the stored known-object block's line for
  the book gives Work, its item (if the model names it) is `enriched` onto it and never `new` or `retyped`, no `set_type` is
  written, and no `published_by` claim names the book; the ledger holds one owner row for each of the two objects; the first
  command logs `OWNER_RETYPE_READ` twice and the second none. Real charges stay within the Spend below.
- **Trace:** `OWNER_RETYPE_READ` (2) and `LAKE_TYPES_READ changed=2` in the first command; `changed=0` in the second.

## Spend

Real charges only, at most **USD 0.50** in all, for AC-12: the pipeline's descriptions of the two short invented notes and one
real graph note run on the direct route. The setup's graph runs use injected answers and cost nothing. The Verifier reads each
command's `cost_usd` and the pipeline's call costs, and stops before a step that would pass the cap. No other criterion makes a
model call.

## Known limits

- **Commands that never open the Lake** (`types preview`; `inbox list` and `show`; `inbox accept` and `merge`, which write the
  store; the module's MCP tools) see an owner's change only once a command that reads the Lake has read it back. `types apply`
  then refuses `preview_stale` when the change alters its plan, and the owner previews again.
- **The Inbox page's Apply** checks its digest through `types preview`, which reads no Lake (`apps/server/src/GraphInbox.ts`), so
  after an owner's retype that alters the plan the started `types apply` ends refused `preview_stale` inside the run. The owner
  sees the page's existing words for it, "Something changed since these prices were shown.", with "Show the new prices"; the new
  prices already include the owner's change (the refused run stored it), and a second Apply goes ahead. Nothing in the server or
  the web app changes.
- **A type the registry cannot name** (made in the app, several types, plain Thing) is not read back; the store keeps its type,
  and the entry still refuses to retype the object. It reaches the graph through the inbox, as any new type does.
- **A stop between the app's `set_type` and the ledger row** of a rule's retype (`enter._retype`) leaves the Lake retyped with no
  rule row; the next command reads it back as an owner row, and the type is held. The owner can change it in the app.
- **A stop between `retype undo`'s `set_type` and its store write** (`ledger_commands.py`) leaves the Lake at the former type
  and the rule row not undone; the next command reads the former type back as an owner row, so the undo's type holds, as the
  owner's. Found while building, from the code (2026-12-16). Both stops (this one and the one above)
  are deferred to [T-169](../../tasks/backlog/T-169-a-stop-between-a-lake-retype-and-its-ledger-row-is-not-read-as-the-owners.md).
- **A Lake restored from a copy** whose types differ from the store's is read back as owner rows: the types are held for good and
  `retype list` and `history` show them as the owner's.
- **A change undone before the next command** (the owner sets a type and back again in between) leaves no row; the trash judges
  the object by its types, as today.
- **A long command** (`process --all`) reasons, for every note, from the types read at its start; a change made later is seen only
  by the entry's retype check until the next command.
- **A hand-written or foreign `enter` claims file** can still retype an object the owner set: `enter._retype` checks only the
  Lake's types, so a declaration whose `retype_from` is the owner's type is carried out and writes a rule row after the owner row.
  `process`, the fill and the backfill never build one (`settle` holds), and `enter.py` does not change.
- **An object `enter` made by ref only** has a ref and no index row, so the read-back never reads it and its by-ref end keeps the
  old type. "By ref and by Lake ID alike" holds for objects the index holds.
- **An owner's type is held for good**: no later release or rule retypes the object; the owner changes it in the app.
- **The backfill's "may be" mark** (SPEC-104 B12, `backfill.may_be_mark`) still names a narrowing type on an object held by an
  owner row, as it does today on an undone one; the hold keeps the type. B12's offer of a backfill for such an object is
  unchanged too.
- **An open widening entry** for an object the owner retyped stays open for the owner to accept or reject.
- **Links withdrawn by the owner's type** come back only if the owner sets a type their class admits, or widens the class.
- **The `project` command** does not read back; it decides no types.

## Scope of change

**Code that changes** (all in `apps/graph/src/kos_graph/`):

- `retype.py`: the read-back (`list_objects` per root, the owner rows, the events); `state` reads an owner row as held at the
  owner's type; `settle` names the hold `owner`; an owner row ends a held candidate (`held_candidates` or `candidate_type`).
- `extraction/commands.py`: `_process` calls the read-back after `registry.ensure`.
- `inbox/types_commands.py`: `types apply` calls the read-back after the guard and `material.ensure`, then computes the preview
  again when it changed something and refuses `preview_stale` on a different digest.
- `cli.py`: `enter` calls the read-back after `registry.ensure`.
- `extraction/batch.py`: `kept_type_of` treats `retype_held: owner` as `undone`; `_retyped_by_file` leaves out an object whose
  latest row is an owner row.
- `inbox/fill.py`: `_endpoint` gives a stored item of an owner-held object the index's type.
- `emptied.py`: `_touched` counts an owner row.
- `ledger_commands.py`: `retype undo` refuses `owner_set` where it refuses `already_undone`, before `_session`; `retype list`'s
  words name the owner's row.

**Tests:** a new test module named after this specification; `tests/test_amendment6_retype.py`'s AC-25 viii test as AC-11 says.

**Records:** `apps/graph/AGENTS.md` (the read-back, the owner row, `owner_set`, the two events); the pointer lines in SPEC-069 (amendment 37's
touched rule), SPEC-074 (Amendment 6) and SPEC-104 (B2, B4), written on 2026-12-16.

**Untouched:** `enter.py`, `session.py`, `store.py` (no store step: `decided_by` exists), `registry.py`, `widening.py`,
`extraction/index.py`, `extraction/matching.py`, `extraction/run.py`, `extraction/stages.py`, `inbox/memindex.py`,
`inbox/backfill.py`, `inbox/service.py`, `inbox/preview.py`, every file under `harness/` (the broker, runner, route and inputs
included), `apps/server`, `apps/web`, `packages/lake`, the registry files and the extractor versions (no prompt or digest
changes).

**Must keep working:** SPEC-074 Amendment 6's retype, widening, undo and history; SPEC-104 B2, B4, B9, B11 and B12; the
entry's exact-type check (`RETYPE_SKIPPED type_changed`); the empty-object trash and its hold; both routes of `process`.

## Open questions

None open. The Architect's four questions of the draft were settled by reading 1 (see "Verifier readings"); its findings are
answered in the text: AC-10 (finding 1), Part 2, Part 3 and AC-9 (finding 2), rule 2 and AC-7 (findings 3 and 9), Known limits
(findings 4, 5, 6 and 8), Part 4 (finding 7), and the wording of "The code today", "What is read" and Part 5 (finding 9).

## Verifier readings

- Read 2026-12-16 by a Verifier (Opus), reading 1, before any code, at `be131c1`: 2 blocking findings, 9 non-blocking. Not
  ready.
  The claims about the code hold:
  - `asrt_retypes.decided_by TEXT NOT NULL DEFAULT 'rule'`, with no CHECK, is in step 7 (`store.py:81-84`), and `retype.record`
    writes the literal `'rule'` (`retype.py:139-140`): `owner` needs no migration.
  - `reconcile_index` follows the latest row (`retype.py:47-59`) and runs before matching in a note run (`run.py:389`), a
    backfill (`backfill.py:598`) and `types apply` (`types_commands.py:190`), never in `enter`.
  - The index's writers are `add_object` (`index.py:312`), `reconcile_index`, `record` (`retype.py:53,143`), `retype_handed`
    (`run.py:669-672`) and the undo (`ledger_commands.py:159`).
  - The refs' writers are `put_ref` (`store.py:297`), then `reconcile_index`, `record` and the undo.
  - The entry's exact-type check is `RETYPE_SKIPPED type_changed` (`enter.py:82-89`).
  - By ref the entry reads the ref's type (`enter.py:159-164`); by Lake ID it reads the Lake's mapped types (`enter.py:170-173`,
    `session.py:47-58`).
  - `_type_check` only logs (`enter.py:152-154`).
  - The staged range check reads the index (`stages.py:365-366`), and so do the Harness route's `KNOWN.tsv`
    (`harness/inputs.py:287-289`) and the candidate line.
  - `fill._endpoint` reads a stored item's draft type (`fill.py:207-210`).
  - `_retyped_by_file` selects only rows of the file (`batch.py:457-469`). An owner row (content ID null) is never among them,
    so the change is needed.
  - `_touched` compares the Lake's types with the ref's (`emptied.py:130-132`).
  - `list_objects` lists a type and its subtypes with `typeIds`, the trash left out (`apps/server/src/Mcp.ts:143-151,473-474`).
    The fake Lake does the same (`tests/fakelake.py:126-135`).
  - `Objects.setType` replaces every type (`packages/lake/src/operations/Objects/setType.ts`); setting `#thing` leaves
    `[system:thing]`.
  - `Registry.roots()` is `registry.py:177-179`. The base registry has four roots (`registry/base.toml`; `system_work` is under
    Work), and the pack adds the roots Concept and Publication: four calls, then six.
  - The recommended state `(to_type, from_type, "owner")` reads right in every consumer: `match_compatible`'s undone branch, the
    truth tests of `keep_links` (`widening.py:149-158`), `preview.py:39`, `matching.py:311,336`, `fillpolicy` and `lifts`
    through `settle`.
  - The B4 fit reads the raw row's `to_type` (`service.py:311-314`), the owner's type.

  Every command that reads the Lake and then reasons from the store's type is covered, with one exception (finding 2):
  - `process` covers both routes, the second look, matching and joining, the Harness `KNOWN.tsv` and the trash.
  - `types apply` covers the fill, the backfill and the preview check.
  - `enter` covers the by-ref check and the trash.
  - `retype undo` is guarded by its own exact check (`ledger_commands.py:137-138`) and by `owner_set`.
  - `types preview`, `inbox accept` and `merge` read no Lake (a stated limit).
  - `project` and `history` decide no type.

  Data loss: the empty-object trash cannot delete an owner-retyped object on any order of events, given `_touched` counts any
  owner row under the store's marker:
  - read back first, then emptied: the owner row keeps it;
  - changed after the command's read-back: no row yet, but the ref differs from the Lake, so `touched`;
  - a type the store cannot name: no row, the ref differs;
  - changed twice, or after a rule row: any owner row;
  - a stop between `set_type` and the rule row: an owner row;
  - a ref-only object: the ref differs.

  `after_withdrawal` is the only trash path (`emptied.py:186-243`, called once at `enter.py:511`, for complete batches only: the
  fill and the backfill build `complete=False`).

  1. [blocking] AC-10 does not yet require what the product session asked: a test that runs the real trash path and that proves
     the owner row, not a type mismatch, keeps the object. As written it holds today and would hold with the read-back broken.
     Say that:
     - (a) the run goes through `process` to `emptied.after_withdrawal` and `_judge`, with no stub of `emptied`, `_touched`,
       `_judge` or the writer's `trash`;
     - (b) after the run `asrt_refs.type_key` is `work` and an owner row exists, the fake Lake object is not trashed, and no
       `trash` call was made;
     - (c) a control: the same stand and run without the owner's change trashes the agreement (`OBJECT_TRASHED`), so the run
       reaches the trash and the hold does not apply;
     - (d) a change made after the read-back and before the entry (wrapped as in AC-8) and a second owner row back to the
       original type also end `EMPTY_KEPT reason=touched`;
     - (e) the test fails when `_touched`'s owner-row check is removed.
  2. [blocking] Part 3's "unless the owner set exactly that type" lets code claim a link the owner's type does not admit.
     - The case: the owner changes a held object away from its type and back, with a command reading each change. Its index
       then equals `held_as`, so `retype.candidate_type` gives `held_type` (`retype.py:129-132`).
     - What follows: `plan_fills` plans its supporting links as in range for a Publication end (`fill.py:180-183,209-210,
       284-291`). `lifts` builds the lift, which `settle` holds `retype_held: owner` (`fill.py:403-410`).
     - `hold_publications` takes only `retyped`, `new` or `unsure` items (`batch.py:526`). The planned `published_by` keeps
       `range: ok` (`fill.py:336`) and is claimed on an object the owner set to Product.
     - This goes against Part 2 ("a link the owner's type does not admit is not claimed") and item 3 ("never retyped by code").
       The B4 fit reads the candidate too (`service.py:316-320`).
     - Fix: an owner row ends the object's B11 candidacy. `candidate_type` gives None for an object whose latest row is an
       owner row (`retype.py`, in scope). Add the case to AC-9 (1). An undone row takes the same path today; that is SPEC-104's
       and can stay as it is.
  3. [non-blocking] Rule 2's K: require K to be a type of the composed registry that the model extracts, else `kept`.
     - `system_work` is under Work (`base.toml:61-63`), so Work's call lists an object set to it. It would become an owner row
       to a type made by code.
     - `asrt_registry_ids` may hold the ID of a type the composed registry no longer has.
  4. [non-blocking] `enter` with a claims file can still retype an owner-held object.
     - `_retype` checks only the Lake's types (`enter.py:82-90`). A declaration whose `retype_from` is the owner's type is
       carried out and writes a rule row after the owner row.
     - `process` never builds one (`settle` holds), so only a hand-written or foreign file reaches it.
     - Recommended: state it in Known limits rather than touch `enter.py`.
  5. [non-blocking] An object `enter` made by ref has a ref and no index row (`enter.py:135-137`), so the read-back never reads
     it, and its by-ref end keeps the old type.
     - Part 2's "by ref and by Lake ID alike" holds for index objects; say so in Known limits.
     - Optional: make no `list_objects` call when no index object has a Lake ID (a store fed only by `enter`).
  6. [non-blocking] Add to Known limits:
     - A Lake restored from a copy is read back as owner rows, held for good and shown as the owner's in `retype list` and
       `history`.
     - A change undone again before the next command leaves no row, and the trash judges the object by its types, as today.
     - During a long `--all` command only the entry's retype check sees a later change. The command's other notes reason from
       the type read at its start.
  7. [non-blocking] "No store write" for `owner_set` needs the refusal where `already_undone` is (`ledger_commands.py:101-104`).
     That is before `_session`, which starts a run row and runs `registry.ensure` (`ledger_commands.py:113-122`). Say so.
  8. [non-blocking] The Inbox page's Apply checks its digest through `types preview` (`apps/server/src/GraphInbox.ts:840,867`),
     which reads no Lake. After an owner's retype, the started `types apply` then ends refused `preview_stale` inside the run.
     Say in Known limits what the owner sees, or add the step to AC-12.
  9. [non-blocking] Wording:
     - The known-object line is `stage_blocks.candidate_line` (`stage_blocks.py:43`). There is no `known_line`.
     - `retype_handed` writes the index only, never the refs.
     - The inbox commands write the store and never open the Lake.
     - `history --json` already gives `decided_by` (`retype.py:171-175`): no code there.
     - Each released root adds one call, the owner's own types included.
     - AC-7: a type made in the app under a root is listed and counts `kept`, not `unlisted`; name its supertype in the stand.
     - Name the log function of the two new events.
  - The Architect's four open questions, settled from the code:
    1. Confirmed. `plan_fills` plans every latest full run's `out_of_range` link now in range (`fill.py:268-291`). A plan with
       links is not `coverage_only` (`fill.py:162-163`), and its keys enter the digest (`fill.py:697-698`), so the first
       apply's `preview_stale` follows. The item path (`fill.py:203-210`) is the one to change; a label end already reads the
       index (`fill.py:181`).
    2. Confirmed. `TYPE_UNEXPECTED` is a log line only (`enter.py:152-154,249-252`), so the claims are entered.
    3. Settled, no change. A backfill asks only for the release's new types, and an owner row's former type was the object's
       own before, so no former-type item reaches a backfill. A new-type item that narrows the owner's type passes
       `_type_conflicts` (`backfill.py:813-815`) and is held.
    4. Settled. `project.py` reads no object type.
  - AC-12 is concrete: the scenario notes exist (`apps/graph/scenarios/publications/`), with the development doc's new data
    directory, Chrome through Playwright, the page's type select and MCP `set_type`, one real direct staged run, and USD 0.50.
    AC-1 to AC-11 are testable with the fake Lake. AC-1 to AC-6, AC-8 and AC-9 (1, 2) fail today; AC-7 and AC-10 hold today
    and guard against regressions. Nothing in Scope touches
    `harness/` (T-127). No function beyond the fix. Spend: none.
- Read 2 on 2026-12-16 by the same Verifier (Opus), only the changed text, at `be131c1`: 0 blocking findings, 2 non-blocking.
  Ready with notes.
  - Reading 1's eleven findings are resolved as meant:
    - 1: AC-10's four real-path runs (a) to (d) and their checks hold against the code. In (d) only the owner-row check keeps
      the object: after the second owner row the ref is `product`, like the Lake. Control (b) shows the trash is reached and
      the hold of `after_withdrawal` does not apply. Today (a) fails on the ref and the row, and (b) passes.
    - 2: an owner row ends B11's candidacy (Part 2, Part 3, Scope). `held_candidates` feeds only the fill (`fill.py:232`)
      and the inverse fit (`service.py:309`). Leaving owner-held objects out there removes the lift, the count and the
      planned `published_by`, with no caller changed.
    - 2 (tests): AC-9 (1a) and (1b) fail today. With no read-back the index stays `product`, so the candidate lifts and the
      fill claims `published_by`; in (1b) it also retypes.
    - 3 and 9: K must be `staged_extractable` (`registry.py:173-175`). In AC-7's five stands, an app type under Product is
      listed and counts `kept`; one under `thing`, and `system:thing` itself, count `unlisted`; `system_work` counts `kept`.
      In each stand the entry refuses the backfill's retype `type_changed`.
    - 4, 5, 6 and 8: the known limits are added. The Inbox page shows a run that ended refused `preview_stale`
      (`inboxPage.tsx:753`) with the words "Something changed since these prices were shown." (`inboxWords.ts:279`) and
      "Show the new prices" (`inboxPage.tsx:870,920`), as the spec says.
    - 5 (calls): with no index object holding a Lake ID, the read-back makes no call, and AC-11 says so.
    - 7: `owner_set` is refused where `already_undone` is, before `_session`.
    - 9 (wording): the function is `candidate_line`, `retype_handed` writes the index only, `history` needs no code, each
      root adds a call, and the events' function is `retype`, as `RETYPE_UNDONE` has.
  - Nothing new contradicts the code. Every AC is still testable on the fake Lake (its `set_type` and `list_objects` behave
    as the stands need). The ACs that fail today are AC-1 to AC-6, AC-8, AC-9 (1a, 1b, 2) and AC-10 (a). No `[blocking]`
    line is left.
  1. [non-blocking] "The code today" still says "Every graph command that writes connects to the Lake after the test-Lake
     guard". The inbox commands write the store and never open the Lake; Known limits now say this rightly. It is a wording
     fix in place.
  2. [non-blocking] Scope allows `held_candidates` or `candidate_type`. Only the former keeps `inbox/service.py` and
     `inbox/fill.py` unchanged: `candidate_type` has no ledger at hand, and `service.py` is in "Untouched". The Implementer
     takes Part 2's recommended way, or carries the ledger in `Candidates`.
  - Status set to `ready`.
