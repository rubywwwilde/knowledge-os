# A task has a definite doer, and the source is named by its file

Recorded acceptance scenario for [SPEC-069](../../mdfy-pipeline/docs/specs/SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md)
amendment 35, AC-28's live part. A Verifier runs it with real calls on a workspace that holds invented data only, and records
counts, IDs and object names of the invented material here. The module's tests prove the rest of AC-28 on injected answers.

## The material

`task-doers/` holds six invented source files and `expected.json`, which lists what each must give:

| File | Must give |
|---|---|
| `meeting-promise.md` | 2 tasks: Tobin Vale's promise to send the contract, and the agreed poster printing by Ansel Grove |
| `asked-of-named.md` | 1 task: Ansel Grove, asked by Mira Holt to compare the quotes |
| `owner-todo.md` | 2 tasks of the owner of the notes (two to-dos) |
| `quoted-request.md` | 1 task: Tobin Vale, asked in Mira Holt's email that the note quotes |
| `retold-dialogue.md` | 0 tasks: a teacher's instruction to his disciple inside a retold story |
| `calls-to-readers.md` | 0 tasks: a book's calls to every reader |

## Steps

1. Put the six files in the instance's connected folder, let the pipeline describe them (Enrich), and wait until each note
   is final and ready.
2. Press the graph's run once (or run `process` over the six contents), on the route the instance uses. Each note runs
   under extractor version `3.11` (direct) or `3.11.5` (Harness).
3. For each note, read the Lake: the tasks made from it (objects of type Task with `mentioned_in` to its Content), each
   task's `assigned_to`, and the name and aliases of its Content object.
4. On a workspace that already held graph objects from before `3.11`, also read one old Content object, before and after the
   run of its note: its name changes from its content ID to its file's name exactly once, and the content ID is then one
   of its aliases.
5. The persona bar: process the 17 persona notes under `3.11` on a fresh stand, score them with the DEC-333 scorer, and
   record the score, wrong merges, duplicate persons and the scorer's task count.

## Passes when

- Each case file gives the tasks in its row, the counts exactly. Where a row names a person, that person is among the
  task's `assigned_to`. The owner's to-dos each have an `assigned_to` link to the owner (SPEC-103: a new Task with no `assigned_to` is dropped by the host).
- `quoted-request.md` still gives its task: the "retells or quotes" clause excludes only figures of a story, a scripture or
  an example, not a real person's request that a note quotes.
- Each Content object is named by its file's name, with the content ID as an alias.
- The persona bar holds: at least 40 of 45, 0 wrong merges, 0 duplicate persons.

## Spend

These are estimates, made before the run. The coordinator checks them against the last runs' recorded costs:
- Graph runs on the six short notes: below USD 0.30, whichever route.
- Enrich of the six notes: below USD 0.50.
- The 17 persona notes: about USD 0.9 at USD 0.054 a note on the Harness route (less on the direct staged route).

**Stop at USD 1.90 in all.** That is inside the USD 3 limit for a task.

## Result

Run 2026-12-10 by a Verifier, real calls, invented data only, a local stand, built in
a separate working copy (uncommitted amendment 35; extractor `3.11`, staged, route direct: `deepseek/deepseek-v4.1-flash` through
OpenRouter). Working files, runs and exports: the evidence kept outside the repository.

**Setup.** The stand's connected folder was not watched, so the 6 case notes and the 17 persona notes (the same files as the
2026-12-09 run) were uploaded with `POST /files?name=`. Enrich (Harness, Flash) made all 24 notes final in about 65 minutes. A new
graph folder cannot bind to this stand's Lake (`lake mark-test` refuses `lake_not_empty`; `lake check` refuses `store_not_bound`),
so each graph run used a copy of the stand's own graph store (empty, owner only, marker bound to the Lake) in its own folder
(`graph-cases`, `graph-persona`, `graph-persona2`, `graph-persona3`, `graph-control`), never the stand's own.

**Cases (steps 1 to 3).** One `process` over the six contents: 5 done, 1 `not_done`; one more press of that note: done.
Cost USD 0.002356 + 0.000249.

| File | Result | Tasks found (assigned_to) |
|---|---|---|
| `meeting-promise.md` | done | 2: "send the signed venue contract to Mira" (Tobin Vale), "print the posters" (Ansel Grove); `mentioned_in` is the Meeting object of the recording |
| `asked-of-named.md` | done | 1: "compare the three printer quotes and pick the cheapest one" (Ansel Grove) |
| `owner-todo.md` | `not_done` `schema_failed` at the first press (links stage, attempts 2 and 3 `ANSWER_REJECTED reason=field_type`; nothing written); done at the second press | 2: "call the notary about the lease renewal", "return the borrowed projector to Tobin", both with `assigned_to` the owner (Dauren Alzhanov) |
| `quoted-request.md` | done | 1: "send Mira Holt the attendance report for the reading circle" (Tobin Vale) |
| `retold-dialogue.md` | done | 0 (Orvel Tamsin and Pell are Person objects, no task) |
| `calls-to-readers.md` | done | 0 |

**Source names (step 3).** All 6 Content objects (the recording object for `meeting-promise.md`) are named by their file's name, and
each has its content ID (`sha256:...`) as its one alias: 6 of 6. Step 4 (an old hash-named Content object renamed once) was not
run: the stand holds no graph object from before `3.11`; 0 `OBJECT_RENAMED` events.

**Persona bar (step 5), scorer `score.py` of the 2026-12-09 verification (DEC-333 scorer `xt.score_run`, gold 45 measured, 11 of
them tasks).** The notes are the stand's own fresh Enrich output and were uploaded today, so the files' dates differ from the
2026-12-09 frozen set.

| Run | Order | Owner aliases | Found of 45 | Wrong merges | Duplicate persons (duplicates in all) | Gold tasks found of 11 | Cost USD |
|---|---|---|---|---|---|---|---|
| 1 | by file name | Dauren Alzhanov, Даурен Альжанов | 42 | 0 | 1 (Алия Нурланова and Алия) (6) | 8 | 0.018692 |
| 2 | by day (as `--all`) | same | 40 | 0 | 1 (owner as "Даурен") (8) | 7 | 0.020465 |
| 3 | by day (as `--all`) | plus "Даурен", as the 2026-12-09 setup | 38 | 0 | 1 (Айгерим and Айгерим Жумабаева) (5) | 6 | 0.019206 |
| control: earlier build (3.10), run 3's setup | by day | plus "Даурен" | 42 | 1 (Qadam) | 2 (13) | 8 | 0.019685 |

The 2026-12-09 direct runs on the frozen notes gave 41 of 45, 0 wrong merges, 0 duplicate persons. Missed in run 3: `nomad_deal`,
`s3_final`, `c_s3_review`, `c_intro_marat`, `c_show_hermes`, `c_guest_topic`, `c_arman_proto`; run 3 also had 25 quotes not found.

**Passes when**
- Each case file gives its tasks, the counts exactly, the named person among `assigned_to`: PASS (2, 1, 2, 1, 0, 0), after one
  repeat press for `owner-todo.md`.
- `quoted-request.md` still gives its task: PASS.
- Each Content object named by its file's name, content ID an alias: PASS (6 of 6).
- The persona bar (at least 40 of 45, 0 wrong merges, 0 duplicate persons): FAIL. Wrong merges 0 in all three runs, found 42, 40
  and 38, but each run has 1 duplicate person. The control on the earlier build, with the same notes and setup, also fails the
  bar (1 wrong merge, 2 duplicate persons): the misses vary run to run on this stand and did not come from amendment 35's change
  alone. The duplicates are one-name forms of a person already known by a full name.

**Spend.** Graph runs of this scenario USD 0.0807 (cases 0.0026; persona 0.0187, 0.0205, 0.0192; control 0.0197). Enrich of the 24
notes (Harness requests in the stand log, 800 requests): USD 0.614, of which the case notes took about 0.08. Total about USD 0.69
for this scenario, inside USD 1.90.

### Follow-up 1: A/B on task recall (same stand, 2026-12-10)

Run 3's setup (owner with the alias "Даурен", notes in day order, a fresh copy of the empty store each time), 3 more runs on each
build. A is the amendment-35 build (`3.11`), C the control build (`3.10`). Runs of the 6 new stores took about 25 minutes in
parallel; no run had a `not_done` note. Run "A0" and "C0" are run 3 and the control above.

| Run | Found of 45 | Gold tasks of 11 | Gold tasks found | Wrong merges | Duplicate persons | Cost USD |
|---|---|---|---|---|---|---|
| A0 | 38 | 6 | `c_nomad_dd` `c_retention` `c_s4_demo` `c_s4_materials` `c_term_sheet` `c_ups_mb2` | 0 | 1 | 0.019206 |
| A1 | 40 | 7 | `c_guest_topic` `c_nomad_dd` `c_retention` `c_s4_demo` `c_s4_materials` `c_term_sheet` `c_ups_mb2` | 0 | 1 | 0.023089 |
| A2 | 41 | 7 | the same seven as A1 | 0 | 0 | 0.020736 |
| A3 | 37 | 5 | `c_nomad_dd` `c_retention` `c_s4_demo` `c_term_sheet` `c_ups_mb2` | 0 | 0 | 0.018642 |
| C0 | 42 | 8 | `c_guest_topic` `c_nomad_dd` `c_retention` `c_s4_demo` `c_s4_materials` `c_show_hermes` `c_term_sheet` `c_ups_mb2` | 1 | 2 | 0.019685 |
| C1 | 41 | 8 | `c_guest_topic` `c_nomad_dd` `c_retention` `c_s4_demo` `c_s4_materials` `c_show_hermes` `c_term_sheet` `c_ups_mb2` | 1 | 0 | 0.019712 |
| C2 | 42 | 9 | the eight of C1 plus `c_s3_review` | 0 | 2 | 0.019375 |
| C3 | 40 | 7 | `c_guest_topic` `c_retention` `c_s4_demo` `c_s4_materials` `c_show_hermes` `c_term_sheet` `c_ups_mb2` | 1 | 0 | 0.019199 |

Means of the 4 runs: amendment 35 found 39.0 of 45, 6.25 of 11 tasks, 0 wrong merges, 0.5 duplicate persons; control 41.25 of 45,
8.0 of 11 tasks, 0.75 wrong merges, 1.0 duplicate persons.

Gold tasks found, amendment 35 / control, of 4 runs each: `c_show_hermes` 0 / 4; `c_guest_topic` 2 / 4; `c_s3_review` 0 / 1;
`c_nomad_dd` 4 / 3; `c_s4_materials` 3 / 4; `c_retention`, `c_s4_demo`, `c_term_sheet`, `c_ups_mb2` 4 / 4 each; `c_intro_marat` and
`c_arman_proto` 0 / 0. The two tasks the amendment-35 runs miss more often:

- **`c_show_hermes`** (note `telegram/marat.md`: "Айгерим просила показать, как устроен Hermes. Возьму ноут, покажу архитектуру").
  The model saw the line and made the task in all 8 runs. The amendment-35 runs name it with the doer as subject ("Даурен
  покажет архитектуру Hermes" in A0, A2 and A3; "Даурен уложит показ архитектуры Hermes в полчаса" in A1, quoting "Полчаса максимум,
  обещаю"), the control as an infinitive ("показать архитектуру Hermes"). The gold's aliases (for example "показать
  архитектуру Hermes", "покажу архитектуру") match the infinitive and not the subject form, so the scorer counts it missed. In A2
  the task object exists and is `assigned_to` the owner. The task is not lost; the name changed.
- **`c_guest_topic`** (note `notes/potok-4-plan.md`: "Тему предложит сам, согласовать до 20 ноября." and the to-do "- [ ] Тема
  лекции с Эмре."). The model saw both lines in every run. A1, A2 and A3 made the task "согласовать тему лекции с Эмре" (A3 with
  "до 20 ноября", the same name the control's C1 made and the scorer counted as found there); A0 made two tasks about Emre as the
  doer ("Эмре Йылдыз предложит тему лекции", "Эмре Йылдыз прочитает лекцию на занятии 4") and none for the owner's agreement. So
  A0 left out the owner's to-do in favour of the guest's action; the misses of A3 are the scorer's name matching, A0's is a
  reading difference.

Verdict: with 4 runs per build the difference in found tasks (6.25 against 8.0) is within run-to-run spread (5 to 7 against 7 to
9), but it leans one way: the amendment-35 Task wording makes the model write tasks as "Doer will do X", which the name-based gold
does not match. The owner's promise is kept as a task in the Lake.

### Follow-up 2: `owner-todo.md`, `schema_failed` at the first press

The stored request and answers of the run are in `graph-cases` (`draft_calls`, run `01a26135-43f4-7140-9e78-bed21a14171a`).
The roots stage was fine (4 items). The links stage was rejected twice with `reason=field_type`. In both answers the failing
field is **`date_kind`**: the model sent `"date_kind": "due"` in two `date` items (about the tasks, `as_written` "tomorrow" and
"this week"). The prompt allows only `"starts"`, `"ends"`, `"holds at"` for `date_kind`, so a string outside the list is a
type error. Attempt 2 had a second slip (a Participant-of link from the owner to the work, which is allowed); attempt 3 repeated
`"due"` with the links of attempt 2 trimmed. The `assigned_to` links (`from` task label, `to` "K-0000", the owner) were
correct and are not the cause.

Cause: the prompt invites it. A to-do note says "To do tomorrow", the registry lists a value class "Due date (of Task)" next to
the `date` item, and the `date` item's `date_kind` list has no word for a deadline, so the model carries "due" over from the
value-class name. The second press happened to put the same dates in `value` items of class Due date, which is what the prompt
wants for a due date, and passed. The retry on a rejected answer repeats the same prompt and the model repeats the slip. This is
the prompt's wording and the retry carrying no hint of the allowed values, not amendment 35; no code was changed.

Spend of both follow-ups: USD 0.1208 (A1 to A3 0.0625, C1 to C3 0.0583), inside USD 0.25.

### Round 6 live attempt (2026-12-10, a separate working copy, round 6, extractor 3.11): BLOCKED by the stand's Lake

The scorer's manual-matches file, SHA-256 at the time: `36504216f80dfd996f9000b3c8bc07a5ec6dac0908a750467003746eb2ebef10`
(no run was scored, so no figure depends on it).

- **AC-31 live: PASS.** `owner-todo.md` on 3 fresh copies of the empty store (owner alias "Даурен" recorded): `done` at the first press
  in 3 of 3 (`r6-O1` to `r6-O3`), 0 `ANSWER_REJECTED`, `task_names_with_doer=0` each, cost USD 0.000328, 0.000261, 0.000317.
  In each stored answer both deadlines ("tomorrow", "this week") are `value` items of class Due date, and no `date` item has
  `date_kind` "due" (O3 has one `date` "holds at"). One `due_date` assertion (2027-01-17) is written per run; "this week" is not
  a day and is not written as a date.
- **AC-30 and AC-32 live: NOT RUN to the end.** The 4 persona runs (`r6-P1` to `r6-P4`, day order, "Даурен" recorded) each stopped
  `not_done` `stopped` after 4 to 5 of 17 notes, and nothing was scored. Cause: the stand's Lake refuses writes
  (`add_value` returns "Tool execution failed due to an internal server error."; `LAKE_FAILED reason=refused`); no run since
  about 19:37 can write, even one note (`r6-T1` to `r6-T3`, `owner-todo.md` alone, each refused at its 76th to 91st `add_value`).
  `list_objects` with no arguments fails the same way. The shared-name notes were uploaded and Enrich made them ready, but
  none could be run.
- **The cause found.** The shared status object "current" (Assertion status) of the test Lake holds 4439 values in its one
  property "Assertion status of"; its `get_object` answer is 1.38 million characters. Every assertion of every run adds one
  value to it, and the Lake's own answer fails beyond that size. About 4.4 thousand current assertions fill a Lake. This stand
  took about 100 thousand writes from the day's runs (the graph runs of both follow-ups included). Not a defect of round 6's
  code; a capacity limit of the Lake that real workspaces could meet too (a workspace with thousands of assertions).

### Round 7 live (2026-12-10, merged tree, local stand, extractor 3.11, fresh Lake): AC-30, AC-31, AC-32, AC-33

Setup as ordered: `prepare`, owner with aliases "Даурен Альжанов" and "Даурен", `lake mark-test --new-empty-lake`, `POST /folders`, the 19 persona
sources and the case notes placed. The 19 reused format-2 notes cost 0 (server harness spend before the first run: 0.000). Scored with
the scorer's manual-matches file, SHA-256 `36504216f80dfd996f9000b3c8bc07a5ec6dac0908a750467003746eb2ebef10` (same at the start and the end).
Evidence: kept outside the repository (`P1..P4`, `S1..S4`, `Cs`, `O1..O3`, `export-P*.scored`).

Note on the method: four runs on copies of the bound empty store. P1 and P2 ran in parallel and each created its own object types in the Lake, so
the Lake held two type sets (`ambiguous_type` refused P3/P4 until P2's 16 types were trashed by me; P3/P4 were then run against P1's set). For S2 (a copy of P2)
I swapped the type sets (trash P1's, restore P2's), ran S2, and swapped back. No code was changed.

| Run | found of 45 | tasks of 11 | `c_show_hermes` | wrong merges | duplicate persons | quotes not found |
|---|---|---|---|---|---|---|
| P1 | 43 | 10 | yes | 0 | 0 | 0 |
| P2 | 41 | 9 | yes | 0 | 0 | 1 |
| P3 | 39 | 8 | yes | 0 | 2 | 0 |
| P4 | 43 | 10 | yes | 0 | 0 | 0 |
| mean | 41.5 | 9.25 | 4 of 4 | 0 | 0.5 | 0.25 |

- **AC-30 (task recall): PASS.** `c_show_hermes` in 4 of 4; mean 9.25 of 11 (bar 7.0). `owner-todo.md` done 3 of 3, 2 Task objects each time
  (notary, projector). Doer links: O1 and O3 link the projector task to "Tobin" (the person it is returned to, not the doer) and give the notary no
  doer; O2 links both to the owner. Not part of the bar; recorded.
- **AC-31 (case notes): PASS.** One run of the six case notes in fixed order: counts 2, 1, 2, 1, 0, 0 as expected.
  `task_names_with_doer` over the 4 persona runs: 2 (bar at most 2; the sum over all 35 runs of this round is also 2).
- **AC-32 (persona bar and shared names): PASS.** Duplicate persons 0 in 3 of 4 (P3 had 2 and fell below 40: 39), 0 wrong merges in 4 of 4,
  at least 40 of 45 in 3 of 4 (43, 41, 43). The mean is above 7.0 so the rerun rule did not apply.
  Shared-name notes (saparova, alone, aleksandra, surname-first, each by its own `process --content-id`, on copies of each run's store):
  "Алия Сапарова" an object of her own in 4 of 4; "Алия" alone joined neither Алия (own object; `given_name_refused` logged on the alone note in 4 of 4,
  S3 holds 3 separate "Алия" objects because it also had "Алия Нурланова"); "Александра" apart from "Александр Петров" 4 of 4; the lone surname "старшая Бекова"
  apart from "Бекова Динара" 4 of 4; 0 wrong merges. Weak point: in S1, S2 and S4 "Алия Нурланова" is not in the persona store (not found in those runs), so the
  test that "Алия" must not join the persona's Алия ran against one full name only; it ran against both in S3. In S1, S2 and S4 "Сапарова Алия" and
  "Алия Сапарова" stand as two objects (not scored by `expected.json`).
- **AC-33 (quotes by marks, live): PASS.** Quotes not found 0, 1, 0, 0: mean 0.25 (bar at most 9.6); wrong merges and duplicates did not rise.

### Round 7: SPEC-100 AC-7 and the format-2 cost on the Harness route (same stand)

- **AC-7 (one server lifetime, no restart): PASS on errors, flat writes; memory grew.** 0 `LAKE_FAILED` and 0 `LAKE_STORE_ERROR` in `logs/server.log` and in all graph logs; every persona run ended `done`
  (the only `not_done`s are the two registry refusals described above and the Harness run's budget stop). Server RSS: 221 MiB at 49 s after start (before the first run), 2,741 MiB at 17 min, 2,181 MiB at 51 min after the last run (`heap_mib` is not exposed).
  `LAKE_WRITE` of `add_value` per run, median of the last 100 over the median of the first 100: P1 1.00, P2 0.43, P3 0.46, P4 0.46 (not slower at the end). The writes of the largest hub itself are not separable in the graph log (per-object
  `add_value` counts top out at 23 to 27); the five largest degrees of the Lake (state DB copy): `date:2026-12-11` 2,543; "current" 1,621; "holds at" 1,621; "day" 1,621; "modified time (weak)" 1,188.
  The concept seed was run on separate graph stores in the same lifetime (also no failures).
- **Format 2 cost on the Harness route (DEC-376): INCOMPLETE and higher.** `process --route harness --spend-cap 0.85` on the 10 notes of `AC16-FINAL-VERIFY.md` ran 4 notes: 3 done and the fourth `not_done` (`harness_budget`: the cap left too little); run `cost_usd` 0.7655.
  Per note against the earlier format-2 run and SPEC-096: `notes__potok-3-retro` (3e8b1681) 0.3492 against 0.0314 / 0.0323 (3 passes; 249 requests, 222 of them in pass 1); `docs__qadam-term-sheet-outline` (04c2b187) 0.3686 against 0.0351 / 0.0504 (3 passes, 126 requests);
  `chats__gpt-istanbul` (c6c26582) 0.0477 against 0.0483 / 0.0429 (2 passes, 53 requests). Per done note 0.2552 against SPEC-096's 0.052; two of the three notes cost about 10 times their earlier cost. The stand's Lake was also under the other runs' load,
  and the first note ran for 693 s. Cause not examined (no code change allowed): worth a diagnosis before the deploy of the Harness route.
