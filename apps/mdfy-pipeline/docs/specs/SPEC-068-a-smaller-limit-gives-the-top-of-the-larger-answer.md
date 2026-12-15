---
id: SPEC-068
title: The reranker chooses among the same passages whatever the limit, so a smaller limit gives the first notes of a larger answer
roadmap: R-07
status: ready
created: 2026-12-01
updated: 2026-12-15
---

Amended 2026-12-15: [Amendment 1](#amendment-1-2026-12-15) reranks before the per-note cap, makes the web page's answer and the `answer` tool say when the index was still being built, and measures search and answers before and after, M1 included (task [T-128](../../tasks/active/T-128-search-keeps-the-unit-that-holds-the-answer-and-says-when-the-index-is-still-being-built.md), decision [DEC-094](../decisions/DEC-094-search-reranks-before-the-per-note-cap-and-an-answer-says-when-the-index-was-still-being-built.md)). It replaces steps 5 to 10, "The property"'s second consequence and AC-3 below; the rest stands.

Amended again 2026-12-15: [Amendment 2](#amendment-2-2026-12-15) makes the judged runner's record name the units each search returned and the passages each answer sent, writes the same on two new log lines by content ID and unit ID, and makes the web page show a written answer whose `index` it cannot read. It lifts two lines of Amendment 1's "Must not change" narrowly; the rest stands.

Task: [T-086](../../tasks/done/T-086-a-smaller-limit-gives-the-top-of-the-larger-answer.md). Decision: [DEC-068](../decisions/DEC-068-search-reranks-a-pool-fixed-before-the-limit-and-cuts-the-notes-after.md) (where the rerank step stands; amends DEC-065's "Where the reranker cuts"). Changes [SPEC-063](SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md) as listed under "What this replaces".

## Current state (checked in the code on 2026-12-01 at `5d67fce`)

`search()` in `apps/search/src/kos_search/rank.py` ranks notes by their best fused unit (step 5), keeps the first `limit` notes, caps each to `units_per_note`, sorts those units by fused score (step 6), sends the first `RERANK_DEPTH` (20, `rerank.py`) to the reranker and orders the answer as the reranked units by `relevance`, then the rest in fused order. `engines.reranker` is `not_needed` when that cut answer holds fewer than 2 units. So the passages the reranker sees depend on `limit`. On the invented cloud stand the question "кто отвечает за поставку" puts the stand's contract note first at `limit` 8 (its passage has `relevance` 0.15, the highest; most others near 0.00) and leaves it out at `limit` 2, because at `limit` 2 the contract is not among the two notes of best fused score. The order among reranked passages (relevance first, ties in fused order) is as designed and stays.

Who sees the change: the web page asks with `limit: 20` (SPEC-066, `apps/web/src/search.ts`), so its answers do not change (AC-3). The console sends the tool's default `limit` 8 (SPEC-066), so its default answers can change: T-084's console scenario may not replay word for word. An agent's call with `limit` below 20 changes the same way.

## What we build

The same request and answer shapes and the same events. Which notes a `limit` below 20 returns, their order, when `not_needed` holds, and three log keys change.

The steps after step 4 become:

5. **The capped fused order.** Every note that any engine reached, ranked by its best unit as today; each note's units taken in score order up to `units_per_note` (the per-note cap); all those units across all notes sorted by fused score from the highest, equal scores kept in the order of this step (the earlier note, then the earlier unit), as today's tie rules. A unit whose row, or whose note's row, the index does not hold is left out here, before anything is counted (today such a unit is dropped after the cut, so the answer can hold fewer notes than `limit`; now the next note fills its place). Nothing in this step depends on `limit`.
6. **The candidates.** The first `RERANK_DEPTH` (20) units of the capped fused order, or all of them when fewer. They do not depend on `limit`.
7. **`engines.reranker` and the call.** With fewer than 2 candidates the state is `not_needed`, whatever the job's state, and no call is made. With 2 or more candidates the state is the reranker's (`used`, `not_configured`, `loading`, `timed_out`, `unavailable`, `failed`, as SPEC-063 defines each), and when the job may be called all candidates go in one call, each document built as today. So the state depends on the candidates, never on `limit` or on how many units are returned: `limit` 1 with `units_per_note` 1 says `used` (or why not) when the query has 2 or more candidates, and carries `relevance` on its one unit when `used`.
8. **The answer order.** The candidates by `relevance` from the highest, equal values in capped fused order; then every other unit of the capped fused order, in that order. Without `relevance` (any state but `used`) the answer order is the capped fused order.
9. **The cut.** Notes in the order of their first unit in the answer order; the first `limit` notes are the answer, each with all its capped units. Units of notes not chosen are dropped, candidates included.
10. **`rank`.** The returned units, in answer order, numbered 1..N without a gap. `notes` follow their smallest `rank`, a note's units by `rank`, as today. `relevance` is on exactly the returned units that were candidates, so at `limit` below 20 a returned answer can hold fewer than min(20, N) units with `relevance`.

Every unit of the capped fused order is kept for step 8, so a note with no candidate can still fill the `limit`; the order is bounded by what the engines return (at most 50 documents each), so it holds at most about 150 units before the cap.

**The property.** For the same index, query, filters, `versions` and `units_per_note`, and the same reranker scores for the candidates, the answer at a smaller `limit` is the first notes of the answer at a larger one, each with the same units in the same relative order and the same `score` and `relevance`; their `rank` values are renumbered over the smaller answer and may be lower. Consequences, each assuming the index does not change during the query:

- **Without the reranker** (any state but `used`), the answer order is the capped fused order, whose notes come in today's step-5 order: every answer holds the notes, units, `score` and `rank` that `5d67fce` gives, at every `limit`. Only `engines.reranker` can differ: where `5d67fce` says `not_needed` because the cut answer held one unit, the new answer gives the reranker's state when the query has 2 or more candidates.
- **At `limit` 20 or more** the answer equals today's at the same scores, `engines` included: a candidate's note has its best unit at or above the candidate's place, so it is among the first 20 notes, and today's selection already held every candidate. The new answer at `limit` L is today's answer at `limit` max(L, 20) cut to its first L notes, with `rank` renumbered. AC-16's sets (asked at `limit` 50) and the web page (20) are therefore unchanged.
  - Replaced 2026-12-15 by [Amendment 1](#amendment-1-2026-12-15): with the reranker, answers can change at every `limit` where the candidates change.

**Cost and latency.** At most 20 documents per rerank call, as today at the default `limit` 8 with `units_per_note` 3. A query with a small `limit` or `units_per_note` (for example `limit` 2, or `limit` 1 with `units_per_note` 1) now sends up to 20 documents where it sent 2 to 6 or none, so it costs one rerank call of up to 20 documents (DEC-065 measured about $0.0016 a question) and takes the rerank time of 20 passages (median about 1.6 s with the hedge). No query sends more than a default query does today. SPEC-063's AC-17 targets were set for 20 documents and stand unchanged.

**Log.** `QUERY_ANSWERED` keeps `reranked`, the count of returned units carrying `relevance` (as before), and gains three keys, each about the rerank call this query made. A call is made when at least one request was sent (a `PROVIDER_CALL job=rerank purpose=query` line), whatever its outcome; when none was sent the keys are `0` and `-` (fewer than 2 candidates, no job, the job loading or in its cool-down, a key refused before sending, or the child's own rerank code raising before a request):

- `rerank_documents`: the count of documents sent; equal to the `documents` of that call's `PROVIDER_CALL job=rerank purpose=query` lines.
- `rerank_digest`: the SHA-256, 64 lowercase hex characters with no prefix, of the UTF-8 text made of one line `<content ID>:<unit ID>\n` per candidate, in candidate order.
- `rerank_score_digest`: the SHA-256, in the same form, of one line per candidate, in candidate order, holding its score as `relevance` gives it (clamped to 0..1, rounded to 6 digits) printed with exactly 6 decimals (`0.150000\n`); `-` when the call gave no scores (`timed_out`, `unavailable`, `failed`).

The digests hold no text, only identifiers and numbers, and let a reader see from the log alone whether two answers reranked the same passages with the same scores, which separates provider variance from a defect. Two answers are **comparable** when their `rerank_digest` are equal, their `rerank_score_digest` are equal and not `-`, and every unit both answers hold has the same `score`. The server drops a child's line with an unknown key whole (`searchFields` in `apps/server/src/Search.ts`), so the three keys are added to its classifier in the same change (`rerank_documents` as a counter; the two digests as 64 hex characters or `-`), and to the search tests' mirror of the server's forms (`apps/search/tests/test_review_fixes.py`).

**What the tool tells agents.** The MCP tool's descriptions (`apps/server/src/McpSearch.ts`) and `docs/mcp-schema.md` say: `relevance` is on the returned passages the reranker scored, which are among the first 20 passages of the whole ranking before the notes are cut to `limit`, so a short answer may have it on fewer passages; `engines.reranker` is `not_needed` when the query matched fewer than 2 passages in all (not when the answer holds fewer than 2); with `limit` below 20 the reranker may bring in a note of lower `score`; and asking a smaller `limit` gives the first notes of a larger answer when the scores are the same. Only the descriptions' text changes, not the schemas.

Replaced 2026-12-15 for `relevance` and `not_needed` by [Amendment 1](#amendment-1-2026-12-15), Part A, "What the tool tells agents".

**`relevance` on screen.** Unchanged here. The console and the web page print it with two decimals (SPEC-066), so most reranked passages read "0.00" while their order is real. A separate small change is recommended (Open questions).

### What this replaces in SPEC-063

The Orchestrator writes a dated pointer line to this specification beside each:

- Line 28, the glossary's **fused order** ("all the units the answer holds"): now the capped fused order of step 5 above, over every reached note.
- "Ranking", steps 5 and 6: now steps 5 to 10 above.
- Line 209, "With the reranker (the rerank job is ready, the answer holds at least 2 units …), the child sends the first 20 units of the fused order": now 2 or more candidates, and the candidates of step 6.
- "Reranking changes neither which notes nor which units the answer holds": true only at `limit` 20 or more.
- `not_needed` "fewer than 2 units": now fewer than 2 candidates.
- Line 282, the Log table's `QUERY_ANSWERED`: `reranked` is "returned units carrying `relevance`" (not "units scored"); add `rerank_documents`, `rerank_digest` and `rerank_score_digest`.
- AC-19, first bullet: "exactly min(20, the answer's units) units carry a `relevance`" becomes "the returned units that are candidates carry a `relevance`, at most 20"; "the one-unit answers say `not_needed`" becomes "answers with fewer than 2 candidates say `not_needed`" (the three `limit: 1, unitsPerNote: 1` questions say `used` when they matched 2 or more units). Second bullet: at `limit` 8 the reranked answer may hold notes the unreranked one does not; its comparison holds at `limit` 20 or more.

## Acceptance criteria

### AC-1 · A smaller limit gives the first notes of a larger answer, with a fixed reranker

- **Verified by:** the search module's test, on the stub provider with a fixed score per document text (the score depends on the text only), over an index of at least 12 invented notes built so that: the passage of highest score has a score no other passage has, is its note's best fused unit (so `units_per_note` 1 keeps it), is among the first 20 units of the capped fused order with both `units_per_note` 3 and 1, and belongs to a note whose best fused unit ranks third or lower among notes; and the capped fused order's first 20 units span more than 8 notes. One query asked at every `limit` from 1 to 8 with `units_per_note` 3, then with `units_per_note` 1.
- **Passes when:** for each pair of limits k < m, the answer at k has the first k notes of the answer at m by content ID in the same order, each with the same unit IDs in the same order and the same `score` and `relevance`; `rank` runs 1..N without a gap in each; the note of the highest-scored passage is first at every limit, 1 and 2 included; every rerank request recorded by the stub carries the same documents in the same order whatever the limit, at most 20; `engines.reranker` is `used` at every limit, `limit` 1 with `units_per_note` 1 included.
- **Trace:** `QUERY_ANSWERED reranker=used` with the same `rerank_documents`, `rerank_digest` and `rerank_score_digest` at every limit of one `units_per_note`.

### AC-2 · Without the reranker the answers are today's

- **Verified by:** the module's test: the index of AC-1 and its query with no rerank job, at limits 1 to 8 and 20, `units_per_note` 3 and 1; then with the stub answering 500. Expected answers are in `apps/search/tests/fixtures/rank_5d67fce.json`, written by `apps/search/tests/record_rank_answers.py`, which builds the index of AC-1 and AC-3 and asks the queries of AC-2 and AC-3 using only code that exists at `5d67fce` (the stub provider and the module's public `search`). The Implementer runs it at `5d67fce` before changing `rank.py`. The record is byte-stable: JSON with sorted keys, fixed indentation and a final newline, holding no temporary path, operation ID, timing or cost; the generator imports only modules present at `5d67fce`.
- **Passes when:** each answer's notes, units, `score` and `rank` equal the recorded ones, and `engines.words`, `exact` and `vectors` too; `engines.reranker` equals the record except where the record says `not_needed` and the query has 2 or more candidates, where it says `not_configured` (no job) or `unavailable` (500); the prefix property of AC-1 holds over the limits; no `relevance` appears.
- **Trace:** no job: `QUERY_ANSWERED reranker=not_configured reranked=0 rerank_documents=0 rerank_digest=- rerank_score_digest=-`. Stub at 500: the first query `reranker=unavailable` with `rerank_documents` equal to its `PROVIDER_CALL job=rerank`'s `documents`, a 64-hex `rerank_digest` and `rerank_score_digest=-`; later queries within the cool-down `reranker=unavailable rerank_documents=0 rerank_digest=- rerank_score_digest=-`, with no `PROVIDER_CALL`.

### AC-3 · At limit 20 or more the reranked answer is today's

Replaced 2026-12-15 by AC-12 of [Amendment 1](#amendment-1-2026-12-15).

- **Verified by:** the module's test, the index and stub scores of AC-1, `limit` 20 and 50 with `units_per_note` 3, against the records of AC-2's fixture made with the same stub scores.
- **Passes when:** each answer equals the recorded one, `engines`, `rank` and `relevance` included.

### AC-4 · Fewer than 2 candidates need no reranker; 2 or more do, whatever the limit

- **Verified by:** the module's test: an index whose only matching note has one unit; and one with two matching notes of one unit each, asked with `limit` 1, `units_per_note` 1, first with the stub ready, then with no rerank job.
- **Passes when:** the first answers `not_needed` with no rerank request at the stub and no `relevance`; the second answers `used` with one rerank request of 2 documents and `relevance` on its one unit, then `not_configured` with no `relevance`.
- **Trace:** `QUERY_ANSWERED reranker=not_needed rerank_documents=0 rerank_digest=-`; then `reranker=used rerank_documents=2 reranked=1`; then `reranker=not_configured rerank_documents=0`.

### AC-5 · On the cloud stand the small-limit answer is the top of the limit-20 answer

- **Verified by:** the Verifier, on the invented cloud stand of T-085, both jobs ready and nothing pending, through the MCP `search` tool, `unitsPerNote` 3. First, before the build, on `5d67fce`: "кто отвечает за поставку" at `limit` 20, asked three times; the first two notes of each answer and the stand's contract note's place are recorded. That answer cut to two notes is the expected `limit` 2 answer (the property). Then, on the build: the same question at `limit` 2, 8 and 20, each asked twice.
- **Passes when:** for every comparable pair ("Log") of the build's answers of different limits, the smaller answer's notes are the first notes of the larger, with the same units in the same order. If the contract is among the first two notes of all three `5d67fce` `limit` 20 answers, it is in every build `limit` 2 and `limit` 8 answer that is comparable with a build `limit` 20 answer; otherwise (in none or only some of the three, reported), every build `limit` 2 answer comparable with a build `limit` 20 answer holds that answer's first two notes, and the contract's place is reported beside the reason (its `relevance` against the two notes ahead of it). At least one comparable pair of `limit` 2 and `limit` 8, and one of `limit` 2 and `limit` 20, is required: when one is missing, the question is asked up to three more times at each limit; still missing, the Verifier reruns this criterion with each job ordered to one provider (`allow_fallbacks: false` in the stand's models file, as DEC-065's amendment measured) before judging; still missing is "not comparable", and this criterion is not accepted.
- **Trace:** `QUERY_ANSWERED reranker=used rerank_documents=20` (or fewer, if the stand has fewer candidates) for each answer, correlated by operation ID with `MCP_SEARCH_READ` and one or two `PROVIDER_CALL job=rerank purpose=query`, whose `upstream`s are reported.

### AC-6 · The prefix property holds over the stand's questions

- **Verified by:** the Verifier, through the MCP `search` tool. (a) Base stand, local bge-m3 embedding (query vectors do not vary between calls), the rerank job on the stub provider with fixed scores by text: every question of the `stand25` and `cross` sets (41) at `limit` 2 and 8, `unitsPerNote` 3. (b) Cloud stand, both jobs ready: the same questions at `limit` 2 and 8.
- **Passes when:** (a) for every question the `limit` 2 notes are the first two notes of the `limit` 8 answer with the same units in the same order, and both lines carry the same `rerank_digest` and `rerank_score_digest`. (b) Every question whose two answers are comparable ("Log") meets (a)'s condition; at least 10 of the 41 questions are comparable. When fewer are, the Verifier reruns (b) with each job ordered to one provider (`allow_fallbacks: false` in the stand's models file, as DEC-065's amendment measured) before judging; still fewer, part (b) is not accepted. The questions that are not comparable are counted, with which digest differed and the rerank `upstream`s of both answers; no threshold on them.
- **Trace:** `QUERY_ANSWERED` per question; `PROVIDER_CALL job=rerank` for the upstreams.

### AC-7 · Recall does not fall

- **Verified by:** SPEC-063's AC-16 procedure (the recall driver of T-085's scenario, `scenarios/check_search_recall.py`) on the cloud stand, the four sets at `limit` 50, `unitsPerNote` 3; then the same sets at `limit` 8, reported.
- **Passes when:** at `limit` 50 AC-16's pass lines hold as they stand (on the indexable stand subset an MRR of at least 0.85 and @8 missing at most one question more than V14; cross at least 0.70), and no set's MRR is more than 0.05 below T-085's figure (stand 0.872, cross 0.806, chat 0.730, quoted 0.819); every answer with 2 or more candidates says `used` for both engines, or is asked once more as in AC-16. The `limit` 8 MRR, @1 and @8 per set are reported beside them, with no threshold. (At `limit` 50 the answers equal today's at the same scores, so a fall is provider variance or a defect; the 0.05 margin is the one T-085 used for the same variance.)
- **Trace:** `QUERY_ANSWERED` for each question.

### AC-8 · Latency and cost stay within SPEC-063's targets

- **Verified by:** SPEC-063's AC-17 run of 50 queries with both jobs ready on the cloud stand, then 20 of them at `limit` 2.
- **Passes when:** the 50 meet AC-17's targets (median at most 4.0 s, 95th percentile at most 10.0 s, maximum at most 13.0 s, at most 3 lacking a job's part); every `rerank_documents` is at most 20; the median and 95th percentile of `rerank_ms`, and the cost per query, at `limit` 2 and at the default are reported side by side. A run that misses only through provider timeouts is rerun, as in T-085, and all runs are reported.
- **Trace:** `QUERY_ANSWERED`, `PROVIDER_CALL job=rerank`.

### AC-9 · The log says what was reranked and the server keeps the line

- **Verified by:** the module's tests of AC-1, AC-2 and AC-4 reading stderr; the module's test of the server's forms (`test_review_fixes.py`); the server's test of the relay of a `QUERY_ANSWERED` line with the three new keys; on the cloud stand, the server's log for AC-5's queries.
- **Passes when:** `QUERY_ANSWERED` carries `reranker`, `reranked`, `rerank_documents`, `rerank_digest` and `rerank_score_digest` as "Log" defines them, and every key it carried before; a digest recomputed by the test equals the logged one, taking the IDs from the candidate list (the first 20 units by `rank` of the same query's answer at `limit` 50 with no rerank job, which is the capped fused order) and the scores from those units' `relevance` in the same query's reranked answer at `limit` 50; the server relays the line with these fields; no query or unit text is logged.
- **Trace:** `QUERY_ANSWERED`, `PROVIDER_CALL job=rerank`.

### AC-10 · The tests and checks pass, and the record of today's answers is genuine

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the root, with the load average recorded beside the result; `git diff --stat`. The Verifier makes a separate working copy at `5d67fce`, copies in only `record_rank_answers.py`, runs it, and compares its output with the committed `rank_5d67fce.json`.
- **Passes when:** all pass; the regenerated record equals the committed one byte for byte; the existing rerank tests pass unchanged except where they asserted the replaced lines of SPEC-063 (named in the work log); `apps/search/pyproject.toml`, `apps/search/uv.lock` and the MCP tool's input and output schemas are unchanged in shape, the two description texts of `McpSearch.ts` named under "Scope of change" excepted; only the files of "Scope of change" changed.

## Scope of change

May change:
- `apps/search/src/kos_search/rank.py` (`search()` from step 5 on, and the three log keys);
- `apps/search/tests/`: new tests, `record_rank_answers.py`, `fixtures/rank_5d67fce.json`, invented text only; the counters and digest forms of `test_review_fixes.py`;
- `apps/server/src/Search.ts` (`searchFields`: the three keys) and its test;
- `apps/server/src/McpSearch.ts`: the text of the `relevance` description and of the `engines` description (`not_needed`), as "What the tool tells agents" says; not the schemas, the fields or their types; and any test that asserts those texts;
- docs that describe the order: `docs/mcp-schema.md` ("Searching the notes": the `rank`/`relevance` paragraph, "Reranking changes neither …", and `not_needed` in the `engines` paragraph), `apps/search/docs/child-interface.md` (the `not_needed` line and the order paragraph), `apps/search/AGENTS.md` (the rerank sentence of the paragraph on cloud jobs and the summary line at the top); the dated pointer lines in SPEC-063 and DEC-065, which the Orchestrator writes.

Must not change: the request and answer shapes of the MCP tool, the route and the child; the engines, fusion (steps 1 to 4), tie rules, `RERANK_DEPTH`, the rerank call's body, deadlines, hedges and job states; the cutting and index versions; anything in `apps/mdfy-pipeline/src`; the console and web page code.

Must keep working: SPEC-063's AC-7 (the same order after a rebuild), AC-19 as amended above, and SPEC-066's console and page (they read `rank` and `relevance` and are unchanged; the console's default answers at `limit` 8 can differ, as "Current state" says).

## Open questions

- [non-blocking] Showing `relevance`. Recommended as a separate small change against SPEC-066 (console and web page, their tests): print `relevance` with up to 3 significant digits and no trailing zeros (0.947, 0.15, 0.00312; exactly 0 as "0"), and say once on the page that it is the reranker's 0-to-1 judgement, compared only within one answer. Two decimals hide the order the reranker found when most passages score below 0.005. Not in this task.
- [non-blocking] Candidates beyond the per-note cap (DEC-065's "rerank before the cap", stand 0.848 with the local pair, never measured with Qwen) remain a question for a larger question set; this change keeps the cap before the reranker.
  Answered 2026-12-15 by [Amendment 1](#amendment-1-2026-12-15): option A, rerank before the cap.
- [non-blocking] A smaller pool for small limits, to save cost, would break the property again; DEC-068 records why the pool is fixed.
- Read on 2026-12-01 by a Verifier (Opus): 2 blocking, 11 non-blocking. Corrected the same day by the Architect: B1 (`engines.reranker` defined from the candidates in step 7, AC-2's equality and traces, the log keys defined per call made), B2 (the tool's two description texts and `docs/mcp-schema.md` in scope, AC-10 excepts them), N1 (AC-5's expectation from `limit` 20 on `5d67fce`), N2 (`rerank_score_digest`, comparable pairs only, minimums of 1 and 10), N3 (rows dropped before counting, the property stated for an unchanging index), N4 (digest serialization), N5 (SPEC-063 lines 28, 209, 282 and the doc lines named), N6 (the console's `limit` 8), N7 (AC-16's pass lines kept beside the 0.05 margin), N8 (AC-1's fixture conditions), N9 (DEC-068's cost wording), N10 (`test_review_fixes.py`), N11 (the record's file, generator and regeneration at `5d67fce`). None rejected. Status stays `draft` until the Verifier confirms the corrected lines.
- Second reading on 2026-12-01 set the status to `ready` with 5 non-blocking notes; applied the same day as wording by the Architect: R1 (AC-5's branches use comparable pairs, "all three"), R2 (comparable also needs an equal `score` on shared units, defined once under "Log"), R3 (a missed minimum is rerun with each job ordered to one provider before judging), R4 (AC-9's digest from the candidate list and `relevance`, not the stub's request), R5 ("the call made" is at least one request sent; the record is byte-stable).
- Corrected 2026-12-01 by the Orchestrator after the live check: the slice's scope includes the module's records (`docs/STATE.md`, the task, its scenario, and the dated pointer lines in SPEC-063 and DEC-065), which the methodology requires. AC-6 (b)'s rerun with the rerank job held to one provider was made on the base stand with local embeddings, since the cloud stand's query vectors also vary between calls. The Orchestrator accepts it as meeting the rule, because the property under test is the order the module builds, not the cloud's answers.

## Amendment 1 (2026-12-15)

Task: [T-128](../../tasks/active/T-128-search-keeps-the-unit-that-holds-the-answer-and-says-when-the-index-is-still-being-built.md). Decision: [DEC-094](../decisions/DEC-094-search-reranks-before-the-per-note-cap-and-an-answer-says-when-the-index-was-still-being-built.md) (amends [DEC-068](../decisions/DEC-068-search-reranks-a-pool-fixed-before-the-limit-and-cuts-the-notes-after.md) and DEC-065's "Where the reranker cuts"). The product session decided on 2026-12-15 that line 2's next task fixes search's per-note cap, measures search and answers before and after (M1 included), and decides how search and answers say that the index is still being built.

### Current state (read in the code at `0c5ce62`)

- **The cap comes before the reranker.** `search()` in `apps/search/src/kos_search/rank.py` (lines 243–265) keeps each reached note's units in fused order up to `units_per_note`, with one refinement of the last slot (close fused scores with the same literal level: the fragment's own vector settles it). Only then are the first `RERANK_DEPTH` (20, `rerank.py`) units of that capped order sent to the reranker (line 268). At the default `units_per_note` 3, a unit that is the fourth or later of its note by fused score reaches the reranker only when the last-slot rule swaps it into the third slot.
- **M1 shows the loss.** M1 of the months stand's control set asks, in Russian, for the liquidation preference and the option pool of an invented funding round. The round's term sheet holds the answer in its section 4 ("Liquidation preference. 1x, non-participating", and the option pool of 10%). With vectors present, a search after T-119's run returned the term sheet's units f3, f2 and f1 (ranks 1, 7 and 17) and not section 4's unit f5, which is the fourth or later unit of its note by fused score. The answer then gives the option pool and names the liquidation preference as missing. The note's indexed text is byte-identical at cut versions 13 and 14, so the cut is not the cause (SPEC-106, Part R). The planning session's search of 2026-12-15 on `0c5ce62` (MCP `search`, `limit` 50, `unitsPerNote` 10, nothing pending over 30 notes and 219 units; its record is outside the repository. The 219 count every unit row of today's index, including those of the Spanish note removed from the stand, whose rows stay in the index unlinked to any file; the 216 of SPEC-106 Part R are the units held and searchable. The stand did not grow) reached 29 units of 9 notes, no note more than 10, so its order by `score` is the whole fused order. f5 is 15th of the 29 (score 1.0000); the term sheet's f2 is 1st (2.7488) and its f1, f3 and f4 are 7th, 8th and 10th, so today's cap of 3 keeps f2, f1 and f3. The first 20 of that order were the reranker's 20 documents, and it put f5 first among them (`relevance` 0.9998, ahead of f3's 0.984).
- **The answer takes its passages from the search answer.** `passages_of` in `apps/search/src/kos_search/answer.py` takes the first `MAX_PASSAGES` (8) units by `rank`, skipping speech units when transcripts may not go; `budget` then sends at most `PASSAGE_BYTES` (6,000) per passage and `PASSAGES_BYTES` (16,000) in all. The MCP `answer` tool searches with `limit` 8 and `unitsPerNote` 3 by default; the web page's answer reuses the page's search (`limit` 20, `unitsPerNote` 3). So the answer can only cite a unit the search returned among its first 8 by `rank`.
- **What says the index is still being built, today.**
  - The child's search answer carries `index.pendingVectors`, and `engines.vectors` is `pending` when the query used vectors while some passages lack one (`rank.py` line 182).
  - The search route `POST /notes/search` and the MCP `search` tool return `index` with `notes`, `units`, `pendingNotes`, `pendingVectors` and `complete`; `complete` is true when the first reconciliation finished, no note waits and `pendingVectors` is 0 (`McpSearch.ts` line 344). The tool's description says that `index.complete` false means the results may be incomplete. `MCP_SEARCH_READ` logs `complete`.
  - The web page's results say "Indexing isn't finished (N notes, M passages waiting): results may be incomplete." above the notes, and its state line says "meaning used, still indexing (M passages to go)" (`apps/web/src/search.ts`, `incompleteLine` and `stateLine`; SPEC-066). The console says the same in its state line.
  - The route `POST /notes/answer` and the MCP `answer` tool return the same `index` beside the answer (`McpAnswer.ts` line 366); for a reused search the child returns that search's `index`. The tool's description does not mention it. `MCP_ANSWER_READ` does not log it.
  - The web page's answer block shows nothing about the index: `WrittenAnswer` in `search.ts` does not decode `index`, and `AnswerBlock` in `searchPage.tsx` has no line for it. A person reads the answer above the results, so an answer written while vectors were missing looks like any other.
  - The judged runner `apps/search/scenarios/graph_compare.py` already refuses to answer while the index is incomplete (SPEC-106 Amendment 3, Part R: exit code 8, `vectorsPending`).
- **The recall driver** `apps/mdfy-pipeline/scenarios/check_search_recall.py` asks every question at `limit` 50 and `unitsPerNote` 3 only, and marks a run partial only when its last answer said `index.complete` false.

### Part A · The reranker chooses among a note's units before the cap

**Options compared.** Each keeps `RERANK_DEPTH` 20, so each sends the same one rerank call of at most 20 documents per query as today: no change in cost (about USD 0.0016 a query, DEC-065; SPEC-063 measured USD 0.0036 to 0.0057 a call for 20 long passages) or in the call's time (median about 1.6 s with the hedge). They differ in which 20 go.

| Option | Which 20 the reranker sees | M1 | Cost of the choice |
|---|---|---|---|
| **A. Rerank before the cap (chosen)** | The first 20 units of the fused order of every reached unit, whatever its place in its note; the cap is applied after reranking | f5 is 15th of the query's 29 reached units by fused score, so it becomes a candidate; in the one recorded query the reranker put it first among the 20 (relevance 0.9998) | The 20 can come from fewer notes: one long note with many close units can fill them. Measured once, with the local pair (DEC-065): stand MRR 0.848 against 0.862 (@1 18 in both), which is one question below the 0.85 line AC-15 enforces; cross 0.907 against 0.741, chat 0.734 against 0.714, quoted 0.889 in both. Never measured with Qwen. No new constant |
| B. A higher cap for candidates only (for example 6 per note) | The first 20 of the fused order with at most 6 units per note | f5 reaches the reranker only when it is at most its note's sixth unit, which nobody has measured | A second cap to tune and explain beside `units_per_note`; no measurement of any value |
| C. Keep a unit beyond the cap when its vector or exact level clears a bar | Today's 20, plus or instead of units over the bar | Depends on f5's levels, which are min-max scaled per query | A threshold on scaled levels, fitted to four small sets; it moves when the fusion moves |
| D. More candidates (`RERANK_DEPTH` 40) with the cap kept | Today's capped order, 40 deep | Not fixed: the cap still drops f5 before the reranker | Twice the documents per call; more cost and time for no gain on M1 |

A is chosen. It is the only option with a measurement behind it, it adds no constant, and it removes an interaction (two cuts in a row) instead of adding one. Its main risk is the stand set: its one measurement fell one question below AC-15's 0.85 line there, with the local pair. Its second risk is fewer notes among the candidates; the log's new `rerank_notes` shows it on every query, and AC-15 bounds its effect on recall. If AC-15 fails on that cause, the fallback is B with a measured value, through a new amendment.

**What changes in the steps.** Steps 1 to 4 and the tie rules are unchanged. Steps 5 to 10 of "What we build" become:

5. **The fused order.** Every unit any engine reached, and the unit a note card counts for (step 4), whose row and whose note's row the index holds; all of them across the notes by fused score from the highest, equal scores in the order of the notes (by their best unit, as today), then of the units within a note (today's order). Nothing here depends on `limit` or `units_per_note`.
6. **Each note's capped list.** A note's units in today's order up to `units_per_note`, with today's last-slot rule, as `0c5ce62` computes it (`capped`). The **capped fused order** is every note's capped list across the notes, sorted as `0c5ce62` sorts it.
7. **The candidates.** The first `RERANK_DEPTH` (20) units of the fused order of step 5, or all of them when fewer. They depend on neither `limit` nor `units_per_note`.
8. **`engines.reranker` and the call.** As in step 7 of "What we build", over these candidates: fewer than 2 is `not_needed` with no call; 2 or more is the job's state, and all candidates go in one call, each document built as today.
9. **The units each note keeps (the cap, after the reranker).** With `relevance`: the note's candidates by `relevance` from the highest (equal values in fused order), then the units of its capped list that are not candidates, in that list's order; the note keeps the first `units_per_note` of these. Without `relevance` (any state but `used`): the note keeps its capped list, as today. With `relevance`, a note can keep both the unit the last-slot rule left out of its capped list (when it is a candidate) and the unit the rule put in its place; this is intended: the reranker's judgement then decides between them, and the rule only settles the fused order.
10. **The answer order, the cut and `rank`.** With `relevance`: the kept candidates by `relevance` from the highest (equal values in fused order), then every other kept unit in capped fused order. Without `relevance`: the capped fused order. Notes come in the order of their first unit in the answer order; the first `limit` notes are the answer, each with its kept units. `rank` numbers the returned units in answer order 1..N without a gap. `relevance` is on exactly the returned units that were candidates.

**Consequences, each for the same index, query, filters, `versions` and reranker scores.**

- **The prefix property holds as before.** Nothing before the cut depends on `limit`, so the answer at a smaller `limit` is the first notes of the answer at a larger one, with the same units, `score` and `relevance`. AC-1 keeps testing it.
- **Without the reranker nothing changes.** The answer order is the capped fused order, so every answer equals `0c5ce62`'s at every `limit` (AC-2's record holds). Only `engines.reranker` can differ: a query whose capped order has 1 unit but which reached 2 or more units now has 2 or more candidates, so it says the job's state instead of `not_needed` (AC-2 already allows this).
- **With the reranker, answers change only where the candidates change.** When the first 20 units of the fused order are the first 20 of the capped fused order (no note has more than `units_per_note` units among them, and the last-slot rule swapped none of them), the answer equals `0c5ce62`'s at every `limit`. Otherwise it can differ at every `limit`, 20 and 50 included: a note may return a unit beyond its first `units_per_note` by fused score, its units may come in another order, and another note may rise or fall. This replaces the second consequence of "The property" ("At `limit` 20 or more the answer equals today's").
- **Who sees it.**
  - The web page (`limit` 20, `unitsPerNote` 3): the notes, their passages and their order can change on any search where the reranker is used.
  - The console and agents (MCP `search`, default `limit` 8): the same. An agent's request and answer shapes do not change; a note still holds at most `unitsPerNote` passages.
  - The answer path: the MCP `answer` tool and the route (search at `limit` 8) and the web page's answer (the page's `limit` 20 search, reused) send the first 8 units by `rank`. These change when the first 8 change, and then the passage numbers `[n]` change with them. `answer.py` does not change.
- **`RERANK_DEPTH` and the call.** `RERANK_DEPTH` stays 20; every call sends at most 20 documents, as today; `rerank_digest` and `rerank_score_digest` keep their definitions over the candidates. A query that today sent fewer than 20 because its capped order was short can now send up to 20, never more than a default query sends today.
- **`relevance` on fewer passages.** A candidate cut by its note's cap is not returned, so an answer at `limit` 20 can hold fewer than 20 units with `relevance` even when the query had 20 candidates.
- **Local time.** The child reads the index rows of every reached unit instead of the capped ones: at most about 200 point reads (three engines of at most 50 documents each, plus note cards), against at most about 150 today. No new provider call is made. AC-17 bounds the added time.

**Log.** `QUERY_ANSWERED` gains two counters; every key it carried stays.

- `rerank_notes`: the number of distinct notes among the candidates of the call made; `0` when no call was made (the same rule as `rerank_documents`).
- `beyond_cap`: the number of returned units that are not in their note's capped list (step 6); `0` without `relevance`.

The server's classifier `searchFields` in `apps/server/src/Search.ts` gains both as counters in the same change (it drops a line with an unknown key whole), and so does the search tests' mirror of its forms (`apps/search/tests/test_review_fixes.py`).

**What the tool tells agents** (`apps/server/src/McpSearch.ts`, `docs/mcp-schema.md`; descriptions only, no schema change):
- `relevance`: the reranker scored the first 20 passages of the whole ranking, taken before each note is cut to `unitsPerNote` and before the notes are cut to `limit`; so an answer may carry it on fewer passages, and the reranker may bring in a note of lower `score` or a passage that is not among its note's best by `score`.
- `engines.reranker` `not_needed`: fewer than 2 candidate passages in the whole ranking (the words "after the per-note cap" go).
- "Reranking changes neither which notes nor which passages the answer holds at `limit` 20 or more" (`docs/mcp-schema.md`) goes: reranking can change both at any `limit`.

### Part B · Search and answers say when the index is still being built

**The rule.** One flag says it everywhere: `index.complete`, as SPEC-063 defines it (the first reconciliation finished, no note waits, `pendingVectors` is 0). Every place that shows search results or a written answer says so when it is false, in words that name what waits. Nothing is held back or waited for: results and answers are given as today. No new field is added to any answer.

**What each surface says.**

| Surface | Today | After this amendment |
|---|---|---|
| Search route `POST /notes/search`, MCP `search` | `index` with `complete`, `pendingNotes`, `pendingVectors`; `engines.vectors` `pending`; the description explains `index.complete` | Unchanged |
| Web page, results | "Indexing isn't finished (N notes, M passages waiting): results may be incomplete." and "meaning used, still indexing (M passages to go)" | Unchanged |
| Console | The same line in its state line | Unchanged |
| Answer route `POST /notes/answer`, MCP `answer` | `index` beside the answer; the description is silent | The tool's description gains one sentence: "index.complete false means notes or their meaning were still being indexed when the passages were found, so the answer may miss what they hold; say so with the answer." The `index.complete` annotation of `AnswerAnswer` says the same. No field changes |
| Web page, answer block | Nothing | The line below, under the answer |
| Server log | `MCP_SEARCH_READ` has `complete` | `MCP_ANSWER_READ` gains `complete` (`true` or `false`) on every path that writes the line: the `index.complete` the call returns; on a path that ends in a tool error and returns no `index` (`answer_not_configured`, a refused job, `daily_cap_reached`), the server's `progress.complete` at that moment |

**The web page's answer line.** When a written answer's `answer.state` is `answered`, `not_found`, `rejected` or `no_passages`, and its `index.complete` is false, the answer block shows one line. Its words are exact:

- `answered`, `not_found`, `rejected` (an answer was written, or refused after it was written):

  > Indexing wasn't finished (N notes, M passages waiting): this answer may miss something.

- `no_passages` (the search found nothing to write from, so no answer exists):

  > Indexing wasn't finished (N notes, M passages waiting): the search may have missed what isn't indexed yet.

- Every file given in `filters.fileIds` in the trash: the server answers `no_passages` without searching. The web page never meets this case, because it sends no `filters` (`requestOf` in `apps/web/src/search.ts`); it reaches only tool and route callers, who get `index` and no words. Were it ever shown, it would take the `no_passages` words.

N is `index.pendingNotes` and M is `index.pendingVectors` of the written answer, counted as the results' line counts them ("1 note", "2 notes"). M is the count when the passages were found (the search's own, also for a reused search); N is the server's count when the answer was written. The words therefore name no moment.

Where it stands:
- `answered`, `not_found`, `rejected`: after every other line of the block (the statements, `missing`, the state's words, the removal lines, the sources line "Written by a model from …") and before the "Try again" button when that button is shown (`rejected` with `wrong_language` or `no_statements`). The button stays the block's last element.
- `no_passages`: today `showsBlock` shows nothing under the block's heading for this state (`apps/web/src/search.ts`). With `index.complete` false the block shows this line alone under its heading; with `index.complete` true it shows nothing, as today. `no_passages` while the index is incomplete is the case where the line matters most: the search found nothing perhaps only because the notes are not indexed yet.
- Not shown for `refused`, `not_configured`, `search_not_ready`, `timed_out`, `unavailable` or `failed`: nothing was written from passages, and the results area or the retry line already speaks.

`WrittenAnswer` decodes `index` as an optional key, so a written answer without it shows no line.

**What an agent's tool output carries.** Unchanged in shape. `search` and `answer` both carry `index.complete`, `index.pendingNotes` and `index.pendingVectors`, and `engines.vectors` `pending` when the query used vectors while some passages had none. The `answer` tool's description now tells the agent to say so with the answer.

**A reused search.** The page's answer reuses the page's search; the child then returns that search's `index` (its `pendingVectors` when the passages were found), and the server combines it with its own `pendingNotes` and reconciliation at the time of the answer. So an answer written after notes stopped waiting can say `complete` true for passages found while they waited; the results' line above, read from the search itself, still says it. This edge stays; it is recorded under "Open questions of Amendment 1".

### Part C · The measurement

**Conditions, for every run below.** The months stand (the control set of 40 questions, invented data) for the answers and for M1's search; the model stand of SPEC-063's AC-16 (its four sets) for recall. Both jobs ready on the providers the stands' models files name, each job ordered to one provider with fallbacks off (`order: [X]`, `allow_fallbacks: false`). For rerank this keeps the scores of the same documents fixed between calls (SPEC-063's amendment measured it). For the embedding it is not measured: query vectors have varied between calls (T-086's AC-6), so a before/after difference can come from the embedding as well as from the change. Each comparison therefore reports, per question, whether the before and after answers are **comparable**: every unit both hold has the same `score` (the definition of "Log" above, restricted to `score`). Every answer says `index.complete` true; a run with any other answer is not reported. **Before** is `0c5ce62`'s code; **after** is the build. Both run on the same index, with no re-cut between them: the build changes no cut or index version, and the Verifier checks that the index's `cut_version`, notes and units are equal in both. Paid runs start only after the product session approves the figure below.

**1. Recall, no answer spend** (AC-15). `check_search_recall.py` on the model stand, the four sets of SPEC-063's AC-16 (`stand25`, `cross`, `chat`, `quoted`; 83 questions, about 85 searches with the re-asks AC-16 allows, as T-086 recorded), once before and once after, `limit` 50, `unitsPerNote` 3. The driver gains `--derive-limit 8`: from each `limit` 50 answer it also scores the `limit` 8 answer, which is its first 8 notes with `rank` renumbered (the prefix property), so no second call is made. The driver also records each answer's `index.complete` and marks the run partial when any answer said false.

**2. Which answers can change, no answer spend** (AC-14). A new script `apps/search/scenarios/sent_passages.py` (standard library only) asks `POST /notes/search` for each of the 40 control questions with the runner's request (`limit` 8, `unitsPerNote` 3) and writes, per question, the passages the answer would be sent: the first 8 units by `rank` after every skip rule of `passages_of` (a speech unit, and every unit of a note of kind `media`, are skipped when transcripts may not go; `--transcripts yes|no`, as the stand's answer job allows), as `contentId:unitId`, with `index.complete` and the operation ID. With `--compare BEFORE.jsonl` it lists the questions whose sent passages differ as a set from before's, each marked comparable or not (Part C's conditions). The **changed set** S is those questions plus M1; a question whose difference may come from the embedding stays in S (S may be larger than the change alone needs, never smaller).

**3. M1's search, no answer spend** (AC-13). M1's question through the MCP `search` tool: once on the before code at `limit` 8, and on the after code three times at `limit` 8 and once at `limit` 20.

**4. Judged answers on S** (AC-16). `apps/search/scenarios/graph_compare.py --mode off --only S`, once on the before code and once on the after code, each into its own `--out`; the after run names the before run with `--baseline`. The before run is needed: no judged graph-off run on prompt `a6` with every question complete exists (T-119's `a5` runs are not comparable with `a6`, SPEC-106 "Comparability").

**The cost formula (USD).** Every figure has two parts, reported apart (the owner's rule of 2026-12-15): the **charge**, which the providers bill for search and the answer, and the **judge's estimate** at list price, which nobody is billed for because the judge runs on a subscription.

Charge = s × (2 × 40 + 2 × 85 + 5) + 2 × n × (s + p)
Judge's estimate = 2 × n × j

- n: the questions in S, M1 included (1 to 40);
- s: one search, its query embedding and its rerank call of at most 20 documents: 0.0016 typical (DEC-065; T-081's AC-17 run measured 0.0013), at most 0.006 for 20 long passages (SPEC-063 measured USD 0.0036 to 0.0057 a rerank call);
- p: one graph-off answer with its meaning check: 0.0010 typical (T-118's full run: 0.080 for 80 answers, graph on and off, an older prompt); at most 0.002, since prompt `a6` can add one retry call;
- j: the judge of one answer, traps included, at list price: 0.0281 (T-118's full run: 2.244 for 80 answers);
- 2 × 40 + 2 × 85 + 5 = 255 searches: the changed-set searches before and after (40 each), recall before and after (about 85 each), and M1's five searches.

Charge, typical: 0.41 + 0.0052 × n. Charge, upper (s = 0.006, p = 0.002): 1.53 + 0.0160 × n. Judge's estimate: 0.0562 × n.

| n | Charge, typical | Charge, upper | Judge's estimate (list price) |
|---|---|---|---|
| 1 (M1 alone) | 0.41 | 1.55 | 0.06 |
| 10 | 0.46 | 1.69 | 0.56 |
| 20 | 0.51 | 1.85 | 1.12 |
| 40 (the whole set) | 0.62 | 2.17 | 2.25 |

Steps 1 to 3 are charge only (255 × s: 0.41 typical, 1.53 upper) and tell n before any judge runs. The runner's `--max-spend` counts the product's charge and the judge's estimate together, per run; each of the two runs of step 4 gets its own share, 1.5 × n × (0.002 + 0.0281) rounded up to the cent, and at least USD 0.25, so that with a small S one costly trap question cannot stop a run early (the runner stops when the sum spent plus its mean per question passes the share). The floor is part of the approved figure: with n of 5 or less it sets each run's share. The runner adds nothing for a call that has no cost figure (only the router's and the selection's calls are booked at their caps, and a graph-off run makes neither), so its spend line can read below the real charge; the charge reported is the providers' figure, and a call without one is counted and named. The figure covers one run of each step: a rerun (a run AC-15 or AC-16 does not report, or a repeat after a fix) needs a new approval.

### Acceptance criteria of Amendment 1

AC-2 and AC-4 stand unchanged. AC-1 and AC-9 stand with these readings, and their test changes with them (`apps/search/tests/test_rank_limit.py`, named in AC-20):
- **AC-1.** The fixture condition "among the first 20 units of the capped fused order" reads "of the fused order" (step 5 above). The candidates no longer depend on `units_per_note`, so "every rerank request … carries the same documents in the same order whatever the limit" holds across both `units_per_note` too. On AC-1's fixture (`record_rank_answers.build`: 14 notes of 3 reached units each) the call sends 20 documents at `units_per_note` 1, where it sent 14 at `0c5ce62`, and the same 20 as at `units_per_note` 3. The note of the highest-scored passage is still first at every limit and both `units_per_note`.
- **AC-9.** The candidate list from which the test recomputes the digests is the first 20 units by `rank` of the same query's answer at `limit` 50 with no rerank job and `units_per_note` 10; the scores are the `relevance` of those units in the same query's reranked answer at `limit` 50 and `units_per_note` 10. Both are exact when no note holds more than 9 of those 20 units (then no note's cap, nor its last-slot rule, touches them, and every candidate is returned); the test asserts that condition.

AC-3 is replaced by AC-12. AC-5 to AC-8 are not repeated: they measured the property and its cost, which this amendment does not change in kind; AC-15 and AC-17 measure what changes. AC-10 is replaced by AC-20 for this change.

### AC-11 · A passage beyond the per-note cap reaches the reranker and can lead its note

- **Verified by:** the search module's test, on the stub provider with a fixed score per document text, over an invented index in which one note has at least 5 units reached by the query, the unit with the highest stub score being its fourth or later by fused score and among the first 20 units of the fused order; asked at `limit` 1, 8 and 20, `units_per_note` 3 and 1.
- **Passes when:** that unit is the first unit of its note and holds `rank` 1 at every limit and both `units_per_note`; its note holds at most `units_per_note` units; the stub's rerank request holds that unit's document and at most 20 documents, the same at every limit and both `units_per_note`; the answer at `limit` 1 and 8 is the first notes of the answer at `limit` 20; `relevance` is on exactly the returned units that were candidates.
- **Trace:** `QUERY_ANSWERED reranker=used rerank_documents=N` (N at most 20) with `beyond_cap` at least 1 and `rerank_notes` equal to the distinct notes among the request's documents.

### AC-12 · The reranked answer changes only where the candidates change

- **Verified by:** the module's test: (a) the records of AC-3 (`stub_scores` in `rank_5d67fce.json` and `rank_wide_5d67fce.json`), each recorded key asked again on its index with the same stub scores; (b) an invented index of at most 6 notes, each with at most 3 units the query reaches, with stub scores chosen so that the expected answer, written by hand in the test, differs from the fused order; asked at `limit` 2, 8 and 20 with `units_per_note` 3.
- **Passes when:** (a) every recorded key whose first 20 units are the same in the fused order and in the capped fused order (the test decides it from the index it built and names the keys) gives the recorded answer, `engines`, `rank` and `relevance` included; every other key gives an answer with `beyond_cap` or a different candidate list in its `rerank_digest`, and the work log names these keys; the two fixture files and `record_rank_answers.py` are unchanged byte for byte. (b) The answers equal the hand-written one, `relevance` included.
- **Trace:** `QUERY_ANSWERED` with `beyond_cap=0` in (b).

### AC-13 · M1's search returns the term sheet's section 4 among the first 8 passages

- **Verified by:** the Verifier, on the months stand under Part C's conditions: M1's question through the MCP `search` tool on the before code once at `limit` 8, and on the after code three times at `limit` 8 and once at `limit` 20, `unitsPerNote` 3, five searches in all, apart from AC-14's (Part C step 3). The section-4 unit is the term sheet's unit whose text holds "Liquidation preference", identified from the index.
- **Passes when:** before, the unit is not returned (as recorded at T-119); after, in each of the four answers it is among the first 8 units by `rank`, so it is among the passages sent to an answer; every answer says `index.complete` true. Reported, with no threshold: its `rank` and `relevance` in each answer, and whether it is the term sheet's first unit (the cloud reranker's scores vary between calls, so its first place in the recorded query is not required).
- **Trace:** `QUERY_ANSWERED reranker=used beyond_cap=N` (N at least 1) and `rerank_notes`, correlated by operation ID with `MCP_SEARCH_READ complete=true`.

The criterion rests on f5's recorded place: 15th of 29 in the fused order of every reached unit ("Current state"). Had it been 21st or lower, option A would not have reached it, and M1 would have been a report here rather than a pass line.

### AC-14 · The questions whose sent passages change are found from search alone

- **Verified by:** `sent_passages.py` on the months stand, the 40 control questions, before and after, then `--compare`; its unit test with a fake server (two answers per question, one with a speech unit and one with a unit of a `media` note among the first 8, `--transcripts no`).
- **Passes when:** the unit test's lists skip the speech unit and the `media` note's unit as `passages_of` does, and `--compare` lists exactly the questions whose sets differ; on the stand, every answer says `index.complete` true, and the report gives S (with M1 added when absent), n, whether each question's two answers are comparable, and for each question in S the passages that left and came. A passage that came is marked **beyond the cap** when its note was returned before and the unit was not among that note's units before; **unknown** when its note was not returned before. The after search's `beyond_cap` count is reported beside the marks. No answer is asked.
- **Trace:** one `MCP_SEARCH_READ` or route search per question, with `QUERY_ANSWERED`.

### AC-15 · Recall does not fall, and the candidates' notes are reported

- **Verified by:** Part C step 1, before and after, with `--derive-limit 8`.
- **Passes when:** at `limit` 50 after: on the indexable stand subset the MRR is at least 0.85 and @8 misses at most one question more than V14 on that subset, and `cross` is at least 0.70 (SPEC-063 AC-16's lines); no set's MRR is more than 0.05 below its before figure (T-085's margin: the embedding's variance between calls is not removed by holding it to one provider), and no set's @8 is lower by more than one question; at the derived `limit` 8, no set's @8 is lower than before by more than one question. Every answer says `index.complete` true and `engines.reranker` `used` (or `not_needed`). Reported, with no threshold: MRR, @1, @8 and @50 per set before and after, at both limits; the questions whose place changed, each marked comparable or not; per set the median and the minimum of `rerank_notes` before and after, and the questions with `rerank_notes` of 3 or fewer after; the count of answers with `beyond_cap` above 0.
- **Trace:** `QUERY_ANSWERED` per question.

### AC-16 · The judged answers on the changed questions are not worse, and M1 is answered whole

- **Verified by:** Part C step 4: `graph_compare.py --mode off --only S`, before and after, prompt `a6`, check `c2`, the same judge.
- **Passes when:** M1 after passes the judge with both items, the liquidation preference (1x, non-participating) and the option pool (10%), and its sent passages hold the section-4 unit; across S, after's pass count is at least before's minus one, and after's mean recall is at least before's minus 0.05; no record has `vectorsPending`. Every question that passes before and fails after is reported with its cause read from the records (a passage lost from the sent set, or the same passages and a different answer). The spend of each run is reported in two parts, the charge and the judge's estimate at list price, against the approved figures.
- **Trace:** `ANSWER_WRITTEN` per answer, correlated with its search's `QUERY_ANSWERED`.

### AC-17 · Cost and latency stay as they are

- **Verified by:** the `QUERY_ANSWERED` lines of AC-15's before and after runs.
- **Passes when:** every `rerank_documents` is at most 20; the median of the local part of each query (`elapsed_ms` − `embed_ms` − `rerank_ms`) after is at most 20 ms above before's; the median `elapsed_ms` after is at most 4.0 s and its 95th percentile at most 10.0 s (SPEC-063 AC-17's targets). Reported beside them: the median and 95th percentile of `elapsed_ms` and `rerank_ms`, and the median `cost` per query (a charge), before and after.
- **Trace:** `QUERY_ANSWERED`, `PROVIDER_CALL job=rerank`.

### AC-18 · The web page's answer says when the index was still being built

- **Verified by:** the web unit tests of the words, of `WrittenAnswer` (with and without `index`) and of the block's lines per state; in Chrome on a stand whose answer and rerank jobs are on the stub provider and whose embed job runs on the local `sentence-transformers` runtime (no charge, no judge), right after a folder of many invented files is placed, so that `index.complete` is false for a while: a question ending with `?` while pending, a question that finds nothing while pending (`no_passages`), and both again after `VECTORS_FILLED` brings pending to 0.
- **Passes when:** while pending, the answered question's block shows "Indexing wasn't finished (N notes, M passages waiting): this answer may miss something." with N and M equal to the written answer's `index.pendingNotes` and `index.pendingVectors`, after every other line of the block, and the results' own line is shown as before; the question that finds nothing shows the block's heading and, alone, "Indexing wasn't finished (N notes, M passages waiting): the search may have missed what isn't indexed yet."; after, the line is absent and the `no_passages` block shows nothing under its heading, as today. Unit tests: the first words are shown for `answered`, `not_found` and `rejected`, the `no_passages` words for `no_passages`, and never for `refused`, `not_configured`, `search_not_ready`, `timed_out`, `unavailable` or `failed`; for `rejected` with `wrong_language` the line comes before the "Try again" button, which stays last; a written answer without `index` decodes and shows no line.
- **Trace:** `MCP_ANSWER_READ channel=http complete=false`, then `complete=true`.

### AC-19 · The answer tool and the log say it to agents

- **Verified by:** the server's tests of `McpAnswer.ts` for every path that writes `MCP_ANSWER_READ` (written, trashed, refused, search not ready); `tools/list` on a running stand; on the stand of AC-18, the MCP `answer` tool while pending and after.
- **Passes when:** the `answer` tool's description holds the sentence of Part B and the `index.complete` annotation says the answer may miss what is not indexed; the tool's input and output schemas are unchanged in shape; every `MCP_ANSWER_READ` carries `complete`: the `index.complete` the call returned, or, on a path that ends in a tool error with no `index`, the server's `progress.complete` at that moment; on the stand the tool returns `index.complete` false with the counts while pending and true after, and the log lines agree. No line holds the question or a passage.
- **Trace:** `MCP_ANSWER_READ complete=false`, then `complete=true`.

### AC-20 · The tests and checks pass, and only the scope changed

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the root, with the load average recorded beside the result; `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`; `git diff --stat` against `0c5ce62`.
- **Passes when:** all pass; AC-2 and AC-4's tests pass unchanged; AC-1 and AC-9's test in `test_rank_limit.py` changes only as "Acceptance criteria of Amendment 1" reads them (the candidate list from the answers at `units_per_note` 10, 20 documents at `units_per_note` 1) and passes; AC-3's tests are replaced by AC-12's; the work log names each changed assertion; `QUERY_ANSWERED` carries `rerank_notes` and `beyond_cap` and the server relays a line with both (its test); `apps/search/pyproject.toml`, `apps/search/uv.lock`, `pnpm-lock.yaml`, the request and answer shapes of the tools, the routes and the child are unchanged; only the files of "Scope of change of Amendment 1" changed.

### Scope of change of Amendment 1

May change:
- `apps/search/src/kos_search/rank.py`: `search()` from step 5 on, and the two log keys;
- `apps/search/tests/`: new tests, invented text only; `test_rank_limit.py` (AC-1 and AC-9's test read as above; AC-3's two tests replaced by AC-12's); the counters of `test_review_fixes.py`; `test_providers.py` (its case "only the first twenty units" expects 20 documents, not 10, as candidates are now taken before the cap); `test_semantic.py` (its case "one linked entry" expects 4 documents, not 3, for the same reason);
- `apps/search/scenarios/sent_passages.py` (new) and its test;
- `apps/mdfy-pipeline/scenarios/check_search_recall.py` (`--derive-limit`, each answer's `index.complete`);
- `apps/server/src/Search.ts` (`searchFields`: the two counters) and its test;
- `apps/server/src/McpSearch.ts`: the description texts of `relevance` and `engines` only, and any test asserting them;
- `apps/server/src/McpAnswer.ts`: the tool's description, the `index.complete` annotation, `complete` on `MCP_ANSWER_READ`; `McpAnswer.test.ts`;
- `apps/web/src/search.ts` (`WrittenAnswer`'s optional `index`, the line's words, `showsBlock` for `no_passages` with an incomplete index), `apps/web/src/searchPage.tsx` (`AnswerBlock` and `WrittenText`), `apps/web/src/search.test.ts`; `apps/web/e2e/search.spec.ts` (one new case for the answer block's line);
- docs that describe these: `docs/mcp-schema.md` (the `rank`/`relevance` paragraph, `not_needed`, the `answer` section's `index.complete`), `apps/search/docs/child-interface.md` (the `not_needed` line, and the order paragraph with its list of `QUERY_ANSWERED`'s keys, which gains `rerank_notes` and `beyond_cap`), `apps/search/AGENTS.md` (the summary line and the rerank sentence); the dated pointer lines that the Orchestrator writes (below);
- the module's records of the task: `apps/mdfy-pipeline/docs/STATE.md`, T-128, its scenario in `apps/mdfy-pipeline/scenarios/`, and the pointer lines in SPEC-063, SPEC-091, SPEC-106, DEC-065 and DEC-068.

Must not change: `apps/search/src/kos_search/answer.py` (`MAX_PASSAGES`, the byte budgets, `passages_of`); the engines, fusion (steps 1 to 4), tie rules and the last-slot rule; `RERANK_DEPTH`, the rerank call's body, deadlines, hedges and job states; the cut and index versions; `apps/search/src/kos_search/store.py` and its schema; the graph module and its extraction; the per-workspace process layout; `apps/search/scenarios/graph_compare.py`; `record_rank_answers.py` and the two `rank_*5d67fce.json` fixtures; anything in `apps/mdfy-pipeline/src`; the console's code.

Must keep working: the prefix property (AC-1); answers without the reranker (AC-2); SPEC-063's AC-7 (the same order after a rebuild); SPEC-066's console and page; SPEC-091's answer block and SPEC-106's runner guard.

### What Amendment 1 replaces

The Orchestrator writes a dated pointer line to this amendment beside each:
- In this specification: steps 5 to 10 of "What we build"; the second consequence of "The property"; "What the tool tells agents" for `relevance` and `not_needed`; AC-3; the Open question "Candidates beyond the per-note cap" (answered: option A).
- SPEC-063: the glossary's **fused order** and "Ranking" steps 5 and 6 (already pointing here); "Reranking changes neither which notes nor which units the answer holds"; the Log table's `QUERY_ANSWERED` gains `rerank_notes` and `beyond_cap`.
- SPEC-091, "The web page": the answer block gains the line of Part B, and a `no_passages` answer shows it alone while the index is incomplete; its log table's `MCP_ANSWER_READ` gains `complete`.
- SPEC-106, Part R: "that task also decides how search or the answer tells the person that the index is still being built" is decided by Part B.
- DEC-068 ("the 20 are now the first of the capped fused order") and DEC-065 ("Where the reranker cuts"; its open question on reranking before the cap): amended by DEC-094.

### Open questions of Amendment 1

- [non-blocking] Diversity of the candidates. Option A lets one long note fill the 20 candidates. AC-15 reports `rerank_notes`; if recall falls on that cause, the fallback is a per-note ceiling on candidates (option B) with a measured value, in a new amendment.
- [non-blocking] A reused search's `index.complete` (Part B, "A reused search") can read true for passages found while notes waited. Fixing it would need the server to keep each search's `pendingNotes` until its answer; the results' line already says it on the page. Left as it is.
- [non-blocking] One run per side cannot separate a one-question change from model variance (T-118's reading). AC-16 allows one question and reports each loss with its cause; a larger S is the owner's choice through the approved figure.
- [non-blocking] The spend of Part C (charge typical USD 0.41 + 0.0052 × n, judge's estimate 0.0562 × n at list price) needs the product session's approval before any paid run; it falls outside the line's earlier spend cap (T-128's work log).
- Read on 2026-12-15 by a Verifier (Opus): 3 blocking, 13 non-blocking. B1 (AC-9's candidate list is "the capped fused order"; on AC-1's fixture at `units_per_note` 1 the new candidates are 20 units of 14 notes against 14, so AC-1/AC-9's test fails on the documents count and `rerank_digest`: redefine AC-9's list, state AC-1 at `units_per_note` 1, put that test in scope and in AC-20 as changed), B2 (the web line for `no_passages`: `showsBlock` shows no block for it today; say whether the line shows alone, and its place beside Try again), B3 (f5's place in the fused order of every reached unit is not recorded, so AC-13 may fail after the paid run: record it before `ready`, at no spend or one search with the rerank job off; "the term sheet's first unit" reported, not required). Non-blocking: N1 (query vectors vary between calls, so S and AC-15's 0.03 margin mix variance with the change), N2 (option A's 0.848 is below the 0.85 line, DEC-065), N3 (`sent_passages.py` must also skip `media` notes, as `passages_of` does), N4 (the per-passage beyond-cap mark is not in `beyond_cap`), N5 (AC-13's before search: MCP or route), N6 (`--max-spend` is per run), N7 (cost caveats: upper raises only s, reruns not counted, 85 answers recorded at T-086, 0.0057 is SPEC-063's figure), N8 (module records and `child-interface.md`'s key list in scope), N9 (N is read at answer time), N10 (`complete` on refusal paths), N11 (the last-slot rule can bring a fourth unit in), N12 (AC-18's spend), N13 (step 9 can keep a swapped unit and its replacement). The prefix property holds; the cost arithmetic is right. Status stays `draft`.
- Corrected on 2026-12-15 by the Architect: B1 (AC-1 and AC-9 read anew under "Acceptance criteria of Amendment 1": AC-9's candidate list and scores from the answers at `units_per_note` 10, exact when no note holds more than 9 of the 20, which the test asserts; AC-1 sends 20 documents at `units_per_note` 1, the same as at 3; `test_rank_limit.py` in scope and in AC-20 as changed), B2 (the line's place in every state: after every other line and before "Try again"; a `no_passages` answer shows it alone under the heading while the index is incomplete, nothing otherwise; AC-18 asks both), B3 (f5's place recorded in "Current state" from the planning session's search at `limit` 50 and `unitsPerNote` 10 on `0c5ce62`: 15th of 29 reached units, so a candidate under option A, and first by `relevance` in that query; AC-13's pass line is f5 among the first 8 passages sent to the answer, its rank and whether it leads its note reported; the case of a place past 20 kept as one sentence). Non-blocking, all applied as wording: N1 (the embedding's variance named in Part C's conditions, comparable pairs reported in AC-14 and AC-15, the margin kept at 0.05), N2 (0.848 is one question below 0.85, in the options table and the choice), N3 (`media` notes skipped as `passages_of` does, in step 2 and AC-14's unit test), N4 (the per-passage mark defined from the before answer, "unknown" otherwise), N5 (every M1 search through MCP, the before one counted), N6 (`--max-spend` per run, its share), N7 (85 recall searches, 255 in all; `p` up to 0.002 for `a6`'s retry; SPEC-063's 0.0057; reruns need a new approval; the figures split into the charge and the judge's list-price estimate by the owner's rule of 2026-12-15), N8 (module records and `child-interface.md`'s key list in scope; SPEC-063's log table pointer), N9 (the words name no moment; when N and M are read is stated), N10 (`complete` on error paths is `progress.complete`), N11 (the last-slot rule's swap named in "Current state"), N12 (AC-18's stand on the stub and a local embedding), N13 (keeping both the swapped unit and its replacement is intended, in step 9). None rejected. Status stays `draft`.
- Second reading on 2026-12-15 by a Verifier (Opus) of the corrected lines: 0 blocking, 4 non-blocking. B1, B2, B3 and N1 to N13 are fixed; AC-9's list from the answers at `units_per_note` 10 is exact under its "at most 9 of the 20" condition, the cost table's arithmetic is right (charge 0.41 + 0.0052 × n, at most 1.53 + 0.0160 × n; judge's estimate 0.0562 × n), and the prefix property still holds. f5's place rests on the planning session's record outside the repository, not read here. Non-blocking: R1 (`graph_compare.py` adds nothing for a call with no cost figure, so its spend line can read below the charge, not above it; only the router's and selection's calls are booked at their caps, and graph-off makes none), R2 (with a small S, `--max-spend` of 1.5 × n × 0.0301 can stop a run early on one costly trap question, as the runner stops when the spent sum plus its mean passes the cap; give each run a floor), R3 ("Current state" counts 219 units over 30 notes where SPEC-106 Part R counts the stand's 216; say whether the stand grew), R4 (the line's "this answer" reads oddly where no answer was written, `no_passages`, and also shows when every given file is in the trash). Status set to `ready`.
- Corrected on 2026-12-15 by the Architect, as wording: R1 (the runner adds nothing for a call with no cost figure, so its spend line can read below the charge), R2 (each judged run's `--max-spend` share has a floor of USD 0.25), R3 (219 units are today's index rows, the removed Spanish note's unlinked rows included; 216 are held and searchable; the stand did not grow), R4 (exact words per case: "this answer may miss something" where an answer was written; "the search may have missed what isn't indexed yet" for `no_passages`; the all-trashed case never reaches the page, which sends no `filters`, and would take the `no_passages` words). No behaviour beyond the words changes. Status stays `ready`.
- Corrected on 2026-12-15 by the Architect, with Amendment 2: "Scope of change of Amendment 1" now lists three files the build changed as consequences this amendment states, found by the build's review: `apps/search/tests/test_providers.py` ("only the first twenty units" expects 20 documents, not 10), `apps/search/tests/test_semantic.py` ("one linked entry" expects 4 documents, not 3) and `apps/web/e2e/search.spec.ts` (one new case for the page's line). No behaviour changes.

## Amendment 2 (2026-12-15)

Asked by the product session on 2026-12-15, before T-128's measurement (task [T-128](../../tasks/active/T-128-search-keeps-the-unit-that-holds-the-answer-and-says-when-the-index-is-still-being-built.md), decision [DEC-094](../decisions/DEC-094-search-reranks-before-the-per-note-cap-and-an-answer-says-when-the-index-was-still-being-built.md)). It adds
identifiers to the judged runner's record and two new log lines, and makes the web page read a written answer's `index`
leniently. It changes no order, prompt, selection, budget, answer shape or existing log line. It costs no paid call.

### Current state (read in the code at `0c5ce62` and in Amendment 1's build)

- **A breakdown of failed answers could not place 25 of its 68 rows.** The product session read each item that T-119's failed
  judged answers missed against the stage where it was lost (its record, outside the repository). For 25 rows it could not tell
  whether the unit that holds the item was in the search's result, or whether it was sent to the model. Two records are missing:
  - `QUERY_ANSWERED`'s `semantic_units` lists the returned fragment units by unit ID only, note by note. A unit ID such as
    `mdfy-v3-0-f3` repeats across notes, so the list does not say which note a unit belongs to. This blocks 23 rows.
  - `apps/search/scenarios/graph_compare.py` reads `answer.passages` (in `fill_from_answer` and `cited_content`), counts the
    graph's passages and drops the list. Its record does not say which passages went to the model. This blocks all 25.
- **The runner already holds both lists.** The search body it posts to `/notes/search` returns every unit with its note's
  content ID. The answer body carries `answer.passages`, each with `n`, `contentId`, `unitId` and `origin` (`search` or
  `graph`), among others, and its text (`passages_of` in `answer.py`, `make_passage` in `graph.py`, `docs/mcp-schema.md`). The
  search's passages are numbered first, from 1; the graph's follow. There are at most 14: 8 of the search (`MAX_PASSAGES`) and 6
  of the graph (`MAX_GRAPH_PASSAGES`).
- **`ANSWER_WRITTEN` counts the passages and names none** (`passages_sent`, `graph_passages`, their bytes and cuts). Every path
  that writes it has at least one passage; with none the child writes `ANSWER_REFUSED` instead. On the job gate (job held,
  loading, unavailable) it is written with the search's passages and `requests` 0: no model call was made.
- **Identifiers already reach the log as digests.** `rerank_digest` is the SHA-256 of the candidates' lines
  `<content ID>:<unit ID>`. A content ID is `sha256:` followed by 64 lower-case hex digits. A unit ID is made by the cutter from
  the note's structure, but a table's row unit carries its first and last header cells (`table_units` in `cut.py`), so a unit
  ID can hold a header's words, in any script.
- **The relay drops a long line whole.** `pipelineStderr` in `apps/server/src/PipelineProcess.ts` discards any child line over
  4,096 characters, timestamp included, without a dropped-line report. `searchFields` in `apps/server/src/Search.ts` then drops
  a line with an unknown key or a value of another form. `apps/search/tests/test_review_fixes.py` mirrors the server's forms.
- **The web page drops a whole written answer for one bad `index` field.** `WrittenAnswer` in `apps/web/src/search.ts` decodes
  `index` as an optional struct whose three fields (`complete`, `pendingNotes`, `pendingVectors`) are all required. An `index`
  that is `null`, or has a field missing or of another type, fails the decode of the whole written answer, so its statements do
  not show. Since Amendment 1 the page reads `index` for its line.

### What changes

1. **The runner's record names the units returned and the passages given.** Each record of `graph_compare.py` gains three
   fields, with no text in any of them:
   - `resultUnits`: the search body's units in `rank` order, each `<content ID>:<unit ID>`. It is `null` when no search body was
     read.
   - `passages`: the answer's `answer.passages` in `n` order, each `{n, contentId, unitId, origin}`. It is `null` when no answer
     was read (an HTTP failure, an unread search, a bad body, `vectors_pending`).
   - `passagesSent`: whether those passages reached the model: true when the answer's `ANSWER_WRITTEN` line has `requests` above
     0, false when it has 0 (the job gate), `null` when the log has no such line. The record's `state` and `reason` say the same
     from the answer's side.
   Nothing else in the record changes, nor the requests, the guard, the judging, the scoring, the spend or the reader files.
2. **A new search line, `QUERY_UNITS`, names each returned unit's note.** Right after `QUERY_ANSWERED`, with the same
   `operation_id`, the child writes one to three `QUERY_UNITS` lines with `part`, `parts` and `result_units`: the returned units
   in `rank` order, each entry `<content ID>:<unit ID>`, joined by commas, at most 24 entries a line. They name at most the first
   60 units by `rank`, the web page's whole result (`limit` 20, `unitsPerNote` 3); `QUERY_ANSWERED`'s `units` gives the total,
   so fewer entries than `units` means the list was cut. A search that returns no unit writes no `QUERY_UNITS`.
   `QUERY_ANSWERED` and `semantic_units` stay as they are.
3. **A new answer line, `ANSWER_PASSAGES`, names the passages.** Right before every `ANSWER_WRITTEN`, with the same
   `operation_id`, the child writes one `ANSWER_PASSAGES` line with `sent_passages`: the answer's `passages`, the search's and the
   graph's, in `n` order, in the same entry form. It lists the same passages that `passages_sent` and `graph_passages` count, on
   every path, the job gate included. Whether they reached the model is `ANSWER_WRITTEN`'s `requests`: 0 means no call was made.
   `ANSWER_WRITTEN` stays as it is.
4. **One entry form that never drops a line.** One helper in `rank.py`, which `answer.py` already imports, writes every entry:
   - the content ID as it is when it reads `sha256:` and 64 lower-case hex digits, else `-`;
   - the unit ID as it is when it is 1 to 64 characters from `A-Z`, `a-z`, `0-9`, `.`, `_` and `-` and starts with a letter or a
     digit; else `~` and the first 16 hex digits of the SHA-256 of its UTF-8 bytes, which a reader can match against the index
     offline. A header's words never reach the log.
5. **The line budget.** The relay's 4,096 characters bound every child line. An entry is at most 136 characters, so a
   `QUERY_UNITS` line of 24 entries is under 3,500 characters with its timestamp and keys, and an `ANSWER_PASSAGES` line of 14
   under 2,100. `apps/search/docs/child-interface.md` names the budget, so a later key is measured against it.
6. **The server keeps both lines.** `searchFields` accepts `result_units` (1 to 24 entries) and `sent_passages` (1 to 14
   entries) in the entry form of point 4, joined by commas; `part` and `parts` join the counters. Any other value drops the line
   whole, as today. `test_review_fixes.py` mirrors the form.
7. **The page reads a written answer's `index` leniently.** `WrittenAnswer` takes `index` as an unknown value, and the page reads
   it apart. An `index` it can read gives Amendment 1's line (Part B). An `index` it cannot read gives no index line, and the
   answer still shows: `index` absent or `null`, a field missing, or a field of another type. The results' own line and the
   decode of the search answer stay as they are.

The logs still hold no text, only identifiers and numbers.

**Part C's runs.** Part C's judged runs (step 4) use this amendment's runner on both sides. The runner reads both lists from the
search and answer bodies over HTTP, and `requests` from `ANSWER_WRITTEN`, which the before code also writes; so the run on the
before code records them too. `QUERY_UNITS` and `ANSWER_PASSAGES` appear only in the after side's log. AC-16 reports, for each
question whose answer changed, the passages each side sent.

### Acceptance criteria of Amendment 2

### AC-21 · The runner's record names the units returned and the passages given

- **Verified by:** `apps/search/tests/test_graph_compare.py`, with stubbed bodies and log lines: an answer with 3 search and 2
  graph passages and `requests` 1; the same on the job gate with `requests` 0; an HTTP failure of the answer; an unread search;
  a bad answer body; a `vectors_pending` search.
- **Passes when:** `resultUnits` equals the search body's units in `rank` order as `<content ID>:<unit ID>`, and `null` for the
  unread search; `passages` equals the answer's list in `n` order with exactly `n`, `contentId`, `unitId` and `origin`, and
  `null` for the four cases without an answer; `passagesSent` is true, false on the gate, and `null` without an
  `ANSWER_WRITTEN` line; no record holds a passage's text; every other field equals what the code at `0c5ce62` writes.
- **Trace:** the record's `resultUnits`, `passages` and `passagesSent`.

### AC-22 · The search log names each returned unit's note

- **Verified by:** a test in `apps/search/tests/` on invented notes: two notes that each hold a unit `mdfy-v3-0-f3`, both
  returned; a search at `limit` 20 and `units_per_note` 10 that returns more than 60 units; a table note whose header cells are
  Cyrillic; a search that finds nothing.
- **Passes when:** the `QUERY_UNITS` lines follow `QUERY_ANSWERED` with its `operation_id`; joined in `part` order, their
  entries are the returned units in `rank` order, so the two `f3` units carry different content IDs; the long search writes 3
  lines of 24, 24 and 12 entries, `parts=3`, while `units` gives the total; the table's row units appear as `~` and 16 hex
  digits; the empty search writes no `QUERY_UNITS`; every line is at most 4,096 characters and holds none of the notes' or the
  query's words; `QUERY_ANSWERED` and the search answers are unchanged.
- **Trace:** `QUERY_UNITS part=1 parts=3 result_units=sha256:…:mdfy-v3-0-f3,…`.

### AC-23 · The answer's log names its passages on every path

- **Verified by:** tests in `apps/search/tests/test_answer.py` and `test_answer_graph.py` on the stub provider: an answer with 8
  search passages; an answer with the graph on that adds graph passages; an answer on the job gate (job held).
- **Passes when:** each writes one `ANSWER_PASSAGES` right before its `ANSWER_WRITTEN`, with the same `operation_id`;
  `sent_passages` equals the answer's `passages` in `n` order, its first `passages_sent` entries the search's; on the gate it
  lists the search's passages and `ANSWER_WRITTEN` has `requests=0`; the line holds no passage's or question's words; for the
  same request the prompt the stub receives, `PROMPT_VERSION`, the passages chosen and their bytes, and `ANSWER_WRITTEN`'s keys
  are the same as at `0c5ce62`.
- **Trace:** `ANSWER_PASSAGES sent_passages=sha256:…`, then `ANSWER_WRITTEN passages_sent=8 requests=1`.

### AC-24 · The relay and the server keep the longest lines and drop a malformed one

- **Verified by:** `apps/server/src/Search.test.ts`, through `pipelineStderr` with `searchFields` (the real relay); the mirror in
  `apps/search/tests/test_review_fixes.py`.
- **Passes when:** a `QUERY_UNITS` line of 24 entries and an `ANSWER_PASSAGES` line of 14, every unit ID 64 characters long,
  with the child's timestamp and the longest operation ID, are relayed whole with their values unchanged; so are entries with `-`
  for the content ID and `~` with 16 hex digits for the unit ID; a line is dropped whole when its value has 25 entries (15 for
  `sent_passages`), an entry with 63 hex digits or upper-case hex, or a unit ID with a space or over 64 characters; the mirror
  passes on the child's own lines.
- **Trace:** the relayed lines in the test.

### AC-25 · A written answer whose `index` the page cannot read still shows

- **Verified by:** `apps/web/src/search.test.ts`.
- **Passes when:** written answers whose `index` lacks `pendingVectors`, has `complete` as the string `"false"`, or is `null`
  each decode, show their statements and give no index line; an answer without `index` does the same; an `index` with its three
  fields gives AC-18's line as before.
- **Trace:** the test cases.

### AC-26 · The tests and checks pass, and only Amendment 2's scope changed

- **Verified by:** `uv run --locked pytest` in `apps/search`; `pnpm check` and `pnpm test` at the root;
  `python3 methodology/gm.py check .` in `apps/mdfy-pipeline`; `git diff` of Amendment 2's change.
- **Passes when:** all pass; `answer.py` only gains the `ANSWER_PASSAGES` call; `rank.py` only gains the `QUERY_UNITS` lines
  and the entry helper; `graph_compare.py` changes only in `shape_record`, `fill_from_answer`, where it reads the search body and
  `ANSWER_WRITTEN`'s `requests`, and the docstring's list of record fields; `QUERY_ANSWERED`, `ANSWER_WRITTEN`,
  `PipelineProcess.ts`, `PROMPT_VERSION`, `ROUTE_VERSION`, `CHECK_VERSION`, `MAX_PASSAGES`, the byte budgets, `passages_of`,
  `budget`, the selection of facts and every request and answer shape of the tools, the routes and the child are unchanged; no
  dependency or lock file changed; only the files of "Scope of change of Amendment 2" changed.
- **Trace:** `git diff --stat`.

### Scope of change of Amendment 2

May change:
- `apps/search/scenarios/graph_compare.py`: `shape_record`, `fill_from_answer`, the reading of the search body's units and of
  `ANSWER_WRITTEN`'s `requests`, and the docstring's record fields; `apps/search/tests/test_graph_compare.py`;
- `apps/search/src/kos_search/rank.py`: the `QUERY_UNITS` lines and the entry helper;
- `apps/search/src/kos_search/answer.py`: the `ANSWER_PASSAGES` call only;
- `apps/search/tests/`: the tests of AC-22 and AC-23, invented text only; the mirror in `test_review_fixes.py`;
- `apps/server/src/Search.ts` (`searchFields`: the two keys, `part` and `parts`) and `apps/server/src/Search.test.ts`;
- `apps/web/src/search.ts` (`WrittenAnswer`'s `index` and the reading the line is built from) and `apps/web/src/search.test.ts`;
- docs: `apps/search/docs/child-interface.md` (the two lines, the entry form and the 4,096-character line budget); the
  Orchestrator's dated pointer lines in SPEC-063's and SPEC-091's log tables;
- the module's records: `apps/mdfy-pipeline/docs/STATE.md` and T-128.

Must not change: `QUERY_ANSWERED` and `ANSWER_WRITTEN`; the relay (`PipelineProcess.ts`) and its limit; the prompts and their
versions; `passages_of`, `budget`, `MAX_PASSAGES` and the byte budgets; `graph.py` and the selection of facts; the order of
search; the request and answer shapes of the tools, the routes and the child; `apps/server/src/McpAnswer.ts` and
`McpSearch.ts`; `graph_compare.py`'s requests, guard, judging, scoring, spend and reader files; `store.py` and its schema; the
graph module and its extraction; the per-workspace process layout; the rule that no log line holds text.

Amendment 2 lifts Amendment 1's "Must not change" for one new log call in `answer.py` and for `graph_compare.py`'s record only.
The rest of that list stands.

### What Amendment 2 replaces

The Orchestrator writes a dated pointer line to this amendment beside each:
- SPEC-063's log table: `QUERY_UNITS` follows `QUERY_ANSWERED`.
- SPEC-091's log table: `ANSWER_PASSAGES` comes before `ANSWER_WRITTEN`. SPEC-091, "The web page": a written answer whose
  `index` the page cannot read still shows, with no index line.
- Amendment 1's "Must not change", as above.

### Open questions of Amendment 2

- [non-blocking] `semantic_units` now overlaps `QUERY_UNITS`. It stays, so that readers of earlier logs keep one key across both;
  dropping it is a later change.
- [non-blocking] Units past the 60th by `rank` are not named in the log. The answer reads only the first 8, the judged runner
  records its whole result itself, and the web page returns at most 60. The recall driver (`limit` 50, up to 150 units) reads its
  units from the answer, not the log; an agent's search at a larger `limit` is named only in part.
- [non-blocking] The search answer's own `index` (the results' line) is still decoded strictly. The server always sends its three
  fields today; the same leniency there is a later change.
- [non-blocking] The fused order before the cap (the breakdown's record (c)) and the texts the checks removed (its record (d))
  stay unlogged. Neither is asked for here.
- Read on 2026-12-15 by a Verifier (Opus): 2 blocking, 5 non-blocking. B1 (a 60-entry list on `QUERY_ANSWERED` passes the
  relay's 4,096-character limit, which drops the whole line silently; AC-24 tested `searchFields` alone), B2 (`sent_passages` on
  the job gate was both "every passage" and `-`). Non-blocking: a unit ID can hold a table's header words; AC-21 lacked the bad
  body; the gate's passages were not sent; the runner could keep the search's units itself; name the line budget.
- Corrected on 2026-12-15 by the Architect: B1 (the lists move to two new lines, `QUERY_UNITS` of at most 24 entries in up to 3
  parts and `ANSWER_PASSAGES` of at most 14, each under the budget at its longest; `QUERY_ANSWERED` and `ANSWER_WRITTEN` are
  unchanged; AC-24 passes the longest lines through `pipelineStderr`), B2 (`sent_passages` always lists the answer's passages,
  as `passages_sent` counts them, the gate included; `requests` says whether the model got them; AC-23 tests the gate).
  Non-blocking, all applied: a unit ID outside the form is written `~` and 16 hex digits of its SHA-256, a content ID outside it
  `-`, so no unit drops a line; AC-21 adds the bad body and the unread search; the runner saves `passagesSent` from
  `requests`; the runner saves `resultUnits` from the search body, on both sides; `child-interface.md` names the 4,096-character
  budget. Status stays `draft`.
- Second reading on 2026-12-15 by a Verifier (Opus) of the corrected lines: 0 blocking, 3 non-blocking. B1 and B2 are fixed. Recomputed in the child's own form (timestamp, `[IMP:9][search][QUERY_UNITS]` or `[answer][ANSWER_PASSAGES]`, a 36-character `operation_id`, `part`, `parts`, entries of 136 characters at the longest): `QUERY_UNITS` of 24 entries is 3,418 characters and `ANSWER_PASSAGES` of 14 is 2,038, both under the relay's 4,096. The relay takes any block name of `[A-Z_]{1,32}` with no list of blocks, and the new keys are `Search.ts`'s, in scope. Non-blocking: S1 (Part C step 4 names `--server-log`, without which `passagesSent` and the costs are `null`), S2 (say whether the record's `resultUnits` and `passages` keep raw unit IDs, which a table row's header words can reach, or the log's `~` form), S3 (outside this amendment: `semantic_units` has no bound on its entries, so a search of 500 units can pass 4,096 and lose `QUERY_ANSWERED` silently; a backlog line). Status set to `ready`.
- Corrected on 2026-12-15 by the Orchestrator, as wording (S1, S2): Part C step 4's two runs pass `--server-log` with the stand's server log, without which `passagesSent` and the costs are `null`. The runner's record keeps the raw unit IDs in `resultUnits` and `passages`, as the answer body gives them: the record stays outside the repository beside the answer's own text, and only the logs use the `~` form. S3 goes to the product session as a backlog item beside the relay's silent drop of long lines.
