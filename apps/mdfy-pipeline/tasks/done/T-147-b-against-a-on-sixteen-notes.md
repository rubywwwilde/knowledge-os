---
id: T-147
title: B against A on sixteen notes
status: done
roadmap: R-07
spec: SPEC-104
created: 2026-12-15
updated: 2026-12-16
---

## Goal

Find out whether the graph's Harness route keeps its recall with B's sampling (temperature 1.0, top_p 0.95, thinking off)
on the sixteen notes of SPEC-104's AC-20, so that the volume run can go on B if it does. T-140 saw B halve the cost per pass
and leave no pass empty on two notes, but lose one gold item. The owner's word: "Check B on 16 notes". No default changes
here: one run per note can only propose.

## Acceptance criteria

- [x] AC-1 The bars, the whole-set recall and the choice rule are written and dated before the first paid request
- [x] AC-2 A and B run on one shared Enrich of the sixteen notes, on today's `main`, within USD 1.0 in all
- [x] AC-3 The table gives T-140's measures per variant, the recall per note and the whole-set recall, and the rule's result

## Evidence

Everything ran on invented data in the line's working folder outside the repository, on one app instance at a time,
with the code of `graph-quality` at `ff2b06a`, which was `main` when the plan was dated. `main` gained `a9c4361` (T-145) at
17:45Z, during the Enrich, and more commits later. None of them changes `apps/graph` (tree `6f584dea` throughout), but some change
the pipeline and the server (`8f41240` gives the describing model the file's names), so a note described on today's `main` may
differ from the notes the graph read here: AC-2's "today's `main`" holds for the graph's code, and for the rest means `main` as
the plan was dated. Model: Go deepseek-v4.1-flash, version
unconfirmed.

**AC-1.** The plan (`acceptance/t147-plan.md`) was made read-only at 17:36:26Z with SHA-256
`5bc192c3678a8ac0414266cea65ad6677e8562a6bdc5e2748da98884e80eb71a`, before the first paid request (Enrich, after 17:37:22Z).
It fixes the bars, the whole-set recall G1 (persona `found_reachable` plus the graph-quality expected items found, over
`reachable` plus 15 expected items), G2 to G4, one pass per note at a cap of 0.10 (the large note 0.35), and the rule: B is
proposed only if G1, G2 and G3 are each within 5 points of A's, G4 is at most A's plus 1, and B has no more empty passes and
no more replies at the cap than A; otherwise "keep A". A Verifier (Opus) read it three times before any paid step.

**AC-2.** One Enrich of the 19 files (15 notes, 3 Lake files and the large note) with the ceiling at 0.38: 19 of 19 final and
described, 54 passes, USD 0.31667. The stand was then stopped and copied (`stand-base`). A ran on the stand; the stand was
moved aside and the copy put back for B. Before each variant a check read the restart's log from its size before the start:
a reconciliation with 19 versions all final, no Enrich pass, no outcome and no budget refusal, both times (the ceiling of
those starts was 0.01). A cost USD 0.14097 and B USD 0.20331 (`--harness-temperature 1.0 --harness-top-p 0.95`). In all USD
0.66095 of 1.00.

**AC-3.** Figures from the graph's own logs, the persona scorer (`score.py`, `measure.py`) and a blind scoring of the 8
graph-quality notes by a Sonnet agent, given both exports as X and Y with neutral ids; a coin thrown at 18:53:55Z, 15 s after
B's first command started and 19 s before B's first note ended, set X = B. A separate Sonnet verifier recomputed every figure
from the raw files (`t147/result-check.md`).

| | A | B |
|---|---|---|
| Persona notes: `found_reachable` / `reachable` | 26 / 49 | 43 / 49 |
| Graph-quality notes: expected items found (blind) | 13 / 15 | 13 / 15 |
| **G1 whole-set recall** | **39 / 64 = 60.9** | **56 / 64 = 87.5** |
| G2 links right (pooled over the persona notes) | 98.1 (53 links, 1 wrong) | 98.8 (82, 1) |
| G3 tasks matched (pooled) | 26.3 (19 Tasks, 14 unmatched) | 17.0 (53, 44) |
| G4 wrong items (blind) | 1 | 2 |
| Passes / passes that produced nothing / replies at the cap | 18 / 2 / 2 of 173 | 18 / 0 / 0 of 243 |
| Notes done | 14 of 16 | 16 of 16 |

Per persona note, F1 A / B: aliya 100 / 80, sozvon-sanzhar 77.8 / 77.8, grok-homelab 0 / 75, potok-4-plan 0 / 100,
claude-qadam-dd 100 / 66.7, gpt-assistant-hiring 100 / 100, qadam-memo 100 / 100. A's two zeros are its two empty passes:
each reply was cut at 16,384 output tokens and the pass ended `no_output / harness_worker_exit`, the note `not_done
harness_failed`. Both variants miss the same two expected items (no link from a note to the Lake files `afishi-potok5.txt`
and `smeta-tipografiya-2027.csv`), and both made a new Person of variant-other's misspelled name (reported apart, as the plan
says). The large note, with no gold: distinct objects A 27, B 29, union 40, in both 16 (A 67.5 %, B 72.5 % of the union),
three passes each. Over the five persona notes where both produced output, G3 is A 26.3, B 13.9.

Items found by one variant only: A only 3 (aliya 1, claude-qadam-dd 2); B only 20, all in A's two empty notes (grok-homelab
3, potok-4-plan 17); the graph-quality notes are equal. So **B does not hold recall**: its higher G1 comes entirely from the two
notes where A's reply was cut and A kept nothing; on the 13 notes where both produced output, A found more. Cost per note: A
USD 0.00881, B 0.01271 (1.44 × A), the reverse of T-140's halving. The blind scorer noted one reading the rules left open: X
(B) made objects named after the two Lake files without a link to them; counted as links they would add 2 to B's found items;
they were not counted, as the plan says.

**The rule: keep A.** Bars 1, 3 and 4 hold; bar 2 fails on G3 (17.0 against 26.3 less 5 = 21.3). Both variants ran all 16
notes, so the rule is read over all of them; leaving A's two empty notes out would fail bar 1 as well (A 39 of 43 = 90.7, B 36
of 43 = 83.7). For the volume run: it goes on A, and A's loss of a whole note to a cut reply is the defect to fix first
([T-151](T-151-a-cut-reply-loses-the-whole-graph.md) is opened for it).


## Work log

- 2026-12-15, Orchestrator: opened at the product session's word, handed over unstarted by the planning session under the
  product session's decision of one session per line. Plan written in the line's sandbox (`acceptance/t147-plan.md`) and read by
  a Verifier (Opus) before any paid step; its first reading found four blocking points (one store makes variant-other's
  person item unscoreable, the Enrich ceiling resets with each process, the large note's cap and order, one pass per note),
  all fixed in the plan.
- 2026-12-15, Orchestrator: the Verifier's second and third readings (the check of the restarts became `t147-check.py`,
  reading the log after the restart; `mark` after the restore for B) ended "ready". Enrich 17:37–18:27Z, A 18:29–18:51Z,
  B 18:53–19:26Z, the blind scoring and the figures' verification after; result "keep A". Stopped here; the task is done.
  Deviations: none from the plan's steps or bounds; `main` moved during the run (see Evidence), with no change to `apps/graph`. Two corrections from the figures' verification: A's links are 53, not
  54, and the coin was thrown 15 s after B's first command started (before any of B's output existed), not before B ran.
  Found on the way, not fixed (outside this task): a browser page that had shown the Lake before a restore from a copy keeps
  showing objects the restored server does not have; the copy has the same backend ID, so nothing detects it. Reported to the
  product session.
- 2026-12-16, Orchestrator: more evidence on A against B, from the first press of the volume run's stage 1b (14 note runs
  on invented notes, 37 passes, 435 replies, all on A, Go `deepseek-v4.1-flash`, version unconfirmed). It changes nothing
  here: the default stays A until the owner decides otherwise.
  - Replies cut at 16,384: 9 of 435 (here A had 2 of 173 and B 0 of 243). Each of the seven first cuts was asked again
    once at B's sampling (SPEC-104 C12) and came back in 93 to 3,112 tokens.
  - Passes stopped by the repeat rule (`harness_repeat`): 8 of 37, 2 of them after a cut in the same pass; one more ended
    `harness_no_progress`. 11 of the 37 passes kept nothing.
  - So A's loop at temperature 0 shows within one reply (a cut) and across turns (a repeat). The cut is answered by T-151 and
    [T-165](../done/T-165-after-a-cut-the-pass-keeps-the-retrys-sampling.md); the repeat ends are held in
    [T-163](../backlog/T-163-the-graphs-output-cap-and-enrichs-cut-replies-wait-for-the-volume-run.md) until the volume run's
    report counts them.
