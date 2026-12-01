---
id: T-086
title: A smaller limit gives the top of the larger answer
status: done
roadmap: R-07
spec: SPEC-068
created: 2026-12-01
updated: 2026-12-01
---

## Goal

A search with a smaller `limit` gives the first notes of the same search with a larger one. Today the search module cuts the notes to `limit` by the fused score before the reranker sees them (`apps/search/src/kos_search/rank.py`, the steps after step 5). So at `limit` 2 the note the reranker would put first can be missing: in the invented stand, "кто отвечает за поставку" ranks the contract first at `limit` 8 and leaves it out at `limit` 2. The reranker is to choose among the same candidate passages whatever the limit, and the notes are cut after it.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10

## Evidence

Verifier (Sonnet), 2026-12-01: an independent pass on the running app, with correlated logs. It used the cloud stand (invented data, Qwen through OpenRouter), the base stand with a stub reranker, and the unchanged code at `5d67fce` for the before-answers. Code state: the uncommitted working copy of `app/search-rank` on base `5d67fce`. Recorded scenario: [T-086](../../scenarios/T-086-a-smaller-limit-gives-the-top-of-the-larger-answer.md). Scripts, logs and answers are outside the repository, with the stand.

Verdict: **accepted**; all 10 criteria passed. The reported case: on `5d67fce` the contract note was first at limit 20 and missing at limit 2; on the build it is first at limits 2, 8 and 20 in all 6 answers. Recall at limit 50 is unchanged (stand 0.872, cross 0.806, chat 0.730, quoted 0.819). Latency at the default limit over 50 queries: median 2.8 s, p95 5.2 s, 0 answers lacking a part. Tests (auxiliary): search 171 passed; server 644, web 166 unit and 79 browser, lake 131 passed. Both fixtures regenerate byte for byte from `5d67fce`. A separate read-only checker (Sonnet) and the Orchestrator's recount matched the figures with their files.

## Work log

### 2026-12-01 · Orchestrator

Opened on the owner's word "Yes, start T-086" (2026-12-01, a structured question in the search session), after the product session observed the case above on the cloud stand with invented data. The reranker's relevance order among the reranked passages was checked and is as designed: relevance first, ties in the fused order. Only the cut before the reranker is the defect. Worktree `app/search-rank` from `main` at `5d67fce`. Commit only on the owner's word.

### 2026-12-01 · Implementer

Built SPEC-068 in the worktree `app/search-rank` at `5d67fce`, nothing committed. First wrote `apps/search/tests/record_rank_answers.py` and ran it on the unchanged `rank.py`: `tests/fixtures/rank_5d67fce.json` (14 invented notes), byte-identical over repeated runs and when regenerated against the old `rank.py` after the change. After the two reviews (no blocking findings) added a second stand of 26 notes, recorded the same way from the old code into `tests/fixtures/rank_wide_5d67fce.json`. Changed `apps/search/src/kos_search/rank.py`: steps 5 to 10 (capped fused order over every reached note, 20 candidates fixed before `limit`, one rerank call, notes cut after it, `rank` renumbered), the log keys `rerank_documents`, `rerank_digest`, `rerank_score_digest`, a call that returns fewer scores than candidates counted as `failed`, and the keys kept consistent when the rerank code raises. Files changed: `apps/search/src/kos_search/rank.py`; `apps/search/tests/record_rank_answers.py`, `tests/test_rank_limit.py`, `tests/fixtures/rank_5d67fce.json` and `tests/fixtures/rank_wide_5d67fce.json` (new); `apps/search/tests/test_review_fixes.py` (existing test: the counter `rerank_documents`, the digest forms and the three keys required in the log, which asserted the replaced log line); `apps/search/docs/child-interface.md`; `apps/search/AGENTS.md`; `apps/server/src/Search.ts` and `Search.test.ts` (the three keys in `searchFields`, one relay test); `apps/server/src/McpSearch.ts` (the `relevance` and `engines` description texts only); `docs/mcp-schema.md`. Run outputs are kept outside the repository, with the stand. Not run: AC-5 to AC-8 (cloud stand, the Verifier's). Deviations: `apps/search/AGENTS.md` changed (in the spec's scope, not in the launch list); the "smaller limit" sentence sits in the `relevance` description, not the tool-level one; the recorder takes an optional second output path and writes the wide record too; `not_needed` is worded "fewer than 2 candidate passages (after the per-note cap)", the spec's own wording being less exact.

### 2026-12-01 · Verifier

Accepted AC-1 to AC-10 live and by the tests, on the uncommitted change over `5d67fce`; the record is `scenarios/T-086-a-smaller-limit-gives-the-top-of-the-larger-answer.md`, the evidence is kept with the stands. Key facts: on `5d67fce` the contract note was left out at `limit` 2 and first at `limit` 20 in all three answers; on the build it is first at `limit` 2, 8 and 20, and the comparable pairs (2 with 8, 2 with 20) are prefixes. AC-6 (b) on the cloud stand had 8 of 41 comparable pairs (all pass); the rerun with the rerank job ordered to one upstream was made on the base stand (local embeddings), 38 of 41 comparable, all pass: a departure, since the cloud stand's models file is not the Verifier's to write, so the Orchestrator may judge AC-6 (b) again. AC-7 equals T-085's figures at `limit` 50. AC-8 median 2.8 s, p95 5.2 s, max 8.5 s at the default; `rerank_ms` median 1,213 against 1,176 at `limit` 2. AC-10: both records regenerated at `5d67fce` byte for byte; `STATE.md` is also modified in the diff. `pnpm build` of `apps/web` was run in the worktree (ignored output) to start the stands. All servers I started are stopped.

### 2026-12-01 · Orchestrator, after the live check

- SPEC-068 got two readings: the first found 2 blocking problems, the second found none. The build was reviewed by Opus and by Sonnet: 0 blocking findings in both rounds. Their notes were fixed with tests, chief among them a 26-note fixture that tests the main claim.
- Live: all 10 criteria accepted. On the unchanged code the contract note is first at limit 20 and missing at limit 2, so the defect reproduced. On the build it is first at limits 2, 8 and 20 in all 6 answers. AC-6 (b)'s one-provider rerun was made on the base stand; the Orchestrator accepts it (dated line in SPEC-068).
- Key-value check: 0 files in the stands' logs, the evidence or the working copy hold either key.
- Left as notes: the test `test_relevance_is_on_exactly_the_returned_candidates` also passes on the old code, so its name claims more than it proves; the other tests carry the proof. No test covers the rerank code raising after a request was sent. The tool text uses "candidate passages" without defining them.
- Remains: the owner's word on a commit.
- The Orchestrator recounted AC-6 (b) from the saved answers and the logged digests, comparing by note and passage. Cloud stand: 15 pairs with equal digests, 8 of them comparable, all 8 prefixes. One-provider rerun: 38 comparable, all 38 prefixes. This agrees with the Verifier. In AC-5's six build answers `rerank_documents` is 20 in five and 17 in one. The 17 is the limit-8 answer whose vectors timed out, so fewer passages were reached; the scenario's "each with 20" is slightly off there.

### 2026-12-01 · Orchestrator, the owner's decision on the commit

- To the structured question "Commit and push T-086 to main?", the owner answered "Yes, commit and push" (2026-12-01). Scope: this slice's files, committed on `main` and pushed to `origin`. All criteria are accepted, so the task moves to `tasks/done/`.

### 2026-12-01 · Orchestrator, after publication

- `9dc4dde` was pushed on the owner's word. CI failed (run 46700245878) in an older server test from T-081, "following the feed > sends a note when the pipeline writes it…". The test waited until the fake child held the note, then read `NOTE_SENT`, which the server logs only after the child's answer. A reviewer (Sonnet) found the same race in the holders test (`HOLDERS_SENT`). Both waits now also wait for the log lines. The change is test-only, reviewed with 0 blocking findings; `pnpm check` is clean and the 644 server tests pass. On the owner's words "Yes, commit and push", it went in a commit of its own.
