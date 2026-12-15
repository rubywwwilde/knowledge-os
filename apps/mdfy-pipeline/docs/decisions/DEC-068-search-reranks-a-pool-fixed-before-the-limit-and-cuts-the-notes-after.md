---
id: DEC-068
title: Search reranks the first 20 passages of the capped fused order before it cuts the notes to the limit, so a smaller limit gives the first notes of a larger answer
status: accepted
date: 2026-12-01
decided_by: architect
amended_by: DEC-094
---

## Context

[DEC-065](DEC-065-search-reranks-the-first-twenty-passages-and-drops-bare-value-cards.md), "Where the reranker cuts", placed the rerank step after the selection of [SPEC-063](../specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md): the first `limit` notes by fused score, each capped to `units_per_note`, then the first 20 of their units by fused score reranked. The lab that chose it asked every question at `limit` 50, where the cut never reaches the reranked passages, so the dependence on `limit` was not seen.

On the invented cloud stand (2026-12-01, the product session) the question "кто отвечает за поставку" puts the stand's contract note first at `limit` 8 (its passage has the highest `relevance`, 0.15) and leaves it out at `limit` 2, because the contract is not among the two notes of best fused score and the reranker never sees it. An agent that asks for a few notes gets a worse answer than the top of a longer one. The owner's word to start the fix (translated from Russian): "Yes, start T-086" (task [T-086](../../tasks/done/T-086-a-smaller-limit-gives-the-top-of-the-larger-answer.md)).

Criteria:
1. For the same index, query, filters, `versions` and `units_per_note`, and the same reranker scores, the answer at a smaller `limit` is the first notes of the answer at a larger one.
2. At most 20 documents per rerank call; SPEC-063's latency targets (AC-17) hold.
3. Recall on AC-16's sets (asked at `limit` 50) does not fall.
4. Without the reranker, or when it cannot run, nothing changes.
5. No change to the request, the answer's shape or the rerank call; the smallest change to `rank.py`.

## Options

- **A. A pool fixed before the limit, after the per-note cap (chosen).** Cap every note's units, sort them all by fused score, rerank the first 20, order the answer as the reranked passages then the rest, and only then keep the first `limit` notes by their first passage. Meets 1 by construction: nothing before the cut depends on `limit`. At `limit` 20 or more the answer is exactly today's (a reranked passage's note has its best unit at or above it, so it is among the first 20 notes), so recall at `limit` 50 and the web page (which asks 20) are unchanged; without the reranker the order is today's at every limit. Cost: a query with a small `limit` or `units_per_note` reranks up to 20 passages where it reranked 2 to 6, the same call DEC-065 measured (about 1.6 s median, $0.0016); a one-passage answer whose query matched 2 or more passages now makes a call.
- **B. A pool before the per-note cap too.** Rerank the first 20 units by fused score whatever their note. Also meets 1, but it changes which passages a note returns, depends on how many sibling passages a note has, and was measured only with the local bge pair (stand 0.848, below the 0.85 threshold by one question); never with Qwen. It stays DEC-065's open question for a larger question set.
- **C. A pool that grows with the limit (for example `limit` × `units_per_note`, at most 20).** Cheaper at small limits, but the candidates still depend on `limit`, so criterion 1 fails exactly where the defect was seen.
- **D. Keep the order and document that a smaller limit is not a prefix.** No code, but agents and the console that ask for a few notes keep missing the best answer; it fails criterion 1.

## Decision

Option A. The rerank step moves before the cut: the candidates are the first 20 passages of the capped fused order across all reached notes; the answer order is the candidates by `relevance` (ties in fused order), then the rest of the capped fused order; the first `limit` notes by their first passage in that order are returned, `rank` numbered over them. `not_needed` means fewer than 2 candidates. Equivalently, the answer at `limit` L is the previous answer at `limit` max(L, 20) cut to L notes, with `rank` renumbered. [SPEC-068](../specs/SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md) states the steps and their acceptance.

This amends DEC-065's "Where the reranker cuts" ("After the per-note cap, over the first 20 units of the answer by fused score across notes"): the 20 are now the first of the capped fused order over every reached note, before the `limit`. The rest of DEC-065 stands.

Amended 2026-12-15 by [DEC-094](DEC-094-search-reranks-before-the-per-note-cap-and-an-answer-says-when-the-index-was-still-being-built.md): the candidates are the first 20 of the fused order of every reached unit, before each note is cut to `units_per_note`.

`engines.reranker` is `not_needed` when the query has fewer than 2 candidates, whatever `limit` and the number of returned units. `QUERY_ANSWERED` gains `rerank_documents` (documents sent), `rerank_digest` (a SHA-256 of the candidates' IDs) and `rerank_score_digest` (a SHA-256 of their scores), each of the call made and `0` or `-` when none was, so a reader can tell from the log whether two answers reranked the same passages with the same scores and separate provider variance from a defect; the server's field classifier gains the three keys, since it drops a line with an unknown key whole.

## Consequences

- An agent may ask for few notes and trust that they are the top of a longer answer, given the same scores. With a cloud reranker or embedding the scores can vary between calls, so two calls can still differ; the log's digest and `relevance` show when they do.
- Small-limit queries cost one rerank call of up to 20 passages where they sent 2 to 6 or none: the same as a default query, and no query sends more than a default query does today.
- "Reranking changes neither which notes nor which units the answer holds" (SPEC-063, `docs/mcp-schema.md`) holds only at `limit` 20 or more; below it the reranker may bring in a note of lower fused score. The docs say so.
- A future cheaper pool for small limits (option C) would bring the defect back; it needs a new decision that weighs this one.
- Long-term upkeep: one fixed pool and one order, independent of the request's size, is simpler to reason about and to test than a selection that the reranker then reorders; the equivalence with the old answer at `limit` max(L, 20) gives the tests a fixed reference.

Corrected on 2026-12-01 after the first reading of SPEC-068 (2 blocking, 11 non-blocking): the cost line now compares with a default query, and the decision names `not_needed` by the candidates and the score digest.
