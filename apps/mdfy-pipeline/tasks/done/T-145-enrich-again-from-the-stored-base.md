---
id: T-145
title: A failed or capped Enrich can be run again from the stored base, from the Note panel and over MCP
status: done
roadmap: R-05
spec: SPEC-114
created: 2026-12-15
updated: 2026-12-15
---

## Goal

The owner's decision of 2026-12-15 (translated): "Yes, build it". A person sees an "Enrich again" button in the Note
panel when Enrich ended in failure or hit its spend cap; a click repeats only the description from the stored base,
with no new conversion. Agents get the same operation over MCP, off by default and under a daily spend limit per
workspace. What is built and how it is accepted: [SPEC-114](../../docs/specs/SPEC-114-enrich-again-from-the-stored-base.md).

## Acceptance criteria

- [x] AC-1: the service describes a non-media item again from its stored base, with no conversion
- [x] AC-2: a capped note keeps its base, and the base comes back for the next description
- [x] AC-3: the service refuses in its order and joins a pending request
- [x] AC-4: the cap test setting reaches the capped path after one pass
- [x] AC-5: `enrichAgain` is offered exactly for the outcomes SPEC-114 lists
- [x] AC-6: the request acts only on the current version of a file of its own workspace, and only when offered
- [x] AC-7: the host verifies a non-media describe-only epoch and records its outcome
- [x] AC-8: agents discover `enrich_again`, and it acts only when turned on
- [x] AC-9: the button is shown when offered, sends once, and says what happened
- [x] AC-10: live, in a real browser and over MCP on invented data, with the spend recorded
- [x] AC-11: the setting is read from the models file, and the ledger counts days across restarts
- [x] AC-12: the store migrates from 8 to 9 and opens 9 as current
- [x] Two reviews (Opus and Sonnet) pass; `pnpm check`, `pnpm test` and the pipeline's tests pass

## Evidence

- Pipeline (AC-1 to AC-4, AC-11 models-file half, AC-12): `tests/test_spec114_describe_again.py` (22) and
  `tests/test_model_config_mcp_enrich.py` (18); 30 of the new cases fail on the earlier source. Affected suites: 245 and
  725 passed (16 skipped); the door and SPEC-114 files 44 passed after the last fix.
- Server and web (AC-5 to AC-9, AC-11 server half): `pnpm check` clean; server suite 49 files, 1077 passed; web suite
  24 files, 353 passed (run apart, `--maxWorkers=2`).
- Reviews: five rounds of two reviewers (Opus, Sonnet). Findings fixed at their root: the tooltip for recordings, a PDF
  past its deadline naming a model, the button hidden when the note could not be read, `not_handed_over` refused as
  busy, the waiting state first missing, then too broad, then tied to the host's watch instead of the service's facts.
  The last round of both passed with nits only, fixed without a further round (product decision 397).
- AC-10, live on an invented stand in a real browser and over MCP: [the recorded scenario](../../scenarios/SPEC-114-enrich-again.md)
  with three rechecks. A, B and D each got one describe-only epoch (convert unit `reused`, no conversion), ended
  `described` with `RESULT_VERIFIED` and `OUTCOME ok=true`; B's `BASE_REUSED` matched its kept base; the MCP ledger held
  one row of 0.50; the limit, the setting off in the second workspace, `digest_busy` while running and `404` across
  workspaces were seen. The waiting sentence under the head and the column's "Queued" / "Waiting to be enriched again."
  were seen while a second ask waited behind the first, and no file read "waiting" after reload. One deviation, recorded
  in the spec: the blank picture C was described (its Docling base holds the "not read" notice), so it served as the
  case the button does not offer. Spend of all live runs: USD 0.163 (0.0517, 0.057, 0.032, 0.022).

## Work log

- 2026-12-15: SPEC-114 written by an Architect (Opus), read three times by a Verifier (Opus), set `ready`. Owner's
  answers recorded in it: the plain base is shown while a capped note is described again; MCP stays, off by default,
  with a daily limit per workspace whose default is USD 2; full scope. Schema order agreed with the other lines: 9 this
  task, 10 the table of file names, 11 "Forget file". Build not started.
- 2026-12-15: built by two Implementers (Sonnet: pipeline; server and web), reviewed in five rounds by Opus and Sonnet,
  checked live four times by a Verifier (Sonnet). Line 5 took the root defect found on the way, the watch's deadline of an
  `again` starting before the new epoch (`PipelineClient.ts`). Done.
- Deviations: AC-10 step 1's picture C ended `ready / described`, not `skipped / no_eligible_text` (recorded in the
  spec). Beyond the first draft, built by the spec's later edits: the `queued` / `enrich_again_waiting` state after an
  accepted ask, judged by the service's row; the processing answer's `media` flag; `ENRICH_AGAIN_RELEASE_FAILED`. The
  Note panel's wiring has no render test (the web tests have no DOM); it was checked in the browser.
