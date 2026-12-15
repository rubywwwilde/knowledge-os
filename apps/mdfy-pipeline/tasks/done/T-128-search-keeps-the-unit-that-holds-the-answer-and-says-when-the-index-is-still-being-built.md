---
id: T-128
title: Search keeps the unit that holds the answer, and says when the index is still being built
status: done
roadmap: R-07
spec: SPEC-068
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Search keeps at most 3 units of a note before the reranker sees them. That drops the passage that answers a question
when it is the fourth or later unit of its note, as M1's term sheet showed. This task changes the cap, measures search
and the answers before and after (M1 included), and makes search and its answers say when the index is still being built.

## Acceptance criteria

Set by SPEC-068's Amendments 1 and 2.

- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14
- [x] AC-15
- [x] AC-16
- [x] AC-17
- [x] AC-18
- [x] AC-19
- [x] AC-20
- [x] AC-21
- [x] AC-22
- [x] AC-23
- [x] AC-24
- [x] AC-25
- [x] AC-26

## Evidence

Code: `ac005f9` (built and checked as `dba4e3d` on `3661776`; rebased onto T-121's `bc85fa2`, which shares no file with it,
the T-128 diff byte-identical; after the rebase the server's search, relay and answer-tool tests pass, 136, and
`pnpm check` is clean). Reviews: Opus and Sonnet, each passing the whole change and again the one post-review fix.

- AC-11, AC-12: `apps/search/tests/test_rank_limit.py` (a passage beyond the cap reaches the reranker and leads its
  note; the recorded answers changed only where the spec says, (a) and (b)), with `test_providers.py` and
  `test_semantic.py` (the repeated-cards rule still guarded: the test fails when the rule is disabled). Live, on the
  months stand: M1's question on the page (`limit` 20, `unitsPerNote` 3), search op `755c4a3e…`: `rerank_notes` 7,
  `beyond_cap` 3, the term sheet's f5 1st of 21 and first of its note.
- AC-14: unit part `apps/search/tests/test_sent_passages.py` (6 tests): the sent set, the skips of `passages_of`,
  `--compare`, the exit codes. Stand part (Part C step 2, the planning session): `sent_passages.py` on the months stand,
  40 questions before and after, all 80 answers `complete` true. S = 34 (M1 among them), n = 34; the 6 outside S: M4,
  M11, M13, M19, M22, M23. Comparable 7 of 34 (M5, M7, M9, M24, C2, C11, C14); the other 27 not, as the query embedding
  varies between calls. 54 passages left and 54 came: 41 marked beyond the cap, 0 unknown, and 13 marked `present` by
  the script (returned before, not among the first 8 sent). 30 of the 40 after searches have `beyond_cap` above 0.
- AC-19: `apps/server/src/McpAnswer.test.ts`: `complete` on every `MCP_ANSWER_READ` path, equal to the returned
  `index.complete` where the child answers. Live, accepted with two deviations from the criterion's stand:
  - pending: on a throwaway copy of the months stand, MCP `answer` op `da736ff5…` returned `index` {pendingVectors 313,
    complete false} and its line said `complete=false`;
  - after: on that copy the reading after indexing came from the page's answer `23e8bf10…` (`channel=http`, the same
    `answerFor` path), which logged `complete=true`; the MCP tool's `true` came from the months stand with nothing
    pending, op `9e94b5b9…` (an answer that was itself rejected `wrong_language`, with `index.complete` true);
  - the copy ran on the stand's cloud providers, not on AC-18's stub stand with a local embedding.
  The tool's description holds the sentence on `index.complete` false.
- AC-20 and AC-26: one recorded run on `ac005f9`, 2026-12-15 from 12:18Z: `uv run --locked pytest` in `apps/search` 741
  passed, 5 skipped (load average 4.61 at its start); `pnpm check` exit 0 (load 5.01); `pnpm test` exit 0, lake 141,
  server 985, web 337 (load 12.83 at its end); `gm.py check` 0 errors. `git diff --stat 0c5ce62 ac005f9` outside the
  module's records: 30 files, the files of both amendments' scope plus T-121's two code files; the two code reviewers
  reported the scope and that AC-2's and AC-4's tests pass unchanged, AC-1/AC-9 and AC-3 changed only as the spec reads
  them, and the work log names each changed assertion. `QUERY_ANSWERED` carries `rerank_notes` and `beyond_cap`, relayed
  by the server (`Search.test.ts`, `test_review_fixes.py`). No lock file changed.
- AC-21: `apps/search/tests/test_graph_compare.py`, 9 new tests: `resultUnits`, `passages`, `passagesSent`, their `null`
  and `[]` cases, a bad body and an unread search.
- AC-22: `apps/search/tests/test_log_names_units.py`. Live: op `755c4a3e…` one `QUERY_UNITS` line of 21 entries in the
  page's order (21 of 21); op `036e518a…` (`limit` 50, `unitsPerNote` 10, 29 units) parts 1/2 (24) and 2/2 (5); over the
  stand's run, 84 `QUERY_ANSWERED`, each with its `QUERY_UNITS`, every entry well formed, `RELAY_DROPPED` 0.
- AC-23: `test_answer.py`, `test_answer_graph.py`, `test_answer_faults.py` (the job gate, `requests=0`). Live: op
  `784a23a7…`, `ANSWER_PASSAGES` the line right before `ANSWER_WRITTEN`, its 8 entries equal to the answer's `passages`
  n 1..8, `requests` 1.
- AC-24: `apps/server/src/Search.test.ts` pushes lines of the longest form the spec computes (24 and 14 entries of 136
  characters, with a 36-character operation ID; 3,418 and 2,038 characters by the spec's reading) through the real
  `pipelineStderr` and finds them whole, and drops and counts seven malformed forms; the mirror and the length bound in
  `test_review_fixes.py`; the entry form in `test_log_names_units.py`.
- AC-25: `apps/web/src/search.test.ts`: an `index` lacking a field, with `complete` a string, or null decodes, shows the
  answer and gives no line; a well-formed one gives the line.
- AC-18: the unit tests of `search.test.ts` and the end-to-end case. Live, answered form: on a throwaway copy of the
  months stand, with an invented 300-section note's vectors filling, the answered block's last line read "Indexing
  wasn't finished (0 notes, 238 passages waiting): this answer may miss something.", after every other line of the
  block, and after indexing it was gone (screenshots). Live, `no_passages` form: on a throwaway copy of the stub stand
  (stub answer and rerank and embed, the embedding calls held back by the stub's delay; by the planning session's
  report), a question sharing no word with any note: the page, op `bb212adc…`, showed under "Answer" alone "Indexing
  wasn't finished (0 notes, 4 passages waiting): the search may have missed what isn't indexed yet.", with the results'
  own line; after `VECTORS_FILLED`, op `202406bc…`, the heading with nothing under it and no results line. MCP `answer`
  filtered to the new note, op `402f01c9…`: `no_passages`, `index` {pendingNotes 0, pendingVectors 4, complete false}.
  No charge. The line's place before "Try again" is the unit tests' case for `rejected`.
- AC-13 (the planning session, months stand, MCP `search`, `unitsPerNote` 3): the section-4 unit is the term sheet's f5,
  the only unit holding "Liquidation preference". Before (`3661776`, `limit` 8, op `03582978…`): not returned,
  `index.complete` true. After (`ac005f9`): rank 1 in all four searches, `limit` 8 three times (ops `7092409e…`,
  `3f94157f…`, `8ad8c295…`; relevance 1, 0.9998, 1) and `limit` 20 once (op `4f3d44a1…`, relevance 1); the term sheet's
  first unit each time; `index.complete` true, `beyond_cap` 3, `rerank_notes` 7, `rerank_documents` 20 in each.
- AC-15 (Part C step 1, `check_search_recall.py --derive-limit 8` of `01d6b88`): on a throwaway copy of SPEC-063 AC-16's
  model stand, re-cut by cut 14 to 52 notes and 336 units, Enrich off, embed and rerank each held to one provider;
  before and after on the same index, 85 searches a side, every answer `complete` true, `engines.reranker` `used` in all
  85 after. MRR / @1 / @8 / @50 at `limit` 50, before → after: stand (23) 0.978/22/23/23 → 0.978/22/23/23; cross (18)
  0.806/14/15/15 → 0.972/17/18/18; chat (24) 0.793/18/20/21 → 0.855/19/22/23; quoted (18) 0.889/15/18/18 →
  0.931/16/18/18 (before's Q4, Q5, Q6 had no reranker, `timed_out` and `unavailable`; asked again with it, before is
  0.931/16/18/18). At the derived `limit` 8 no @8 falls (cross 15 → 18, chat 20 → 22). Lines: stand 0.978 ≥ 0.85 with no
  @8 miss, cross 0.972 ≥ 0.70, no MRR falls. Moved: X7, X8, X9 and C-P1 not found → 1, C-P8 not found → 2, quoted Q5 4 →
  1 (the missing reranker before); C-P9 39 → 38 is noise (re-asks reverse it). Asked again with full answers kept,
  comparable (every shared unit's score equal): X9, C-P8, Q6; not comparable: X7, X8, C-P1, C-P9, Q4, Q5 (shared-unit
  score differences up to 0.29). `rerank_notes` after, median/min: stand 9/6, cross 10/7, chat 7/4, quoted 11/3 (only
  quoted Q16 at 3); 60 of 85 after answers have `beyond_cap` above 0. The before code logs neither field.
- AC-16 (Part C step 4, `graph_compare.py` of `ac005f9`, two asks a side, each answer judged 3 times by j2, by
  majority): on the 10 questions of the product session's scope, the items carried went from 34 to 41 of 46 and the
  passing answers from 13 to 14 of 20; on the 5 whose carried facts changed (M1, M17, C6, C10, M20) 12 → 19 of 24 and 3
  → 5 of 10; on the 5 drawn at random (M16, C1, C5, M25, M10) 22 → 22 of 22 and 10 → 9 of 10 (the one loss, M25 after-b:
  the same 8 passages as after-a, which passes, and a different answer; its question expects an abstention, and only the
  runner's own judging marks it abstained, so 1 of 3 judgings passes it). M1 after passes in both asks, 3 of 3 judgings
  each, with the liquidation preference and the 10% option pool; f5 is passage 1 of 8 in both (before: not sent, and the
  liquidation preference carried in neither ask). Gains: M1's liquidation preference, C6's missing term (before
  `not_found` twice), C10's investment date, two of M17's items; one M17 item lost (2 → 1). The three judgings disagree
  on pass for 7 of 40 answers, so the pass differences are inside their scatter. No record has `vectorsPending`, and
  every record has `indexComplete` true with nothing pending (the planning session's report). C10 and M20 fail on both
  sides. Charge per run: before 0.0286 and 0.0279, after 0.0294 and 0.0292, USD 0.115 in all, inside Part C's share of
  USD 0.46 a run for n = 10, which counts the charge and the judge's estimate together (about 0.44 a run with all three
  judgings), and the approved plan's USD 0.50 for the step (relayed by message); the judge's estimate apart, below.
- AC-17 (the `QUERY_ANSWERED` lines of AC-15's runs, 85 a side): `rerank_documents` at most 20 on both; the local part
  (`elapsed_ms` − `embed_ms` − `rerank_ms`) median 9.0 → 10.0 ms; `elapsed_ms` median / p95 2,389 / 5,607 → 2,129 /
  3,661 ms; `rerank_ms` median / p95 1,111 / 2,032 → 1,102 / 1,524 ms; median cost a query 0.002047 → 0.002090 USD.
- Spend of the measurement (real charge, Part C's numbering): steps 1 to 3 USD 0.603 in all: AC-14's searches 0.199, of
  which 0.066 a duplicate run made by mistake and not approved; AC-13 0.0058; AC-15's copy 0.398, of which about 0.037
  for 18 re-asks to tell comparable questions; against Part C's typical 0.41 and upper 1.53 for these steps. Step 4 USD
  0.115. The second `no_passages` attempt's copy 0.0756. The judge, on the subscription, apart at list price (the
  owner's rule of 2026-12-15): USD 1.655, for two asks a side judged three times each, against Part C's 0.56 for one
  judging of each of 10 answers on both sides; no bound was set for the judge, whose estimate is reported apart.
- Found by the measurement:
  - Caused by this task's option A, and left to its own task: a note's unit that ranks low in the fused order can fall
    out of the reranker's 20 candidates when units beyond the cap of stronger notes fill them; SPEC-068 Amendment 1
    named the risk in its open question on the candidates' diversity, with option B as the fallback. M20: the data-room
    table unit that holds MRR $36 400 was sent before (4th) and is not after (18th of 22, below the 20 candidates);
    asked now, the reranker scores it 0.654, 4th of 22. No answer stated the figure on either side, so the answers do
    not show it. The product session decided on 2026-12-15 (relayed by the planning session) that it is its own task,
    after the language fix and the answer's details task, because those two change the answers this measurement compares
    and the fix needs its own measurement of the candidate window.
  - Not a defect: the runner's router and selection costs on the before side (router 0.020 and 0.040, selection 0.024)
    are above the log's real charge (0.0002 and 0.004) because four records held a timed-out router or selection call
    with no cost figure, booked at the per-answer cap of USD 0.02 (SPEC-106 Amendment 4's known effect); the runner
    reports the booked figure and counts such calls under `noFigure`, as that amendment says. The real charge is the
    log's.
- Spend of the live check: real charge about USD 0.044 (0.0071 on the months stand, 0.0372 on its copy, mostly Enrich of
  the invented notes); no judge. Records: the planning session's, outside the repository.

## Work log

### 2026-12-15 · Orchestrator · opened
- The product session's decision of 2026-12-15: the per-note cap is line 2's next task, after T-119's commit. The
  spec is an amendment to SPEC-068, read by a Verifier before any code. A before/after search-quality measurement covers
  M1. The task also decides how search and answers say the index is still being built. The paid measurement's estimate
  goes to the product session before any run; it falls outside the spend cap of T-119's measurement.
- An Architect (Opus) is drafting Amendment 1 and DEC-094.

### 2026-12-15 · Orchestrator · the spec is ready; the build starts
- Amendment 1 and DEC-094 drafted by the Architect (Opus): rerank before the per-note cap, the answer's line when the index
  was still being built, and the before/after measurement with its cost in two parts (the charge, and the judge's estimate
  apart).
- Read twice by a Verifier (Opus): 3 blocking points in the first reading (the reranker tests at `units_per_note` 1, the
  page's line for `no_passages`, M1's evidence), all fixed; `ready` at the second reading.
- M1's evidence (the planning session, one search, charge USD 0.0011): the term sheet's section 4 is 15th of 29 units by
  fused score, inside the reranker's 20, and the reranker put it first.
- Two Sonnet implementers started: the search child's ranking with its tests and docs; the two measurement tools.

### 2026-12-15 · Orchestrator · built by three Sonnet implementers
- Search child (`rank.py`): steps 5 to 10 of Amendment 1; `QUERY_ANSWERED` gains `rerank_notes` and `beyond_cap`;
  `child-interface.md` and the search `AGENTS.md` follow.
- Changed assertions, each a consequence the amendment states:
  - `test_rank_limit.py`, AC-1 and AC-9: the candidate list comes from the no-job answer at `limit` 50 and
    `units_per_note` 10, asserting no note holds more than 9 of the 20; the scores from the reranked answer at the same
    settings; 20 documents at `units_per_note` 3 and 1; `reranked` equals the answer's units only at 3.
  - `test_rank_limit.py`, AC-3's two tests: replaced by AC-12 (a), over both recorded fixtures, and AC-12 (b).
    AC-12 (a) finds the candidates changed only on the wide fixture's keys `limit=20,per=1` and `limit=50,per=1`;
    there it checks `beyond_cap` at least 1 and the digest; every other recorded key equals its record.
  - `test_providers.py`, "only the first twenty units": the rerank request now holds 20 documents, not 10, and the units
    carrying `relevance` are at most 20, not exactly 20.
  - `test_semantic.py`, "one linked entry": the rerank request now holds the note's 4 reached units, not 3.
  - `test_review_fixes.py`: the two counters added to the mirror of the server's forms.
- New tests: AC-11 (a sixth unit scored highest reaches the reranker and leads its note, `units_per_note` 3 and 1);
  `test_sent_passages.py` (6); the recall driver's `test_check_search_recall.py` (4).
- Measurement tools: `apps/search/scenarios/sent_passages.py` (new; it sends no token, as `graph_compare.py` sends none)
  and `check_search_recall.py --derive-limit`.
- Server and web: `searchFields` gains the two counters; the `answer` tool's description and `index.complete`
  annotation; `MCP_ANSWER_READ` carries `complete` on its four paths; the page's two lines and `no_passages` while the
  index is incomplete; `docs/mcp-schema.md`. No existing assertion changed. `pnpm check` clean; server 977, web 336,
  search e2e 19 passed.
- The pointer lines of "What Amendment 1 replaces" are written in SPEC-063, SPEC-068, SPEC-091, SPEC-106, DEC-065 and
  DEC-068.

### 2026-12-15 · Orchestrator · the review fixes and Amendment 2
- The Opus review of the build blocked on one test: the edited "one linked entry" test no longer guarded the
  repeated-cards rule. Fixed by a Sonnet implementer with an assertion that fails when the rule is disabled (proved with a
  throwaway mutation), with six smaller fixes: an unused value in `rank.py`, two tighter test checks, the
  `QUERY_ANSWERED` key list in `child-interface.md`, `complete` on a refusal path of `MCP_ANSWER_READ`, and
  `--derive-limit` refusing values outside 1 to 50. The Sonnet review passed.
- The product session asked for passage logging before the measurement: 25 of the 68 failure rows of T-119's measurement
  could not be placed. SPEC-068 Amendment 2 (the Architect, Opus): `QUERY_UNITS` and `ANSWER_PASSAGES` log the returned
  units and the given passages by ID only, on lines under the relay's 4,096 characters; the runner saves `resultUnits`,
  `passages` and `passagesSent`; the page reads a written answer's `index` leniently. Read twice by a Verifier (Opus):
  2 blocking points in the first reading (a 60-entry list would pass the relay's limit; two rules at the job gate),
  fixed; `ready` at the second.
- Built by two Sonnet implementers. Search child: `log_entry` and the `QUERY_UNITS` lines (`rank.py`); one
  `ANSWER_PASSAGES` call at the top of `written()`, which every path reaches, the job gate included (`answer.py`); the
  runner's `resultUnits`, `passages` and `passagesSent` (`graph_compare.py`). Server: `searchFields` takes `result_units`
  (1 to 24) and `sent_passages` (1 to 14) in the strict entry form, and `part`/`parts`; the longest lines pass the real
  relay whole. Web: a written answer's `index` is read apart, and an unreadable one is dropped.
- Within this task's own uncommitted tests: Amendment 1's build had asserted, in `search.test.ts`, that a partial `index`
  fails the whole decode; Amendment 2 reverses that, and the test now expects the answer to show. No assertion of the
  committed tests changed in Amendment 2. `test_graph_compare.py`'s stub gains `index` and `requests` in its replies, with
  defaults that leave the existing tests as they were.
- AC-22's long search patches `rank.ENGINE_DEPTH` to 200 in its test to return more than 60 units; no source changes.
- search 741 passed, 5 skipped; server 979; web 337; `pnpm check` clean. Pointer lines written in SPEC-063 and SPEC-091.
- `MCP_ANSWER_READ`'s `complete` on a refusal the child returns: the review fix of the first round made it the server's
  progress alone, which also changed the returned `index.complete` (it could say complete while 5 passages waited). Part B
  overrides only the paths that return no `index`; a child's refusal returns one. Reverted by the Orchestrator to the
  returned index's own value, and the test now expects `complete` false with 5 passages waiting.

### 2026-12-15 · Orchestrator · committed; live check
- Review notes kept here, not as evidence: two reviewers fed 24 awkward IDs (Cyrillic, 65 characters, empty, a
  newline, other content-ID forms) through `log_entry` and the server's form, all accepted (their reports).
- Live check by the planning session on a stand started from the tested tree: items 1, 2, 3, 5 and 6 pass; item 4 (the
  page's line) passes for the answered form and its removal, its `no_passages` form not reached. Evidence above.
- Committed as `dba4e3d`, rebased onto `bc85fa2` (T-121) as `ac005f9`, `main` moved to it; not pushed.
- Found in the live check, outside this task: a Russian question naming things in Latin («Кто CTO в Qadam AI?») is
  rejected `wrong_language` by SPEC-106's script rule, which takes the sentence's first capital for a name. Reported to the
  product session; its fix needs a SPEC-106 amendment and waits for its decision on the task.
- Stopping point: the measurement (AC-13 to AC-17) and the live `no_passages` form of AC-18 remain.

### 2026-12-15 · Orchestrator · measured; closed
- The planning session ran Part C on the product session's scope (option 3 for Part C step 4: the 5 questions whose
  carried facts changed and 5 drawn at random from the other 25 with a unit beyond the cap) and caught AC-18's
  `no_passages` form on the stub stand at no charge. It ran them as the Verifier; its result files were checked by a
  Sonnet verifier, and the facts it sent by message (M1's judgings and passages, `graphState`, the index state, M25's
  passages, the stub stand's operations, M20's rerank score) rest on its report. The records are the planning session's,
  outside the repository. The Verifier's report passes AC-13, AC-14, AC-15 and AC-17; the Orchestrator accepted AC-16
  and AC-18 on its figures, after two reviewers (Opus, Sonnet) checked this evidence against the sources.
- Every criterion is accepted with its evidence; the task moves to `done`.
- Deviations: AC-16 ran on 10 questions (the product session's option 3), not on all of S (34), with two asks a side
  each judged three times by majority (the approved plan, not one judging of one run), and in `--mode router`, not
  `--mode off`: `graphState` was off in all 40 records, so no graph facts were sent. AC-14's report marks a third kind
  of passage that came, `present` (13 of 54), beside beyond the cap and unknown. AC-15 ran on a copy of the model stand
  re-cut by cut 14 (52 notes, 336 units, against the 46 and 319 of T-085's figures), so its figures are not comparable
  with T-085's. AC-18's answered form was seen on a copy of the months stand on cloud providers, and its `no_passages`
  form on the stub stand with the stub's embedding, not the local `sentence-transformers` runtime the criterion names.
  AC-19 as recorded above.

