---
id: T-140
title: The sampling experiment of the graph's Harness route
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Measure whether other sampling settings of the graph's Harness route (temperature, top_p, thinking) leave fewer replies cut at the
output cap and fewer passes that produce nothing, without losing quality, and propose a winner by a rule fixed before the run. No
default changes here: a change of default is a later task with its own measurement.

## Acceptance criteria

- [x] AC-32 Live: the three variants measured, and a winner named only by the rule fixed in advance (SPEC-104, C7.8) — the rule
  proposes none; A's graph spend over its own cap is a recorded deviation the product session accepted

## Evidence

**Fixed before the first run (2026-12-15).** The settings, the material, the measures and the rule are SPEC-104's C7.8 and AC-32, as
committed with T-117 in `4339e86` (13:20:55Z), which was rebased with no change to SPEC-104 or `apps/graph` onto `main` as
`878a4e3`; this task runs them unchanged, except the day, the spend rule and the method below:

- Material: two of SPEC-103's AC-6 invented persona notes, the chat note whose draft was capped twice and the messenger note whose
  reviews were capped twice; three passes each, by `process --again --route harness`, one fresh stand per variant, on Go's `deepseek-v4.1-flash`
  (version unconfirmed), on (b)'s tree `a55fd001`, src `90383492`, the same `apps/graph/src` as `878a4e3`.
- Variants: A as now; B temperature 1.0, top_p 0.95, thinking off, cap 16,384; C temperature 1.0, top_p 0.95, thinking on with a
  budget of 8,192, cap 32,768. C runs only if its probe passes (one one-token request at `max_tokens` 32,768 with thinking on, and one
  tool turn sent without its thinking block).
- Measures, per variant: passes that produced nothing; each pass's end reason (`budget` and `share` stops included); requests,
  seconds and charged USD per pass; replies at the cap (`finish=max_tokens`); `thinking_blocks` and `reasoning_tokens`; quality by
  the scorer below. The table also says whether C's second request carried the thinking blocks back (by its bytes and input
  tokens) and whether `reasoning_tokens` ever passed the budget.
- B or C wins clearly over A only if all of these hold: its six passes have no reply at the cap; it has at most one pass that produced
  nothing, and fewer than A; each scorer figure, per note, is not lower than A's by more than 5 points of 100; for B only, its
  requests per pass and its USD per pass are at most 1.5 times A's. C's cost is reported beside its result, not as a bar. If A has
  no reply at the cap and no pass that produced nothing, the run is inconclusive. If both B and C win, both are reported and B is
  proposed first. Six passes per variant can only propose.
- Quality: the persona measurement's scorer of SPEC-103's AC-6, outside the repository. Which of its figures are compared, each on a
  scale of 100, is written by the planning session into its sandbox record before the first paid request, and that record's SHA-256
  prefix is sent to the product session before it; this task records the full hash (below).
- Spend: at most USD 1.50 in all (the owner's word for C7, "Yes, cap $1.50"), separate from T-117's; each variant within its own
  `--spend-cap`, A and B USD 0.40, C USD 0.60. dsh's session logs, if kept at all, stay only in the line's sandbox `DSH_HOME`, never in
  the product (C7.9).
- The day: SPEC-104's spend section has C7's experiment run "on a day with no other live check, inside USD 2 a day". The product
  session's decision of 2026-12-15 replaces that: it runs today, at once, after AC-20 ended, with no other live check of this line
  at the same time. The limit that holds for the day is the project's ceiling of USD 10 a day across all lines, set by the
  orchestrating session's brief for every line, not the line's USD 2. This line's spend today before T-140: about USD 1.14 (the planning session's total).
- The probe of Go's `messages` route was run on 2026-12-14 and accepted every variant's settings; its record is the planning
  session's (`T-117-c7-probe.md` in the line's shared notes).

**Dated by the planning session before the first paid request.** Its sandbox record `acceptance/t140-plan.md`, written
2026-12-15T13:46:05Z, its lines unchanged since (two dated additions follow them, below), SHA-256 `731bb84d182b6341cf9b58314152e21ed70135299a73ef49a6525501b0d07ce8`; the hash's
prefix went to the product session before the first paid request, the full hash to this task after variant A had started, with the
file unchanged. It names the scorer's figures (the AC-6 scorer: `score.py` on `kos-graph export --run`, then `measure.py`); its
lines 43 to 45 and 47, word for word:

- **F1 reachable recall** = 100 × `found_reachable` / `reachable` (the scorer's `per_note`);
- **F2 links right** = 100 × (link items − `wrong_links`) / link items (`per_note.items.link`, `per_note.wrong_links`); 100 when
  there are no link items;
- **F3 tasks matched** = 100 × (`task_items` − `tasks_unmatched`) / `task_items` (`measure.py`'s `per_note`); 100 when there are no
  Task items.

"A note's figure for a variant is the mean over its three runs. A run whose pass produced nothing still counts: it scores what was
written, or 0 when nothing was." The record restates C7.8's four conditions and its inconclusive, both-win and C-cost cases. The
bars themselves were committed in SPEC-104 with `4339e86` at 13:20:55Z, before this record and before any run; that commit
is not on `main`, where the same SPEC-104 text is in `878a4e3` (committed at 16:53Z by the rebase), so on `main` the dating rests on
the record's hash above, the record restating the bars.

The order of events, in UTC, from the planning session's transcript and stand A's server log (the two delivery times come from
that session's message results and cannot be checked from files): the record was written at 13:46:05;
the prefix `sha256 731bb84d…` was delivered to the product session at 13:46:36.264; variant A's first paid request, Enrich's first
`HARNESS_MODEL_REQUEST` on stand A, was at 13:46:51.384 (its first `HARNESS_PASS_STARTED` at 13:46:48.619); the full hash reached
this task at 13:47:13.717; the graph's first `HARNESS_MODEL_REQUEST` (variant A, the chat note's run 1) was at 13:56:58.982. So AC-32's "dated before the first run" is met by the hash committed to before
the first paid request (no model output exists before it), while the figures' text entered this evidence later.

**Method and changes during the run.** The record above was added to twice, below a dated line each time, with its earlier lines
unchanged: at 15:01:02Z, after variant A and during B (SHA-256 `9d45d4006faf12efc6a0ec9193f3580b1c1d49f9de35e09cce01bf2a2c95f3f4`),
and at 15:21:02Z, during B and before C (SHA-256 `684509f9e55747e5d3d4065956a0141ef054d59ebe7f3f85a0f0fc3c6d60998b`, its last
version). Neither addition changes a bar or a scorer figure. What they record:

- *The first attempt was void for the messenger note.* Both notes ran in one command at cap 0.13: the chat note's runs are valid and
  are A's chat runs 1–3, but the messenger note was refused `harness_budget` in all three, at no cost (a pass needs about USD 0.10
  left), and the first exports were refused `draft_not_found` (export takes a note's run id). The method became one `process --again` command per note,
  three runs per note, each with `--spend-cap` = min(0.20, or 0.30 for C, the variant's cap less its settled graph spend); a variant
  stops when that is below 0.10. Under (b)'s code a note's run makes one to three passes, and every pass counts.
- *The comparison set* is the same for every variant: the chat note's runs 1–3 and the messenger note's runs 1–2 (variant A's
  spend left no room for the messenger note's run 3). B's sixth run is reported apart.
- *Caps.* A and B USD 0.40 each on the graph; C lowered from 0.60 to 0.45 by the product session so that the whole stayed within
  USD 1.50. Then the whole cap was raised to USD 1.70 by the owner's word, "Yes, to $1.70", asked by the product session and relayed
  by it (the planning session did not see the question): stand B's Enrich cost USD 0.130 against about 0.045, because one Enrich pass
  timed out (the T-142 defect, fixed on `main` and absent from tree (b)). C's graph cap stayed 0.45.
- *A pass of C that ends `harness_budget`* is marked cap-limited; if one decided a bar of C, C would be "inconclusive", not a loss.
  Fixed before C ran.
- *A dry run* lists each paid stand's commands and their count before it runs; a paid script is never edited while it runs.

## Result (2026-12-15)

**The rule proposes none.** Neither B nor C clearly wins over A, and no default changes. The planning session's record is
`acceptance/t140.md` in its sandbox (SHA-256 `6b7f8f41a059397380cc2a4745673de37cf80487f609200e52c0cfcd2cac7722`); a separate
read-only verifier (Sonnet) recomputed its figures from the raw logs and found none wrong, and this task's Orchestrator recounted the
passes, cut replies and end reasons from the runs' logs, with the same counts.

| Comparison set | A | B | C |
|---|---|---|---|
| Runs | 5 | 5 | 4 (the chat note's run 3 not run: 0.0786 left of 0.45) |
| Passes / produced nothing | 13 / 6 | 15 / 0 | 11 / 5 |
| Replies at the cap | 1 of 229 | 0 of 181 | 4 of 56 |
| End reasons | described 7, repeat 4, worker exit 1, budget 1 | described 15 | described 6, worker exit 4, timeout 1 |
| Requests / seconds / USD per pass | 17.62 / 171.1 / 0.02530 | 12.07 / 80.2 / 0.01345 | 5.18 / 435.8 / 0.03376 |
| Chat note F1 / F2 / F3 | 50 / 100 / 20.0 | 100 / 100 / 15.9 | 100 / 100 / 16.7 |
| Messenger note F1 / F2 / F3 | 100 / 86.0 / 14.3 | 80 / 95.5 / 14.3 | 100 / 100 / 25.0 |

On the runs all three share (the chat note's runs 1–2, the messenger note's 1–2): A 10 passes, 4 produced nothing; B 12 and 0; C 11
and 5. B over all six runs: 18 passes, none empty, none cut, USD 0.22630.

- *B* passes bars 1, 2 and 4 (requests per pass 0.68 and USD per pass 0.53 times A's) and fails bar 3: on the messenger note its F1
  is 80 against A's 100. All three of its runs there miss the same gold task, and with four or five reachable gold items one item
  moves F1 by 20 to 25 points.
- *C* fails bar 1 (four replies cut) and bar 2 (5 passes that produced nothing against A's 4 on the same runs). None of its passes
  ended `harness_budget`, so the result is a loss, not inconclusive.
- *A* had a cut reply and passes that produced nothing, so the run is not inconclusive.
- *The probe before C* passed at 15:44:05: Go accepted a one-token request at `max_tokens` 32,768 with thinking on, and a tool turn
  sent without its thinking block. Two tries before it were refused for missing headers, not for the settings: a 403 without a
  `User-Agent` and a 400 without `x-opencode-session`. The probe of 2026-12-14 had accepted every variant's settings.
- *Thinking.* The budget did not hold: 15 of C's 56 replies had `reasoning_tokens` above 8,192, and four reached 32,768 with only a
  thinking block and no tool call; those four are C's cut replies and its four `harness_worker_exit` passes. Whether C's second
  request carried the thinking blocks back cannot be read from its bytes and input tokens, as C7.8 planned: each first reply's
  block held only 6 to 9 reasoning tokens, while the tool results grew the second request by 8,376 to 42,842 bytes; the log keeps no
  per-block size or signature, and the probe showed Go accepts a tool turn without its block, so a 200 proves nothing either.
- *The cap each command got.* A: 0.13 on the chat note's runs (the void attempt's figure; none of those seven passes waited on the
  budget or ended on a `budget` or `share` stop), 0.20 on the messenger note's; A's one `harness_budget` pass is the messenger note's
  run 2, pass 3. B: 0.20 on five runs, then 0.1982. C: 0.30, 0.30, 0.2085, 0.1270.

**Spend.** Enrich and graph, USD: A 0.04328 + 0.50227 = 0.54555; B 0.12987 + 0.22630 = 0.35617; C 0.04203 + 0.37140 = 0.41343; the
probe before C 0.00008. In all 1.31523, within both the first USD 1.50 and the raised 1.70. **A's overrun:** its graph spend was
0.50227 against its cap of 0.40. Its comparison runs cost 0.32888, within the cap; a rewrite of the run script left the old step's
tail in the file, and that tail ran the old step's three commands of both notes again: the chat note ran three more times, for
0.17339, and the messenger note was refused at no cost. These runs are kept apart, outside the comparison. The product
session accepted this as a recorded deviation with which AC-32 closes.

**Findings for later work.**
- Go's DeepSeek V4.1 Flash does not hold a thinking budget: a budget is no guard against a reply spent wholly on thinking.
- Go's `messages` route needs a `User-Agent` (else a 403) and an `x-opencode-session` header (else a 400); the broker sends both.
- B, the settings with thinking off, halved the cost per pass and left no empty pass on these two notes; it lost on one gold item.
  Whether to measure it on more notes is a later task's question, by the rule that six passes can only propose.

## Work log

- 2026-12-15, Orchestrator: opened from T-117's AC-32 at the product session's decision, relayed by the planning session: the
  experiment runs today on (b)'s tree, under its own cap, and T-117's commit does not wait for it. Number checked free by the
  orchestrating session. The planning session runs it.
- 2026-12-15, Orchestrator: recorded the planning session's result; AC-32 accepted with A's overrun as the product session's
  recorded deviation; task closed. Planning session's runs on Go `deepseek-v4.1-flash` (version unconfirmed); its figure verifier
  Sonnet; the recount here by the Orchestrator. Stopping point: nothing open; a further measurement of B would be its own task.
  Deviations: A's graph spend went over its cap (0.502 against 0.40) through a script error, on runs outside the comparison; the
  method changed after a void first attempt to one command per note; C's cap went from 0.60 to 0.45, so C made four runs of five;
  the whole cap was raised from USD 1.50 to 1.70 by the owner's relayed word, and 1.31523 was spent; whether C's second request
  carried the thinking blocks back could not be read from its bytes and input tokens; the probe before C passed only on its third
  try, the first two refused for missing headers rather than for the settings, so C ran; the day as recorded in Evidence.
