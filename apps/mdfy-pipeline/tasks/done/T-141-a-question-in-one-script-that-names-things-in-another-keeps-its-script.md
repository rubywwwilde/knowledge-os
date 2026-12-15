---
id: T-141
title: A question in one script that names things in another keeps its script
status: done
roadmap: R-07
spec: SPEC-106
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A Russian question that names things in Latin, «Кто CTO в Qadam AI?», is read as Latin today and its Russian answer is
refused `wrong_language`; «Who is Тимур Беков?» is read as Cyrillic the same way. After this task the word that opens a
sentence counts as the question's language, so both are answered in their own script. The answer's side of the rule does not
change. Done before the next task that changes the answer's prompt (the answer keeps the passages' details).

## Acceptance criteria

Set by SPEC-106's Amendment 5.

- [x] AC-18
- [x] AC-19
- [x] AC-20

## Evidence

Code: the commit that closes this task, on top of `ac599b0` (its `answer.py` sha256 prefix `7efa4310`). Reviews: Opus and Sonnet in three rounds (the build, with findings from both; the review fixes; the one test fix), both
  passing the last two; their reports are in the
orchestrating session's notes, outside the repository. Spec: Amendment 5, `ready` after three Verifier readings (Opus).

- AC-18: `apps/search/tests/test_script_openers.py`, 60 cases: every question of the examples table and of the known limits
  at its "After" result, the answer side's nine inputs, `other_script` (Amendment 3's cases, the tie case in both orders, the
  `Damu` / `Roadmap` passage), the `ValueError` for both keywords, and three answers through the stub provider («Кто CTO в
  Qadam AI?», «Who is Тимур Беков?», «Когда Series A у Qadam?»): `answered`, `question_script` and `answer_script` as stated,
  `retried` 0, `prompt_version` a6, `check_version` c2 from `ANSWER_CHECKED`, and the last line of both messages naming the
  script. With `01d6b88`'s `answer.py` put back, 25 failed: the 17 table rows whose result changes, the two limits that
  flip, the `ValueError`, the `other_script` test, the three stub answers (`rejected`, `wrong_language`) and the one changed
  assertion of `test_router_and_select.py` («Owner: Марат Султанов.», question side, now `latin`). The Opus reviewer
  compared the rule on 600,000 random mixed-script texts with its own version written from the amendment (question and
  passages sides) and with `01d6b88` (answer side): no difference.
- AC-19 (the planning session, months stand started from this tree, MCP `answer`, `graph: false`, each asked once): «Кто CTO
  в Qadam AI?» op `db541a9d…` `cyrillic` → `cyrillic`, `answered`, `other_script` false; «Когда Series A у Qadam?» op `de9140a8…` `cyrillic` → `cyrillic`, `not_found`, `other_script` false; «Кто CTO и CFO в Qadam AI?» op `7ec0ad88…` `cyrillic` → `cyrillic`, `answered`, `other_script` false; «Who is Санжар
  Темиров?» (an invented co-founder of the corpus, chosen by the planning session from the invented world's definition; the answer
  found him in the notes) op `9b030eb6…` `latin` → `latin`, `answered`, `other_script` true (its
  passages are Cyrillic). All `retried` 0, `prompt_version=a6`, `graph_decided_by=request`, `reason=-`, one
  `MCP_ANSWER_READ` each, `index.complete` true, no `wrong_language` in the log. Before this change the four read `latin`,
  `latin`, `latin`, `cyrillic`. Real charge USD 0.0090 (0.0028, 0.0014, 0.0025, 0.0022), no call without a cost figure, no
  judge. `script_of` on the 40 control questions, no model call: `cyrillic` for all 40 before (`01d6b88`) and after; none
  changes.
- The page, in a real browser (the planning session, months stand from this tree, Chromium): «Кто CTO в Qadam AI?» on
  `/search`, its answer written by the page itself: `answered`, 3 statements from 8 passages, each "checked against the
  source"; no "another language" words; `ANSWER_WRITTEN` op `cf2e6b48…` `question_script=cyrillic`
  `answer_script=cyrillic` `retried=0` `other_script=false` `reason=-`, `graph_decided_by=router` (the page sends no
  `graph`), graph off; no console error (screenshot). Real charge USD 0.0028.
- AC-20: one recorded run on this tree, 2026-12-15 from 15:09Z (load average 16.3 at its start): `uv run --locked pytest`
  in `apps/search` 801 passed, 5 skipped; `pnpm check` exit 0; `pnpm test` exit 0, lake 141, server 985, web 337 and the
  web end-to-end 94; then, as separate commands at 15:21Z, `gm.py check` 0 errors and `git diff --stat 01d6b88` with T-128's closing records
  (`ac599b0`: its task file, SPEC-068 and DEC-094) left out: `answer.py`,
  `apps/search/AGENTS.md`, `test_router_and_select.py` (the one assertion), the new `test_script_openers.py`, and the
  records SPEC-106, DEC-093's pointer line, `STATE.md` and this task. The prompt, its versions, the log's fields, the
  answer's side and every request and answer shape are unchanged; no lock file changed.
- Seen in AC-19's answers, outside this task: «Кто CTO в Qadam AI?» answered correctly and added two statements about
  another company's CTO change; «Кто CTO и CFO в Qadam AI?» gave the CFO as missing. Both are about what the answer keeps
  from its passages, the next task's subject.

## Work log

### 2026-12-15 · Architect

Wrote SPEC-106 Amendment 5 from the product session's instruction ("a capital that opens a sentence is grammar, not a
name"), checked the rule on the amendment's examples and on the current search suites with the rule substituted for
`script_of` (no model call, no code changed). `status: ready` stays; the amendment waits for a Verifier's reading before
any code.

Settled the 8 non-blocking notes of the Verifier's reading 1 in the amendment's text (its "Notes of reading 1 settled"
line): set 1 gains a tie step, the script of the last opener, before the letters; the known limits, `other_script`'s flips,
AC-18's failing cases, AC-19's Trace and AC-20's records are corrected; DEC-093 has a pointer line. Re-checked the rule on
every example and on the whole search suite with the rule substituted (no model call, no code changed).

Settled reading 2's blocking finding (step 3 counts only capitalised openers; four lower-case-first questions added as
examples and AC-18 cases) and its two notes (`passages=True` beside `answer=True`; two more AC-18 cases). Re-checked every
example, limit and the whole search suite with the rule substituted.

### 2026-12-15 · Implementer

Built Amendment 5 in `apps/search/src/kos_search/answer.py` (`openers_of`, `script_of(text, answer=False, passages=False)`, `other_script` passes `passages=True`), tests first in `apps/search/tests/test_script_openers.py` (57 cases; 25 failed at `01d6b88` with the one changed assertion in `test_router_and_select.py`), `apps/search/AGENTS.md` phrase on `script_of`. Not committed; review and check are next.

### 2026-12-15 · Implementer (review findings)

Applied both reviews: `marked_words` computes the opener flag in the same pass as `words_of` (which keeps its signature), `script_of` has no duplicated unpacking and one `_leaders` helper for the ranking steps, `other_script`'s docstring and `apps/search/AGENTS.md` say the passages count openers without the last-opener step, the stub test no longer compares a constant, the table's "today" column is marked as documentation, and the three added known limits are in `LIMITS` (60 cases in `test_script_openers.py`). Behaviour unchanged.

### 2026-12-15 · Orchestrator · second review round

Both reviewers (Opus, Sonnet) passed the review fixes; the Opus reviewer found the stub test's comment wrong (the meaning check does run, `check_state=not_needed`, and `ANSWER_CHECKED` carries `check_version=c2`). The Orchestrator replaced the comment with `checked(err)["check_version"] == "c2"`; `test_script_openers.py` 60 passed. The live check (AC-19) is with the planning session.

### 2026-12-15 · Orchestrator · checked; closed

- The planning session ran AC-19 on the months stand from this tree (`answer.py` sha256 prefix `7efa4310`, its diff
  `1f2ab5ca`); its result file was checked by a Sonnet verifier. Its records are outside the repository.
- Every criterion is accepted with its evidence; the task moves to `done`.
- Deviations: none in the code. Verification: AC-20's diff against `01d6b88` leaves out T-128's closing records, committed
  between them in `ac599b0`. The criteria are ticked by the Orchestrator: AC-18 on the two reviewers' runs of the tests,
  AC-19 on the planning session's live check (run as the Verifier and checked by a Sonnet verifier), AC-20 on the recorded
  run. The Deviations line stands here, in the closing entry, as for the other tasks of this line.

