---
id: T-116
title: Graph objects and the owner's inbox made trustworthy
status: active
roadmap: R-07
spec: SPEC-103
created: 2026-12-14
updated: 2026-12-14
---

## Goal

The graph keeps a Task only when the note names who is to do it, sends a spelling variant of a known person to the
second look instead of making a second person, names no object by a hash, links a file named in a note to that file in
the Lake, and the inbox shows readable keys and type names and says what Apply waits for. Built and accepted by
[SPEC-103](../../docs/specs/SPEC-103-graph-objects-and-the-inbox-made-trustworthy.md), on invented data only.

## Acceptance criteria

- [x] AC-1 A new Task without an assigned_to link is never written, and the review is told why
- [x] AC-2 An assigned_to that does not name its doer is dropped; the owner's are judged by turns
- [ ] AC-3 The six task-doer cases still give their tasks, on both routes
- [ ] AC-4 Advice and a deal are not tasks
- [x] AC-5 The persona bar holds on the direct route
- [x] AC-6 On the Harness route the noisy notes lose their false tasks at no higher cost
- [x] AC-7 A spelling variant of a known person is asked, never merged by code
- [x] AC-8 A meeting is named by its file and date, and an old hash name is replaced once
- [x] AC-9 A file named in a note links to that file in the Lake, and nothing else of the file changes
- [x] AC-10 The inbox gives readable keys and names and says what Apply waits for
- [ ] AC-11 A large note runs two passes when its first review is kept
- [ ] AC-12 On the control set the graph answers people and task questions at least as well as before

## Evidence

Acceptance ran on the line's stand from this working tree, on invented data (the persona notes and the case notes of
`apps/graph/scenarios/graph-quality/` and `scenarios/task-doers/`), with the extractor on Flash; each run names the tree digest it
stood on. The run folders, scorer outputs and per-note measurements are kept with the line's evidence outside the repository.

- AC-1 · Pass. Tests with injected answers on both routes; live, Harness, `assistant-chat.md` on a fresh store:
  `TASKS_CHECKED task_without_doer=1`, the advice Task and its link to the assistant dropped, the owner's own Task kept.
- AC-2 · Pass. Tests of the three rules (cases i to viii of the amendment of 2026-12-14 after acceptance (2), the non-speaker case,
  the grown and proposed doer types); live, the five Telegram notes give `doer_not_in_quote=0`.
- AC-3 · Direct: pass on all six cases (2, 1, 2, 1, 0, 0 tasks, each with its doer; `owner-todo.md` both to the owner). Harness:
  five of six; `asked-of-named.md` gives 2 tasks for the bound of 1 ("compare the three printer quotes", "pick the cheapest one",
  both to the right doer): the model split one request into two steps. Not met as written; recorded, the bound kept.
- AC-4 · `deal-not-task.md` 1 task to the owner, both routes: pass. `assistant-chat.md`: direct on a stand writing Enrich format 2
  gives 1 task (`assistant_turns=2`), pass; Harness on a fresh store gives 1 after the fix of D-3, pass; direct on a format-1 note gives
  2, the known limit of DEC-089. `telegram-promise.md` on the Harness route gives 3 tasks for 2: the third is an order its doer reports
  as already done, which A1's text already excludes (model judgment, recorded; the direct route gave 2).
- AC-5 · Pass (tree 5934bc87): found 43 of 45 (before 42), wrong merges 0, duplicate persons 0, reference tasks 9 of 11 (before 8),
  Task items matching no reference 40 (before 56), both reference links found, `doer_not_in_quote=0` on the Telegram notes, cost
  USD 0.0351 (before 0.0385). Again on the final code (tree 3d90e923): found 43 of 45, wrong merges 0, duplicate persons 0,
  reference tasks 9 of 11, Task items matching no reference 43 (before 56), Task items 74 → 58, the reference link the before-run
  found (c_ups_mb2 → ilyas) found, `doer_not_in_quote=0` and `assistant_turns=0` on the five Telegram notes, cost USD 0.0463.
- AC-6 · Pass (tree 3d90e923), against the 2026-12-11 run on the seven notes: unmatched Tasks 108 → 31, Task items 124 → 43,
  reference tasks 7 of 7, wrong `assigned_to` 3 → 1 (a recipient taken for the doer), wrong `participant_of` 6 → 5, cost
  USD 0.679 → 0.501, output tokens 451,794 → 337,039. Per note, Task items before → after: aliya 7 → 8, sozvon-sanzhar 11 → 3,
  grok-homelab 20 → 6, potok-4-plan 18 → 10, claude-qadam-dd 28 → 9, gpt-assistant-hiring 18 → 2, qadam-memo 22 → 5.
- AC-7 · Pass (tree 37937050), after the fix of D-1: stand 1, `SECOND_LOOK_ASKED variant_pairs=1`, "same", one Person with the alias
  and cause `spelling_variant`; stand 2, "not same", a new Person with exactly one `possibly_same_as`, nothing merged.
- AC-8 · Pass: `planerka-potok5.md` makes a Meeting named "planerka-potok5", no hexadecimal run; the hash rename, the app's rename
  left alone and the fill and backfill names by tests; the non-literal header case by a format-2 test (a format-1 header names the
  meeting by its title as written). The stand's graph view shows an older "Meeting 5b0f087a214d" from the copied Lake, which no
  store of this work made.
- AC-9 · Pass in substance: each named file holds one Mentioned in link per naming run, quoting its name; `plan.txt` none; no
  batch declares, renames, retypes or trashes a file. The Lake was not read before the first run; the after-read and batches stand in.
- AC-10 · Pass in a browser: the sidebar and the graph view show "File", "Folder" and "Text"; accepting "Place" stores the key
  `place`; the Apply dialog preselects nothing, its button reads "Choose how to apply" with the hint beside it, and names the price
  once a way is chosen.
- AC-11 · Tests pass for F2. Live on the 62,632-character note, F2 was not reached: pass 1 was stopped by the repeat guard and pass 2
  was cut at the 16,384-token output ceiling; pass 3 published its draft for USD 0.054 (bar 0.20). Open as a live criterion.
- AC-12 · Not run: line 2's months graph, the before-graph of the control set, does not exist yet.

Defects found by acceptance and fixed: D-1 (a spelling variant the candidate block did not offer was not asked), D-2 (an assistant
the answer made no item for was not known), D-3 (a Task whose only doer link was to a product survived). Findings left outside this
task: Harness passes that produce nothing (11 of 21 on AC-6, 85 % of its cost; a non-repeating walk of 170 requests on a 603-byte note and 184 on AC-6 that the
repeat guard cannot catch, and replies cut at the output ceiling) and the Publication pack's narrowing; both go to the next task of this line. The graph
suite failed once in three runs of one tree (1 test, name not captured) and passed twice (1814 passed, 3 skipped).

## Work log

- 2026-12-14, Orchestrator (line 1 build session): the code folder was handed over by the line's planning session, which
  keeps the line's stand and the measurements in the sandbox. SPEC-103 is a draft written by an Opus Architect; an Opus
  Verifier reading is in progress. Before-figures at the branch's base commit, direct route on the persona notes:
  42 of 45 reference objects, 0 wrong merges, 0 duplicate persons, 8 of 11 reference tasks, 74 Task items of which 56
  match no reference, 5 wrong links, USD 0.0385.
- 2026-12-14, Orchestrator: SPEC-103 read twice by an Opus Verifier. Round 1: not ready, 8 blocking findings (the doer
  check dropped chat doers, the review bullet deleted kept promises, turns were found in to-do lists, organisation doers
  were dropped, an unrelayable log field, an index rename that did not exist, two criteria that a correct build could
  fail); the Opus Architect resolved all. Round 2: one blocking finding (AC-5 required a link the direct before-run did
  not find), resolved; status `ready`. Replay of the final task rules on the persona drafts of 2026-12-11: rule 1 drops
  2 of 41 links to persons other than the owner (no reference link), rule 2 drops 48 of 68 owner links (10 notes with
  turns), rule 3 drops 83 of 169 new Tasks; on AC-6's seven notes 62 Tasks, none matched to a reference.
- 2026-12-14, Implementers (Sonnet, three): slice 1 built A, D(d), F2 and the versions (2.12, 3.12, route 3.12.8); the
  web part built D(b) and D(e); slice 2 built B, C, D(c) and E. Deviations: `tasks_dropped` counts Task items only; a
  link whose quote was not found is not a doer link and leaves with its Task; a spelling variant the candidate block did
  not offer stays `unsure` with its one pair and is not asked (recorded in SPEC-103 B); only a recorded meeting of this
  note's own reference is renamed; the non-literal header case of AC-8 is shown with a format-2 header (a format-1
  header names the meeting by its title as before); variant decisions are not counted as unquoted merges;
  `LAKE_FILES_MENTIONED files` counts the note's own file; the new event `FILE_NAME_UNKNOWN` (a fill or backfill keeps
  the content ID name when the Lake refuses the file's name). Beyond the spec, at the owner's rule that built-in and grown
  types read alike: the type picker, the type marks, the new-field control and the object page show system type names
  capitalised, and the end-to-end locators follow.
- 2026-12-14, Reviewers (Opus and Sonnet), three rounds: round 1 found a dangling object on a confirmed variant, an
  untested speaker rule, 19 broken end-to-end locators and five minor points; round 2 found a false sentence in the
  module guide and lowercase names left on four screens; round 3 passed on both. Checks on the reviewed tree: graph
  suite 1779 passed, 3 skipped (base 1659); `pnpm check` clean; web unit tests 299 passed; the eight changed
  end-to-end specs 59 passed. Measurement and the live criteria run on the line's stand by the planning session.
- 2026-12-14, Orchestrator: acceptance found D-1, D-2 and D-3; each was fixed at the root (SPEC-103 B and A3 amended after
  acceptance (1) to (3)), reviewed by both reviewers (Opus asked for one more test in round 6; both pass in rounds 7 and 8) and accepted again live. The owner answered Q3 "accept,
  format 2" (DEC-089). Remaining: AC-3 and AC-4 counts on the Harness route (model judgment), AC-11 live, AC-12 (waits for line 2's
  months graph). The task stays active.
