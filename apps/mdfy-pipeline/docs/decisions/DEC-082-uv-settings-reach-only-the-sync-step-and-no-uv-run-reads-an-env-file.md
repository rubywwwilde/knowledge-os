---
id: DEC-082
title: uv's own settings reach only the sync step, without the env file and the project environment; the run steps get none, and no `uv run` reads an env file
status: accepted
date: 2026-12-04
decided_by: orchestrator
---

## Context

[SPEC-064](../specs/SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md), "Named environments for the server's children", gives each step the server starts for the pipeline only the names it needs. Its base row hands every step "every `UV_*` (uv's own settings) except names holding `PASSWORD` or `TOKEN` and `UV_PUBLISH_*`". The steps are `uv sync --locked`, `config check`, `migrate` and `serve`. The rule lives in `isUvSetting` (`apps/server/src/PipelineEnvironment.ts:26`), which `stepEnvironment` applies to every step (`:50`).

[T-100](../../tasks/done/T-100-no-uv-env-file-reaches-the-pipelines-children.md) fixed one leak through that row. `UV_ENV_FILE` reached every step, and `uv run` loads the named file's variables, keys included, into its child. The fix drops `UV_ENV_FILE` from every step and adds `--no-env-file` to the five `uv run` commands the server starts: the pipeline's `serve`, `migrate` and `config check`, and search's `prepare` and `serve`.

Two reviews of T-100, on two different models, found that the same row leaks in two more ways. It is one gap, and its root is the row itself:

- **Credentials written into an index URL reach the run steps.** A name filter cannot see `https://user:secret@host/…` inside `UV_INDEX_URL`, `UV_EXTRA_INDEX_URL`, `UV_INDEX`, `UV_DEFAULT_INDEX` or `UV_FIND_LINKS`. On the real uv, `uv run` passed such values unchanged into the Python child, `serve` included, where they live as long as the service. `config check`, `migrate` and `serve` run with `--no-sync` and never touch an index.
- **`UV_PROJECT_ENVIRONMENT` from the host steers every step.** With it, the pipeline's exact sync would rewrite an environment outside the module, and search's sync, which takes the same `stepEnvironment("sync")`, would then rewrite the same environment from a different lock. Search's run steps do not get the variable, so search would also sync into one place and run from another.
- **The run steps do not need `UV_*`.** Search's `prepare` and `serve` (`apps/server/src/Search.ts:258-266`) have run with no `UV_*` at all since search landed: `prepare` gets the base names and the offline flags, `serve` the search environment. They work. That is the precedent.

The reviews also noted that the spec's quoted command for the check (SPEC-064, "One parser, three readers") and the step paragraph of `docs/development.md` still describe the old rule.

## Options

Criteria, from SPEC-064 and the owner's standing rule to fix a bug at its root:

1. No step gets a value it does not use. Above all, no step that runs the module's own code gets a credential or a setting that changes where uv installs or what it loads.
2. The pipeline and search follow one rule, so that one review covers both.
3. A working install keeps working. Where it cannot, the loss is named and fails loudly.
4. The server keeps building environments from names. It never reads or rewrites a value, because its log shows names only.

**A. Keep the base row and extend the name filter** (also drop `UV_PROJECT_ENVIRONMENT`, `UV_INDEX_URL` and the rest). Lost. Every new uv setting would pass by default. The filter cannot tell a plain index URL from one that holds a credential, and it still gives the run steps settings they never use. This fails criterion 1 for every uv release to come.

**B. `UV_*` to the sync step only; the run steps get none.** Chosen. Only the sync step uses an index, a cache to install from, or a choice of interpreter. The run steps follow search's precedent, which meets criterion 2. The sync step still drops what no install needs: credential names, `UV_ENV_FILE`, and `UV_PROJECT_ENVIRONMENT`, so that each module syncs into its own `.venv`.

**C. As B, but give the run steps a short allowlist (`UV_CACHE_DIR`, `UV_PYTHON_INSTALL_DIR`).** Lost, but kept as the fallback. Measured below: with `--no-sync`, the run steps need no interpreter setting. They do open uv's cache, and that matters only when the default cache cannot be created. An allowlist would make the pipeline differ from search, which has run without it. If an operator's setup needs it, this option is taken in a new decision for both modules at once.

**Credentials inside an index URL for the sync step** (the orchestrator's point 4, not criterion 4 above). Two ways were weighed.

- **Strip `user:pass@` from the sync step's URL-valued `UV_*`.** Lost.
  - The sync's uv is the one consumer such a credential has. Stripping it turns an install that authenticates into one that fails with an index error.
  - The server would read and rewrite values, which breaks criterion 4. A log of names only could not show the rewrite, so the change would be hidden.
  - It would protect only against code that runs during the sync. Both locks have no package without a wheel (31 and 71 packages, checked on 2026-12-04), so the only build backend that runs is the module's own. And code run as the same user can read that user's files in any case.
  - Proxy variables with `user:pass@`, which the sync also takes, are the same class and would need the same treatment.
- **Leave as is.** Chosen. Private-index credentials stay unsupported, as SPEC-064 already says. A credential written into an index URL reaches the sync step only. It no longer reaches `config check`, `migrate` or `serve`, and those were the leak.

**Measured on the real uv (0.11.7), on 2026-12-04**, in a scratch project with invented content, no dependencies, `requires-python = ">=3.12"`, and a separate scratch home:

- The project was synced with `UV_PYTHON` set to an interpreter that default discovery would not choose, and with `UV_CACHE_DIR` set. Then `uv run --locked --no-sync --no-env-file` ran with no `UV_*` at all and with that interpreter's folder off `PATH`. The child ran on the synced interpreter. `.venv` was not touched (its `pyvenv.cfg` kept its time and version). The child's only `UV_*` was `UV_RUN_RECURSION_DEPTH`, which uv adds itself.
- The same run created uv's default cache under `HOME` (12 KB of interpreter data).
- With `HOME` read-only and no `UV_CACHE_DIR`, the run failed at once with exit 2: "Failed to initialize cache". With `UV_CACHE_DIR` alone it ran. With `--no-cache` it also ran, using a cache in `TMPDIR`.
- A sync given `UV_PROJECT_ENVIRONMENT` built the environment at that path, on a different interpreter, and not in `.venv`.
- A run step given `UV_INDEX_URL` and `UV_EXTRA_INDEX_URL` with invented `user:secret@` passed both unchanged to the child.

## Decision

The orchestrator ruled B on 2026-12-04, under the owner's standing rule to fix a bug at its root. The Architect weighed point 4 and the run steps' loss: leave the index URLs as they are, and accept the loss below.

The table of SPEC-064, "Named environments for the server's children", becomes:

| Step | Variables |
|---|---|
| base (every step) | `PATH`, `HOME`, `USER`, `LOGNAME`, `TMPDIR`, `LANG`, `LC_ALL`, `LC_CTYPE`, each when set; `PYTHONDONTWRITEBYTECODE=1`. No `UV_*`. |
| `uv sync --locked` | base, and every `UV_*` that is set except: names holding `PASSWORD` or `TOKEN`, `UV_PUBLISH_*`, `UV_ENV_FILE` and `UV_PROJECT_ENVIRONMENT`; and `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` (either case), `SSL_CERT_FILE`, `SSL_CERT_DIR` when set. No model key, no `MEMORY_OS_*`, no `KOS_MODELS_CONFIG`. |
| `migrate` | base only |
| `config check` | base, `KOS_MODELS_CONFIG`, every `MEMORY_OS_*` that is set. No key: env references are listed, not checked (`--defer-env-keys`). |
| `serve` | base, `MEMORY_OS_DOOR_TOKEN`, `KOS_MODELS_CONFIG`, every `MEMORY_OS_*` that is set, `HF_HUB_CACHE` when set, and exactly the names in the check's `env_names` |

Every `uv run` the server starts passes `--no-env-file`. The pipeline's check step is `uv run --locked --no-sync --no-env-file memory-os config check --json --defer-env-keys`; `migrate` and `serve` carry the same flags.

Search's sync takes the sync row through `stepEnvironment("sync")`. Its `prepare` and `serve` keep their own environments, which hold no `UV_*`, and the same flag.

What this supersedes in SPEC-064:

- the base row's "and every `UV_*` (uv's own settings) except names holding `PASSWORD` or `TOKEN` and `UV_PUBLISH_*`";
- the `uv sync --locked` row, which gains the `UV_*` it took from the base, minus the two new exclusions;
- the quoted check command in "One parser, three readers", which gains `--no-env-file`.

The rest of SPEC-064 stands. That includes the rule that an `{ env = … }` key reference may not name a `UV_*` variable: the sync step still takes `UV_*` and must hold no key.

## Consequences

- `config check`, `migrate` and `serve` hold no uv setting of the host and no value of an index URL. The credential-in-URL leak and the env-file leak are closed for the module's own code. The pipeline and search now follow one rule.
- `UV_PROJECT_ENVIRONMENT` and `UV_ENV_FILE` reach no step, so each module syncs into and runs from its own `.venv`. An operator who set `UV_PROJECT_ENVIRONMENT` on purpose gets the module's `.venv` instead, with no line to say so. The `STEP_ENVIRONMENT` line of the sync shows the name missing.
- What an operator who relied on uv settings in the run steps loses, with `--no-sync`:
  - **`UV_PYTHON`, `UV_PYTHON_INSTALL_DIR`, `UV_PYTHON_PREFERENCE`: nothing.** The run uses the `.venv` the sync built, whatever interpreter the sync chose and wherever it lies.
  - **`UV_CACHE_DIR`: a small second cache.** The run steps open uv's default cache (`$HOME/.cache/uv` on macOS), about 12 KB of interpreter data. Where that folder cannot be created, a read-only home for example, every run step fails at once with exit 2.
    - At the check step, exit 2 reads as `invalid_model_config`. uv's own line ("Failed to initialize cache") is not logged: the server drops the check step's stderr, and the log holds only `CONFIG_CHECK_EXIT exit_code=2`. Where the sync uses the same default cache (no `UV_CACHE_DIR` and no `UV_NO_CACHE` on the host), it meets that cache first and fails as `ENVIRONMENT_SYNC_EXIT` with uv's reason.
    - Search's run steps have needed the same writable cache since they landed.
    - The remedy is a writable home cache, or option C in a new decision.
  - **`UV_OFFLINE` and the index settings: nothing.** A `--no-sync` run neither installs nor downloads. `UV_NO_CACHE` is as `UV_CACHE_DIR` above: without it the run steps open the default cache.
- uv still reads its user-level config through `HOME` in every step, and adds `UV`, `VIRTUAL_ENV` and `UV_RUN_RECURSION_DEPTH` to a run's child. A config file cannot name an env file. Whether the run steps get `UV_NO_CONFIG` is not decided here.
- Credentials in an index or proxy URL still reach the sync step, and private-index credentials stay unsupported.
- The ambiguity of exit 2 at the check step was there before this decision: any failure of uv itself there reads as `invalid_model_config`. This decision adds one more way to reach it, the unwritable cache. Separating uv's failures from the check's own refusal is a separate defect, left for its own task ([T-101](../../tasks/backlog/T-101-tell-uvs-own-failure-from-the-models-files-refusal-at-the-check-step.md)).

### Acceptance criteria for the code

[T-100](../../tasks/done/T-100-no-uv-env-file-reaches-the-pipelines-children.md) builds this and ticks each one with its evidence. Its first criterion and its earlier test, which kept uv's other settings on every step, are superseded by this decision.

- [ ] **AC-a.** `stepEnvironment` gives `UV_*` to the sync step only. A vitest case with a host fixture holding `UV_CACHE_DIR`, `UV_INDEX_URL` with an invented `user:secret@`, `UV_PYTHON`, `UV_ENV_FILE`, `UV_PROJECT_ENVIRONMENT`, `UV_PUBLISH_USERNAME`, `UV_INDEX_PASSWORD` and `UV_AUTH_TOKEN` checks two things.
  - The sync's `UV_*` names equal exactly `UV_CACHE_DIR`, `UV_INDEX_URL` and `UV_PYTHON`.
  - `config_check`, `migrate` and `serve` hold no name starting with `UV_`.
- [ ] **AC-b.** Search's `sync` gets the same `UV_*` names as the pipeline's, and its `migrate` step (`kos-search prepare`) and `serve` hold none. A vitest case in `Search.test.ts` checks this with the AC-a fixture.
- [ ] **AC-c.** Every `uv run` the server starts carries `--no-env-file`. One invariant test walks every command of `defaultLaunch` and `searchLaunch`, calling function fields with a placeholder: every command whose program is `uv` or `uvx` is counted (7 today: 2 syncs, 5 runs), and every `uv run` among them carries `--no-env-file` before the command it runs and no `--env-file`. A uv command added later changes the count and is looked at.
- [ ] **AC-d.** On the stand, the server starts the pipeline through the app and it reaches ready. The host environment holds:
  - `UV_PROJECT_ENVIRONMENT` naming an empty scratch path;
  - `UV_ENV_FILE` naming an invented file with an invented key.

  Checked: the scratch path is still empty. The `STEP_ENVIRONMENT` line for `sync` has neither name, and the lines for `config_check`, `migrate` and `serve` have no `UV_*` name. The environments of both processes of `serve`, the uv launcher and the worker (`worker_pid`), read with `ps eww` as SPEC-064 does, hold neither the invented key nor any `UV_*` the host set. One harmless `UV_*` set on the host (for example `UV_CACHE_DIR`) appears in the sync's line and in no other.
- [ ] **AC-e.** The comment above `defaultLaunch` (`apps/server/src/PipelineProcess.ts:400-402`) and the one on `isUvSetting` describe the new rule. They also say that uv itself adds `UV`, `VIRTUAL_ENV` and `UV_RUN_RECURSION_DEPTH` and reads its own config files. `docs/development.md`'s step paragraph says the same as the table above.
- [ ] **AC-f.** `pnpm check` and `pnpm test` pass.

## Carried into the integration branch (2026-12-09)

The fix was found only in a working copy and was carried here by the product decision product decision 379. Against this branch's code, `searchLaunch` also has a `capabilities` step (`kos-search capabilities`), so the invariant test counts 8 commands (2 syncs, 6 runs), and all six runs carry `--no-env-file`. The branch's test that pinned the old behaviour of `stepEnvironment` ("it still passes `UV_ENV_FILE`") now says the opposite. The comments, `docs/development.md` and SPEC-064 follow this decision.
