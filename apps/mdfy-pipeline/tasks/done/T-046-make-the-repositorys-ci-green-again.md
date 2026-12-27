---
id: T-046
title: Make the repository's CI green again
status: done
roadmap: R-05
created: 2026-11-24
updated: 2026-11-24
---

## Goal

The repository's CI on `main` passes again. It has been red since the pipeline's first push: a supervisor test asserts restart delays measured on the wall clock and fails on the slow runner, and every web e2e test server starts the pipeline child on a runner without `uv`, which loops failed environment syncs and makes timing-sensitive e2e tests fail. The owner chose to land the fix as its own commit ([Q-045](../../docs/archive/OWNER.md#q-045--decision--closed--land-the-ci-fix-as-its-own-commit)).

## Acceptance criteria

- [x] The supervisor tests use a controlled clock, not wall time.
- [x] A documented server setting starts no pipeline: availability reads `down` with reason `disabled`, the hand-off answers from memory, nothing loops; `pnpm start` is unchanged by default.
- [x] The web e2e servers use the setting; every e2e spec passes with it.
- [x] `CI=1 pnpm test` passes twice locally without `uv` on PATH; after the push, the repository's CI run of the commit is green.

## Evidence

Verifier: Claude Sonnet 5.5, 2026-11-24. Commit `e1ab691` of the Knowledge OS repository (pushed to `origin/main`), read from a clean copy at that commit.

1. The supervisor takes an injectable clock (`now`, default `performance.now()`) for the "stayed ready" time; `PipelineProcess.test.ts` drives it with a hand-moved clock, ends stub workers from the ready callback, and uses a stub sleeper for the backoff delays. The remaining `Date.now`/`setTimeout` uses are polling helpers and stub-worker scripts, not assertions on restart delays. Pass.
2. `Pipeline.ts` reads `PIPELINE_DISABLED` (default false) and uses `disabledPipelineProcess()` (phase `down`, reason `disabled`, no child, one `PIPELINE_DISABLED` log line); `docs/development.md` documents it; `PipelineView.test.ts` has a layer test (availability `down`/`disabled`, the hand-off holds, nothing sent, no note). Running-app check, kept outside the repository (`t046-check`, run 2): the default server logged `ENVIRONMENT_SYNCED`, `SPAWN`, `READY_VALIDATED`, `RECONCILED`; the disabled server logged only `PIPELINE_DISABLED` and `PIPELINE_SEEN down/disabled`, no spawn or restart; screenshots show "Not enriched" for the default and "Pipeline not running" with the note panel saying "(disabled)" for the disabled one. Pass.
3. `apps/web/e2e/fixtures.ts` adds the option `pipeline` (default false) and passes `pipelineEnv(pipeline)` to every test server; `childEnv.spec.ts` checks that a developer's own value cannot leak in either way. CI ran all 67 e2e specs green. Pass.
4. Local runs are in the Work log (two without `uv`). CI run 45491330178 on `e1ab691`: status completed, conclusion success, job `check` in 7 min; Lake 119 passed; server 405 passed, 5 skipped (410); web unit 75 passed; web e2e 67 passed (4.8 min). Pass. Deviation: the criterion names `CI=1 pnpm test`; the commit makes CI run `pnpm test:ci` (packages one after another, job limit 25 minutes), because the unit tests and Playwright competing for two cores was a second cause of the e2e failures. Recorded as a deviation, not a failure.

Pre-commit reviews (Opus and Sonnet, two rounds) and the running-app check are kept outside the repository (`t046-*` review files; `t046-check` and its second run). Owner's word: "As a separate commit." (Q-045) and "Yes, commit and push".

## Work log

- 2026-11-24 · Orchestrator. Opened from CI runs 45442441453 and 45471869315 (red on `main`); the owner chose a separate commit.
- 2026-11-24 · Orchestrator. The CI run on the app side's `29afeb0` also failed: 11 web e2e tests at the Lake-opening wait (`apps/web/e2e/fixtures.ts:219`), on `d2ca293` it was 2; the same suite passes locally under CI's conditions (no `uv`, two workers), so the runner's slowness is part of the cause.
- 2026-11-24 · Implementer (Claude Sonnet 5.5). Built on a clean copy of `origin/main` (`29afeb0`): the supervisor's "stayed ready" time comes from an injectable clock and its tests no longer race on wall time (the stub is ended from the ready callback); a server setting `PIPELINE_DISABLED` starts no pipeline child (availability `down`, reason `disabled`, the hand-off holds); the web e2e fixtures set it unless a test opts in; one sentence in `docs/development.md`. `pnpm check` clean; `CI=1 pnpm test` without `uv` passed twice (119 Lake, 75 web unit, 409 server, 67 web e2e each). The 11 failures did not reproduce here, so only the GitHub run after the push can show whether a second cause remains. Next: two reviews (Opus, Sonnet) and a check in the running app, then the owner's word.
- 2026-11-24 · Verifier (Claude Sonnet 5.5). Read the diff of `e1ab691`, the check logs and screenshots, and CI run 45491330178 (success on `e1ab691`; 119, 405 + 5 skipped, 75, 67 passed): all four criteria pass; deviation: CI runs `pnpm test:ci`, not `pnpm test`. Task left in `active/` for the Orchestrator to move.
- 2026-11-24 · Orchestrator. Committed and pushed as `e1ab691` by the owner's word (in conversation, translated: "Yes, commit and push"); CI run of the commit green. Closed.
- Deviations: CI runs a new script `test:ci` (the workspace packages one after another) instead of `CI=1 pnpm test`, because the review traced the runner's failures to the server's unit tests running beside the browser tests on two cores; the job limit was raised to 25 minutes; the folder watch's quiet-folder test got wider margins instead of a controlled clock, since its file-system timestamps cannot be moved.
