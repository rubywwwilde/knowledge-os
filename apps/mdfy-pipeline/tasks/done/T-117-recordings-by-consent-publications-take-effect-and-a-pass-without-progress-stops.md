---
id: T-117
title: Recordings reach the graph only by consent, publications take effect, and a Harness pass without progress stops
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-14
updated: 2026-12-15
---

## Goal

A note the Harness described from a recording goes to the graph as a transcript, on both routes, only when an egress rule names
`transcripts` (the owner's answer of 2026-12-14, [DEC-090](../../docs/decisions/DEC-090-a-recording-the-harness-described-goes-to-the-graph-by-the-transcripts-rule.md)),
and the runs already stored are relabelled with no model call. The Publication type takes effect on the books a graph holds, by the
option the measurement chooses. A Harness pass that produces no new answer for a bound scaled by its note stops, and every model turn
is logged by tool and hash. Built and accepted by
[SPEC-104](../../docs/specs/SPEC-104-publications-take-effect-and-a-harness-pass-without-progress-stops.md), on invented data only.

## Acceptance criteria

- [x] AC-1 A note the Harness described from a recording is read as a transcript
- [x] AC-2 Both routes ask the transcripts question for a recording and run only when a rule allows it
- [x] AC-3 The runs already stored are relabelled once, from their notes, behind the test-Lake guard, with no model call
- [x] AC-4 A relabelled recording filters other notes' known-object blocks unless a rule names transcripts, and `unknown` clears only by a reading
- [x] AC-5 An existing store keeps its objects, and a store whose rule names transcripts behaves as before
- [x] AC-6 Every model request of a Harness pass logs its turn's tool, call count and signature hash, and nothing of the turn's text
- [x] AC-7 A pass that produces no new answer state for its bound of requests is stopped, and the bound follows the note's size
- [x] AC-8 A pass that is still producing, or that writes late within its bound, is never stopped, on a long note too
- [x] AC-9 A stopped pass is reported, a stopped draft keeps what it wrote, and the note's passes go on
- [x] AC-10 An answer-state check that fails never stops a pass, the state follows the export's choice, and nothing of the scratch reaches the log
- [x] AC-11 The relay keeps every new field, and the server is unchanged
- [x] AC-12 (option a) Product's line depends only on whether the registry holds Publication — not applicable: option (b) was chosen (DEC-091)
- [x] AC-13 (option b) Publication takes over objects of exactly Product or Work, never of a subtype
- [x] AC-14 A backfill link through a known object that an item names by its label is claimed
- [x] AC-15 An inverse merge is judged by the type each object has now
- [x] AC-16 On injected answers in the acceptance's order, the chosen option ends with both books Publications and their links claimed
- [x] AC-17 A workspace where Publication is already released is not changed by this task
- [x] AC-18 Live: an invented recording reaches the graph only by a transcripts rule, on both routes, and old runs are relabelled
- [x] AC-19 Live: the two options for Publication are measured on invented notes and one is chosen by the rule stated in B6
- [x] AC-20 Live: Harness runs log every turn and stop no pass that produces
- [x] AC-21 A planned or unfinished work of the owner's is never made a Publication, retyped or new; a book with its author, publisher or a citation is still one
- [x] AC-22 The pack's Publication says that a planned work is not one, and a released store keeps its wording
- [x] AC-23 A pack entry that joins a model's open proposal shows the pack's name and definition; an owner's entry keeps the owner's words
- [x] AC-24 An accept that waits for another entry says which, and is not done for the owner
- [x] AC-25 The app's inbox page shows the pack's words with the server and the web app unchanged
- [x] AC-26 Live: both options measured again with B9 and B10, and one chosen by B6's rule
- [x] AC-27 A quote across escaped punctuation is found, in a recording's note and in a text note
- [x] AC-28 The broker logs how each reply ended, with nothing of its content
- [x] AC-29 The Harness route's sampling is settable within its bounds, and at the defaults nothing sent changes
- [x] AC-30 With thinking on, thinking blocks pass both ways; with thinking off they are refused as today
- [x] AC-31 The fingerprint stays at the defaults and changes with any other setting; the log carries the settings
- [x] AC-32 Live: the three variants measured, and a winner named only by the rule fixed in advance — moved to [T-140](../active/T-140-the-sampling-experiment-of-the-graphs-harness-route.md) by the product session's decision (2026-12-15)
- [x] AC-33 SIGINT ends a Harness pass as cleanly as SIGTERM, and the process then ends by SIGINT
- [x] AC-34 The same write seen three times in a pass stops it as a repeat, consecutive or not
- [x] AC-35 The idle bound is 60 for a note of at most 2,000 characters and today's above it
- [x] AC-36 A held book and the merged link that supports it: the merge is accepted and the book becomes a Publication at the fill
- [x] AC-37 A narrowing type a fill covered is still offered by the backfill to the known objects it narrows
- [x] AC-38 A stopped pass that kept only type proposals ends the note `not_done`, and a proposal no item uses makes no entry
- [x] AC-39 An item that names its own run's proposal by name becomes its instance
- [x] AC-40 The middle rule: a publisher, or an author and a citation

## Evidence

- The intermittent graph test of T-116 is found: `test_harness_route.py`'s pass-start test pinned `seconds_left`, which is the pass's
  deadline less the wall-clock time the run had taken, so a busy machine read 1769 instead of 1770. The test now accepts the range the
  clock allows (1740 to 1770); the product code was right. Every full run since names its failures (`-rfE`).
- Graph suite on the base tree (the change without an option): 2117 passed, 3 skipped (the Docker-only cancel tests), one run, no
  parallel workers. The server's run-line test on the regenerated fixture: `GraphRun.test.ts` 83 passed (`--maxWorkers=2`).
- Option trees on the same base, each the base plus its own files only: option (a) 154 passed and option (b) 194 passed in their
  covering sets; option (b)'s full suite 2122 passed, 3 skipped, on the sync before the last review fixes.
- Tests written to fail on the code before each change, run against a copy of the source with the change taken out by hand:
  B9 hold 18 of 18, B10 join 5 of 9, A6 quotes 5 of 8, C6 broker outcome 3 of 6, C7 sampling 28 of 30, C8 cancel 24 of 33,
  C9 repeat and idle 25 of 27, B11 and B12 11 of 14, review round 1 fixes 19, rounds 2 to 4 fixes 4, 1 and 2. A test that passes on
  the old code is a guard that should, and each report names it.
- Review, before the commit: two reviewers on different models (Opus and Sonnet) over the whole change and both option diffs, six
  rounds. Rounds 1 to 4 found blocking defects, each fixed at its root with a failing test: a held book named by its label was never
  lifted; a lift could take another note's quote and links; `types preview` counted differently from `types apply` three ways (the
  fill's own books, links the hold leaves out, lifted links); a client close that times out leaked containers; a late outcome row was
  lost so spend booked at the reservation; a version-keyed merge check (asked for in round 3, wrong) refused merges for good. Rounds 5
  and 6 found none. Reports: the shared notes of this line, `T-117-review-{opus,sonnet}[-rN].md`.
- The product session chose the stricter support rule for a Publication (an author other than the owner plus a publisher or a
  citation). Recount on the three stores of AC-19 and AC-26: all 16 gold books typed Publication had it, none had an author alone.
  The accepted cost: a book named only as "X by Y" stays a Product, shown by `retype list`, until a run names its publisher or a
  citation.
- Models named in evidence: Go deepseek-v4.1-flash, version unconfirmed.

- **AC-25 (live, base tree 3c59ab43, src fc0f95a1).** On a fresh stand, a staged run with injected answers made the model entries "published" and "cites" (`PROPOSALS_FOUND … no_instance=0`). Adding the pack gave `INBOX_DECIDED took_over=1` for both. The inbox page shows "Published by · link between things · from a pack" with the pack's definition and its instance, and "Cites" likewise. Accepting before Publication is refused with the page's plain words (409; `GRAPH_INBOX_REFUSED reason=domain_unknown` under one operation id). `git diff 3ca40fe -- apps/server apps/web` is empty. Spend USD 0.0097.
- **AC-27 (live, same tree).** On AC-18's invented recording, with transcripts allowed: `QUOTES_FOUND items=19 found=19 not_found=0`, `created=6`. After the swap to the rule without transcripts, the text note's run gives `EGRESS_DECIDED also_refused=1` and `BLOCKS_FILTERED forms_withheld=2 objects_withheld=2 entries_withheld=1`, and the person stays one object. Spend USD 0.037 (cap 0.05).

- **F-7 and C10/C11 (2026-12-15).** The AC-26 re-measure found a repeat-stopped pass whose kept part held 40 type proposals and nothing else; the note ended `done` and 37 junk entries reached the inbox. C10 ends such a pass `not_done` (`refused=no_items`) and places no proposal without an instance (`no_instance`); C11 makes an item that names its run's proposal by name that proposal's instance. Read on copies of 37 sandbox stores: 43 of 140 placements had no instance, none later decided is lost, and C11 recovers 15 items. Tests: `test_spec104_c10_no_items.py` (8) and `test_spec104_c10_c11_types.py` (14); `test_38_a_stopped_pass_that_kept_three_proposals_and_nothing_else_describes_nothing` and `test_38_the_note_is_read_again_by_the_next_process` fail on the source before C10 and pass now. Spec reading round 18; reviews round 7 (Opus, Sonnet): no blocking finding.
- **The middle rule (2026-12-15).** The product session chose it after the re-measure showed the stricter rule losing both lantern books on one missing author link (stand (a): P1 3/5 stricter, 5/5 middle, read from the drafts). Stricter implies middle, so the 16 gold books stay supported. Known limit: a planned book whose publisher is named passes, the owner's own included; the decoy `publisher-plans.md` ("Lamps on the Quay") is counted on its own P4 line. Tests: `test_spec104_publications_middle.py` (16; 13 fail on the stricter code, the other 3 pass under both rules). Spec reading round 19; reviews round 8 (Opus, Sonnet): no blocking finding. Full graph suite: base 2,157 passed, option (b) 2,171 passed, each with 3 skipped (Docker).
- **Notes not fixed (non-blocking).** "My guide" and "Lamps on the Quay" have no end-to-end test at the fill (the rule is tested at its function and the note run). An instance whose item is dropped later still counts as a use, by C10.3. `service._candidate` keeps an unused `draft` argument.
- **Digests after the middle rule.** Base tree 01f55221, src 711a1597; (a) tree 6e3ee96c, src 615e374c; (b) tree a55fd001, src 90383492.

- **AC-26, the choice (2026-12-15).** Option (b) is chosen by B6 (DEC-091). (b), run 2 on tree a55fd001: P1 5/5 (lantern 2/2), P2 13/15 (lantern 7/9), P3–P6 hold, type_conflict 0. (a), recounted under the middle rule from its drafts: P1 5/5, P2 11/15 (lantern 5/9, below the bar of 6). Each option ran once; (a) was not re-run on its middle tree. (b) run 1 was void through a procedure error (one of four concept-naming types merged) and was set aside. F-7 checked live on a55fd001: two phase-1 passes stopped by the repeat guards ended `not_done reason=harness_repeat` with no inbox entries, and ended `done` when pressed again. Spend USD 0.631 of the 0.70 cap. Record: sandbox `acceptance/ac26.md`, verified 10 of 10 by a read-only Sonnet verifier. (b)'s files are now on the base; its `apps/graph` equals (b)'s tree (src 90383492), whose full suite passed 2,171 with 3 skipped.
- **Findings from the re-measure, recorded and not fixed (the product session's word).** (1) Model object types that name the pack's Concept or Publication must be merged by hand: 1 in (a), 6 in (b) run 2 ("Written work" into Publication; Practice, Record, Term, Teaching and Rule into Concept); missing three of four in (b) run 1 cost 4 of 5 concepts and 5 lantern links. Open: can the inbox offer these as one action, or can code merge them? (2) A duplicate Concept "Quietwork" in (b) run 2: the backfill matched the fill's object, decided `unsure`, and made a new object with `possibly_same_as`; the concept gold's no-duplicate rule would count it. (3) A lantern re-press dropped 13 model link items as `unknown_type` (founded, teacher of, published, coined, author of, cites, names ×2, located in, practises, keeps, teaches, states) because that run proposed only object types; the backfill wrote the pack's links in their place. (a) had none.

- **Two follow-ups opened (numbers from the orchestrating session).** T-131: the graph reads the owner's type change in the Lake back into its store; until then a book the middle rule wrongly made a Publication and the owner corrected in the app is still a Publication to later runs (DEC-091's known limit; must land before any graph run on the owner's real workspace). T-132: a link class can be timeless (F-8: an authorship written `holds at` the note's date shows on that day only). F-8 touched no bar.

- **AC-18 (live).** Sandbox `acceptance/ac18.md`: the recording reached the graph only under a transcripts rule, on both routes. Its one failed step, the text note withholding 0 objects (D-4), was run again in `acceptance/ac27-live.md` on base tree 3c59ab43 and passed with `objects_withheld=2`. The person stayed one object.
- **Criteria map (2026-12-15).** A read-only Sonnet agent mapped each criterion to its proof: `test_spec104_*.py` 331 passed; the harness cancel, repeat, route, run-lines and broker files 134 passed; `git diff 3ca40fe -- apps/server apps/web` empty. AC-7's replays use the bound of today's long notes (120), because C9.2 limits the bound of 60 to notes of at most 2,000 characters; the 60 itself is pinned by AC-35's test. Map: shared notes, `T-117-criteria-map.md`.

- **AC-19, closed by its re-measure.** On 2026-12-14 both options failed P4 on the same planned-work decoy, so neither was chosen
  (SPEC-104, AC-19's result). B9 followed, and the choice AC-19 asks for was made by the same B6 rule in AC-26's re-measure on
  2026-12-15: option (b) (DEC-091; the entry "AC-26, the choice" above). AC-19 is ticked on that result.
- **AC-20 (live, tree a55fd001, src 90383492, lockfiles unchanged).** Sandbox `acceptance/ac20.md`. 16 notes, 17 graph passes: the 8
  notes of `scenarios/graph-quality/` (the folder holds 8 notes and 3 Lake files, not the nine the criterion says), SPEC-103's AC-6 seven
  persona notes, and the 62,632-character note. Every request after a tool turn carries `tool`, `calls` and `sig` (136 of 136); every
  `HARNESS_PASS_ENDED` carries `idle_max` and `idle_bound` (17 of 17); no pass stopped `no_progress`. The large note ended `done` in 2
  passes, both `described`, `idle_max` 14 and 31 against a bound of 126. One repeat stop (`chats__grok-homelab`, a bash cycle of 8)
  ended `not_done`; one worker exit at `tokens_out_max=16384` (`chats__gpt-assistant-hiring`, largest request 69 KB), the defect SPEC-104 leaves out of scope (SPEC-103 AC-6's `harness_worker_exit` passes).
  Spend about USD 0.336 for the two sets (cap 0.60), 0.122 for the large note (cap 0.35), 0.0033 for an aborted start. The per-pass table
  (requests, `idle_max`, `idle_bound`, `bound`, spend) is in that record. A Sonnet verifier confirmed all 10 figures it checked.
- **A finding for the pipeline line, outside this task.** The large note was first run on the shared stand while the persona runs used
  it: its Enrich pass stopped at 10 minutes (`HARNESS_STOP reason=timeout`), ended `no_output` (USD 0.054), and was then reported
  `HARNESS_NOT_PUBLISHED reason=source_unreadable`, which names the source and not the timeout. The app has no route or MCP tool to ask
  Enrich again for one file. Run alone on a second stand of the same tree, Enrich took 3 passes and published. Passed to the
  orchestrating session for the pipeline line on 2026-12-15.
- **AC-32, moved (2026-12-15).** The product session moved the sampling experiment into T-140, with its own USD 1.50, to run at
  once on (b)'s tree; T-117's commit does not wait for it. Only the C7 probe of 2026-12-14 ran under T-117.

## Work log

- 2026-12-14, Orchestrator: SPEC-104 written by the Architect (Opus) and read by a Verifier (Opus) in two rounds (7 blocking findings,
  then 1, all resolved). Part A came in from a later review of the search line: a recording the Harness described was read as text.
  The owner chose that the Harness route reads it by a transcripts rule (DEC-090).
- 2026-12-14, Orchestrator: OWNER.md gained Q-063 and Q-064, both closed. AC-18 accepted live (USD 0.041). It found D-4, a quote across
  the speech note's escaped punctuation; the graph's reader now decodes it (A6), and the writer stays as the note contract sets it.
  AC-19 failed P4 for both options on a planned-work decoy, so B9 (a planned work is not a Publication) and B10 (a pack entry that
  joins a model's proposal shows the pack's words) were added to SPEC-104 by the Architect (Opus) and read by the Verifier (Opus).
  B9, B10, A6 and C6 were built by Sonnet.
- 2026-12-14, Orchestrator: C7 (settable sampling, the owner's experiment with its own USD 1.50) and C8 (SIGINT like SIGTERM, cleanup
  bounded in two steps) were specified by the Architect (Opus), read by the Verifier (Opus) and built by Sonnet.
- 2026-12-14, Orchestrator: AC-26 on option (a) found F-4 (one write repeated between varying shell calls until the budget ended)
  and F-5 (120 requests with no write). C9 stops both: a write seen 3 times in a pass, and an idle bound of 60 for notes of at most
  2,000 characters, chosen from 48 answered passes on notes of 285 to 1,621 characters; larger notes keep today's bound. Architect
  and Verifier Opus, build Sonnet.
- 2026-12-14, Orchestrator: AC-26 (a) also found F-6, both lantern books left Products. First read as a deadlock between B9's hold
  and the inverse merge (B11, kept for books a hold does make); the Verifier traced the stand's store and found the real cause, a
  fill that had covered the note for Publication so the backfill never offered it. B12 offers a narrowing type again (Publication
  and Concept) where only a fill covered it. The product session asked for a test that reproduces the lantern case and fails without
  the fix, and for a decoy of a planned book by someone else; both are in, and it chose the stricter support rule. Verifier rounds 13
  to 17 (Opus); build Sonnet; the orchestrator then set one targeted reading per amendment, with only blocking findings holding a build.
- 2026-12-14, Orchestrator: review by Opus and Sonnet in six rounds; fixes by Sonnet; spec text kept in step by the Architect (Opus).
  Option trees rebuilt on each base by three-way merge of their own files. Not fixed, recorded: `service._candidate` keeps an unused
  `draft` argument after the round-4 revert.
- 2026-12-15, Orchestrator: the AC-26 re-measure found F-7, a pass stopped by the repeat guard that kept only type proposals, ended
  `done` and put 37 junk entries in the inbox, and an item that named its run's proposal by name dropped `unknown_type`. C10 and C11
  fix both (Architect Opus, Verifier Opus round 18, build Sonnet, review round 7 by Opus and Sonnet). The product session chose the
  middle Publication rule (Architect Opus, Verifier Opus round 19, build Sonnet, review round 8). Option (b) was chosen by AC-26
  (DEC-091), its files were copied onto the base, and review round 9 (Opus and Sonnet) found nothing blocking. The base's
  `apps/graph` is byte-identical to (b)'s; full graph suite 2,171 passed, 3 skipped. AC-18, AC-20, AC-25 and AC-27 were accepted
  live by the planning session on Go deepseek-v4.1-flash, version unconfirmed; a Sonnet agent mapped every criterion to its proof.
  T-131 and T-132 opened. Docs review by Opus and Sonnet: three errors of fact fixed (a ref's type is also changed by the retype
  ledger; the 16384 exit is SPEC-104's out-of-scope defect, not AC-11; AC-19's closing was not recorded). Open: AC-32, the sampling
  experiment, waits for the product session's choice of day. Task spend about USD 1.65 of 3, by the planning session's running total.
- 2026-12-15, Orchestrator: committed as `4339e86` on this line's branch, rebased onto `01d6b88`, not pushed; graph suite on the
  rebased tree 2,171 passed, 3 skipped, and the server's `GraphRun.test.ts` 84 passed. The product session then moved AC-32 into
  T-140, its own task with its own USD 1.50, to run on (b)'s tree; every other criterion is accepted, so T-117 is closed. Stopping
  point: nothing of T-117 is open; T-131, T-132 and T-140 carry its follow-ups.
  Deviations: in the product, none; where the build or a live check showed the spec wrong, the Architect amended SPEC-104 first and
  the Verifier read the amendment before the code: D-4 (AC-18) → A6; AC-19's P4 failure → B9, B10; F-4 and F-5 → C9; F-6 → B11,
  B12; F-7 → C10, C11; the stricter rule's losses → the middle rule. Option (a) was built
  on its own tree for the measurement and not committed, as B6 and DEC-091 set. AC-32 runs under T-140, not here. B8's inbox entry
  is the next task's, by the spec.
- 2026-12-15, Orchestrator: by the orchestrating session's word, rebased onto `main` `53f0604` as `878a4e3` without waiting for
  T-140; SPEC-104 and `apps/graph` are unchanged from `4339e86`, which is not on `main`. OWNER.md and STATE.md conflicted and kept
  the other lines' lines. On the rebased tree the graph suite gave 2,171 passed, 3 skipped; `pnpm check` passed; the server's
  vitest 985 of 985, the web's 337 of 337. The web's Playwright run was not done: no server or web file changed. Stopping point:
  `main` moved to this records commit, not pushed.
