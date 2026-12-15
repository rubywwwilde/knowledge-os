---
id: T-140
title: The sampling experiment of the graph's Harness route
status: active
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

- [ ] AC-32 Live: the three variants measured, and a winner named only by the rule fixed in advance (SPEC-104, C7.8)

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
2026-12-15T13:46:05Z and read-only since, SHA-256 `731bb84d182b6341cf9b58314152e21ed70135299a73ef49a6525501b0d07ce8`; the hash's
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

The order of events, in UTC, from the planning session's transcript and stand A's server log: the record was written at 13:46:05;
the prefix `sha256 731bb84d…` was delivered to the product session at 13:46:36.264; variant A's first paid request, Enrich's first
`HARNESS_MODEL_REQUEST` on stand A, was at 13:46:51.384 (its first `HARNESS_PASS_STARTED` at 13:46:48.619); the full hash reached
this task at 13:47:13.717, before any graph request by the planning session's report (the result adds the graph's first request
time). So AC-32's "dated before the first run" is met by the hash committed to before
the first paid request (no model output exists before it), while the figures' text entered this evidence later. The result adds the time of the graph's first
`HARNESS_MODEL_REQUEST`.

**Method, as the planning session runs it (the pass-count reading and the cap cut were written during variant A's run; they change
no bar).** Under (b)'s code a Harness run of a note is usually one pass (15 of 16 notes in AC-20),
so "three passes each" is done as three `process --again` runs per variant, each with both notes: about six passes per variant. Each
run has its own `--spend-cap` (A 0.13, B 0.13, C 0.20), so three runs stay within C7.8's 0.40, 0.40 and 0.60, which bind the graph runs only; Enrich,
about USD 0.03 a stand, sits outside them and inside the USD 1.50; the nine runs' caps add to 1.38, so if Enrich would take the
total past USD 1.50, the next variant's per-run caps are cut to what is left. A run that makes more passes has every pass counted, and the bars apply to all of a variant's
passes; where variants end with different pass counts, "at most one" and "fewer than A" are judged by count, as C7.8 words them,
and the table gives each variant's pass count beside them. dsh's session logs are not kept; whether C's second request carried the thinking blocks back is read from the bytes and
input tokens in the graph's own request and outcome lines.

## Work log

- 2026-12-15, Orchestrator: opened from T-117's AC-32 at the product session's decision, relayed by the planning session: the
  experiment runs today on (b)'s tree, under its own cap, and T-117's commit does not wait for it. Number checked free by the
  orchestrating session. The planning session runs it.
