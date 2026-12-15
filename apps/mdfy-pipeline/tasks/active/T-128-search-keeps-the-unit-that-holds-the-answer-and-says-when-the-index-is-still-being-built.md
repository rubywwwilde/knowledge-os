---
id: T-128
title: Search keeps the unit that holds the answer, and says when the index is still being built
status: active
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

- [ ] AC-11
- [ ] AC-12
- [ ] AC-13
- [ ] AC-14
- [ ] AC-15
- [ ] AC-16
- [ ] AC-17
- [ ] AC-18
- [ ] AC-19
- [ ] AC-20
- [ ] AC-21
- [ ] AC-22
- [ ] AC-23
- [ ] AC-24
- [ ] AC-25
- [ ] AC-26

## Evidence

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

