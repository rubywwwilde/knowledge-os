---
id: T-129
title: The answer keeps the details of the passages it was sent
status: done
roadmap: R-07
spec: SPEC-106
created: 2026-12-15
updated: 2026-12-15
---

## Goal

T-119's measurement lost items the model had been sent: initials, surnames, dates, formats, a list cut short, a corrected
date given as current, and an AI assistant's advice given as the user's own rule; T-141's live check saw another company's
CTO change added to «Кто CTO в Qadam AI?». After this task the answer's prompt asks for the details of the cited
passages, the later of a corrected value, who speaks, and statements that answer only the question asked, without
refusing answers it gave before, and a rejected answer's log line says what shape the model's reply had. Prompt `a7`
(Amendment 6) was measured and not adopted as written; prompt `a8` (Amendment 7) is `a7` with `a6`'s count line.

## Acceptance criteria

Set by SPEC-106's Amendment 6 (prompt `a7`): measured 2026-12-15 and not adopted as written. Closed as the product
session ruled at T-129's close (see the work log):
- [x] AC-21 · closed as superseded by [Amendment 7](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-7-2026-12-15--prompt-a8-takes-back-1-to-5-statements-and-a-rejected-answer-logs-the-shape-of-its-reply) and [Amendment 8](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-8-2026-12-15--with-no-links-sent-a-statements-facts-is-ignored-and-the-statement-is-kept) (built for `a7`)
- [x] AC-22 · closed as superseded by [Amendment 7](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-7-2026-12-15--prompt-a8-takes-back-1-to-5-statements-and-a-rejected-answer-logs-the-shape-of-its-reply) and [Amendment 8](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-8-2026-12-15--with-no-links-sent-a-statements-facts-is-ignored-and-the-statement-is-kept) (not passed: the targets, controls and form lines failed)
- [x] AC-23 · passed (see Evidence)
- [x] AC-24 · closed as superseded by [Amendment 7](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-7-2026-12-15--prompt-a8-takes-back-1-to-5-statements-and-a-rejected-answer-logs-the-shape-of-its-reply) and [Amendment 8](../../docs/specs/SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md#amendment-8-2026-12-15--with-no-links-sent-a-statements-facts-is-ignored-and-the-statement-is-kept) (`a7` is not adopted)

Set by SPEC-106's Amendment 7 (prompt `a8` and the reply's shape in the log).

- [x] AC-25
- [x] AC-26
- [x] AC-27 (accepted on the closing condition of Amendment 8, SPEC-106 "How T-129 closes"; measured: X1 clean in 3 of 3 and no empty answer; C2 refused in 2 of 3, which Amendment 8 answers; M25-b's and X2-b's form lines are read on content by Amendment 8, see "Known spread")
- [x] AC-28
- [x] AC-29

Set by SPEC-106's Amendment 8 (with no link sent, a statement's `facts` is ignored and the statement kept). T-129 closes
when C2 has no refusal (AC-32), X1's three `a8` asks are clean (measured) and X2 and M25 pass on content.

- [x] AC-30
- [x] AC-31
- [x] AC-32 (on the three asks over the answer route; the page ask took the path with links, see Evidence)
- [x] AC-33

## Known spread

Seen in Amendment 7's `a8` measurement, 1 of 3 asks each. They concern the answer's form, not its facts, and are not a new
round.
- **M25 ask b:** it says the board is not yet set as statements, with no `missing` (`reply_missing_chars 0`). It names no
  board member.
- **X2 ask b:** it gives "the CFO is not named" as a cited statement, so `missing_outcome` is `covered`, not `kept`. It names
  no one as the CFO.
- **The form drifts under `a6` too.** The replay's `a6` control answered M25 with statements (`answerable` true) where
  Amendment 6's `a6` asks had given `not_found`; both of the replay's `a6` replies still kept a `missing`.

## Evidence

Code: the commit that closes this task, rebased onto the current `main` (`answer.py` sha256 prefix `09845f49`).
Reviews: Opus and Sonnet on each build, both passing the last round of each (`a7` in two rounds; `a8` and its shape fields in
two rounds; the validator fix in one round, whose three low findings are applied: two in records, and the third, a test case, is met by
the direct `check()` test named under AC-30). Specification:
SPEC-106 Amendments 6, 7 and 8, each `ready` after an Opus Verifier reading (6 and 7 in two readings, 8 in one). The
measurements and checks are the planning session's and the Verifiers' records, outside the repository.

- AC-23: the probe of the meaning check `c2` on 12 pairs, run twice on each tree: on `a0102a2` 10 of 10 faithful pairs
  `supported` both times, on the `a7` tree 10 of 10 and 9 of 10, and both drifted pairs `contradicted` in every run, so no
  faithful pair fails in both runs on either tree. USD 0.0060. It carries over, since `a8` changes neither the meaning check
  nor its request.
- AC-25: the `a8` count line is byte-equal to `a6`'s (`a0102a2`); the six named assertions moved; `test_prompt_a7.py` became
  `test_prompt_a8.py`. Both reviewers compared the line by script.
- AC-26: `test_answer_reply_shape.py` (24 cases at the `a8` build): the six fields on an answered, a rejected, a retried, an
  invalid and a null-content reply, `reply_cites` counting entries ([1], [1, 5], [2] give 4), every `reply_error` code
  reached (`other` by a direct validator test), a hedged call, the widest line (1,189 characters) under the relay's 4,096,
  and no reply text in the log, searched raw, as the log escapes it and by a marker word. `Search.test.ts` relays the line
  (51 passed). The Opus reviewer's mutations: logging reply text fails 6 tests; reading `reply_error` whatever the outcome
  fails the hedged test, which passed 120 of 120 runs idle and under load.
- AC-27: 7 questions, 3 asks each, graph off, on the months stand with `a8` (`answer.py` `376101d0`). Required items found per
  ask, of 18 in the sent passages: by anchor alone `a6` 11.5, `a7` 12.5, `a8` 13.7; with the judge for what anchors left,
  13.5, 14.0, 15.0. No `no_statements` in 21. X1 clean in 3 of 3 («Жумабаева» with CTO in one statement; no Orda, Bastau or
  Арман item). C7 «Айгерим С.» held in 3 of 3; M11 «Кожахметов» is named in 3 of 3, but in ask b only as the August contractor,
  which the judge counts absent. C2 was refused `removed_fact` in 2 of 3, with
  `reply_facts_listed` equal to the statement count: the model copied `cites` into `facts`. Amendment 8 answers it (AC-30
  to AC-32). M25-b and X2-b: see "Known spread". Every `ANSWER_WRITTEN` carried the shape fields; no call without a cost
  figure; index complete. Real charge USD 0.058; the judge USD 0.83 at list price, apart.
- AC-28: X1 on the page in a real browser on the `a8` tree: op `31b46da9…`, `prompt_version=a8`, three statements about Qadam
  AI, no Orda statement, `reply_answerable` true, `reply_facts_listed` 0, `reply_cites` 5, `reply_statement_chars` 312,
  `reply_missing_chars` 0 and `reply_error` `-`, no console message, a screenshot. USD 0.0026.
- AC-29: covered by AC-33's run on the final tree, which holds Amendment 7's change unchanged. `git diff --stat 4f84fea`
  (the `a7` build): 16 files, Amendment 7's and 8's code and tests and the records; no lock file.
- AC-30: `answer.py:765` keeps a statement and empties its `facts` when no link was sent. Two new tests (graph off;
  graph asked for and `none_found`) with a C2-shaped reply (four statements, `facts` equal to `cites`): answered, 4 kept,
  `removed_fact=0`, every `facts` empty, `reply_facts_listed=4`. With the fix reverted, 4 tests fail (the two new, the two
  moved). The links-sent case that still removes an unsent number is met by the direct `check()` test at
  `test_answer_graph.py:205`, the function the stub path calls. The Opus reviewer's nine mutations were all caught.
- AC-31 (offline, no model call; a Sonnet Verifier): the replay's stored C2 replies through the real validator and check,
  `b0f5a1a`'s code against the fixed tree. `a7`, `c` and `g`: refused with `removed_fact` 4, 3 and 4 before; answered with
  4, 3 and 4 kept and every `facts` empty after. The controls `a`, `b`, `a6` and `f` are unchanged.
- AC-32 (live, the same Verifier, `answer.py` `09845f49`): C2 three times over the answer route with the graph off, all
  answered with `removed_fact` 0: ask c listed `facts` on all four statements (`reply_facts_listed=4`) and kept all four with
  `facts` empty; asks a and b listed none; ask b lost one statement to the meaning check (`unsupported`). All three have
  `index.complete` true, `prompt_version=a8`, `graph_decided_by=request` and `graph=off`. The anchors of the round
  (`q_round_2`, 600 000), the second cheque (`q_amt_2`, 50 000) and the hop (`marat_check`, 100 000) are in all three,
  settled by anchor, so no judge ran. The index's content fingerprint (SHA-256 of the units' content ID, unit ID and text,
  in order) is `29572a7a9999d7f5…`, the one recorded at Amendment 7's measurement. Asks a and b were sent a different
  eighth passage than ask c (`passage_bytes` 6085 against 6454), from the live search; 8 passages each time. The asks used
  the Verifier's own script with the runner's flow (search, then answer with `graph:false`) rather than the frozen runner.
  The page ask (op `142246a0…`) was answered with `removed_fact` 0 and no console error, but the router used the graph (one
  link sent), so it shows the path with links unchanged rather than the fix. Real charge USD 0.0106.
- AC-33: one run on the committed tree after the rebase onto `main`, 2026-12-15 18:57Z to 19:09Z: `apps/search` 853 passed,
  5 skipped; `pnpm check` exit 0; `pnpm test` lake 141, server 1,115, web 369 passed, web end-to-end 93 passed and 1 failed
  under a load average near 20; the end-to-end suite alone, run again at once, passed 94 of 94. The failing test's name was
  not kept; T-129 changes nothing the web app runs. `gm.py check` 0 errors. The same run before the rebase (18:41Z to
  18:51Z) passed in full: lake 141, server 986, web 337, web end-to-end 94. `git diff --stat a0102a2`:
  STATE.md, SPEC-106, this task, `apps/search/AGENTS.md`, `answer.py`, the search tests (`stub.py`, `test_answer.py`,
  `test_answer_graph.py`, `test_answer_reply_shape.py`, `test_prompt_a6.py`, `test_prompt_a8.py`,
  `test_router_and_select.py`, `test_script_openers.py`), `Search.ts` and `Search.test.ts`. No lock file changed. `git diff --stat b0f5a1a` (Amendment 7's build): 7 files,
  Amendment 8's scope (`answer.py`, the two test files, `apps/search/AGENTS.md`, SPEC-106, this task and STATE.md).
- Spend: real charges USD 0.255 of the approved 0.62 (Amendment 6's measurement 0.172, the replay 0.0146, `a8` 0.0576, the
  fix 0.0106); the judge, on the subscription, apart at list price (about USD 3.77 over the task).

## Work log

### 2026-12-15 · Architect

Wrote SPEC-106 Amendment 6 from the planning session's failure analysis of T-119 ("sent but not used", 18 rows) and the
product session's instruction on T-141's two observations; checked in the invented world and its 30 texts that Qadam AI has
no CFO, so «Кто CTO и CFO в Qadam AI?» is a control that stays a half-answer. No code changed, no model called. `status:
ready` stays; the amendment waits for a Verifier's reading before any code, and its paid runs for the product session's
approval of the real-charge figure (upper USD 0.56 then; see below).

### 2026-12-15 · Architect

Settled reading 1 of Amendment 6 (2 blocking, 7 notes) in the text: the reminder line carries the rules' conditions; C1 and
C2's hop outcomes measure the multihop answers; `test_answer_graph.py:131` is in scope; a headroom target line, bounds on
the checks' removals and on noise, the entity outcomes' units, the judge by its pilot commit, the probe's spend reported. The
set is 16 questions: real charge typical about USD 0.18, upper USD 0.62; the judge's list-price estimate USD 2.7 typical,
5.4 upper, apart. Waits for the Verifier's check of the corrected lines.

### 2026-12-15 · Implementer

Built Amendment 6's prompt `a7` in `apps/search`, from the three fenced blocks, word for word. `answer.py`: `PROMPT_VERSION` is
`a7`; `PROMPT_HEAD` has the "1 to 5" line in place of the "2 to 5" line and the four new rules after the line on citations
(before the quoting rule); a new constant `REMINDER` holds the user message's reminder line, which `messages_for` adds after
the passages and the links block, one empty line before it, so the script instruction stays the last line of both messages
and, with no script, the reminder is the last line; the docstrings name `a7`. Tests: the seven assertions of AC-21 moved
(`test_answer.py:337`, `test_answer_graph.py:125`, `:251` and the test name at `:124`, `test_router_and_select.py:125`,
`test_script_openers.py:139`, `test_prompt_a6.py:47`; `test_answer_graph.py:131` now ends with the links block, one empty
line and the reminder), and the new `test_prompt_a7.py` (20 cases: the lines word for word and once each, `a6` held as literals
and equal with the edits undone, the three shapes, the half-answer, the graph answer, the retry, the check's and the router's
bodies, the session header, the log's `a7` and `c2`, `AGENTS.md`). `apps/search/AGENTS.md`: "its prompt `a6`" is `a7`, with a
few words on what it adds. No model called; no dependency changed; `STATE.md` and the specification not changed by the Implementer, the scenarios untouched.
Deviations: none from the amendment; the `a6` literals include the unchanged `PROMPT_LINKS` and `PROMPT_TAIL`, so the
comparison is byte for byte over the whole system message, not the head only.

### 2026-12-15 · Architect

Wrote SPEC-106 Amendment 7 from Amendment 6's measurement, the planning session's diagnosis and its verification, and the
replay of 28 exact requests (outside the repository). Amendment 6 is recorded as measured and not adopted as written. Prompt
`a8` is `a7` with `a6`'s count line "2 to 5 short statements": in the replay, the prompts with "1 to 5" refused 6 of 16
calls, and those with "2 to 5" none of 12. The risk is named: X1's guard against another company's statements now rests on
the question-only rule alone. `ANSWER_WRITTEN` gains the reply's shape on every layer: `reply_answerable`, the counts of
statements listing `facts`, of cites, of statement and `missing` characters, `reply_error` for a reply that failed
validation, and the `first_*` set for a retried answer's first reply. `Search.ts` learns the thirteen keys. The reply's text is
not logged on any layer, by the product session's decision (it would break `07-ldd.md` rule 5 and search's log rule for one
case like M16); M25 passes as `not_found` or answered with a `missing` and no invented board member. The
measurement is the after side only: 7 questions (C2, C10, M25, X1, X2, C7, M11), two asks, compared with Amendment 6's `a6`
and `a7` sides. Real charge typical about USD 0.04, upper 0.15, from the about 0.43 left of the approved 0.62; the judge's
list-price estimate is USD 0.57 typical, 1.34 upper, apart. No code changed, no model called. The amendment waits for a
Verifier's reading. The paid runs wait for the product session's approval of the figure.

### 2026-12-15 · Architect

Settled reading 1 of Amendment 7 (2 blocking, 6 notes) together with the owner's rule for answer measurements of the same
day (recorded outside this module). `reply_cites` counts the entries of the cites lists, with a worked value in AC-26. "The measurement" now says,
for each pass line, whether the log, an anchor, the judge or the Verifier's reading settles it, and gives the matching rules.
AC-27 has 7 questions × 3 asks; its closing lines are no new refusal and no Orda mix-up, and C7's and M11's held gains are
reported to the product session. The `first_*` retry set is dropped under the freeze: six log keys remain. `reply_error` is
the last refusal recorded. `_Run` is in the scope, and a null `content` case is added. Real charge typical about USD 0.06,
upper 0.24, from the about 0.43 left; the judge's list-price estimate is USD 0.55 typical, 2.10 upper, apart. No code
changed, no model called. Waits for the Verifier's check of the corrected lines and the product session's approval of the
figure.

### 2026-12-15 · Implementer

Built Amendment 7 as written, no commit, no model called.
- `answer.py`: `PROMPT_VERSION` is `a8` and the count line is `a6`'s again, byte for byte. `answer_validator` builds one validator
  per call that records the code of its last refusal in `validate.code` (`envelope`, `content`, `json`, `shape`, `missing`,
  `missing_parts`, `statement`, `kinds`, `integers`, `other`), by a `ValueError` subclass that carries the code; the message is
  never kept. `_Run` gains `reply` (the five shape fields of the reply the state was judged from, absent when no call returned
  a valid one) and `reply_error`. `Answerer.call` sets both from the first call, `Answerer.retry` sets `reply_error` from the
  retry's validator, and `call` replaces `reply` with the retry's when the retry's reply is valid. `Answerer.written` emits them
  after `statements_with_facts`. The docstrings name `a8`.
- Tests: the six assertions moved to `a8`; `test_prompt_a7.py` is `test_prompt_a8.py` (`git mv`), with `a6`'s count line, the
  comparison with `a6` taking back the four lines only, the documentation case, and a case that "1 to 5" is in no shape.
  `test_answer_reply_shape.py` holds AC-26's `apps/search` cases (21 tests). `tests/stub.py` gained one behaviour key,
  `raw_body`, so a test can send a 200 whose body has no `choices`, a null `content` or is not an object.
- `apps/search/AGENTS.md`: "its prompt `a8` (2 to 5 statements; ...", Amendments 6 and 7, and the "Log" paragraph names the
  shape fields as a flag, counts and a code, never text.
- Server: `Search.ts` has the six keys (`reply_answerable` a flag; `reply_facts_listed`, `reply_cites`, `reply_statement_chars`,
  `reply_missing_chars` counters; `reply_error` a code) with a comment naming Amendment 7. `Search.test.ts` has the relay case
  (a line with every field kept; `reply_cites=-1`, `reply_answerable=maybe`, an empty or 65-character `reply_error` and a
  non-numeric count dropped whole).

After review (tests only, `answer.py` unchanged): `quiet()` also searches each text as `log.py` writes it and a marker `zqx` held by every invented reply; a hedged-call test (first attempt refused after the hedge started, the hedge valid) and cases for `missing` and `missing_parts`; `other` is reached by a unit test only (the Python 3.14 JSON parser takes deep nesting, so no stub reply reaches it).

Deviations: none from the amendment's text. Three readings are recorded here. (1) `reply_error` is `-` whenever the outcome is
not `bad_answer` (a timeout, a status, a non-object 200), and for a hedged call the validator's last recorded code is used, as
the amendment says. (2) With a retry whose call is not a `bad_answer` (a timeout, say), `reply_error` is `-` (the last answer
call) and the shape is the first reply's. (3) The `other` code covers any exception the validator's own steps do not name.

### 2026-12-15 · Architect

Wrote SPEC-106 Amendment 8 from the `a8` measurement (outside the repository) and the product session's decision: `a8`
stays. With no link sent (`facts_sent` 0, which covers the graph off and a graph asked for but not used), `check()` ignores a
statement's `facts` and keeps the statement. The kept statement carries an empty `facts`, so the web app and MCP see none of
those numbers. `reply_facts_listed` still shows a copied `facts`. The path with links sent is unchanged, and no version or
log field moves.

Criteria AC-30 to AC-33:
- a stub test that fails before the fix;
- the replay's three stored C2 replies (`a7`, `c`, `g`) run offline at no cost; `a8`'s own C2 replies are not stored;
- C2 × 3 live plus a page ask: real charge typical about USD 0.01, upper 0.04, from the about 0.38 left of the approved 0.62;
  the judge's list-price estimate is USD 0.12 typical, 0.25 upper, apart;
- the suites and the scope.

Recorded M25-b and X2-b as known spread, and the closing condition. No code changed, no model called. Waits for a Verifier's
reading, then the product session's approval of the figure.

### 2026-12-15 · Implementer

Built SPEC-106 Amendment 8, the validator fix, as the specification and Verifier reading 1 give it.
- `apps/search/src/kos_search/answer.py`, `check()`: with no link sent (the map of sent links is empty) a statement's own `facts` is
  read as an empty list, so nothing is judged as `fact`, nothing counts in `facts_cited`, `facts_uncited` or `statements_with_facts`,
  and the kept statement carries `facts` empty. One line plus the docstring. With links sent nothing changes. `reply_facts_listed` is
  read from the reply before the check and still shows what the model wrote. No version moved; no log key added.
- Tests: new C2-like case (four statements, `facts` equal to `cites`, graph off) in `test_answer_reply_shape.py`; the same reply with
  `graph=true` and a read that finds no link (`none_found`, `facts_sent=0`) in `test_answer_graph.py`; both end `answered`, four kept,
  `removed_fact=0`, every `facts` empty, `reply_facts_listed=4`, `reply_cites=7`, and keep the `zqx` marker and `quiet()`-style checks.
  Moved: `test_answer_graph.py` line 206 (now four kept, `removed["fact"]` 0, `facts` empty), and the first assertion of
  `test_facts_listed_with_the_graph_off_are_counted_as_entries_not_as_values` (now `answered`, three kept, `removed_fact` 0; an
  answered shape has no `reason`, so the `reason` pair is gone). Links-sent tests, including line 205, are unchanged.
- Failing first: with the fix reverted once, the four tests above fail (two new, two moved) and the other 86 of the two files pass;
  the fix was restored and they pass.
- `apps/search/AGENTS.md`: one clause in the answer's paragraph (with no link sent a statement's `facts` is ignored and the statement kept), added on the coordinator's word.
- Suites: the four covering files 167 passed; the whole `apps/search` run 853 passed, 5 skipped (849 + 2 new tests and 2 moved assertions, matching the Verifier's model of the fix).
  `gm.py check .`: 0 errors, 4 notes (map and STATE length, drift audit due, owner questions).

Deviations: The none_found test sits in `test_answer_graph.py`, not beside the
shape tests, because that file's `make` fixture builds the graph.

### 2026-12-15 · Orchestrator · checked; closed

- `a8` stays (the product session's decision): it beats `a6` on found items (13.7 against 11.5 per ask by anchor), gives no
  empty answer and keeps X1 clean. C2's refusal is fixed in the check (Amendment 8), not in the prompt.
- T-129 closes on Amendment 8's condition: C2 has no refusal (AC-32), X1's three `a8` asks are clean (AC-27), and X2 and M25
  pass on content (see "Known spread").
- Deviations: Amendment 6's criteria AC-21, AC-22 and AC-24 are closed as superseded, not passed (the product session's
  ruling, next entry). AC-27 is accepted on
  Amendment 8's closing condition, not on its own C2, X2 and M25 lines. AC-32's page ask could not take the graph-off path,
  since the page sends no graph setting and the router used the graph; the three asks over the answer route cover the fix,
  and they ran through the Verifier's own script with the runner's flow, not the frozen runner.
  AC-30's links-sent case is met by the direct `check()` test, not by a stub graph answer.
  AC-29 is covered by AC-33's run. The criteria are ticked by the Orchestrator on the reviewers' runs, the planning
  session's measurements and an independent Verifier's checks.

### 2026-12-15 · Product session · ruling on Amendment 6's criteria

- AC-23 passed, and is ticked as passed with its evidence. AC-21, AC-22 and AC-24 are closed as superseded by Amendments 7
  and 8. The product session's call at T-129's acceptance, recorded without a review round.

## Later findings

Small findings of T-129, outside `a8`; each is a small step of its own when it is taken up.
- **The `facts` line is sent with no links.** It reads "lists the numbers of the links …" even when no links are sent. With
  "1 to 5", the model copied `cites` into `facts` and the check removed every statement (C2 after-b). Replay variant `f`'s
  line, "`facts` is an empty list: no links are given with these passages.", left it empty. Amendment 8 defuses it in the
  check, since the statement is kept whatever `facts` holds. The prompt's line stays as it is, by the product session's
  decision.
- **C7's full-name rule cannot fire.** Its condition, "with the same topic", never holds: 9 of the stand's 30 notes have no
  topic, including all 6 chat exports. A chat export could take its `"name"` as its topic at indexing.
- **An empty answer could be "not found".** A reply with `answerable` true and no statements is, by its content, a not-found
  reply. The check could map it to `not_found` with its `missing`, in place of `rejected no_statements`.
- **M16's online format.** The meaning check removed the statement that kept the online format, as `overstated`, in 3 of 4
  asks (one on `a6`). The removed text is not logged, and the product session decided not to log text now.
- **A copied cite can match a sent link.** With links sent, a statement whose `facts` repeats its `cites` keeps any number that
  happens to equal a sent link's, so the page shows "joined through the graph" for a link the statement never used. This
  predates Amendment 8, which leaves the path with links unchanged (reading 1 of Amendment 8, note 4).
