# Concept and Publication released, with Concept's bar

Recorded acceptance scenario for [SPEC-074](../../mdfy-pipeline/docs/specs/SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md)
Amendment 5, AC-24, and *[Amendment 6]* AC-27 (the retype in this part's own order, on both ways) and SPEC-069 amendment 37's
AC-29 (the empty-object trash, step 11). A Verifier runs part 1 with real calls on a fresh stand that holds invented data only, and records counts, IDs
and the names of the invented material here. Part 2 is the release to a workspace, done on the owner's word; its result is recorded
as counts only. The module's tests prove AC-21 to AC-23, AC-25 and AC-26 on injected answers.

`KG` is `PYTHONPATH=apps/graph/src apps/mdfy-pipeline/.venv/bin/python -B -m kos_graph`, run from the repository root. `D` is the
stand's graph data folder, `URL` its app's `/mcp`, `WHO` and `TEXT` who decides and on what basis. Every `process` and `types apply`
runs with `--test-lake`; add `--route harness --spend-cap USD` where the instance uses the Harness route.

## The material

`concept-gold/lantern-school.md` is one invented philosophical note: an invented teacher, school, teaching, principle and terms,
and no real teaching. `concept-gold/expected.json` lists the six gold concepts, the two gold publications, nine gold links, the
words that are not concepts (common words, three calls to the reader, two section themes, a town) and what must be zero.

*[Amendment 6, reading S-4]* `concept-gold/quiet-ledger.md` is the decoy: an invented note about an invented app named "Quiet
Ledger", made and sold, with a book-like name. Its gold, in `expected.json`, is one Product object that must never be retyped.
The Implementer writes it with the amendment.

## Part 1: the gold on a fresh stand

Part 1 runs in its own order: the note's full run first, then the release. *[Amendment 6, reading B-2]* The books are
seeded as Product by the control build, and the release then runs both ways, each on its own stand, so that the retype is
exercised on the backfill and on the press. Neither a drop (`type_conflict`) nor a duplicate is expected.

1. **The seed.** A fresh stand S0 of the control build (the integration branch, extractor
   `3.10`): the Lake marked test while new and empty, and the owner recorded (an invented name).
2. Put `lantern-school.md` and `quiet-ledger.md` in the instance's connected folder. Let the pipeline describe them
   (Enrich), and wait until both notes are final and ready.
3. `KG process --data D --mcp URL --test-lake --all` on the control build. Record from the Lake the Product objects made
   from the notes, with their Lake IDs and names. Record also the Task objects.
   - **When fewer than both books are Product:** enter an invented claims file that declares each missing book as a
     Product (`KG enter --url URL --data D --test-lake --claims FILE`, `URL` the Lake's `/mcp`), and record that this seed was used.
   - "Quiet Ledger" must be a Product. If it is not, record it and declare it in the same claims file.
4. **Two stands.** Stop S0. Make stands A and B from it, each a whole copy of the stopped stand (the app's Lake folder and
   the graph folder together), on their own ports from the launch configuration. Or seed A and B each by steps 1 to 3. Record
   which. Then install the new build on both: SPEC-069 amendments 35 to 38 and SPEC-074 Amendments 5 and 6, extractor
   `3.11` and `3.11.5`.
5. On each of A and B: `KG inbox add --data D --by WHO --basis TEXT --from
   apps/graph/registry/proposals/concept-and-publication.toml`. Where an entry is `joined` (a proposal of the run had its
   name), it is the same entry. Then `KG inbox list --data D --json`, and `KG inbox accept --data D --entry P-000N --by
   WHO --basis TEXT` for each of the eight pack entries. Reject any other proposal of the run.
6. On each: `KG types preview --data D --json --price-in IN --price-out OUT`. Record:
   - the release (2 object types, 4 link classes, the widenings);
   - `narrows` and `retype_pool` (at least 3: two books and the decoy);
   - `from_draft` (`objects_new`), `backfill` (`notes`, `calls`, `cost`) and the `digest`.

   Stop if `cost` is above the spend below.
7. **Stand B, way (b), the backfill.** `KG types apply --data D --mcp URL --test-lake --preview DIGEST --by WHO --basis
   TEXT --max-calls N`, `N` the preview's `calls`.
   **Stand A, way (a), the press.** `KG types apply --data D --mcp URL --test-lake --preview DIGEST --by WHO --basis TEXT
   --no-backfill`, then `KG process --data D --mcp URL --test-lake --all`.
   On each, record:
   - `release`, `version`, `fills`, `backfills` (`requests`, `cost_usd`), `claims_refused` and `retyped`;
   - the `OBJECT_RETYPED`, `RETYPE_SKIPPED` and `RETYPE_LINK_OUT_OF_RANGE` events;
   - the drafts' `type_conflict` drops.
8. On each, read the Lake and `graph.sqlite` read-only:
   - the Concept and Publication objects made from the note, with their names and aliases, and the links among them;
   - for each Concept object, the draft item it came from and its `bar` (`basis`, `units`);
   - the draft items `candidate` (dropped `concept_bar`) with their names, and the `CONCEPT_BAR_CHECKED` events;
   - `KG retype list --data D --json`: each row with its from, to, content and quote;
   - `KG history --url URL --data D --object ID --as-of TODAY --json` for each retyped object: its `type_changes`;
   - the inbox entries of `origin: code` that the retype proposed, and the `about` link of each retyped book;
   - "Quiet Ledger": its Lake ID, type and ledger rows.
9. **Stand A only: a later full run keeps the link.** `KG process --data D --mcp URL --test-lake --content-id CID
   --again` for `lantern-school.md`. Record `withdrawn`, and whether each `about` link to a retyped book is still
   current with its Lake value.
10. Score each stand against `expected.json`. Each Publication object's Lake ID is compared with the Product's of step 3.
11. *[amendment 37]* **An object left with no claim** (on stand A). Put a second version of the note in the connected
    folder: the same file without its section "On Evenings" (from that heading to the end). Wait until it is final and
    ready, then run `KG process --data D --mcp URL --test-lake --content-id CID2`. Record:
    - the output line's `trashed` and the `OBJECT_TRASHED`, `EMPTY_KEPT` and `EMPTY_HELD` events;
    - `KG emptied list --data D --json`;
    - for each trashed object, its assertions' statuses, read from the store.

    Then `KG emptied restore --data D --mcp URL --test-lake --object ID --by WHO --basis TEXT` for "Letters on
    Quietwork". Read its Lake ID, type and trash state, and its `history` `trash_changes`.
12. **The release-first order** (kept from before Amendment 6). On a fresh stand C of the new build: the release first
    (steps 5 to 7, way (b)), then the note's full run. Record `retyped` and the links written.

## Passes when (part 1)

- *[Amendment 6, reading B-2]* **The retype was exercised.** `asrt_retypes` holds at least 2 rows on stand A and at least 2
  on stand B. A stand with 0 rows is recorded "not exercised", never PASS.
- *[Amendment 6]* On each of A and B:
  - each gold publication that step 3 made a Product is a Publication object with the same Lake ID;
  - each has one `asrt_retypes` row and one membership assertion with its quote, and `history` shows the change;
  - no item that names it is dropped `type_conflict`.
- *[Amendment 6, reading S-4]* "Quiet Ledger" keeps its Lake ID and type Product, and has no `asrt_retypes` row, on both
  stands. A retype of it is a wrong retype and fails part 1.
- *[Amendment 6, reading B-1]* Each `about` link to a retyped book is current, with its Lake value and a widening entry of
  `origin: code`. On stand A it is still current after step 9.
- On each of A and B: at least 5 of the 6 gold concepts are Concept objects; each Concept object's draft item has a `bar`
  with `basis` `explained` or `used`.
- At least 80% of the Concept objects meet the rule on a reading by the Verifier (named as a term, and explained in its quote or
  used as a term in two or more paragraphs). None of the words `expected.json` lists as not concepts is a Concept object.
- Both gold publications are Publication objects; at least 6 of the 9 gold links are written.
- 0 Task objects, 0 Product objects besides "Quiet Ledger", 0 wrong merges, 0 duplicates.
- *[amendment 37]* Step 11: "Letters on Quietwork" is trashed and every trashed object has each of its assertions withdrawn.
  No Person, Organization, Content object or the owner is trashed, and no `EMPTY_HELD` is logged. After `emptied restore`,
  the book is out of the trash with its Lake ID and type Publication, and `trash_changes` shows its trash and restore with
  who and why.
- Step 12: no retype, and at least 6 of the 9 links.
- The persona bar holds on the same build. *[amendment 38]* It is judged by SPEC-069 AC-32's live run
  (`task-doers-and-source-names.md`, its follow-up for amendment 38): duplicate persons 0 in at least 3 of 4 runs, 0 wrong
  merges, and at least 40 of 45 in at least 3 of 4 runs. Until AC-32 passes, part 1 is recorded "held on AC-32", not PASS.

## Part 2: the release to a workspace (on the owner's word)

These are the steps; each `accept` and the `apply` are the owner's decisions. Which way step 5 goes depends on whether the
instance's notes already ran under extractor version `3.11`: the rise of SPEC-069 amendments 35 and 36 makes the next press read
every note once again in any case, so a backfill before that press would read every note twice.

1. Before: the build of part 1 is installed; `KG types preview --data D --json` shows no open release. Read `graph.sqlite`
   read-only: the `extractor_version` of each content's latest full run (`run_runs`). Notes whose latest full run is below
   `3.11` will be read again by the next press.
2. `KG inbox add --data D --by WHO --basis TEXT --from apps/graph/registry/proposals/concept-and-publication.toml`.
3. `KG inbox list --data D --json`; `KG inbox accept --data D --entry P-… --by WHO --basis TEXT` for each of the eight pack entries
   (an entry that joined an open proposal of the same name keeps that entry's ID).
4. `KG types preview --data D --json --price-in IN --price-out OUT`. Show the owner both costs before any apply (DEC-384: the
   calls and cost first):
   - **the backfill's**: the preview's `backfill.notes`, `calls` and `cost`;
   - **the press's**: the number of notes from step 1 that the next press reads again, times the mean cost of one full note run
     recorded in this instance (`run_runs.stages_json` `total.cost` of its last full runs; on the Harness route the runs'
     `harness_cost`), with the minutes the same way.
   Go on only on his word, naming which way step 5 goes.
5. **(a) The notes have not run under `3.11`** (the usual case right after this build):
   `KG types apply --data D --mcp URL --test-lake --preview DIGEST --by WHO --basis TEXT --no-backfill`. This writes release 1
   (Concept, Publication, their four link classes and the widenings) and fills from the old drafts with no model call (only the
   Concepts that meet the bar). Then press the graph's run once (or `KG process --data D --mcp URL --test-lake --all`): each note
   is read once under `3.11`, with Concept, Publication and the narrowed Product, and its full run covers the new types, so no
   backfill is left (`KG types preview` then shows 0 backfill notes).
   **(b) The notes already ran under `3.11`:** `KG types apply --data D --mcp URL --test-lake --preview DIGEST --by WHO --basis
   TEXT --max-calls N`, `N` the preview's `calls`. The backfill reads each note with a missing type once.
6. **Objects already written** *[Amendment 6]* *[amendment 37]* (2026-12-10: the instance held 1 described note, with graph
   objects 22 task, 5 product, 4 person and 1 meeting).
   - **Products.** On either way, a Product object that a claim of Concept or Publication names is retyped in place
     (SPEC-074 Amendment 6): way (a)'s full run, or way (b)'s backfill. `KG retype list --data D --json` shows the
     owner each retype with its quote, and `KG retype undo` takes one back on his word.
   - **Books typed Work** *[SPEC-104 B2]*. Publication also narrows the bare type Work (exactly that type: never a Task, Project
     or Meeting), so a book the full run typed Work is retyped in the same way, by the backfill or a later full run; the
     backfill's known block offers a bare Work object only when the note names it.
   - **Links that do not fit.** Links the new type does not fit stay, and are offered in his inbox as widenings, for him
     to decide.
   - **Tasks.** The note's full run under `3.11` (way (a)) makes no task from the text's calls to its readers. Each old
     task left with no current assertion goes to the trash (SPEC-069 amendment 37). The hold against a poor run does not
     fire here: the press runs under a new extractor version (`DEC-384`, third round, answer 2). `KG emptied list --data D --json`
     lists them, and the app's trash or `KG emptied restore` brings one back.
   - **Before the apply,** show the owner `retype_pool` from the preview and the count of Task objects; neither predicts
     how many retype or go to the trash.
7. Record: the way taken, the release number and version, fills, the press's or the backfill's runs and cost, the `retyped`
   and `trashed` counts, the widening entries proposed, the `type_conflict` drops, as counts only.

## Spend

Estimates made before the run; the coordinator checks them against the last runs' recorded costs:

- Part 1: the graph run of one note and its one backfill call, below USD 0.20; Enrich of one note, below USD 0.10. *[amendment
  37]* Step 11: the Enrich of the second version and its graph run, below USD 0.05 (the earlier run: USD 0.013 Enrich, USD 0.0015
  graph).
- *[Amendment 6, reading B-2 and S-4]* The decoy note's Enrich and graph run, the second stand's release, stand A's press
  and step 9's rerun, and stand C: about USD 0.03 more (graph runs about USD 0.002 a note on the direct staged route, and
  Enrich about USD 0.013 a note, from the earlier runs). If A and B are seeded separately rather than copied, add one
  seed run.
- The persona bar is shared with amendment 35's scenario, which budgets it.

**Stop at USD 0.40 for part 1.** With amendment 35's scenario (USD 1.90) the total stays below USD 2.30, inside the USD 3 limit
for a task. Part 2's costs are the two figures of its step 4, shown to the owner before the apply.

## Result

*[Amendment 6]* Part 1 under SPEC-074 Amendment 6 and SPEC-069 amendment 37: not run yet. The result below is of the build
before them, and is kept as it was recorded.

### Result before Amendment 6

Part 1 run 2026-12-10 by a Verifier, real calls, invented data only, a local stand, built in
a separate working copy (extractor `3.11`, staged, direct route). The graph store is a copy of the stand's empty store in its own
folder (a new folder cannot bind to the stand's marked Lake). Part 2 was not run (the deployed instance). Files:
the evidence kept outside the repository.

**Run in the scenario's order (steps 1 to 8), `graph-concept`.**
1. Enrich of `lantern-school.md` done (content ID `sha256:0838b0a7...`). `process --test-lake`: done, cost USD 0.001498. The note
   gave Person Oren Valdis, Organization Lantern School and Fennick House, Work "On Steady Attention", Product "The Lantern
   Notebooks" and "Letters on Quietwork", 0 Task objects. `proposals`: P-0001 Practice, P-0002 Teaching, P-0003 Artifact,
   P-0004 Place (none of them named Concept or Publication, so no pack entry `joined`).
2. `inbox add --from concept-and-publication.toml`: P-0005 to P-0012 new; the 8 pack entries accepted, the 4 proposals of the run
   rejected.
3. `types preview`: release 1 (version 0.1.1): 2 object types (Concept, Publication), 4 link classes (Developed by, Authored
   by, Published by, Cites), the widenings (`about`, `part_of`, and `mentioned_in`, `same_as`, `possibly_same_as` by code);
   `from_draft` `objects_new` 0; `backfill` 1 note, 1 call, cost USD 0.00134; digest `80ba3d19...`.
4. `types apply --max-calls 1`: done, release 1, version 0.1.1, `fills` all 0, `backfills` done 1, requests 2, cost USD
   0.000615, `claims_refused` 0. `BACKFILL_DROPPED`: `endpoint_unknown=2 type_conflict=1`. `CONCEPT_BAR_CHECKED concepts=5
   explained=5 used=0 candidates=0`.
5. The Lake and `graph.sqlite` after the apply:
   - Concept objects 5: Quietwork, double ledger, tessaren, Threefold Listening, Rule of the Second Reading, each with a draft
     `bar` of `basis` `explained` (units 2, 1, 1, 1, 1). "Lantern School" is an Organization, made by the earlier full run.
   - Publication objects 0. The backfill dropped "Letters on Quietwork" as `type_conflict` against the Product object of the
     same name that the full run had made before the release, and did not give "The Lantern Notebooks" at all (it stays a
     Product). Product objects: 2.
   - Links written among the gold objects: 2 of 9 (Quietwork developed_by Oren Valdis; Quietwork part_of Threefold Listening).
   - Draft items `candidate`: 0; the not-concept words: none is a Concept object.
6. Score against `expected.json`: concepts 5 of 6, publications 0 of 2, links 2 of 9, Task objects 0, Product objects 2, wrong
   merges 0, duplicates 0.

**Supplementary run, release before the note (`graph-concept2`, not the scenario's order).** On a second copy of the empty store:
the same 8 entries accepted, `types preview` (0 backfill notes), `types apply --no-backfill` (release 1, version 0.1.1, no model
call), then `process` of the same note once (cost USD 0.000701). Result: `CONCEPT_BAR_CHECKED concepts=6 explained=5 used=0
candidates=1` (candidate dropped `concept_bar`: "Steady Attention"); Concept objects 5 (same five, `explained`); Publication
objects 2 (The Lantern Notebooks, Letters on Quietwork); links among the gold objects 6 of 9 (Quietwork developed_by Oren Valdis,
Quietwork part_of Threefold Listening, The Lantern Notebooks authored_by Oren Valdis and published_by Fennick House, Letters on
Quietwork authored_by Oren Valdis and cites The Lantern Notebooks); Task objects 0; Product objects 0; wrong merges 0;
duplicates 0. Lantern School is an Organization, "Letters on Quietwork about Quietwork" and "Threefold Listening part_of
Lantern School" are not written.

**Passes when (part 1), on the scenario's order**
- At least 5 of 6 gold concepts are Concept objects, each with a `bar` of `explained` or `used`: PASS (5 of 6, all `explained`).
- At least 80% of the Concept objects meet the rule on the Verifier's reading, and no listed non-concept is a Concept object:
  PASS (5 of 5 read as a named term explained in its quote; none of `expected.json`'s nine words is a Concept).
- Both gold publications are Publication objects: FAIL (0 of 2; 2 Product objects). At least 6 of 9 gold links: FAIL (2 of 9).
- 0 Task, 0 Product, 0 wrong merges, 0 duplicates: FAIL on Product (2), the rest 0.
- The persona bar holds on the same build: FAIL (see `task-doers-and-source-names.md`: 42, 40 and 38 of 45, 0 wrong merges, 1
  duplicate person in each run; the earlier build did no better in a control run).

The supplementary order passes every line of the concept part (5 of 6, 2 of 2, 6 of 9, 0 Task, 0 Product, 0, 0). The failure of
the scenario's own order is the one the part 2 text calls way (b): terms and books the full run typed Product before the release
stay Product, and the backfill drops a Publication that names one as `type_conflict`; the "0 Product" line of part 1 cannot hold
in that order for a note whose books the full run types Product.

**Spend.** Part 1 graph runs USD 0.001498 + 0.000615 (+ 0.000701 supplementary), Enrich of the note about USD 0.013 (the stand's
Harness requests are not split per note): about USD 0.016, inside USD 0.40.

### Round 6 live attempt (2026-12-10): BLOCKED by the stand's Lake, AC-27 not exercised

- **The default type ID check (before the release).** One `get_object` on the stand for the Product "The Lantern Notebooks"
  (made by the earlier run) gives `typeIds` of only the registered Product type ID. The app adds no default type ID, so the
  retype would not skip for that reason.
- **The seed.** Two seed stores (`r6-SA`, `r6-SB`) ran `lantern-school.md` and `quiet-ledger.md` (Enrich done, both ready) on the control
  build (the main working copy, 3.10). Both stopped `not_done` `stopped` during the first note: the stand's Lake began refusing
  every `add_value` (internal server error). The seeds hold Product objects (Letters on Quietwork, The Lantern Notebooks and
  five terms) in the store index but their Lake writes did not finish; "Quiet Ledger" was not reached.
- **Cause.** The shared status object "current" holds 4439 values and its `get_object` answer is 1.38 million characters;
  the Lake fails beyond that (see `task-doers-and-source-names.md`, round 6 attempt). Nothing past the seed ran: no release,
  no `asrt_retypes` row, no `retype list`, no step 9, 11 or 12. All of AC-27 is recorded "not exercised".

### Round 7 live (2026-12-10, merged tree, local stand): AC-27, partly exercised

One Lake, so one stand's Lake held three graph stores (A, B, C, each a copy of the bound empty store). Stands A (press) and B (backfill) did NOT have
separate Lakes, and the control build (3.10) refused the store (`too_new`, schema 7), so the books could not be seeded as Product by it.
The seed was the new build's own full run of both notes (before any release), which made the five coined terms Products (not the books).
The books came out as Work objects ("The Lantern Notebooks", "Letters on Quietwork", on B also "On Steady Attention"), not Product.
Evidence: kept outside the repository (`CA`, `CB`, `CC`).

- Inbox: `inbox add` then 8 accepts on each stand (on A, "published by" joined an open proposal as P-0001; on B all 8 were new). Preview digests: A `7b6bc832…`, B `66785dcc…`;
  14 release entries, `narrows` 2, `retype_pool` 7; backfill A 2 notes / 2 calls / 0.0012, B 2 notes / 2 calls / 0.0014 (the cost of the preview, not a spend).
- **Stand B (backfill, way (b)): `types apply` release 1, version 0.1.1, `objects_retyped` 5, backfill requests 2, cost 0.000446, `claims_refused` 0.** 5 `asrt_retypes` rows
  (Product to Concept: Quietwork, double ledger, tessaren, Threefold Listening, The Rule of the Second Reading). 2 drafts items dropped `type_conflict` in the backfill.
- **Stand A (press, way (a)): `types apply --no-backfill` then `process --all` left both notes `unchanged` (they already ran under 3.11); `process --again` on both notes retyped 5**
  (5 `asrt_retypes` rows, 5 `OBJECT_RETYPED`, 0 `RETYPE_SKIPPED`, 0 `RETYPE_LINK_OUT_OF_RANGE`, 0 `type_conflict`); `withdrawn` 2.
- **Decoy "Quiet Ledger": Product with its Lake ID kept, 0 `asrt_retypes` rows, on A and B: PASS.**
- `CONCEPT_BAR_CHECKED` (A press): concepts 5, explained 5, used 0, candidates 0. 5 of 6 gold concepts are Concept objects (Lantern School stays an Organization): meets "at least 5 of 6".
- **Not met on A and B: the two gold publications are Work, not Publication, so no book was retyped to Publication and the `about`-link-to-a-retyped-book check was not exercised.**
  The 5 retype rows are for terms, not books. The seed (the new build's run of both notes before the release) did not follow the spec's control-build seed. That says
  the retype-of-books path is not exercised here; it needs the control-build seed on a separate Lake. Not a defect found in the code.
- Step 9 (A, `process --again` on the lantern note): done above as the press; `about` links stand current for "The Lantern Notebooks".
- **Step 11 (A): PASS.** The second version has to be a new version of the same file (a new file leaves the first version's claims). After overwriting `lantern-school.md` with the version
  without "On Evenings" and `process --content-id CID2 --again`: `trashed` 1, `withdrawn` 13, `OBJECT_TRASHED` for "Letters on Quietwork" (2 assertions), `EMPTY_KEPT` 1 (`made_by_code`), 0 `EMPTY_HELD`;
  `emptied list` shows it trashed, reason `no_current_assertion`. No Person, Organization, Content object or the owner trashed. `emptied restore` brought it back (not trashed;
  `trash_changes` shows trash and restore, with who "Verifier (invented stand)" and the basis).
- **Step 12 (stand C, release first): release 1, `retyped` 0, 0 `asrt_retypes`, then the full run: 2 Publication objects ("Letters on Quietwork", "The Lantern Notebooks"),
  5 Concept objects, "Quiet Ledger" still Product.** Links current: mentioned_in 16, developed_by 4, cites 3, part_of 2, authored_by 2, published_by 1, about 1 (13 non-source links; not matched one by one to the 9 gold links).
  Surprise: 4 Task objects on C ("Keep your ledger honest", "Read each page twice", "Rest before you answer", "fix the slow start on older phones"): three come from the note's calls to the reader, against the bar of 0 Task objects besides the decoy's one; A and B held 1 Task.
- Verdict for part 1: **not PASS**: retype rows 5 and 5 (at least 2: met) but on terms; the book-to-Publication retype not exercised on A or B; step 12 shows 3 Task objects from the calls to the reader. The persona line: AC-32 passed in this round (see `task-doers-and-source-names.md`), so "held on AC-32" is lifted.
