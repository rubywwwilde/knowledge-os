---
id: DEC-094
title: Search reranks the first 20 passages of the whole fused order before each note is cut to its passages, and an answer says when the index was still being built
status: accepted
date: 2026-12-15
decided_by: architect
---

## Context

[DEC-068](DEC-068-search-reranks-a-pool-fixed-before-the-limit-and-cuts-the-notes-after.md) made the reranker's 20
candidates the first 20 passages of the capped fused order: every reached note cut to `units_per_note` (default 3) first.
[DEC-065](DEC-065-search-reranks-the-first-twenty-passages-and-drops-bare-value-cards.md) left "rerank before the cap" open:
measured once with the local pair (stand MRR 0.848 against 0.862, @1 18 in both, one question below the 0.85 line; cross 0.907 against 0.741; chat 0.734
against 0.714; quoted 0.889 in both), never with Qwen.

M1 of the months stand's control set (invented data) asks for the liquidation preference and the option pool of a funding
round. The term sheet holds both in its section 4 (its unit f5). With vectors present, f5 is the fifth unit of its note by
fused score, so the cap of 3 drops it before the reranker sees it, and the answer names the preference as missing. A search
of 2026-12-15 with `unitsPerNote` 10 and `limit` 50 (the planning session's record, outside the repository) placed f5 15th
of the query's 29 reached units, and the reranker, given the first 20, put it first (`relevance` 0.9998). The note's
indexed text is the same at cut versions 13 and 14
([SPEC-106](../specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md),
Part R).

The same work found that 2 of a judged run's 40 questions were searched while one note had no vectors yet. Search and the
answer's tool both returned `index.complete` false; the web page's answer block and the `answer` tool's description said
nothing, and the answer's log line did not carry it.

The product session decided on 2026-12-15 that line 2's next task
([T-128](../../tasks/done/T-128-search-keeps-the-unit-that-holds-the-answer-and-says-when-the-index-is-still-being-built.md))
fixes the cap, measures search and answers before and after with M1, and decides how search and answers say that the index
is still being built.

Criteria:
1. A passage that answers the question is not dropped by the per-note cap before the reranker.
2. A smaller `limit` still gives the first notes of a larger answer (DEC-068).
3. No more documents per rerank call, no new provider call, no new constant to tune.
4. Without the reranker, answers do not change.
5. A person and an agent can tell an answer written while the index was incomplete, with the fields that exist.

## Options

**The cap.** Each option keeps 20 documents per rerank call, so cost (about USD 0.0016 a query) and the call's time
(median about 1.6 s) do not change.
- **A. Rerank before the cap (chosen).** The candidates are the first 20 units of the fused order of every reached unit; a
  note keeps its candidates by `relevance` first, then today's capped list, up to `units_per_note`. Meets 1 when the unit is
  among the query's first 20 by fused score, as M1's f5 is (15th); meets 2 (nothing before the cut depends on `limit`), 3 and 4 (without
  `relevance` each note keeps today's capped list). The only option measured: gains on cross and chat, and one question
  less on the stand set, just below its 0.85 line. Its risks: that stand line, and one long note filling the 20, so that
  fewer notes are reranked.
- **B. A higher cap for candidates only.** Meets 1 only when the unit is within the higher cap; a second constant that no
  measurement fixes.
- **C. Keep a unit over a vector or exact bar.** A threshold on levels that are min-max scaled per query; it moves with the
  fusion.
- **D. More candidates with the cap kept.** Does not meet 1: the cap still drops the unit; costs more per call.

**The index rule.**
- **One flag, said everywhere it is not said yet (chosen).** `index.complete` already exists on every search and answer. The
  web page's answer block gains one line (alone when the search found nothing), the `answer` tool's description one sentence, `MCP_ANSWER_READ` the key
  `complete`. Nothing is held back.
- A new field on the answer. Lost: it would repeat `index.complete`.
- Refusing or delaying an answer while indexing runs. Lost: indexing after a restart can take minutes, and a partial answer
  that says so is more useful than none.

## Decision

Option A. The candidates are the first 20 units of the fused order of every reached unit, before any per-note cap. With
`relevance`, a note keeps its candidates by `relevance`, then the units of today's capped list that are not candidates, up
to `units_per_note`; the answer order is the kept candidates by `relevance`, then the other kept units in capped fused order;
the first `limit` notes are returned. Without `relevance` the answer is today's. `RERANK_DEPTH` stays 20.
`QUERY_ANSWERED` gains `rerank_notes` (notes among the candidates) and `beyond_cap` (returned units outside their note's
capped list).

This amends DEC-068's Decision, "the candidates are the first 20 passages of the capped fused order across all reached
notes", and DEC-065's "Where the reranker cuts", "After the per-note cap, over the first 20 units of the answer by fused
score across notes", as DEC-068 restated it: the 20 are now the first of the fused order of every reached unit, before
any per-note cap. It answers DEC-065's open question on reranking before the cap. The rest of DEC-065 and DEC-068 stands.

The index rule: when `index.complete` is false, the web page's answer block says "Indexing wasn't finished (N notes, M
passages waiting): this answer may miss something.", before any "Try again" button, and, when the search found nothing
(`no_passages`), says alone under the block's heading "Indexing wasn't finished (N notes, M passages waiting): the search
may have missed what isn't indexed yet."; the `answer` tool's description tells the agent to say so with the answer;
and `MCP_ANSWER_READ` logs `complete`. Search's own surfaces already say it and do not change.

[SPEC-068 Amendment 1](../specs/SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-1-2026-12-15)
states the steps, the measurement and its cost formula, and the acceptance.

## Consequences

- With the reranker, answers can change at every `limit`, 20 and 50 included, wherever a note has more than `units_per_note`
  units among the query's first 20: the web page, the console, agents and the answer's passages. Where no note has, the
  answer is the same as before.
- SPEC-068's AC-3 records of reranked answers no longer describe the answer; the fixtures stay as history and the test is
  replaced. AC-2's record of answers without the reranker still holds.
- The candidates may come from fewer notes. `rerank_notes` shows it per query; if recall falls on that cause, the fallback
  is a per-note ceiling on candidates (option B) with a measured value, in a new decision.
- The measurement's figure has two parts, reported apart: the providers' charge, about USD 0.41 + 0.0052 × n (at most
  1.53 + 0.0160 × n), and the judge's estimate at list price, 0.0562 × n, which nobody is billed for because the judge runs
  on a subscription; n is the number of questions whose sent passages change, M1 included. It runs only after the product
  session approves it, and a rerun needs a new approval.
- A reused search's `index.complete` can read true for passages found while notes waited; the results' line above still says
  it.
- Long-term upkeep: one cut after the reranker instead of two cuts around it, and no new constant; the index rule reuses one
  existing flag on every surface instead of adding a field.

Corrected on 2026-12-15 after the first reading of SPEC-068 Amendment 1 (3 blocking, 13 non-blocking): f5's recorded place,
the stand line option A's one measurement missed by one question, the answer line's words and its `no_passages` case, and the
cost in two parts.

Corrected again on 2026-12-15 after the second reading: the `no_passages` case has its own words.

Extended on 2026-12-15 by SPEC-068 Amendment 2, before the measurement runs. The measurement must be able to say, for each
missed item, whether its unit was in the search's result and whether it was sent to the model. So the judged runner's record
keeps the search's units and the answer's passages by content ID and unit ID, and whether the model got them. Two new log lines
say the same for any search and answer: `QUERY_UNITS` (the first 60 returned units, at most 24 a line) and `ANSWER_PASSAGES` (at
most 14). Existing lines are unchanged. Every line stays under the relay's 4,096 characters, and a unit ID outside the server's
form is written as a short hash, so no line is dropped and no text is logged. The same amendment applies the index rule's
spirit to the page: a written answer whose `index` the page cannot read still shows, with no index line. This adds no option and
reverses no choice above, so it needs no decision of its own.

Corrected on 2026-12-15 after the first reading of Amendment 2: the lists moved off `QUERY_ANSWERED` and `ANSWER_WRITTEN` to
two lines of their own, within the relay's line budget.

Refined on 2026-12-15 by SPEC-068 Amendments 3 and 4 (task T-143): the candidates are still the fused order's first 20, and
each note with a unit among the first 20 of the per-note-capped ranking adds its best unit when it is not among them, at
most 10 units and 30 documents in all, so a
note's only unit is not crowded out by units beyond the cap of stronger notes and no unit of the first 20 is displaced. The
product session ruled that this refines the choice above and needs no decision of its own.
