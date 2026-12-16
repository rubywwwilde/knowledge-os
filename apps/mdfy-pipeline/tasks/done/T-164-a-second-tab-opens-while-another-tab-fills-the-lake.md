---
id: T-164
title: A second tab opens while another tab fills the Lake
status: done
created: 2026-12-16
updated: 2026-12-16
roadmap: R-05
---

# T-164 · A second tab opens while another tab fills the Lake

## Goal

While one tab of the web app fills the Lake (a watched folder of thousands of files being recorded), a second tab of
the same site often fails to open and shows an empty page; its console has a bare `UnknownError` of LiveStore. The
person must be able to open a second tab during a fill, and must never be left with an empty page: a tab that cannot
open says what happened and what to do.

What happens, measured on an invented stand (1,500 and 5,000 invented notes, installed Chrome driven by Playwright,
2026-12-16):

- A new tab first reads the Lake's saved copy straight from the browser's private file system (OPFS), the adapter's
  "fast path", and on any error it is meant to fall back to asking the first tab's leader for a snapshot.
- While the leader writes that file, Chrome refuses the read with a `NotReadableError`. `@livestore/adapter-web` 0.5.0
  wraps both reads in `Effect.promise` (`dist/web-worker/common/persisted-sqlite.js`), which turns the refusal into a
  defect; the fallback (`Effect.orElseSucceed` in `client-session/persisted-adapter.js`) catches only failures, so the
  tab dies with `~@livestore/common/UnknownError`, an empty message and the `NotReadableError` as its cause.
- Our page then showed nothing: `runtime.ts` kept the empty message, and the page's failure branch treats an empty
  text as no failure.
- Upstream fixed the dependency side (livestorejs/livestore#1716, commit 3a235960e of 2026-11-06, merged 2026-11-19; "fix(adapter-web): recover from invalidated OPFS
  snapshot reads": both reads through `Effect.tryPromise`); release 0.5.1 contains it.

| Build (1,500 notes) | Second tabs opened during the fill | Failed |
|---|---|---|
| `main` as is | 6 (4 during the fill, 2 after it went idle) | 4 of the 4 during the fill |
| Adapter's two reads through `Effect.tryPromise` (throwaway copy) | 8 | 0 |
| Our adapter option `experimental.disableFastPath` (throwaway copy) | 8 | 0 |

The fix in the dependency changes `pnpm-workspace.yaml` and `pnpm-lock.yaml`. The product session put three options
to the owner on 2026-12-16: a patch to `@livestore/adapter-web` 0.5.0 (recommended), the adapter option in our code, or
an upgrade to 0.5.1. The owner's word, relayed the same day: "4th patch, upstream's fix (Recommended)": upstream's
change of commit 3a235960e as a patch of 0.5.0, changing a new file in `patches/`, `pnpm-workspace.yaml` and only the
hash lines of the lock, no other dependency change; the patch's comment names upstream's commit and says it is
dropped at 0.5.1; a commit of its own, apart from the readable message. The readable message is our code and needs
no dependency change.

## Acceptance criteria

- [x] Reproduce · A smallest case on an invented stand: a second tab opened during a 1,500-note fill fails.
- [x] Cause · The failing read, the error's shape and why the fallback does not run are shown on the stand, and a
      throwaway copy with the reads made recoverable opens every second tab.
- [x] Message · A tab whose Lake does not open shows an alert in plain words, never an empty page; for the refused
      read it says the saved copy could not be read while another tab was probably writing it, and to reload.
- [x] Fix · After the owner's choice, a second tab opened during a fill of 5,000 invented notes opens, and every tab
      shows the same 5,000 files as the server once the fill ends.
- [x] Review · Each change passes two reviewers on different models, and a browser check with two tabs during a
      large fill.

## Evidence

- 2026-12-16 · Reproduction and cause (Orchestrator): the table above; probe and logs in the session's scratch
  (`main-1500`, `fix-1500`, `nofast-1500`). The failing tab's error, read in the page: name
  `~@livestore/common/UnknownError`, message empty, cause a `DOMException` named `NotReadableError` ("The requested
  file could not be read…"), 3 of 3 during a 5,000-note fill (the run's output was read in the session, not kept);
  every failed tab of both browser checks below showed the text that only this shape gives.

- 2026-12-16 · Readable message (Verifiers): two reviewers, Opus and Sonnet, PASS in round 2 after round 1's notes
  (a reload during the fill meets the same refusal, so the text says to wait for that tab; the chain of causes is
  walked; LiveStore's note is used). Left as is, by the Opus reviewer's leave: a cause that is a whole Effect `Cause`
  and a `note` below the top error give the generic text, never an empty one. `pnpm check` clean; web 381 tests.
  Browser check (Sonnet, round 1 text, 5,000 notes, build without the patch): 5 of 6 second tabs failed during the
  fill and each showed the alert, none a blank page; a reloaded tab after the fill showed "Objects 5000". Round 2
  text (Sonnet, a fresh stand, 15,027 events): 3 of 6 second tabs failed during the fill, each showing the new text
  exactly with the page around it; the failed tab reloaded after the fill opened with "Objects 5000", as did tab 1.
  The bare UnknownError stays in the console only.
- 2026-12-16 · Patch (Verifiers): `patches/@livestore__adapter-web@0.5.0.patch`, the lock only in its hash lines.
  Two reviewers, Opus and Sonnet, PASS in round 2 after the Opus reviewer's three wording notes of round 1 (the
  Sonnet reviewer had none); the Opus reviewer ran the
  installed function with a refused header read and a refused snapshot read: the patched copy falls back in both,
  the unpatched one dies. Suites on the patch alone: lake 153, server 1,135, web 377, `pnpm check` clean; the web
  suite on `main` with both changes: 381. Browser check (Sonnet, 5,000
  notes, installed Chrome): 40 of 40 second tabs opened during the fill (867 to 12,093 of 15,027 events), no console
  error but the known favicon 404; after the fill a kept second tab, tab 1 and a late tab each held the server's
  5,000 names exactly (missing 0, extra 0), read from each tab's store; the kept and the late tab showed
  "Objects 5000" (tab 1 stayed on the folder page).

## Work log

- 2026-12-16 · Orchestrator (line 3): opened on the product session's word; reproduced, found the cause in
  `@livestore/adapter-web` 0.5.0 and sent the options. The readable message is built (`apps/web/src/lake/stopped.ts`
  `whyFailed`, used by `runtime.ts` and `Layout.tsx`) and is with two reviewers and a browser check.
- 2026-12-16 · Orchestrator (line 3): the owner chose the patch; built, reviewed and checked as above. Two commits on
  local `main`, the readable message first (1decc37) and the patch apart from it (aa4fd73), then these records.
  Done; not pushed.
- 2026-12-16 · Orchestrator (line 3): a review of these records found them true to their sources; its notes are
  taken in (the upstream dates, which reviewer gave the wording notes, the web suite on `main`, tab 1's page, the
  commit ids).
