---
id: T-156
title: A stopped tab says truly what it keeps
status: done
created: 2026-12-15
updated: 2026-12-15
roadmap: R-05
---

# T-156 · A stopped tab says truly what it keeps

## Goal

When the server's history was replaced, the open tab says "Its changes are kept", yet an edit made in the tab after it
stopped shows on the page and is gone after a reload (found by T-152's live check). The message must say what is true:
what the tab holds stays readable here but cannot reach the server, and changes made from now on are lost when the page
is reloaded, so the person copies what they need first. A fix under the owner's freeze (decision 397), given by the
product session on 2026-12-15; the "reset this browser's copy" control stays a later candidate.

## Acceptance criteria

- [x] Test · A unit test pins the message for a replaced history and for any other stop; it fails on the earlier text.
- [x] Live · On an invented stand, a tab stopped by a restored history shows the new message, in a real browser.

## Evidence

- Test: `apps/web/src/lake/stopped.test.ts` (4 tests) pins the replaced-history text, that it no longer says the changes
  are kept, the generic stop text and both fallbacks; against the earlier text 2 of 4 fail (the implementer's scratch
  copy). `whyStopped` moved to `apps/web/src/lake/stopped.ts` so it can be tested without the worker; its behaviour is
  otherwise the same. Web suite 25 files, 373 passed; `pnpm check` clean. `docs/deployment.md` says the same.
- Review: one reviewer (Sonnet) passed it: every sentence matches what the browser does (the leader stops; what the tab
  held stays readable and never reaches the server; later edits are gone on reload).
- Live: on the invented stand of T-152 (restored, the browser's copy of the earlier history), the page built from this
  change showed the new text in its alert, with the earlier types still readable under it.

## Work log

- 2026-12-15, Orchestrator: task opened on the product session's word; the wording is in
  [SPEC-116](../../docs/specs/SPEC-116-a-lake-restored-from-a-copy-is-a-new-history-to-every-browser.md), part E.
- 2026-12-15, Implementer (Sonnet) changed the text and added the test; reviewer (Sonnet) passed; Orchestrator looked at
  it in a real browser on the invented stand. Done.
