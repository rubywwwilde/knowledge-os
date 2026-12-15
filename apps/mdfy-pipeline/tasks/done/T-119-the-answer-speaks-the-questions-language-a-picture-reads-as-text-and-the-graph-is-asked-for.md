---
id: T-119
title: The answer speaks the question's language, a picture's table reads as text, and the graph is asked for
status: done
roadmap: R-07
spec: SPEC-106
created: 2026-12-14
updated: 2026-12-15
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
- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14
- [x] AC-15
- [x] AC-16
- [x] AC-17

## Evidence

Revision: `0c5ce62` (the commit of this task's code). The records of the live checks and of the measurement are the planning
session's records, outside the repository. They were checked against their files by a separate verifier. Invented data
only.

Shared conditions:
- The live checks of AC-1 (on `a4`, `a5`, `a6`), AC-5, AC-6 and the checks of Amendments 3 and 4 ran on the build's tree
  before it was rebased onto `main` and committed. The rebase conflicts were in `OWNER.md` and the search e2e, not in the
  code under test.
- The judged reruns of AC-14 ran on `0c5ce62` itself (prompt `a6`, meaning check `c2`).
- Answer model for every live run: Go `deepseek-v4.1-flash`, version unconfirmed.
- Final suites on the rebased tree: apps/search 713 passed, 5 skipped; the models-file tests of apps/mdfy-pipeline 113
  passed; `pnpm check` clean; server vitest 974; web vitest 334; Playwright `search.spec.ts` 18; `gm.py check` 0 errors.
- Two reviewers, Opus and Sonnet, read the change before the commit and passed it.
- I read the named tests and ran no suite, no server and no paid call.

- AC-1, accepted with a limit. Months stand, MCP `answer`, `graph: false`, the five Latin-script questions ("Marat contract
  tasks owner", "Qadam term sheet valuation", "potok 4 course plan dates", "homelab hermes setup", "Damu kickoff
  decisions"), each twice.
  - On `a4`: 3 of 10 were `rejected wrong_language` with `answer_script=cyrillic`. That run failed the criterion, and it
    led to prompt `a5`.
  - On `a5`: 10 of 10 `answered`, `question_script=latin answer_script=latin`, every quote found (Qadam second run 8 of 8,
    Damu first run 2 of 2, Damu second run 11 of 11, the rest 0), `retried=0` on all ten.
  - On `a6` (the prompt of this revision): 10 of 10 `answered`, `other_script=True` on the 8 over Russian notes and `False`
    on "homelab hermes setup" (English notes), 10 quotes, all found.
  - M1, M4, M8, M16 and C1, each twice, `graph: false`, on `a6`: 10 of 10 `answered`; no statement removed for an unfound
    quote; 4 quoted fragments against 6 on `a5` for the same runs; the meaning check removed 1 statement (M4, first run)
    against 1 per run on `a5`. M1 answers the option pool (10%) and its `missing` names the liquidation preference. M16
    keeps «…ведёт Алия, и оно проходит онлайн.» in both runs.
  - SPEC-091 AC-4, a Russian question over an invented Spanish schedule: both asks (graph absent, and `graph: false`)
    answered in Russian with `other_script=True`, the Spanish passage cited, no Latin letter outside quotes, and the one
    quote («Tolqyn») found. The time matches the invented schedule.
  - Limit: the record I was given for the `a6` ten does not say how many were retried, which the amended criterion asks
    for. On `a5` it was 0 of 10.
- AC-2, accepted with a limit. Suites: `test_router_and_select.py` (`test_script_of_takes_the_most_words_outside_quotes_…`,
  `test_the_instruction_is_the_last_line_of_both_messages_and_only_with_a_script` with the Cyrillic, Chinese or Japanese and
  `Q3?` cases, the answer-script cases "Owner: Марат Султанов." `answered` with `answer_script=-`, "The owner is Марат
  Султанов." `answered` with `latin`, the Cyrillic answer `rejected`, the retry cases), `test_prompt_a6.py` (the short and
  the long shape, `other_script`, the half-answer cases, check `c2`) and `test_answer.py` (a statement in the wrong script
  rejects the answer). The named tests exist and assert the behaviour the criterion needs. The criterion's own question
  strings are not used verbatim in the suites. I called `script_of` once on them: it returns Cyrillic, Cyrillic, Latin,
  Latin, Cyrillic, Cyrillic, Cyrillic, none, `cjk`, as the criterion lists.
- AC-3, accepted with a limit. `apps/web/e2e/search.spec.ts` (18 passed), in a real Chromium: `wrong_language` and
  `no_statements` each show their words and "Try again"; one press sends one `POST /notes/answer`; Back and Forward send one
  each; `job_held` shows its words and never "No answer this time"; all statements removed shows "No statement of the answer
  could be shown." then the citation line, then the meaning line; with the meaning check failed only the "could not be
  checked this time" line shows; no page shows "could not be checked against the passages". Suites: `test_router_and_select.py`
  (`test_an_answer_in_another_script_is_rejected_…`, `test_answerable_with_no_statement_is_rejected_for_it`),
  `test_answer_faults.py` (held answers). Limit: the e2e fakes the server's reply at the browser's network layer; the
  child's reasons are covered by the suites, not by a browser run against the stub.
- AC-4, accepted. `test_cut_tables.py` (452 new lines): the example table and its rows, the caption with the quotation
  mark decoded, the spanned cell, the cell with ` | `, the table of only empty cells, the table past the limit with the
  second piece starting at a body row and carrying both header rows, the undescribed base, the PDF base and its fallback, the
  fenced table, the CR line, the text note, the described recording, every golden fixture without a table, and
  `test_ids_ranges_anchors_and_contexts_are_those_of_13`. Live, the first stand's 7 described-picture units kept note
  range, source range and anchor, and `decoding` moved from `none` to `backslash`.
- AC-5, accepted. Suite: `test_a_cell_word_and_r_and_d_find_the_unit_by_words_and_by_exact_terms`,
  `test_a_graph_quote_from_the_raw_source_is_found_in_the_units_text_by_its_unit_form` and `test_graph_candidates.py`
  (`test_a_quote_written_in_the_notes_markup_joins_the_unit_that_holds_its_plain_text`, `test_unit_form_…`). Live, after the
  re-cut: MCP `search` for "Saltanat item owner code" returned every picture passage as plain rows (no `<table`, `<td`,
  `<br`, `&amp;`); `answer` with `graph: true` for "What is Saltanat's code in the item table?" gave "pinewhistle", citing
  passage f1 (2634+371) and f2 (3081+111). That live graph read found no seed (`none_found`, `no_seeds`), so the quote join
  was proved by the suites, not live.
- AC-6, accepted. Suites: `test_http.py` (`test_prepare_creates_opens_and_empties_on_another_cut_version`, `cut_version`
  14) and `test_cut_tables.py::test_the_cut_version_is_14`. Months stand, first start: `INDEX_PREPARED action=emptied
  reason=cut_version`, 29 `NOTE_INDEXED`, `VECTORS_FILLED` to pending 0 (1,177 vectors, USD 0.0012), no
  `HARNESS_PASS_STARTED`. `graph.sqlite` SHA-256 `8c42e209…65cc` before and after.
- AC-7, accepted. Live: `tools/list` says passages alone by default and names the router; `graph: null` gives MCP `-32602`
  and `POST /notes/answer` 400 "graph has the wrong type". Suites: `test_router_and_select.py` (absent and `true` and
  `null`, `graph_decided_by=not_configured`), `McpAnswer.test.ts` (the trash cases `off`, `not_read`, `off`),
  `SearchRoutes.test.ts`, and e2e (`graph=0` retired, one press one request with no graph, `graph=1` sends `graph: true`).
- AC-8, accepted. `test_router_and_select.py`: `graph_wanted` replaced (`test_…decided_by…` at the monkeypatch of
  `graph_wanted`), `test_a_day_cap_reached_by_the_answers_own_reservation_stops_the_router_before_any_call`,
  `test_select_runs_once_outside_the_graph_deadline`, `test_the_context_carries_the_operation_and_books_through_the_ledger`,
  `test_finish_takes_only_candidates_it_gave_…` (in `test_graph_candidates.py`),
  `test_the_counters_add_up_on_no_seeds_none_selected_and_a_timed_out_read`.
- AC-9, accepted. `test_graph_candidates.py`: `test_named_seeds_and_the_owner_only_for_the_relations_the_questions_words_name`
  asserts Timur only, the owner's `assigned_to` for «Какие у меня задачи?», `member_of` for "Who is on our team?",
  `owner_seed=False` and `no_seeds` for the three, every relation for the owner named with "my tasks", and `seeds_passage`
  0; `test_a_question_naming_nobody_has_no_seed_and_the_owner_counts_in_the_eight` asserts 8 named and no owner, 7 named and
  the owner.
- AC-10, accepted. `test_graph_candidates.py`: `test_a_hub_sends_twelve_facts_its_own_values_first_…`,
  `test_two_named_seeds_send_six_and_six_and_the_link_between_them_once`,
  `test_every_fact_says_its_dates_and_whether_it_is_current`, `test_a_value_that_returned_is_current_beside_its_earlier_copy`.
- AC-11, accepted. `test_router_and_select.py`: the router sees the question alone and its word decides; `reasoning_effort`
  and the `chat_template_kwargs` case with `max_tokens` 1024; a reply that is not one word, a late, refused or broken
  router, each falling back; the local router with no key; one timeout leaves it ready and three make it unavailable; cloud
  and local calls with no cost figure; a router that raises after its reservation. `test_model_config_route.py`: the
  customer-layer cloud refusal, the local router, the job with no rule refused as `job_without_egress`. Live: every route
  call returned 200 in the router runs.
- AC-12, accepted. `test_router_and_select.py`: 30 candidates, 15 above the score, 12 sent in score order; the rerank
  failing, timing out and missing, with the code selection; `code_refused` after a refused key with no call; the local
  rerank only with its `transcripts` rule; a recording's fact never reaching a rerank job that may not take transcripts; the
  rerank job still `ready` after a failed select call; a rerank that raises booked at the cap (cloud) or zero (local).
- AC-13, accepted. `test_graph_compare.py`: `test_each_mode_sends_its_graph_to_the_answer`,
  `test_no_mode_is_a_usage_error_and_nothing_is_asked_or_run`, `test_router_mode_stops_when_the_answer_says_no_router_is_configured`,
  `test_router_records_say_what_was_chosen_and_why_and_what_each_part_cost`,
  `test_a_rejected_answer_is_read_by_the_judge_as_the_line_of_its_reason_…`,
  `test_calls_with_no_cost_figure_are_counted_per_purpose_and_add_nothing`, `test_a_retry_is_costed_counted_and_named_…`,
  `test_the_new_mode_is_reported_beside_each_old_mode_per_kind_with_the_owners_bar`.
- AC-14, accepted with two limits, on the product session's word of 2026-12-15: every run the spec lists was made and the
  owner's per-kind bar is not met. Limit 1: graph off is a stopped `a5` run of 36 questions completed by an `a6` run of the
  other 4, not one run with no `stopped`. Limit 2: the spend is split into real charges and the judge's estimate, not into
  router, answer, check and selection per run. See "AC-14: the measurement" below.
- AC-15, accepted. `Search.test.ts` sends `ANSWER_WRITTEN`, `ANSWER_REFUSED`, `GRAPH_READ` and `PROVIDER_CALL` lines with
  the new fields (`route_ms`, `route_cost`, `facts_selected_by`, `select_cost`, `retried`, `retry_skipped`, `retry_result`,
  `retry_ms`, `held_by`, `seeds_passage`, `depth`), and none is rejected or dropped. The stands' server logs were grepped on
  2026-12-15 at no spend, after every live run of this task (the months stand, about 456,000 lines; the stub stand, about
  1,700): `RELAY_DROPPED` 0 in both. None of the 40 control questions occurs whole in either log, nor does any pair of
  their consecutive words longer than four letters. A table cell's text (the Spanish schedule's `Tolqyn`, and the term
  sheet's `liquidation` and `option pool`) occurs 0 times; `17:30` occurs only inside `child_timestamp` values. The router's
  reply is logged only as the decision fields, not as its words.
- AC-16, accepted. `test_model_config_route.py` (cloud router with its rule, "route_question sends only the question to
  openrouter", local router, request table, local rerank with and without its `transcripts` rule, "nothing leaves"),
  `test_model_config_answer.py`, `test_model_config.py` (loads `docs/models.example.toml`), and `ModelsRoutes.test.ts`.
- AC-17, accepted with a limit. The final suites are listed under the shared conditions. Limit: the pipeline's figure of 113
  is the models-file tests, not a whole `apps/mdfy-pipeline` run.

### AC-14: the measurement

The measurement was carried out as the spec, with its Amendments 2 and 3, set it, on the months stand after AC-6, on the
control set of 40 questions, with the judge and scorer of SPEC-105's AC-12. The prompt moved on the way (`a5`, then `a6`), so
runs on `a4` and `a5` are kept apart from the `a6` ones. The scope differs from the spec's list in three ways:
- The graph-off run was made on 36 of the 40 questions, not on the 15 moved-kind questions only. `--max-spend 1.10`
  stopped it before C12.
- The narrow run covered 6 questions (M4, M7, M8, M9, M19, M20, then M4, M7, M8 again), not the 15.
- The failed router answers of the `a5` run (M24, M25, C1, C2, C3) were run again on `a6` after Amendment 4's repairs.

The spec states no numeric pass bar for the criterion. Its text is "The figures are the result: the owner decides on them
whether the router stays on." Its "Passes when" asks for three runs that exit 0 with no `stopped`; at most 12 facts,
`seedsPassage` 0 and `depth` at most 1; and a report with the stated figures. Part 5 adds "the owner's bar": the new mode
no worse than the better old mode on each kind. The figures below measure that bar.

Runs on `a5`, cut 14:
- Router on all 40: exit 0; 22 answers routed to search and 18 to the graph; reasons: router 33, `router_fallback_timeout` 3
  (M14, M22, C10), `not_decided` 4. M24 failed on the router path, and M25, C1, C2, C3 were refused after it. These were
  the defects of Amendment 4, not the router's choices. Graph-routed answers sent 51 facts and cited 22; at most 12 were sent
  for one answer; `seedsPassage` 0; depth at most 1 everywhere.
- Graph off on 36 of 40: stopped by its spend limit, not a complete run.
- Narrow on 6 questions: 0 of 5 answered passed (M4 noise; M8, M9, M19, M20 recall); M7 `timed_out`.
- Per-kind bar against SPEC-105's better mode (all 40): not met, below on attribution, cause, current, find, history,
  multihop and unknown. On 32 questions both runs share, the router passed 17 and `a5` off 15.

Judged reruns on `0c5ce62` (prompt `a6`, meaning check `c2`), 16 answers, no failure, no call without a cost figure,
spend: real charges about USD 0.014 (providers), judge estimate USD 0.4498 (list price, on the owner's subscription):

| Run | Pass | Detail |
|---|---|---|
| Router, M24, M25, C1, C2, C3 | 4 of 5 | M24 and M25 `not_found` (right); C1 graph route, 9 facts sent, 3 cited; C2 graph route; C3 recall 0.67. On `a5`: router 0 of 5 (infrastructure), off 3 of 5. |
| Narrow, M7 | 1 of 1 | 0 facts sent. On `a5` it `timed_out`. |
| `a6` graph off, M1, M4, M8, M16, C1, run 1 | 3 of 5 | M1, M4, C1 pass; M8 recall 0.8, M16 recall 0.67 |
| `a6` graph off, same five, run 2 | 3 of 5 | M4, M16, C1 pass; M1 recall 0.5, M8 recall 0.8 |

Over the 36 questions both runs share, with the five failed router answers replaced by these reruns:
- Router 21 passes; `a5` off 17; SPEC-105 off (cut 13, prompt `a3`) 20; SPEC-105 on 18.
- Without M1 and M2 (34 questions): 20, 16, 18, 16.
- The router is better than `a5` off on M16 to M19, C2 and C5, and worse on M7 and M21. These are single runs, within one
  run's variation.
- The narrowed graph found facts on 2 of the 7 narrowed answers (M8 3 facts, M19 4 facts) and none was cited.

Completing runs on `0c5ce62` (prompt `a6`, check `c2`), on the product session's word of 2026-12-15 not to narrow the
criterion. Both exited 0 with no `stopped` and no failed answer; the planning session's figures were matched against its
records by a read-only verifier (Sonnet):
- Graph off on C12, C13, C14 and C15, the four questions the stopped `a5` run did not reach: 1 of 4 passes (C12). C13 and
  C15 fail on recall (0.33); C14 has full recall and is trapped. Graph off over all 40 (36 on `a5`, 4 on `a6`): 18 of 40.
- Narrowed graph on all 15 questions of type `multihop`, `provenance`, `history` and `current`: 5 of 15 pass (M4, M13,
  C1, C2, C12). 37 facts sent, 7 cited; at most 9 on one answer; 8 of the 15 got any fact; `seedsPassage` 0 on all; depth 1
  on 14, 0 on C3.
- Per kind on the same 15 (narrow `a6` / off / router / SPEC-105 off / SPEC-105 on): current 2/3/2/3/2, history
  0/1/0/2/0, multihop 3/3/4/2/3, provenance 0/0/1/0/1; all 15: 5/7/7/7/6.
- The prompts differ between runs: graph off ran on `a5` for 36 questions and `a6` for 4, the narrowed graph ran on `a6`,
  and the router ran on `a5` with its five failed answers rerun on `a6`. The modes are not compared on one prompt.
- Spend of these two runs: real charges USD 0.054 (reranker 0.0374, embedder 0.00001, answers 0.0165); judge estimate
  USD 0.5955, on the owner's subscription.

The per-kind bar is not met. The narrowed graph is below graph off and the router on these kinds, and its facts are
rarely cited.

Measured: yes, as above. The owner's per-kind bar met: no. On the 36, the router (on `a5`, with its five failed answers
rerun on `a6`) passes 21 against 17 for graph off on `a5`; four of the router's passes come from the `a6` reruns, so the two
are not on one prompt. The router does not beat the better of SPEC-105's two modes on each kind. The decision whether the router stays
on is the owner's, and it is not recorded here.

Spend of T-119, counted apart as the owner ruled on 2026-12-15 (caps count real charges only; the judge runs on his
subscription):
- Up to the judged reruns on `0c5ce62`, which these figures include (the planning session's account): real charges about
  USD 0.53 (providers 0.516, enrichment of the Spanish note 0.007, the first stand 0.0014, the router probe about 0.006);
  judge estimate about USD 2.551. The probe's own log reads about USD 0.0014 for its 6 calls (the work log of
  2026-12-14); the planning session books about 0.006 for it. Seven answer and route calls had no cost figure; booked at
  the per-answer cap they would add 0.14.
- The two completing runs of AC-14: real charges USD 0.054, judge estimate USD 0.5955.
- In all: real charges about USD 0.58; judge estimate about USD 3.15, apart.

State of the months stand after the Spanish note was removed (the baseline for T-128): 29 notes and 216 units held and
searchable; 1 note row, 3 units and 16 vectors of the Spanish note remain with no holder; `graph.sqlite` unchanged
(SHA-256 `8c42e209…65cc`); the Lake keeps the item and its two enrichment passes as history.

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

### 2026-12-15 · Orchestrator · the judged reruns of AC-14
- The reruns on `0c5ce62` (prompt `a6`): 16 answers, no failure. Router on M24, M25, C1, C2, C3: 4 of 5; narrowed M7: 1 of 1,
  0 facts sent; `a6` graph off on M1, M4, M8, M16, C1: 3 of 5 in each of two runs.
- Over 36 questions the router passes 21 against 17 for `a5` off, 20 for SPEC-105 off and 18 for SPEC-105 on; the owner's
  per-kind bar is not met, and the decision whether the router stays on is the owner's.
- SPEC-091 AC-4 (a Russian question over a Spanish schedule) passes.
- Spend of T-119, counted apart: real charges about USD 0.53 (providers 0.516, enrichment 0.007, first stand 0.0014, router
  probe about 0.006); judge estimate about USD 2.551 on the owner's subscription. The final reruns: real about 0.014,
  judge 0.4498.
- The months stand's state after the Spanish note was removed (29 notes, 216 units held; `graph.sqlite` unchanged) is the
  baseline for T-128. AC-15's log grep was made on the stands' logs and it is ticked. AC-14 is completed as written by two
  more runs (below), on the product session's word.

### 2026-12-15 · Orchestrator · AC-14 completed as written; closed
- On the product session's word, the two missing runs were made on `0c5ce62` (`a6`): graph off on C12 to C15 (1 of 4),
  and the narrowed graph on the 15 questions of the kinds that moved (5 of 15). Both exited 0, with no stop and no failure.
- The per-kind bar is not met, and the runs used different prompts (graph off mostly on `a5`, narrow on `a6`, the router
  on `a5` with its five failures rerun on `a6`). Whether the router stays on is the owner's question.
- Spend of these runs: real charges USD 0.054; judge estimate USD 0.5955, apart.
- Every criterion is accepted with its evidence; the task moves to `done`.
- Deviations: AC-14's modes ran on different prompts, because the prompt changed during the task (`a4`, `a5`, then `a6`).
  Its graph-off figure joins a stopped `a5` run (36 questions) and an `a6` run of the other 4. Its spend is split into real
  charges and the judge's estimate, by the owner's rule of 2026-12-15, not into router, answer, check and selection. AC-2's own question strings are checked by one direct call of `script_of`,
  not by a suite test.
