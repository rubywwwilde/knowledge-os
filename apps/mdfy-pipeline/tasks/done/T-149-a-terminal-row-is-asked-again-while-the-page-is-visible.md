---
id: T-149
title: A terminal row is asked again while the page is visible
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
spec: SPEC-050
---

# T-149 · A terminal row is asked again while the page is visible

## Goal

A page that never asked for a version to be described again still learns that it is: its "Processing" cell and Note
panel follow the waiting and enriching states and then show the new note, with no reload. Found in the live check of
[T-145](../done/T-145-enrich-again-from-the-stored-base.md); the product session called it a defect to fix under the
owner's freeze (decision 397: fixes only).

## Acceptance criteria

- [x] AC-1 · The store asks again registered terminal versions every 30 s while the document is visible and at once
  when it becomes visible, as the [SPEC-050 amendment of 2026-12-15](../../docs/specs/SPEC-050-show-processing-and-the-note-in-the-web-app.md)
  says; its unit test fails on the code before the change.
- [x] AC-2 · Live, two windows side by side: from the moment the clicking window shows the waiting or enriching state,
  the window that did not click shows it (or already the new note) within 31 s and then the new note, with no reload;
  a hidden tab sends no request until shown (the amendment's criterion 2).

## Evidence

- AC-1: `apps/web/src/processing.test.ts`, "the sweep of terminal versions" and the rewritten silence tests; on the code
  before the change 23 of 41 store tests fail (Opus reviewer's run, aliased copy of the earlier `processing.ts`). The
  web suite: 24 files, 369 passed; `pnpm check` clean. A `noteSource` test (ready, enriching on the base, ready on a new
  digest) guards the panel half; it passes on the earlier code too, since `noteSource.ts` did not change.
- Reviews: three rounds of two reviewers (Opus, Sonnet). Fixed at their root: a terminal version registered while no
  timer was armed was never swept (seen after in-app navigation); the replace rule hid SPEC-051 rechecks; the sweep's
  clock was reset by any final answer; terminal versions cut off above 200 waited another 30 s; a successful request
  did not end the failed state; a sweep answering "Not supported" again dropped a pending recheck; a recheck delayed a
  due sweep. Both reviewers passed round 3.
- AC-2, live in a real browser on an invented stand, twice ([the recorded scenario](../../scenarios/SPEC-050-T-149-terminal-sweep.md)):
  the tab that never clicked showed the enriching state within 10.7 s, then 28.5 s, of the clicking tab (bound 31 s),
  and the new note 0.25 to 0.76 s after the description ended, its SHA-256 equal to the service's `note.sha256`; after
  in-app navigation to a capped note (nothing armed) the sweep showed it within 15.4 s; a hidden tab sent 0 requests in
  66 s and 109 s and one within about 50 ms of being shown; a visible folder page of terminal rows sent one request per
  30.0 s, a hidden one none in 190 s. Limits of the check: the browser pane shows no two windows side by side, so tabs
  were used, and its background tabs report themselves visible, so the hidden tab was emulated (the store's own hidden
  path ran, a native hidden tab did not); the waiting sentence was not on screen because the worker was free. Spend
  USD 0.052.

## Work log

- 2026-12-15, Orchestrator (line 3): opened from T-145's live check; amendment of SPEC-050 written.
- 2026-12-15, Verifier (Opus): amendment read twice; NOT READY (4 blocking), then READY; its three last notes applied.
- 2026-12-15, Implementer (Sonnet) built it in three rounds; reviewers (Opus, Sonnet) passed round 3; Verifier (Sonnet)
  checked it live twice. Done.
- Deviations: the live check used tabs instead of two windows and an emulated hidden tab (see Evidence); the amendment
  gained, after the build's first review, the rules that the replace rule is for a sweep's answers only, that the
  sweep's clock moves only with a sweep, and how terminal versions above 200 are carried.
