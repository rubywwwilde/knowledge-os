---
id: SPEC-068
title: The reranker chooses among the same passages whatever the limit, so a smaller limit gives the first notes of a larger answer
roadmap: R-07
status: ready
created: 2026-12-01
updated: 2026-12-01
---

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

**Cost and latency.** At most 20 documents per rerank call, as today at the default `limit` 8 with `units_per_note` 3. A query with a small `limit` or `units_per_note` (for example `limit` 2, or `limit` 1 with `units_per_note` 1) now sends up to 20 documents where it sent 2 to 6 or none, so it costs one rerank call of up to 20 documents (DEC-065 measured about $0.0016 a question) and takes the rerank time of 20 passages (median about 1.6 s with the hedge). No query sends more than a default query does today. SPEC-063's AC-17 targets were set for 20 documents and stand unchanged.

**Log.** `QUERY_ANSWERED` keeps `reranked`, the count of returned units carrying `relevance` (as before), and gains three keys, each about the rerank call this query made. A call is made when at least one request was sent (a `PROVIDER_CALL job=rerank purpose=query` line), whatever its outcome; when none was sent the keys are `0` and `-` (fewer than 2 candidates, no job, the job loading or in its cool-down, a key refused before sending, or the child's own rerank code raising before a request):

- `rerank_documents`: the count of documents sent; equal to the `documents` of that call's `PROVIDER_CALL job=rerank purpose=query` lines.
- `rerank_digest`: the SHA-256, 64 lowercase hex characters with no prefix, of the UTF-8 text made of one line `<content ID>:<unit ID>\n` per candidate, in candidate order.
- `rerank_score_digest`: the SHA-256, in the same form, of one line per candidate, in candidate order, holding its score as `relevance` gives it (clamped to 0..1, rounded to 6 digits) printed with exactly 6 decimals (`0.150000\n`); `-` when the call gave no scores (`timed_out`, `unavailable`, `failed`).

The digests hold no text, only identifiers and numbers, and let a reader see from the log alone whether two answers reranked the same passages with the same scores, which separates provider variance from a defect. Two answers are **comparable** when their `rerank_digest` are equal, their `rerank_score_digest` are equal and not `-`, and every unit both answers hold has the same `score`. The server drops a child's line with an unknown key whole (`searchFields` in `apps/server/src/Search.ts`), so the three keys are added to its classifier in the same change (`rerank_documents` as a counter; the two digests as 64 hex characters or `-`), and to the search tests' mirror of the server's forms (`apps/search/tests/test_review_fixes.py`).

**What the tool tells agents.** The MCP tool's descriptions (`apps/server/src/McpSearch.ts`) and `docs/mcp-schema.md` say: `relevance` is on the returned passages the reranker scored, which are among the first 20 passages of the whole ranking before the notes are cut to `limit`, so a short answer may have it on fewer passages; `engines.reranker` is `not_needed` when the query matched fewer than 2 passages in all (not when the answer holds fewer than 2); with `limit` below 20 the reranker may bring in a note of lower `score`; and asking a smaller `limit` gives the first notes of a larger answer when the scores are the same. Only the descriptions' text changes, not the schemas.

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
- [non-blocking] A smaller pool for small limits, to save cost, would break the property again; DEC-068 records why the pool is fixed.
- Read on 2026-12-01 by a Verifier (Opus): 2 blocking, 11 non-blocking. Corrected the same day by the Architect: B1 (`engines.reranker` defined from the candidates in step 7, AC-2's equality and traces, the log keys defined per call made), B2 (the tool's two description texts and `docs/mcp-schema.md` in scope, AC-10 excepts them), N1 (AC-5's expectation from `limit` 20 on `5d67fce`), N2 (`rerank_score_digest`, comparable pairs only, minimums of 1 and 10), N3 (rows dropped before counting, the property stated for an unchanging index), N4 (digest serialization), N5 (SPEC-063 lines 28, 209, 282 and the doc lines named), N6 (the console's `limit` 8), N7 (AC-16's pass lines kept beside the 0.05 margin), N8 (AC-1's fixture conditions), N9 (DEC-068's cost wording), N10 (`test_review_fixes.py`), N11 (the record's file, generator and regeneration at `5d67fce`). None rejected. Status stays `draft` until the Verifier confirms the corrected lines.
- Second reading on 2026-12-01 set the status to `ready` with 5 non-blocking notes; applied the same day as wording by the Architect: R1 (AC-5's branches use comparable pairs, "all three"), R2 (comparable also needs an equal `score` on shared units, defined once under "Log"), R3 (a missed minimum is rerun with each job ordered to one provider before judging), R4 (AC-9's digest from the candidate list and `relevance`, not the stub's request), R5 ("the call made" is at least one request sent; the record is byte-stable).
- Corrected 2026-12-01 by the Orchestrator after the live check: the slice's scope includes the module's records (`docs/STATE.md`, the task, its scenario, and the dated pointer lines in SPEC-063 and DEC-065), which the methodology requires. AC-6 (b)'s rerun with the rerank job held to one provider was made on the base stand with local embeddings, since the cloud stand's query vectors also vary between calls. The Orchestrator accepts it as meeting the rule, because the property under test is the order the module builds, not the cloud's answers.
