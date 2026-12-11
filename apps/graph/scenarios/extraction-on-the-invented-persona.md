# Extraction, matching and writing on the invented persona

Recorded acceptance scenario for [SPEC-069](../../mdfy-pipeline/docs/specs/SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md)
(week-50 slices 1 to 5), run by an independent Verifier on 2026-12-02 against the uncommitted change on base `fbc04d2`.
Every criterion was driven through the module's own command line (`kos-graph prepare`, `owner`, `process`, `show`,
`export`); the Lake was read with the Verifier's own MCP client (protocol `2025-06-18`, its own client name, read tools
plus one `rename`), the stand's `sync.sqlite` and the module's store with `sqlite3 -readonly`, notes with `read_note`
and the pipeline's compact reader. Real model calls went to one cloud model (`gpt-6.1-terra`) on invented material only.
The invented notes, answers, quotes and names stay outside the repository; this file holds counts, IDs and keys only.

**First pass: rejected** on AC-7, AC-11 (with AC-14's AC-11 clause) and AC-15; the bar of product decision 333 was
met. **Second pass (below): rejected** on AC-14 only (a new defect, 4); every other criterion asked passes. **Third
pass (below): accepted** for week 50; the bar met on two fresh stands. **Fourth pass (below): accepted** after
amendment 23.

## The stand

A server of this working tree started from the launch configuration on a new data and blob directory, its pipeline
instance a copy of the measurement's frozen instance (17 notes, each `ready`, `final`, same note content IDs and
epochs as the measurement), the Lake marked test while new and empty, then a watched folder with copies of the 17
source files (modification time = each document's date, 12:00 UTC), the owner recorded with two aliases. Later the
Verifier placed in the watched folder: a copy of the meeting document with one byte added, the follow-up note of AC-15,
three short invented notes for the checking runs and one invented PDF; the stand's pipeline enriched each with the
cloud model. A second server of the same build, whose Lake was never marked, served AC-9. `KG` is
`PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph`, run from the repository root; every
`process` ran with `--test-lake` and `--today 2026-12-02`.

## Results by criterion

| AC | What was done | Observed | Verdict |
|---|---|---|---|
| AC-1 | `prepare` on a new folder, again, during a running `process`; on a version-1 store made by SPEC-070's commands; on a copy whose `schema_version` was raised to 3 | exit 0 `STORE_MIGRATED from=0 to=2`, `action=created`; exit 0 `action=opened`; exit 3 `reason=in_use`; exit 0 `STORE_MIGRATED from=1 to=2`, every `asrt_` table's earlier rows identical (one row added to `asrt_runs` for the `prepare` command itself); exit 5 `reason=too_new`, the copy's SHA-256 unchanged; tables `draft_*` (4), `idx_*` (5), `run_*` (2), `meta.schema_version` 2 | pass, finding 3 |
| AC-2 | checking run on one of the 17 notes; on an unknown content ID; on the invented PDF, whose note the Verifier's own run of the compact reader refuses (`wrong header version or kind`) | `NOTE_READ` bytes, note digest and eligible digest equal the Verifier's own read (1 of 1; 17 of 17 eligible digests on the real runs); `skipped no_note`, `skipped reader_not_supported`; 0 model calls, 0 `LAKE_WRITE`, 0 Lake events; 149 stored blocks, none holding front-matter text | pass |
| AC-3 | blocks of three real runs and two checking runs over notes that share people | eligible block digest = draft's = the Verifier's (5 of 5); no Lake ID in any block; `recorded_meeting` block exactly on the note typed `meeting_notes`; at most 11 labels, owner `K-0000` in every block; every catalog person the index held was among the candidates; reference dates resolved by the Verifier for 20 runs equal the drafts' (20 of 20); each real request's SHA-256 equals the stored body's and its user message equals the stored blocks rendered through the filled prompt (3 of 3) | pass |
| AC-4 | `process` on a never-processed note with seven models files (no job; `env` key unset; model outside the allowlist; another host; a loopback `cloud` proxy with `forwards_to`; no `text` egress; layer `owner`); `config check`; three starts (job declared, removed, declared) | each exit 7, `not_done` with `model_not_configured`, `key_missing`, `model_not_allowed`, `provider_not_allowed` twice, `job_without_egress`, `layer_not_allowed`; 0 `MODEL_CALL_SENT`; Lake events unchanged; no key, path or variable name in any line; `config check` valid and lists the job; the starts' `STEP_ENVIRONMENT` names identical, the job lines differ only by the job's own line | pass, finding 2 |
| AC-5 | checking runs with a malformed then a valid answer, and with two malformed; a real run with `KOS_GRAPH_FAULT=malformed_first` | `done` with both answers kept, the first `not_json`; exit 7 `schema_failed`, draft kept with two `failures`, no batch, 0 Lake events; the fault run made exactly 2 calls with one request digest | pass |
| AC-6 | checking run with four quotes: present, whitespace differing, absent, front matter only | `QUOTES_FOUND items=4 found=2 not_found=2`; the two found carry their fragment and a byte range whose bytes in the unmarked body equal the quote (the second with whitespace collapsed); the other two `quote_found: false`, not written | pass |
| AC-7 | two checking runs of one note (the second `--again`), a `rename` over MCP, `show` | two drafts, same four keys, distinct run IDs; date items as written with kind and quote, no resolved date; reference dates stored; `show` gives the new name; **the creating run's object items have no Lake ID** (defect 3: 167 of 167 `new` items of the real runs, 5 of 5 here) | **fail** |
| AC-8 | checking runs: three people, two with the same first name as an alias, and an organization; then the Latin spelling, the first name alone (`match: new`), a pick that conflicts with the rule, a mention with only near candidates | Latin form enriched by rule (alias added, one object); the first name and the conflicting pick each one new object with one `possibly_same_as` per candidate (2 and 2); near-only new with no pair (`near=4`); organization new; no Lake ID changed, nothing merged; `idx_pairs` holds exactly these 4 pairs besides 2 unsure pairs of a real run | pass, finding 6 |
| AC-9 | with a real configuration and key: `process` without `--test-lake`; with the stand's store against the never-marked Lake | both exit 4, `flag_missing` and `no_marker`; no `NOTE_READ`, `MODEL_CALL_SENT`, `LAKE_WRITE`; both Lakes' event counts unchanged (80 and 26); no new store row | pass |
| AC-10 | the 17, the one-byte meeting copy and the follow-up are typed `note` by enrichment (no recorded meeting); two invented notes were typed `meeting_notes`: checking runs and then real runs (`--again`) on both | each meeting note's content is a `meeting_recording` named by its content ID with exactly one current `records` link to one Meeting; `participant_of` from the identity parties; the objects of the runs `mentioned_in` the Meeting; the repeated run made no second Meeting (2 recordings, 2 recorded meetings); the 17 notes' objects are `mentioned_in` their Content | pass (real half on the two invented meeting notes, not on the persona's meeting document) |
| AC-11 | 10 objects and 10 links sampled across the real runs (seed 315) | quotes at the stated byte range of the unmarked body equal the assertion's quote (10 + 10); Run is the note run and the assertion is in its `run_writes` (10 + 10); every other value backed by a current or held assertion; **the source's epoch is wrong for 8 objects and 6 links**: `epoch=1` where the pipeline's note has epoch 0 (defect 1) | **fail** |
| AC-12 | (a) `process` again on the 17; (b) the stand's reprocess hook (`full`) on one content, then `process` | (a) exit 0, 17 `unchanged`, 0 calls, 0 `LAKE_WRITE`, 0 Lake events; (b) new note in epoch 257, `done`, new draft beside the earlier one, 10 claims all `unchanged`, 0 `OBJECT_CREATED`, nothing to withdraw, 4 Lake events all from the command's one `LAKE_WRITE` | pass |
| AC-13 | four `process` commands (17 contents; the follow-up; the reprocessed content; the fault run), the store, `sync.sqlite`, a log search | one `run_id` on every line; every note event carries `run`; 20 note runs, none overlapping; every created Lake ID has its `ObjectCreated` with `client=kos-graph/<run_id>` (794 of 794); every event with that client inside the command's window (16,101); 536 assertions, each with a note run as Run and in that run's `run_writes`; 0 hits for names, aliases, quotes, the key, the key file, the models file or machine paths in 23 log files | pass |
| AC-14 | `process` over the 17 in the measurement's order with real calls; `export` scored by the measurement's scorer; Lake Persons counted | 17 `done`, 17 calls (one a note), 0 refused claims; **found 42 of 45** (bar 40), **0 wrong merges**, **0 duplicate persons** (18 Lake Persons = 18 gold persons, the owner once); 41,600 tokens in, 35,415 out (7,100 reasoning), 30.5 s a note; a separate `--all` run on the previous stand: 43 of 45, 0, 0; the browser shows a meeting's participants | bar met; **fail** through the AC-11 clause (defect 1) |
| AC-15 | the follow-up note placed in the watched folder, enriched, then `process` | no new Person, the Latin spelling an alias of the known person (by the model, consistent with the rule); reference dates 2026-11-03 and 2026-11-21; **a new Task was created** for the promise and the `done` state went to it; the known task was not among the candidates and had no earlier state; the follow-up was typed `note`, so no recorded Meeting and no `records` link (defect 2) | **fail** |
| AC-16, AC-17 | slice 6 (week 51) | — | not run |

## Defects

1. **The note epoch 0 is recorded as 1.** `extraction/commands.py:202` passes `epoch=f.epoch or 1`; the pipeline's
   first epoch is 0, so 13 of the 17 notes, the follow-up and the invented notes carry `epoch=1` in `run_runs`,
   `draft_drafts`, `NOTE_RUN_STARTED` and every assertion's Source. The automated tests use epoch 3.
2. **A task named with another inflection is not a candidate.** Step 7 offers known objects whose key occurs in the
   note or that are near a seed mention of the same type; the follow-up's seeds name the promise only as a dated fact,
   so `CANDIDATES_FOUND mentions=3 near=0` offered no task and the model made a new one.
3. **The creating run's draft items never get their Lake ID.** After the hand-off the Lake ID is recorded in
   `idx_objects` but not in `draft_items.lake_id` or the stored draft's items, for every object a run creates.

## T-316 regression

On a fresh Lake: 23 `enter` runs, 73 assertions, statuses 41/30/2, 667 readings with 0 mismatches, 115 `history`
answers with 0 mismatches, re-entry 0 events, store version 2; the batches rebuilt byte-identical; graph suite 318 passed.

## Second pass

After the fixes of defects 1 and 3, the findings on the configuration refusal, `prepare`, `NOTE_READ` and the
module's `AGENTS.md`, and amendment 21 (stem candidates, cut-from-block, placeholders), on the same base. The code's
SHA-256 was the same at the start and the end of the pass. The stand was reset as in the first pass; the follow-up
note was placed after AC-14; amendment 21's notes A to F were invented notes of the stand with injected answers.

| AC | Observed | Verdict |
|---|---|---|
| AC-1 | `prepare` twice on a new folder leaves 0 rows in `asrt_runs`; the version-1 store's `asrt_` tables are identical after the migration to 2; `too_new` exit 5 with the SHA-256 unchanged; `in_use` exit 3 | pass |
| AC-2 | 17 of 17 `NOTE_READ` byte counts, digests, eligible digests and epochs equal the Verifier's read; `state` and `final` come from `read_note`; `no_note` and `reader_not_supported` with no call, write or event | pass |
| AC-4 | the seven models files on an already processed note: each exit 7 `not_done` with its reason in order, no call, no Lake event | pass |
| AC-7 | two drafts with equal keys and epoch 0; the creating run's object items carry their Lake ID in the table and the stored draft (5 of 5 checking, 247 of 247 real); `show` gives a renamed object's new name | pass |
| AC-8 | the original cases as in the first pass; note B's block holds note A's task (by stems); B with the pick leaves the Task count unchanged; B with `new` adds one task and no pair; note C makes a placeholder with 2 pairs; note D enriches it with layer `placeholder`, Person count and pairs unchanged; with six known tasks matching one sentence the block holds five, and a `new` item matching the sixth gets exactly one `possibly_same_as`; the same note and index give the same block (one SHA-256 over three runs) | pass |
| AC-11 | 10 objects and 10 links: quote at range, the pipeline's epoch (0 for 13 notes), the creating item with its Lake ID, Run in `run_writes` | pass |
| AC-12 (a) | 17 `unchanged`, 0 calls, 0 Lake events | pass |
| AC-13 | 4 commands, 36 note runs, 754 of 754 created IDs with their `ObjectCreated` of the command's client, 550 of 550 assertions tied to their note run; 0 hits for names, quotes, key or paths in 34 logs | pass |
| AC-14 | main run: 17 `done`, 17 calls, **found 42 of 45, 1 wrong merge, 1 duplicate person**, 32.0 s a note; a repeat on a fresh stand: 40 of 45, 0, 0, 32.6 s a note | **fail** |
| AC-15 | the follow-up's block holds the known task (by stems) and the known person; no new Person for that person (the Latin spelling an alias); Task count unchanged; the known task's current state is the new one, its source the follow-up's content, epoch 0 and unit; no recorded meeting (the follow-up was typed `note`); but a new Person was made from the owner's pronoun (defect 4) | pass |

4. **An alias that is another object's key is written.** The model gave a person the owner's pronoun as an alias;
   the module adds any form whose key is new to the object, so that person then shares a key with the owner. The
   scorer counts a wrong merge and a duplicate person; in the follow-up the owner's pronoun had two rule hits, was
   made unsure, and a duplicate of the owner was created.

T-316 regression, second pass: the same figures as the first (73 assertions, 41/30/2, 667 readings with 0
mismatches, 115 answers with 0 mismatches, re-entry 0 events, store version 2); graph suite 331 passed.

## Third pass

After the alias guard (amendment 22: a form is written as an alias only when its keys belong to no other object;
the owner's forms are reserved) and the overflow order. The code's SHA-256 was the same at the start and the end.
AC-14 ran twice, each on a fresh stand; the rest ran on the second. **Accepted** for week 50.

| AC | Observed | Verdict |
|---|---|---|
| AC-14 | run 1: 17 `done`, 17 calls, found 42 of 45, 0 wrong merges, 0 duplicate persons (18 Lake Persons, the owner once), 30.3 s a note; run 2: 17 `done`, 17 calls, 42 of 45, 0, 0, 31.7 s a note; AC-11's reading 10 of 10 objects and 10 of 10 links in both | pass |
| AC-15 | the block holds the known task (by stems) and the known person; Person count and Task count unchanged; the person gains the Latin spelling; the known task's current state is the new one with the follow-up's content, epoch 0 and unit; no recorded meeting (typed `note`) | pass |
| AC-8 | the original cases and amendment 21's as in the second pass; amendment 22: an item listing the owner's pronoun and another person's name as aliases writes neither, counts `aliases_kept=2` in both events, makes no pair and no object | pass |
| AC-12 (a) | 17 `unchanged`, 0 calls, 0 Lake events | pass |
| AC-13 | 4 commands, 36 note runs, 743 of 743 created IDs with their `ObjectCreated` of the command's client, 544 of 544 assertions tied to their note run; 0 hits for names, quotes, key or paths in 18 logs | pass |
| Browser | a person, a task with its state, a meeting with its participants | pass |

T-316 regression, third pass: the same figures (73 assertions, 41/30/2, 667 readings with 0 mismatches, 115 answers
with 0 mismatches, re-entry 0 events, store version 2); graph suite 335 passed.

## Fourth pass

After amendment 23 (the alias guard also refuses a form an earlier object of the same answer took; `aliases_kept`
counts only refused forms that would have been written). Checking runs only, on the third pass's second stand, with
seven new invented notes; the code's SHA-256 the same at the start and the end. **Accepted**; the third pass's
AC-14 and AC-15 stand, since none of their stored answers wrote an alias that an earlier object of the same answer
had taken.

| AC | Observed | Verdict |
|---|---|---|
| AC-8 | two new persons of one answer listing one alias: the first takes it, the second `aliases_kept=1`; a person's own name among its aliases counts nothing; Latin spelling by rule; a full name with another person's label makes the placeholder with two pairs; the same name with `new` enriches it (layer `placeholder`, nothing counted, Person count and pairs unchanged); near-only new with no pair; new organization; amendment 21's pick, `new` and cut-from-block cases and the identical block; the owner's pronoun and another person's name as aliases: neither written, `aliases_kept=2`, no pair, no object | pass |
| AC-12 (a) | the 17 again: `unchanged`, 0 calls, 0 Lake events | pass |
| AC-13 | 8 commands, 24 note runs, 56 of 56 created IDs with their `ObjectCreated` of the command's client, 575 of 575 assertions tied to their note run; 0 hits in 11 logs | pass |

Graph suite: 338 passed.
