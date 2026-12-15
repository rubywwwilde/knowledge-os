---
id: T-119
title: The answer speaks the question's language, a picture's table reads as text, and the graph is asked for
status: active
roadmap: R-07
spec: SPEC-106
created: 2026-12-14
updated: 2026-12-14
---

## Goal

Three changes to search's answer and cut, found by the live check of T-118 and by its measurement:
1. An English question over Russian notes gets an English answer instead of a refusal. When an answer is refused, the page
   says why, by reason.
2. A described picture's table is cut into text whose words stay searchable, with unchanged byte ranges. The page shows it
   readably.
3. By the owner's decision of 2026-12-14, "off by default, narrow, re-measure", the graph is used only when asked. Its block
   is narrowed to the objects the question names, with each fact's validity dates. The 15 questions of the kinds that moved
   are measured again.

## Acceptance criteria

Set by SPEC-106.

- [ ] AC-1
- [ ] AC-2
- [ ] AC-3
- [ ] AC-4
- [ ] AC-5
- [ ] AC-6
- [ ] AC-7
- [ ] AC-8
- [ ] AC-9
- [ ] AC-10
- [ ] AC-11
- [ ] AC-12
- [ ] AC-13
- [ ] AC-14
- [ ] AC-15
- [ ] AC-16
- [ ] AC-17

## Evidence

## Work log

### 2026-12-14 · Orchestrator

Opened from the line's planning session after T-118's live check (two defects) and the owner's decision relayed by the
product session (the graph's default and breadth). Spend for the whole task: at most USD 1 for the two defects, and about
USD 0.9 for the re-measure, which the planning session runs on its stand. The server-side stop of an aborted answer is out
of scope.

### 2026-12-14 · Orchestrator, the owner's word on the router

The owner answered, relayed by the product session: "Да, добавляй и поднимай потолок до $8" ("Yes, add it and raise the cap to
$8"); earlier the same day he required decision models to be open-weight. A SPEC-106 amendment adds:
- the job `route_question` behind `graph_wanted`: default DeepSeek V4.1 Flash through Go, one choice between search alone and
  search with the graph, by token probabilities where the provider returns them, otherwise by a strict output format, and
  search alone on doubt or error;
- the reranker scoring behind `select_facts`, with the code selection as the fallback;
- both on a swappable provider, a local one included.
Measurement by the planning session:
- the router mode on all 40 questions;
- "always graph, narrowed" on the 15 questions of the kinds that moved;
- the bar: no worse than the better of the two earlier modes on each kind.
The line's cap is USD 8 at list price in total.

### 2026-12-14 · Orchestrator · built, reviewed, handed to the live check
- SPEC-106 read by a Verifier three times (Opus) and set `ready` with Amendment 1 (the router and the reranker's
  selection; the owner's word "Yes, add it and raise the cap to $8").
- Built by four Sonnet implementers on separate files: the search child's answer and graph side; the cut and the
  runner; the models file's `route_question` job; the server, the web page and the MCP schema.
- Reviewed by two reviewers, Opus and Sonnet, in four rounds. Fixed from the reviews: hollow router and selection
  tests; an explicit hold of recording facts from a reranker without transcripts; the answer's deadline; spend booked
  when a router or rerank call raises; tag-only pieces dropped and tags stripped only where a piece was actually cut;
  a cell's backslash kept on both paths (`cut.unit_form`); the runner's router guards, route from the decision,
  `wrong_language`/`no_statements` as failures, `--compare` kept out of the bar, `models` and `--model-note` per run;
  `route_question` in the Models page's answer stage. Both reviewers' final word: ready for the live check.
- Suites: apps/search 663 passed, 5 skipped; models file 104 passed; server Search, routes, MCP answer and Models
  tests pass; web unit 318 passed; search e2e 17 passed; `pnpm check` clean.
- `docs/models.example.toml`: Flash 1214 was tried and reverted on the owner's later word (stands run Flash on Go);
  one comment line on dated ids stays.
- Left: the live check and the measurement by the planning session (AC-1, AC-5 live, AC-6, AC-14), then the commit.

### 2026-12-14 · Orchestrator · AC-1 failed live; prompt a5 and the one retry
- Live, AC-6 and AC-7's live parts passed; AC-1 failed: 3 of 10 English questions over Russian notes came back wholly
  in Cyrillic on Go Flash with prompt a4.
- SPEC-106 Amendment 2 (read by a Verifier): prompt `a5` puts the script instruction last in the system and the user
  message; the answer's script is judged from its lower-case words only, so an answer of names alone is not rejected.
- The owner answered Q-069, "Yes, at most once": one automatic retry on `wrong_language`, inside the answer's cap and
  time, logged `retried`, `retry_skipped`, `retry_result`, `retry_ms`; the runner records `costRetry`.
- Both reviewers passed a5 and the retry; apps/search 680 passed, 5 skipped; server Search tests and `pnpm check` clean.
- Left: AC-1 and AC-5 live, and the measurement (AC-14) on a5, by the planning session; then the commit.

### 2026-12-14 · Orchestrator · the a5 measurement's defects: prompt a6, half-answers, the runner's guard, the router's session
- The graph-off run on a5 (36 questions) found two defects. The a5 line on names invited quotes for every script: quoted
  fragments rose from 8 to 43, and 2 statements were removed for an unfound quote. And M1 came back `not_found` while a sent
  passage held half its answer: the model wrote one statement, marked the answer not answerable, and the state rule dropped it.
- M1's ranking was read from the index at no spend: the version-14 cut is not its cause (the unit's indexed text is
  byte-identical at 13 and 14). AC-12's M1 search ran before the term sheet had vectors (2 of 40 questions per mode
  did), and with vectors the per-note cap of 3 units before the reranker drops the unit that holds the answer. The cap's
  fix is its own task after this commit (the product session's decision); M1 is a known loss of this measurement.
- The router run found two more. M24's answer failed after every route call: the route call carried the answer's provider
  session, and the provider keeps a session on the serving path its first request got (6 probe calls, about USD 0.0014).
  And one unreadable answer reply held every answer for 30 s (a rule from SPEC-063's table).
- SPEC-106 Amendments 3 and 4, each read by a Verifier (Opus): prompt `a6` (the quoting invitation only when a sent
  passage's text is in another script), the overrule of `answerable:false` under the meaning check, check `c2`; the
  runner waits for vectors and stops with exit 8, `--resume`, `--baseline-exclude`; the route call's own session; an
  invalid reply keeps its readable cost and `finish_reason`, `answer_cut`; a bad reply fails only its answer, three faults
  in a row hold the job, a held answer says `job_held`.
- Built by Sonnet implementers; reviewed by Opus and Sonnet (Opus found the server dropping failed calls' log lines on
  `reply_bytes=-`; fixed, with the other findings, and both passed again). apps/search 710 passed, 5 skipped; server
  Search, McpAnswer and SearchRoutes 86; web search 43 and the search e2e 18; `pnpm check` clean.
- Left: the live check of a6 and the router reruns by the planning session, within the spend the product session allows;
  then the commit.

### 2026-12-14 · Orchestrator · the live check of a6 and the router reruns; the commit
- Live, with no judge (the planning session; records outside the repository): AC-1 on `a6` 10 of 10 English answers in
  Latin script, `other_script` true on the 8 over Russian notes and false on the one over English notes. M1, M4, M8, M16
  and C1 twice each: 10 of 10 answered, no statement removed for an unfound quote, 4 quoted fragments against 6 on `a5`,
  1 meaning removal against 1 per run on `a5`. M1 answers the option pool (10%) and names the liquidation preference in
  `missing`; the model gave the half itself, so the overrule was not exercised live.
- The router reruns: M24 and M25 `not_found` (right), C1–C3 answered with every route call 200; the narrowed M7
  answered. No routed answer failed where its unrouted run answered.
- The cache: `PROVIDER_CALL` now logs `in_tokens` and `cached_tokens` (Amendment 4's addition, read by a Verifier, built,
  both reviews passed). Three questions asked routed and unrouted: the answer's call was 0 cached in both modes; the
  meaning check had some cache hits in both. Routing costs no cache. Why the answer's identical prompt is not cached
  back to back is the provider's serving path, not the prompt's order (the system message is the same for every
  question): an observation, not a criterion.
- Rebased onto `main` (conflicts in `OWNER.md`, kept both entries, and the search e2e, where `main`'s lookup of the page's
  status is kept: the answer is a region, not a status, so it finds one element). Committed on line 2's branch with AC-14's judged figures open.
