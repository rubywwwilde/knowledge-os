# Assertions and the projection on the "Three months" world

Recorded acceptance scenario for [SPEC-070](../../mdfy-pipeline/docs/specs/SPEC-070-assertions-and-the-projection-of-current-links-and-values.md),
run by an independent Verifier on 2026-12-02 against the uncommitted change on base `fbc04d2`, in two passes: the first rejected AC-15; the second, after the fixes and amendments (8) to (15), re-ran every criterion on fresh Lakes and accepted all 18. The table gives the second pass. Every criterion was
driven through the module's own command line; the Lake was read with the Verifier's own MCP client (protocol
`2025-06-18`, read tools only, its own client name), the stand's `sync.sqlite` and the store were read with
`sqlite3 -readonly`, sizes with `stat`. No model was called and no key was in any environment. The invented world,
the hand-made claim table, the registry extension, the batches and every quote stay outside the repository; this file
holds counts, IDs and class keys only.

## The stand

Two servers of this working tree, each started from the launch configuration on a new empty data and blob directory,
with the pipeline and search off and no model variable: the main Lake and the other Lake. `KG` below is
`PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph`, run from the repository root;
`--today 2026-11-09` is given to every writing command. Lake A (main) holds AC-1, AC-3, AC-5 to AC-7, AC-9 to AC-11
and AC-14; the other Lake, reset between uses, holds AC-1's second half, AC-12 twice, and then AC-8, AC-15 and AC-13.
In the second pass both Lakes started new and empty again; AC-1, AC-2, AC-5, AC-7, AC-9 to AC-13, AC-15 to AC-18
were run again, and the rows of AC-3, AC-4, AC-6 and AC-14 stand from the first pass (the registry, builder, dates
and claim checks did not change; the batches rebuilt byte-identical).

## Results by criterion

| AC | What was done | Observed | Verdict |
|---|---|---|---|
| AC-1 | `lake check` with no store; `lake mark-test` without and with `--new-empty-lake`; a second store at the same Lake; a user object on the other Lake, then its mark; `enter` without `--test-lake`, at the other Lake, at `192.0.2.1`; the other Lake reset and marked with the second store; each store at the other's Lake | `lake check` exit 5 `unreadable`, no folder created, no Lake call; exit 2 (`RUN_FAILED step=arguments reason=new_empty_lake_missing`, no folder created) and 0 events; exit 0 and exactly 2 events, `meta.test_lake_marker` equals the marker object's name after `test-lake:`; `lake check` exit 0; `lake_not_empty` twice; `flag_missing`, `no_marker`, `not_loopback` (no `LAKE_CONNECTED`), `marker_mismatch` twice; every refusal exit 4, no `LAKE_WRITE`, 0 events in either Lake | pass |
| AC-2 | `lake mark-test` on a new folder, then `store info`; the store's tables and `meta`; copies with `schema_version` 999, one in WAL mode and one not, then `enter`; a second `enter` during AC-5's run; `history` during that run | `STORE_MIGRATED from=0 to=1`, `STORE_OPENED action=created`; `store info` exit 0; version 1 (the code's one step), `store_id`, `created_at`, the eight `asrt_` tables; both copies exit 5 `too_new` with their SHA-256 unchanged and 0 events; second writer exit 3 `in_use`, 0 events with its client; `history` exit 0 while the entry ran | pass |
| AC-3 | `schema ensure` with base and extension; Lake read; ensure again; seven faulty registries; `Runs on` set not single-valued, `project`, back, `project` | 93 entries mapped (20 types, 9 link classes, 23 value classes with `aliases`, 22 members, 19 Assertion properties), each with one Lake object, expected types as declared, `Aliases` on every non-system type and none on system types; second ensure 0 events; `duplicate_key` (twice), `unknown_parent`, `object_types_not_objects`, `unknown_field`, `name_collision`, `registry_older_than_lake`, each exit 6 and 0 events; with the mark off each agent's `runs_on` shows both values, with it on exactly the later one | pass |
| AC-4 | `three_months.py build`; the Verifier's own script over the world; a table with one line moved | 29 groups, 59 versions, 73 claims, 23 batch files, arrivals 1, 3, 4, 5, 7, 9, 10, 11, 14, 15, 16, 17, 19, 20, 21, 22, 23, 25, 26, 27, 28, 29, 30; every quote is its line, byte range exact, every `contains`, `as_written` and date value in its quote, both content IDs equal the files' SHA-256; exactly 4 `belief_time` exceptions, the same 4 the Verifier's own resolution needs; moved line: exit 1 naming fact and document | pass |
| AC-5 | `enter` of all batches in one file (run `01a2378d-961c-736b-8b3d-79bad4d3f35e`) | exit 0; 73 assertions, each with every field the criterion lists; 73 keys equal the Verifier's recomputation by the recipe; quotes and sources equal the claims; statuses 41 current, 30 superseded, 2 contradicted; store 73 rows `written` with the same keys and Lake IDs; 2,559 events added, all with this run's client; 23 `BATCH_RECEIVED`, 23 `BATCH_DONE`, 73 `ASSERTION_WRITTEN` | pass |
| AC-6 | 10 world claims resolved by hand; an invented file of 4 sources and 4 faulty claims | 10 of 10 agree (interval, time kind, precision, reference date and rule); the 73 also agree with the Verifier's own resolver; invented claims hold at the document date, the meeting date and the UTC date of `modified_at` (a time whose local date differs); `no_reference`, `date_unresolved`, `interval_reversed`, `as_written_not_in_quote`, `holds_at_not_alone`, exit 1, no Lake event holds any of them | pass |
| AC-7 | the 29 subjects read; `history --as-of 2026-11-09` on each | 28 groups hold exactly the world's current value, equal to `history`; `mrr_usd` holds 42000, `history` gives 36400 with 42000 in `contradicted_by`; 25 objects keep their created names, every later name among `Aliases` | pass |
| AC-8 | a fresh Lake, 23 `enter` runs in arrival order, a read of 29 groups and every name after each | 667 readings, 0 mismatches, 13 `mrr_usd` readings from the 11th batch show 42000; no single-valued property ever held two values; no name changed; the last three batches: 12 claims in 12 groups, projections and names unchanged, 12 assertions with Valid from = Valid to = the document's date and `superseded`, `CLAIM_NOT_CURRENT reason=older_valid_time` 6, 3, 3 and no `PROJECTION_WRITTEN` | pass |
| AC-9 | statuses after AC-5 and AC-8; `history` at 2026-09-05 and at today; logs | exactly the two `mrr_usd` assertions contradicted, each with its own quote and source; both dates give 36400 with the later source and 42000 in `contradicted_by`, `projected` 42000; `CONTRADICTION_FOUND` only in the 11th run of AC-8 (and in AC-5's single run), none in a later `project` | pass |
| AC-10 | `history` at D_v, D'_v and today | 115 answers (58, 28, 29), 0 mismatches; every source is an assertion the Lake has with the same key (137 of 137), quote, source fields, interval and status; no withdrawn source, no source of another value; `HISTORY_READ assertions` equals the subject's count | pass |
| AC-11 | `enter` again, `schema ensure`, `project` | 0 events after each; `assertions_known` 73, `held` 2 (hold decisions, one per batch that touches the group), every other count 0; 73 `ASSERTION_KNOWN`, no `LAKE_WRITE`; the Lake read identical | pass |
| AC-12 | fresh Lake, `exit:after_object:10` then a plain run; fresh Lake, `exit:after_value:100` then a plain run | each fault exit 70 after `FAULT_FIRED`; the pending object had 0 values and the key's prefix; the next run found it `by_name` (then `by_id` with 3 values added in the second case); each end: 73 assertions, no property with a value twice, keys equal the recipe, statuses 41/30/2, 115 `history` answers and 29 projections as in AC-5 | pass |
| AC-13 | on AC-8's Lake after the measurement, the six withdrawal batches | (1) the two dropped assertions `withdrawn`, quote and source kept, still under "Subject of", projections back to the earlier inventory; (2) the same two keys `current`, projections back; (3) the journal's personal-agent claim `withdrawn` (two assertions: the original content's and the first new version's, same core), projection unchanged; (4) the original `current` again; (5) `WITHDRAWAL_SKIPPED reason=incomplete`, (6) exit 1, `reason=refused_claims`, 0 status changes in both | pass, finding 8 |
| AC-14 | invented files: a malformed line, an unknown format; one batch with 13 faulty claims, 1 valid number and 1 `code` claim with `quote: null` | exit 6 `not_json` and `bad_format`, 0 events; the 13 reasons as listed, exit 1; no Lake event holds any refused value; `6.50` entered as `number:6.5`; the code claim has no Quote and `origin=code rule=header_member` in Source | pass |
| AC-15 | on a fresh AC-8 sequence: `measure --bytes-only` after the schema, `--reads-only` after batches 10 and 20, `measure` after 23; the Verifier's own counts | totals and parts agree exactly (2,769 = 210 schema + 209 identity + 2,248 assertion + 28 status + 74 projection), values per assertion 15.18 (15 to 16) against the estimate 8 to 10, 20 subjects, 3.65 assertions mean, max 10; sizes equal the Verifier's `stat` (after the schema 1,384,328 and 745,472 bytes, after the entry 5,631,552 and 4,227,072); bytes per event over the entry's 2,559 events 1,659.72 and 1,360.53; 30 calls per read sample; the extrapolation and the three positive read fits recomputed to 3 digits, the three negative slopes carry no prediction | pass |
| AC-16 | the logs of AC-5, AC-8, AC-12 and AC-13 (34 logs, 7,208 lines), searched for 191 strings; every stderr line of the pass | every line in the stated form (the misuse of AC-1 included) with its run's `run_id`; counts equal the summaries and `RUN_FINISHED`; none of the strings found; every importance-10 event has `reason` and `error_class` | pass |
| AC-17 | `pytest apps/graph/tests` | 306 passed (216 in this specification's files, 7 of them for the fixes); the named rules and paths are covered | pass |
| AC-18 | `git status`, diff; `lsof` every second during AC-5; a search of the modules | only `apps/graph/`, the paragraph in `docs/architecture.md` and the paragraph in the module's map from this change (the rest is SPEC-069's); 10 samples, each one TCP connection to the stand's loopback port only; the one environment read is `KOS_GRAPH_FAULT`, the one URL opener is in `lake.py` | pass |

## Defect of the first pass, fixed

1. `three_months.py measure` divided the growth after the schema by all the runs' events (2,769) instead of the
   entry's (2,559), so the extrapolated sizes were 7.6 per cent low. Fixed; the second pass measured 1,659.72 and
   1,360.53 bytes per event.

## Findings of the first pass and what became of them

- Fixed in code: a too-new store not in WAL mode had its header bytes changed; a refused run reported no Lake calls;
  a negative read slope gave negative predictions; a misuse printed a line out of the log's form and created the
  store; `lake check` without a store answered `store_not_bound`; `history` gave no source key.
- Written into the specification (amendments 8 to 15): the first writing command creates the store; the key's time
  kind is the member's Lake name; AC-13's step (3) withdraws every assertion of the file with that core (two here);
  the map gets a paragraph, not a row (the records check refuses a part outside the module); `history` gives
  statuses as of today; a resumed assertion keeps the Run of the run that began it; `held` counts hold decisions.

## Volume at the world's size (second pass)

73 assertions; 15.18 values each (estimate 8 to 10); 30.8 events each; 2.0 events per status change; 35.05 events
per claim. With k = 17 claims a note (assumed): 1,000 notes are about 596,000 events, 989 MB of `sync.sqlite` and
811 MB of `lake/`; 10,000 and 100,000 notes ten and a hundred times that. Writes: `add_value` median 7 ms, 95th
percentile 12 ms. Reads at 73 assertions: medians 1.4 to 2.0 ms; the two reads with a positive slope predict 0.04 and
0.07 s at 1,000 notes.

## Repeat the run

1. Start both launch entries on new empty directories; mark the main Lake; `KG schema ensure --registry <extension>`.
2. `python -B apps/graph/scenarios/three_months.py build --world <world file> --text <text dir> --corpus <corpus dir> --table <table> --out <batches>`.
3. `KG enter --claims <batches>/all.jsonl` and read every Assertion object and every subject over MCP with a client of
   your own; `KG history --ref <ref> --as-of <date> --json` per date of AC-10.
4. On a fresh Lake: 23 `KG enter` runs, one batch file each, reading after each; the three `measure` calls of AC-15;
   then the six `withdrawal-N.jsonl` batches.
