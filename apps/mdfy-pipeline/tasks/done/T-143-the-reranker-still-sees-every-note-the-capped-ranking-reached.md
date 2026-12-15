---
id: T-143
title: The reranker still sees every note the capped ranking reached, beside the units beyond the cap
status: done
roadmap: R-07
spec: SPEC-068
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Since T-128 the reranker's 20 candidates are the first 20 units of the fused order of every reached unit. On the months
stand that let units beyond the cap of stronger notes fill all 20 places, and M20's data-room table, its note's only unit,
was no longer reranked or sent to the answer, though the reranker scores it 4th of 22 when asked. Amendment 3's first fix
reserved places for each capped-window note's best unit, but that traded C6's term-sheet unit (19th of the fused order)
for two reserved units. After this task the reranker gets the fused order's first 20 as T-128 made them, plus, on top,
the best unit of each note the per-note-capped ranking reaches first that is not among them, at most 30 documents. So
M20's table is sent again, C6's and M1's term-sheet units still are, as are T-128's widest recall gains
([SPEC-068](../../docs/specs/SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md) Amendment 4, the product
session's decision of 2026-12-15).

## Acceptance criteria

Set by SPEC-068's Amendment 3, read anew by Amendment 4 (AC-12 (a), AC-27, AC-29 to AC-32), and by Amendment 4. Each
is ticked as Amendment 4 reads it. Amendment 4 replaced Amendment 3's step 7 but no criterion of Amendment 3: it gave
AC-27 and AC-29 to AC-32 new readings and kept AC-28 and AC-33, so none is closed as superseded. Option R's own run of
AC-31 (a) failed, and the rerun on Amendment 4's build is what these ticks rest on.

- [x] AC-27 · passed: the fixture sends 21 documents, the fused first 20 and L, `rerank_reserved=1`; it failed first on
  `c0d734e` because L's document was not in the request
- [x] AC-28 · passed: the new test sends the fused first 20 in order with `rerank_reserved=0`; the named tests pass
  unchanged
- [x] AC-29 · passed: every request equals the computed list, min(20, the fused order's units) plus the added units, at
  most 30; (c) at `units_per_note` 1 sends 25
- [x] AC-30 · passed: `rerank_reserved` is logged and relayed by the server; `McpSearch.test.ts` asserts the `relevance`
  text, "up to 30 passages" included; `tools/list` on the months stand says it, with input and output unchanged in shape
- [x] AC-31 · passed on Amendment 4's build: (a) M20's table 4 of 4, M1's f5 4 of 4, no fact of T-128's after record lost,
  option A's five gains 4 of 4 each; (b) X7, X9 and C-P1 at place 1 in 3 of 3 each (see Evidence)
- [x] AC-32 · passed: M20's table in the sent passages 3 of 3, M1's f5 3 of 3, M1 states both items 3 of 3; 10.3 required
  facts per ask in the answers against the line of 8.5
- [x] AC-33 · passed: the full run on the final tree (see Evidence); only the files of Amendments 3 and 4's scope changed
- [x] AC-34 · passed: failed first on Amendment 3's build (F at fused place 19 not sent, 20 documents); now 22 documents,
  `rerank_reserved=2`
- [x] AC-35 · passed: failed first on Amendment 3's build (20 documents sent); now 30, the 10 added units first in fused
  order, `rerank_reserved=10`
- [x] AC-36 · passed: C6's `ts_missing` carried in the first search and 4 of 4; every `rerank_documents` at most 30 (26
  at most) and equal to min(20, units) + `rerank_reserved`; 95th percentile of `rerank_ms` 4,610 ms, below the 5.0 s hedge,
  with little room (see Findings)

## Evidence

Code: the uncommitted tree on top of `c0d734e` (`rank.py` sha256 prefix `9ad1f6bb`; `rerank.py`'s comment changed after
the reviews). Specification: SPEC-068 Amendment 3, `ready` after three Opus Verifier readings, and Amendment 4, after one
Opus reading with no blocking finding. Reviews: Opus and Sonnet on Amendment 3's build (two rounds each, pass) and on
Amendment 4's build (two rounds each, pass; Opus killed all 21 mutants with assertions). The measurements are the
Verifiers' records and the planning session's, outside the repository. All data invented.

- AC-27 to AC-30, AC-34, AC-35: the tests named in the work log; each failed first as the amendment asked.
- AC-33: one run on the final tree, load average 7.2 at its start: `apps/search` `uv run --locked pytest` 865 passed,
  5 skipped; `pnpm check` exit 0; `pnpm test` exit 0 (lake 141, server 1,115, web 369, web end-to-end 94); `gm.py check`
  0 errors. `git diff --stat c0d734e`: 15 tracked files, plus the new `test_rank_reserved.py` and this task; no scenario,
  fixture, `record_rank_answers.py` or lock file changed.
- Option R (Amendment 3's step 7), on the months stand: M20's table sent 3 of 4, M1's f5 4 of 4, headline 106 of 112,
  AC-32 10.0 required facts per ask; AC-31 (a) failed because C6's `ts_missing` (term sheet f7, fused place 19) was
  displaced by reserved units from places 27 and 31, which an offline rebuild confirmed (USD 0.0000011). Rerank time:
  median 1,131 ms, 95th percentile 1,932 ms; mean cost per search USD 0.00164; mean `rerank_reserved` 2.1.
- AC-31 (a) on Amendment 4's build, 40 searches: all `index.complete`, `vectors=used`, `reranker=used`. Headline count
  107 of 112 (102 before Amendment 1, 106 after T-128 and under option R); M20's `q_mrr_2` gained. `rerank_documents` at
  most 26; mean `rerank_reserved` 1.95 (0 to 6).
- AC-32, 15 asks with the graph off: all complete; 14 answered, 1 `not_found` (C6's third ask). Required facts per ask:
  10.3 in the answers, 12.0 in the sent passages, of 12. M20's answers state the MRR 3 of 3 (option R: 2 of 3). No judge
  ran: the anchors settle the line.
- AC-31 (b), on a new throwaway copy of the model stand (embed and rerank each held to one provider, fallbacks off): 52
  notes and 336 units at the current cut before any search; X7, X9 and C-P1 at place 1 in each of 3 runs (T-128: 1);
  X8, the spare, also 1 in 3 of 3; `rerank_documents` 23 or 24. The copy no longer exists; the run's records and log
  marks are kept.
- AC-36: `rerank_ms` over the 40 searches: median 1,899 ms, 95th percentile 4,610 ms, maximum 6,021 ms; mean cost per
  search USD 0.00181 (option R 0.00164).
- The page: M20 asked once on `/search` in a real browser; console clean; the table was not sent (see Findings, 1 and 2).
- Spend: real charge USD 0.2787 of the 0.65 cap the product session raised from 0.58: option R's run 0.1059, Amendment 4's
  run 0.1193 (40 searches 0.0724, 15 asks 0.0367, the page and probes 0.0101), the model stand's copy 0.0314 (fill
  0.0038, 12 searches 0.0276), the page-miss check 0.0221. On top: the C6 rebuild USD 0.0000011 and the embedding check
  about 0.00004. No judge ran, so no list-price estimate.

### Findings

1. **M20's table is a candidate by a narrow margin.** It was a candidate in 10 of 10 API searches and asks between 20:53Z
   and 21:02Z, but in 7 of 12 in a later run between 21:12Z and 21:15Z by the stand's log (the page missed 3 of 6, the
   API 2 of 6), about 60%. AC-31 (a) passed 4 of 4, but at the later rate a 3-of-4 line would pass only about half the
   time. When it misses, the rule works as written: the table's note is then outside the capped window, so the rule does
   not add its unit. No amendment names this case; Findings 2 gives the cause.
2. **The cause is the query vector.** The months stand's models file pins no embedding provider, so OpenRouter picks the
   upstream per call. Vectors differ between upstreams (cosine down to 0.9976) and within PrimeIntellect and Nebius;
   pinned to DeepInfra, 5 of 5 vectors were byte-identical, so its one vector made the table a candidate every time (6 of 6). The candidate list of
   every miss reproduces only on Nebius vectors. It is not the page and not the rule. The product session gave the fix
   its own task.
3. **Rerank time at up to 30 documents.** Median 1.9 s, 95th percentile 4.6 s against the 5.0 s hedge; 2 of 40 searches
   went over 5 s, both hedged into a second request. Searches that sent 20 documents were slow too, so much of it is the
   provider's variance on that run; it could not be split from the added documents.
4. **C6's fact reaches the answer's passages but not its words.** `ts_missing` was in the sent passages in 4 of 4, but no
   answer stated it (two answered without it, one `not_found`). That is the answer's matter, not search's.

## Work log

### 2026-12-15 · Architect

Wrote SPEC-068 Amendment 3 from T-128's "Found by the measurement" and the planning session's corrected finding: M20's
table fell out of the candidate window, while neither its text nor the reranker is at fault. Compared five options on
T-128's records of M20 and M1; chose to reserve, among the 20 candidates, the best unit of each note in the capped
window, and fill the rest by the fused order. It is the only option the records show keeps both M20's table and M1's
section, it adds no constant, and the call keeps its 20 documents. The stand's saved searches hold only the returned
units, so no rule can be replayed over its real candidates at no spend; the failing-first test (AC-27) carries M20's
and M1's shapes instead. Spend asked for: charge typical USD 0.12, upper 0.58; the judge's estimate apart at list price,
0.17 typical, 0.68 upper. No code changed, no model called. `status: ready` stays on the specification; the amendment
waits for a Verifier's reading before any code, and its paid runs for the product session's approval.

### 2026-12-15 · Architect

Applied the Verifier's reading 1 of Amendment 3 (1 blocking, 10 notes) and the product session's answers. B1: AC-30
now checks the `search` tool's `relevance` description in a new `McpSearch.test.ts` assertion and in `tools/list` on the
stand. AC-1 and AC-9 no longer move; only AC-12 (a)'s wide keys at `units_per_note` 1 do, and AC-27 carries the changed
branch. M20 is read from the after call (18th of the capped window), M1's margin is a bound. AC-31 gains part (b): cross
X7 and X9 and chat C-P1 on the model stand's copy, 3 searches each, in place of the recall run; M20's and the four
controls' repeat searches now come from AC-32's asks, so the charge stays typical USD 0.12, upper 0.58, with a stop
between steps near 0.58; the judge apart, at most 0.68. DEC-094 stands, with a dated pointer line in the amendment and
no decision file touched. The narrow `units_per_note` 1 case is a known limit. Note 8 (set the header to `draft`) is the
Orchestrator's act and makes `gm.py check` flag this task, so it was left. No code changed, no model called.

### 2026-12-15 · Architect

Applied reading 2's B2: AC-31 (b) now makes a new throwaway copy of the model stand as T-128's AC-15 did (its copy was
removed), checks 52 notes and 336 units before searching, deletes it afterwards and keeps its server log; X8 is the
spare. The copy and the model stand's search cost are in the spend: typical USD 0.12, upper 0.579. The pass line reads
the recall driver's place at `limit` 8. The specification's header stays `ready`, as the reading agrees.

### 2026-12-15 · Implementer

Built SPEC-068 Amendment 3 (AC-27 to AC-30, AC-33's checks); nothing committed, no model called, no live stand.

- Change: `apps/search/src/kos_search/rank.py`, step 7 (reserved units, candidates in fused order) and the `rerank_reserved` key
  (counted as the reserved units outside the fused order's first 20, `0` when no call was made); `Search.ts` `searchFields`
  (`rerank_reserved` a counter); `McpSearch.ts` `relevance` description; `docs/mcp-schema.md`, `apps/search/docs/child-interface.md`
  and `apps/search/AGENTS.md`: the sentences the amendment names.
- Failing first, on the unchanged `rank.py` (`c0d734e`): the new `tests/test_rank_reserved.py` and the changed AC-12 (a) test and
  `test_review_fixes.py` gave 11 failed. AC-27's test passed its own preconditions (L's note has one unit, in the capped window,
  with 20 other units above it in the fused order; B is 4th or later of its note, in the fused first 20, not a reserved unit) and
  failed at "L's document is in the rerank request": the request held the fused first 20. The others failed on the missing
  `rerank_reserved` key or the digest of step 7's list. Server: with `Search.ts` and `McpSearch.ts` at `c0d734e`, the two new
  assertions failed (2 failed, 63 passed).
- After: `tests/test_rank_reserved.py` 8 passed; the changed `test_rank_limit.py` and `test_review_fixes.py` pass; whole suite
  `uv run --locked pytest -q` in `apps/search`: 861 passed, 5 skipped; server `Search.test.ts` and `McpSearch.test.ts`: 65
  passed; `pnpm check` exit 0 (no errors; Effect suggestions only); `gm.py check .`: 0 errors, 4 notes. Load average 8.8 at the start.
- Changed assertions of AC-12 (a)'s test (`test_rank_limit.py`): "same" is now decided by step 7's list
  (`expected_candidates`, from answers with no rerank job) equal to the capped first 20; the digest is asserted against step 7's
  list and `rerank_reserved` against its count of reserved units outside the fused first 20; `changed == set()` for both stands
  (the wide stand's `limit=20,per=1` and `limit=50,per=1` now give the recorded answer). AC-1's and AC-9's test did not move.
- Not run: `pnpm test` at the root (not asked of this build), AC-31 and AC-32 (live), `tools/list` on the stand.

Deviations: the `relevance` description says "the best passage of each note that leads the ranking" (the words of "What the
tool tells agents"), not "the capped ranking" (AC-30's shorter form); AC-29 (c) at `units_per_note` 3 asserts the request
against step 7's list and does not require a reserved unit outside the first 20, which its fixture does not produce; the
AC-27 fixture is the Verifier's model (5 notes of 5 sections and a lone note), not a new shape.

Fixes after the code review (Opus, low findings L1 to L7; `rank.py` unchanged, sha256 prefix 27484ea02f46d633):
- L1: `test_rerank_reserved_is_zero_when_no_rerank_call_is_made` (no rerank job, more than 20 units). The mutant that sets
  `rerank_reserved` before the call now fails it.
- L2: `test_a_note_reserves_its_best_unit_when_the_last_slot_rule_kept_another`, the one fixture with an `mdfy-v3-` fragment
  (`units_per_note` 1, 19 plain notes, the rule puts f2 in f1's place; the request must hold f1 and not f2, `rerank_reserved=0`).
  The mutant reserving `capped[cid][0]` now fails it.
- L4: AC-29 (c) reads each note's units at `units_per_note` 10 and asserts at least 2; the per=3 branch asserts each window
  note's best unit is a candidate; `check_request` asserts the prefix property on the (c), (d), (e) and AC-1 fixtures.
- L5: AC-27's `rerank_notes` is the distinct notes among the request's documents, not 6. L6: AC-12 (a)'s changed branch
  asserts "different digest or `beyond_cap` at least 1". Sonnet's nit: the "B is not reserved" comment points at its check.
- L3: the `relevance` sentence now reads "the best passage of each note among the first 20 passages once each note is cut to
  unitsPerNote, and the next passages by score whatever their place in their note", in `McpSearch.ts`, its test,
  `docs/mcp-schema.md`, `apps/search/AGENTS.md` and the spec's two places; the amendment has the "Changed after the code
  review (Opus, L3)" line in its open questions.
- L7: AC-1 test comment, the double parentheses in AGENTS.md, "minus the number of reserved units" in `child-interface.md`,
  T-143's Goal ("read and ready").
- Mutants run with the review's scratch plugin over the three covering files: `always_count` 1 failed (L1's test),
  `capped_first` 1 failed (L2's test), `optionA` 3, `every_note` 3, `count_all` 10.
- After: whole `apps/search` suite 863 passed, 5 skipped; server `Search.test.ts` and `McpSearch.test.ts` 65 passed;
  `pnpm check` exit 0; `gm.py check .` 0 errors.
Deviations: none beyond those above; the L3 wording is the coordinator's, and "(SPEC-068, Amendment 1)" in AGENTS.md now reads "Amendments 1 and 3".

### 2026-12-15 · Architect

Wrote SPEC-068 Amendment 4 on the product session's decision after Amendment 3's live check (AC-31 (a) failed on C6's
`ts_missing`, displaced from fused place 19 by two reserved units; proved offline at USD 0.0000011). The candidates are
now the fused first 20 plus each window note's best unit outside them, at most 10 added (`RERANK_MAX_DOCUMENTS` 30);
`rerank_reserved` counts the added units. Hedge and deadline stay. New criteria AC-34 (C6's shape, failing first on
Amendment 3's build), AC-35 (the cap) and AC-36 (the rerun). Rerun spend: typical USD 0.136, upper 0.470, inside the
0.474 left of 0.58, with little room; the Verifier stops between steps near 0.58. No code changed, no model called.
Stopping point: the amendment waits for one Verifier reading, then two reviewers on the diff.

Amendment 4 build (Implementer, 2026-12-15), on top of the Amendment 3 build (`rank.py` `27484ea0`):
- Change: `rerank.py` gains `RERANK_MAX_DOCUMENTS = 30`; `rank.py` step 7 is the fused first 20 whole plus the added units (each
  window note's best unit not among them, the first 10 in fused order), listed in fused order; `rerank_reserved` is the number
  of added units. Docs and the `relevance` text (`McpSearch.ts`, its test, `docs/mcp-schema.md`, `AGENTS.md` both sentences,
  `child-interface.md`) follow the spec's "What the tool tells agents".
- Failing first, on the Amendment 3 build: AC-34's test failed at "F's document is in the request" (20 documents sent, F at
  fused place 19 displaced); AC-35's test failed with 20 documents sent, not 30; AC-27 (20, not 21), AC-29 (c) at
  `units_per_note` 1 (20, not 25), AC-12 (a) wide `limit=20,per=1` and `test_providers.py` (20, not 23) failed as predicted.
  6 failed, 70 passed over the four covering files.
- Moved tests: AC-27 to 21 documents and `rerank_reserved=1`; AC-29 (c) at `units_per_note` 1 to 25; AC-12 (a)'s changed
  branch now holds the wide keys `limit=20,per=1` and `limit=50,per=1` (30 documents each); `test_providers.py`'s fused-window
  case to 23. The helper `expected_candidates` computes Amendment 4's list. L1, L2 and the other round-1 tests pass unchanged.
- Mutants (scratch plugin `mut4.py`, three covering files): back to option R 5 failed; no cap 1; cap of 20 many (5+);
  cap of 21 added 1 (11th unit) 1; added units ahead of the window 4; last 10 instead of first 10 1; `rerank_reserved` as the
  document count many (5+), +1 13, capped at 5 2.
- After: `apps/search` suite 865 passed, 5 skipped; server `Search.test.ts` and `McpSearch.test.ts` 65 passed; `pnpm check`
  exit 0; `gm.py check .` 0 errors. sha256 prefixes: `rank.py` 9ad1f6bbc16c904e, `rerank.py` 2ddeea49eb4d47fe.
- Spec text: the Verifier's notes 1 to 3 applied in Amendment 4 (the 23-document move stated as fact, the answer ask's upper
  basis, AC-35 run first on the Amendment 3 build), and the product session's cap of USD 0.65 recorded in its spend section.
Deviations: none. AC-34's fixture is 5 strong notes of 5 sections and 2 one-unit notes; AC-35's is 4 strong notes of 6
sections and 14 one-unit notes.

Fixes after the Amendment 4 reviews (Opus 1 to 7, Sonnet nits 1 and 2; `rank.py` logic unchanged): the `rerank.py` comment says a search's call; `McpSearch.test.ts` says Amendment 4 and asserts "up to 30 passages" (reverting the text to "up to 20" fails it); `AGENTS.md` cites Amendments 1, 3 and 4; `child-interface.md` says "fewer than the candidates"; AC-12 (a)'s changed branch asserts `len(chosen) == 20 + outside`; the last-slot docstring and the AC-1 test comment follow Amendment 4. After: `apps/search` suite 865 passed, 5 skipped; server files 65 passed; `pnpm check` exit 0; `gm.py check` 0 errors; `rerank.py` sha256 prefix changed (comment only). Deviations: none.

### 2026-12-15 · Orchestrator · checked; closed

- Amendment 4 stays: it keeps the fused first 20 whole and only adds, so M20's table is sent again (4 of 4 in AC-31 (a))
  and C6's, M1's and T-128's other gains hold. The criteria are ticked by the Orchestrator on the independent Verifiers'
  measurements, the reviewers' runs and the full run on the final tree. AC-12 (a), re-read by both amendments, has no box
  of its own; its test is among the moved tests of AC-33.
- Handed on: pinning the embedding provider, which makes the query vector and so the candidates the same from call to
  call (Findings 2), is its own task, set by the product session. The rerank time at up to 30 documents is watched by the
  volume run.
- Deviations:
  - Option R (Amendment 3's step 7) was built, reviewed and measured within this task, and replaced by Amendment 4 when
    AC-31 (a) failed on C6. Its criteria were read anew, not closed, so every tick is on Amendment 4's build.
  - AC-31 (a) and AC-32 on Amendment 4's build ran through the Verifier's own scripts with the runner's flow, not the
    frozen `sent_passages.py` alone; AC-31 (b) used the frozen recall driver.
  - The page missed M20's table on its first two asks (one per amendment), then 3 of 6; the API missed 2 of 6 in the same
    hour, with the same candidate list. Findings 1 and 2 explain it by the query vector, not the page.
  - After the second review round one comment in `test_rank_limit.py` (line 80, "every window note", the Opus reviewer's
    nit) was fixed. It changes no code, was confirmed by both closing-record reviews, and the full run includes it.
  - Spend: the product session raised the cap from USD 0.58 to 0.65 during the task; USD 0.2787 was charged.
