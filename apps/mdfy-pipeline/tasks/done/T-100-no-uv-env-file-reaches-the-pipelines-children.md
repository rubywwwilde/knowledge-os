---
id: T-100
title: No uv env file reaches the pipeline's children
status: done
roadmap: R-06
spec: SPEC-064
created: 2026-12-04
updated: 2026-12-04
---

## Goal

SPEC-064 gives each step the host starts for the pipeline only the names it needs, so the install steps hold no model key
and `serve` holds only the keys the models file references. One path got around it: `stepEnvironment` passed every `UV_*`
setting through, `UV_ENV_FILE` included, and the pipeline's `uv run` commands did not refuse an env file. If the host's
environment ever held `UV_ENV_FILE`, uv would load that file's variables, keys included, into every step. That includes
`migrate` and the check, which must hold no key. The graph module's run (`GraphRun.ts`, in the graph module's work, not yet on main) already drops it and passes `--no-env-file`; when that module is merged, the same rule applies to it.
This was found by another session's reading of the code and is fixed at its root here, for every child that takes its
environment from `stepEnvironment`.

Defect against SPEC-064; no behaviour a person sees changes.

## Acceptance criteria

The criteria are those of [DEC-082](../../docs/decisions/DEC-082-uv-settings-reach-only-the-sync-step-and-no-uv-run-reads-an-env-file.md),
which widened this task on 2026-12-04 after its two reviews: uv's own settings reach only the sync step, without
credential names, `UV_ENV_FILE` or `UV_PROJECT_ENVIRONMENT`; the run steps get none; every `uv run` passes
`--no-env-file`. The first criterion as first written (uv's other settings kept on every step) is superseded.

- [x] AC-a: `stepEnvironment` gives `UV_*` to the sync step only (vitest, the DEC-082 fixture).
- [x] AC-b: search's sync gets the same `UV_*` names as the pipeline's; its `migrate` (`prepare`) and `serve` none (vitest).
- [x] AC-c: one invariant test over `defaultLaunch` and `searchLaunch`: every `uv run` carries `--no-env-file`.
- [x] AC-d: on the stand, the pipeline started through the app reaches ready with `UV_PROJECT_ENVIRONMENT` and `UV_ENV_FILE`
  set on the host; the scratch environment stays empty; the `STEP_ENVIRONMENT` lines and both `serve` processes' environments
  hold no host `UV_*` beyond the sync's and no invented key.
- [x] AC-e: the comments on `isUvSetting` and above `defaultLaunch`, and `docs/development.md`, describe the rule.
- [x] AC-f: `pnpm check` and `pnpm test` pass; two reviewers on different models read the change.
- [x] Shown on the real uv: with `UV_ENV_FILE` pointing at an invented file holding a key name, `uv run` loads it without the
  flag and does not with it.

## Evidence

Gathered by the orchestrator on 2026-12-04, read by five review rounds (Opus and Sonnet each), and accepted on 2026-12-04 by a separate Verifier (Claude Sonnet 5.5, `verifier-acceptance.md`), who reran the tests and the real-uv check and read the stand's raw files. Evidence
files are kept with the T-099 bench evidence, outside this repository.

- AC-a, AC-b, AC-c: `PipelineEnvironment.test.ts`, `PipelineProcess.test.ts`, `Search.test.ts`: 88 passed (94 with
  `ModelConfigCheck.test.ts`). Fail on the old code, by the second Opus review's scratch-copy runs: 11 of the selected
  cases fail on the code before this task, 7 on the first change, and each DEC-082 exclusion and the flag, removed alone,
  fails its own cases. The invariant test (AC-c) was then widened to nested fields, an option before `run` and the
  flag's place before the command.
- AC-d, stand started through the app's launcher with no model, `SEARCH_DISABLED=true`, and on the host `UV_ENV_FILE`
  (an invented file holding an invented key), `UV_PROJECT_ENVIRONMENT` (an empty scratch folder) and `UV_CACHE_DIR`.
  The pipeline reached ready (`READY_VALIDATED`). `STEP_ENVIRONMENT`: sync `[HOME,LANG,LOGNAME,PATH,PYTHONDONTWRITEBYTECODE,
  TMPDIR,USER,UV_CACHE_DIR]`; config_check, migrate and serve hold no `UV_*`. `ps eww` on the `serve` launcher
  (`uv run --locked --no-sync --no-env-file memory-os serve …`) and its worker: no host `UV_*` and no invented key; the
  worker holds, beyond the step's names, only what uv adds (`UV`, `UV_RUN_RECURSION_DEPTH`, `VIRTUAL_ENV`) and macOS's
  `__CF_USER_TEXT_ENCODING`. The scratch folder stayed empty; the
  invented value is in no log line.
- Browser check: the web app on that server watched an invented folder through "Add folder"; its one text file showed
  "Not enriched", as expected with no text model.
- AC-f: `pnpm check` passes. `pnpm test`: lake 131, web unit 191, server 659 passed. The web end-to-end runs failed under
  a load average of 50–64 from other work on the machine, a different set each time: 8 (`folders.spec.ts:93`,
  `objects.spec.ts:82`, `:95`, `:108`, `:123`, `:156`, `processing.spec.ts:69`, `properties.spec.ts:43`), then 3
  (`properties.spec.ts:136`, `screen.spec.ts:39`, `search.spec.ts:208`), then 1 (`screen.spec.ts:39`) of 79. Each
  passed when re-run on its own (the four files of the first eight: 29 of 29; the three others: 3 of 3; `screen.spec.ts:39`
  also 3 of 3 with `--repeat-each 3`). No end-to-end test starts a uv child: the harness disables the pipeline and search
  for every server it starts unless a test asks for them, and none does.
- AC-f after the fifth reviews (files `evidence/pnpm-check-final.log`, `pnpm-test-final.log`, `e2e-objects156-rerun.log`):
  `pnpm check` exit 0; `pnpm test`: lake 131, web unit 191, server 659 passed; end-to-end 78 of 79, the one failure
  `objects.spec.ts:156` ("Target page, context or browser has been closed" at 30 s) under a load average of about 270;
  re-run alone with `--repeat-each 3`: 3 of 3 passed.
- Real uv (0.11.7): an invented env file's key reached a `uv run` child without the flag and did not with it. Reproduced
  independently by the first Opus review, which also showed that such a file can steer uv itself
  (`UV_PROJECT_ENVIRONMENT`), and that `uv sync` does not read `UV_ENV_FILE`.
- The stand's raw files carry a README naming each file's PIDs, roles, source lines and the launch entry.

## Work log

- 2026-12-04: Built in the T-099 working copy as its own commit. `apps/server/src/PipelineEnvironment.ts`: `isUvSetting`
  excludes `UV_ENV_FILE`. `apps/server/src/PipelineProcess.ts`: `--no-env-file` on `serve`, `migrate` and `check`.
  Tests: `PipelineEnvironment.test.ts` (the host fixture holds `UV_ENV_FILE`; a case per step) and
  `PipelineProcess.test.ts` (the three commands). `PipelineEnvironment.test.ts` and `Search.test.ts`: 31 passed. On the
  real uv (0.11.7), an invented env file's key reached the child without the flag and did not with it.
- 2026-12-04: At the product level's word, search's two `uv run` commands (`apps/server/src/Search.ts`, `prepare` and
  `serve`) carry `--no-env-file` too, with a case in `Search.test.ts`, so every uv child of the server refuses an env file;
  search's step environment already came from `stepEnvironment`. The three server test files: 86 passed. To be told to
  the app's author: the server's uv children no longer read an env file. Remaining: `pnpm check` and `pnpm test` after
  this change, two reviews, the stand start.
- 2026-12-04: Reviews of the first change (Opus, Sonnet: 0 blocking) found the same gap at its root: every step took every
  `UV_*`, so an index URL's credentials reached `serve` and `UV_PROJECT_ENVIRONMENT` steered both modules. The product level
  agreed to widen the task; the Architect wrote DEC-082, a Verifier read it (ready, five wording points applied). Built:
  `stepEnvironment` gives `UV_*` to the sync alone and drops `UV_PROJECT_ENVIRONMENT`; an invariant test over both
  launches; a search test on the same fixture; the step-environment process test now expects `UV_CACHE_DIR` in the sync
  alone. The three server test files: 88 passed. Remaining: `pnpm check`, `pnpm test`, two reviews, the stand (AC-d).
- 2026-12-04: Correction to the second entry: only search's sync step took its environment from `stepEnvironment`; its
  `prepare` and `serve` were built from the base and search's own names and never held a `UV_*`. Second reviews (Opus,
  Sonnet: 0 blocking) applied: the invariant test walks nested fields, finds `run` after options and requires the flag
  before the command; comments name what uv adds (`UV`, `VIRTUAL_ENV`, `UV_RUN_RECURSION_DEPTH`) and `Search.ts` no
  longer says "only"; `docs/development.md` names `LC_ALL` and `LC_CTYPE` and the unwritable-cache failure; the evidence
  names every end-to-end failure and its re-run. The graph module's own run must follow DEC-082 when merged (its server
  code still passes `UV_*` other than `UV_ENV_FILE`); the graph session was told the rule and agreed. Remaining: the
  third review of this change.
- 2026-12-04: Third reviews (Opus: 1 blocking, 5 not). Blocking, applied: `docs/development.md` and DEC-082 said uv's
  "Failed to initialize cache" is relayed beside `invalid_model_config`; it is not, since the server drops the check step's
  stderr (the reviewer's stub probe: the log holds `CONFIG_CHECK_EXIT exit_code=2` alone). Both now say what is logged, and
  that without `UV_CACHE_DIR` the sync fails first with uv's reason. Telling uv's own failure apart from the check's refusal
  stays the separate defect DEC-082 names. Applied too: the invariant test now counts every uv command (7: 2 syncs, 5 runs,
  `argv[0]`'s base name `uv`) and skips the separate value of the options it lists when finding `run` and the command,
  so `uv --directory X run` is counted and `--python 3.14` is not taken for the command (the second entry's "finds `run`
  after options" held only for options without a value); DEC-082 names `UV` among what uv adds. The three server test
  files: 88 passed. When the graph module merges: its `defaultGraphLaunch` joins the invariant test's list and its run
  gets no `UV_*` (its own filter still passes them). Remaining: a fourth review of this delta, `pnpm check` and `pnpm test`
  with their summary lines kept, a Verifier's acceptance.
- 2026-12-04: Fourth reviews (Opus, Sonnet: 0 blocking). Opus confirmed the cache sentences on the real uv through the
  server, and the invariant test in 41 mutation runs. Applied: the docs' condition is the sync's own cache (`UV_NO_CACHE`
  counts as having one); the invariant test counts `uvx` too and forbids `--env-file` before the command; its comment
  says an unlisted value-taking option makes it fail, never pass; DEC-082's AC-c and AC-e match the test and the
  comments. The exit-2 ambiguity at the check step gets its own backlog task, T-101. Remaining: a fifth review of this
  delta, `pnpm check` and `pnpm test` with their summary lines kept, a Verifier's acceptance.
- 2026-12-04: Fifth reviews (Opus, Sonnet: 0 blocking). Opus: the `uvx` count and the `--env-file` ban fail on all 17
  mutation runs; the real uv confirms the `UV_NO_CACHE` sentence. Applied to the records: DEC-082 no longer says losing
  `UV_NO_CACHE` costs nothing, and links T-101. Closed for review at the product level's word: no further rounds for
  cases that do not exist in the code. Known limits of the invariant test (AC-c), each failing loudly or absent today:
  a uv wrapped in another program (`env uv`, `sh -c`, `python -m uv`) is not counted; a `uvx` command is counted but not
  checked for the flag, so a new one changes the count of 7 and is looked at by hand; an option that takes a separate
  value and is missing from the test's list makes the test fail, never pass. Remaining: `pnpm check` and `pnpm test`
  with their summary lines kept, a Verifier's acceptance.
- 2026-12-04: A separate Verifier (Sonnet) accepted every criterion by its own checks: the three server test files 88
  passed, the stand's raw files, the comments and doc, the kept logs, and the real uv (without the flag the invented
  value reached the child, with it `None`). Its caveat on AC-f: no single clean `pnpm test`, since the one end-to-end
  failure passed only on its own re-run. Closed; not committed: a commit waits for the owner's word, as its own commit.
- 2026-12-04: Deviations: from SPEC-064, none in behaviour beyond what DEC-082 decided (uv's settings to the sync step
  alone, `--no-env-file` on every `uv run`); SPEC-064 points to DEC-082 for its step-environment lines. The invariant
  test's known limits are listed above.
- 2026-12-09: Carried into the integration branch by product decision 379, as a hunk on the branch's own files. The branch has one more `uv run` (search's `capabilities`), so the invariant test of AC-c counts 8 commands (2 syncs, 6 runs); the branch test that pinned the old `stepEnvironment` now checks that no step gets `UV_ENV_FILE`. Tests of `PipelineEnvironment`, `PipelineProcess`, `Search` and `GraphRun`: 238 passed. The stand check of AC-d was not repeated here.
