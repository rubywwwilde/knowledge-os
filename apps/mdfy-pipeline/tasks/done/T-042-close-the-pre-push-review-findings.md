---
id: T-042
title: Close the pre-push review findings
status: done
roadmap: R-03
created: 2026-11-24
updated: 2026-11-24
---

## Goal

The change goes to the shared repository with no known defect that breaks it and with records that hold only what the repository may hold. The second pre-push reviews (Opus and Sonnet, kept outside the repository with the review) of the squashed commit found: a scenario driver that passes the whole developer environment and fails the module's own suite; reconciliation that can stall on lookups that keep failing; a version whose outcome line is lost after a transport failure; a version that can get two outcome lines; outcome lines held behind observations in lookup order; a sync failure without its reason; and records that still state one clone's history, one machine's setup, and descriptions of private checks.

## Acceptance criteria

- [x] The module's suite passes; no scenario driver or test passes the developer's whole environment to a service or host.
- [x] Reconciliation cannot stall on a lookup error that is not a transport error; a version ended by a transport failure is still reported when it becomes final; no digest and epoch gets two outcome lines; a sync failure logs its reason. Each with a test.
- [x] No record states a local branch, clone, checkpoint hash, machine path or setup, or describes the owner's private material beyond "a private check outside the repository"; owner's product decisions stay.
- [x] Both reviewers re-read the delta and find nothing blocking.

## Evidence

- The two reviewers (Opus and Sonnet) re-read the delta three times; their last readings of the pushed commit `6678870` found nothing blocking (reviews kept outside the repository). Opus ran the checks on it: `pnpm check` exit 0; `CI=1 pnpm test` lake 119, server 310, web 28, Playwright 62, all passed; module pytest 986 passed, 1 skipped (the SPEC-020 reference comparison). Pushed to the shared repository on 2026-11-24 by the owner's word (Q-041).

## Work log

- 2026-11-24 · Orchestrator. Opened from the second pre-push reviews; the owner's rule is to fix what breaks before the push ([Q-030](../../docs/archive/OWNER.md#q-030--decision--closed--what-to-fix-before-the-push)).
- 2026-11-24 · Implementer (Claude Sonnet 5.5). Closed the code, test, driver and `docs/development.md` findings of the second reviews; the records are for the agent that cleans them. `clean_environment` takes `allow=` (exact variable names, a pattern is refused); `Host.allow` is empty unless a driver that means a model sets `Host.allow = MODEL_VARIABLES`, as the model drivers and `t026_host_acceptance.py` now do. `check_pdf_recovery.py timeout` waits for the discovery limit. Host: a non-transport lookup failure gets three tries and counts in `lookup_failed`; a transport failure or passed limit no longer records the version as reported; reconciliation re-checks the intake after its lookup; settled versions' reports go ahead of waiting observations; `STARTUP_FAILED` carries `detail`, a cleaned last line of the sync's output. `compact_index.guide_records` cannot loop on an over-long reference; two comments no longer name a local hash.
- 2026-11-24 · Implementer (Claude Sonnet 5.5). The servers the end-to-end tests start no longer get `OPENAI_API_KEY` or any `MEMORY_OS_*` (`apps/web/e2e/childEnv.ts`, with `childEnv.spec.ts`); reconciliation skips a stale non-final snapshot of an epoch the hand-off already reported; a lookup cancelled by the worker's exit logs `LOOKUP_CANCELLED`, not `LOOKUP_GAVE_UP`.
- 2026-11-24 · Orchestrator. All four criteria met by the reviewers' last readings and the checks above; the work was pushed as `6678870`. Task closed.
- Deviations: none from the criteria; three rounds of re-reading were needed (records still holding local history and private checks, then the web tests' environment and a duplicate-outcome race), all fixed before the push. Owner product decisions quoted in OWNER.md were kept, against one reviewer's non-blocking advice.
