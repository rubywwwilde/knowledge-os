---
id: T-082
title: One models file per instance, with keys by reference and declared egress
status: done
roadmap: R-06
spec: SPEC-064
created: 2026-11-30
updated: 2026-11-30
---

## Goal

Which model does which job, with which key, and what may leave the machine is read from one
`models.toml` in the instance's data directory instead of 24 environment variables in 9 files.
Each provider declares its locality and has its own key, given only by reference; the customer's
layer never goes to a cloud provider, by code; a check command and the start log explain the
effective configuration; a job skipped because its model is not configured or not reachable is
logged and recorded, never dropped silently. With no file the behaviour stays as today. The
owner decided this on 2026-11-30 (recorded on the product level, outside this repository, with
the design memo, its inventory and its verification).

## Acceptance criteria

From [SPEC-064](../../docs/specs/SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md).

- [x] AC-1 · A stand configured by the file enriches an invented document with a real cloud model, and the start log names each job without a key, a path or an address
- [x] AC-2 · `config check` tells, in words and in JSON, which model does each job and what leaves this Mac, on the synthetic, owner and customer layers
- [x] AC-3 · A file that would expose a key or that others can change, or a key that cannot be obtained, refuses the start with a named reason, and the app stays up without the pipeline
- [x] AC-4 · A file that does not parse, breaks locality, consent or the customer rule refuses the start with a named reason
- [x] AC-5 · With no file, today's variables give today's behaviour, and the start log describes it
- [x] AC-6 · An override is logged as coming from the environment and cannot widen what leaves
- [x] AC-7 · Each provider's key goes only to its own provider, and a local provider receives none
- [x] AC-8 · The install steps receive no key and no model setting; `serve` receives only what it needs
- [x] AC-9 · A job not run because its model is not configured or egress refuses it is logged with job, reason and item, and recorded
- [x] AC-10 · A local model that cannot be reached shows its reason, and nothing goes to the cloud in its place
- [x] AC-11 · The direct summary runs on a configured model other than Terra, and the note and its Contents show it
- [x] AC-12 · A transcript reaches a model, cloud or local, only by a rule that names transcripts, and the speech summary follows the text job
- [x] AC-13 · Search gets the embed job from one call that never raises
- [x] AC-14 · The checked-in example holds no secret and is valid apart from its placeholder keys
- [x] AC-15 · A job's request parameters reach every request of that job and no other, and an unknown or reserved parameter refuses the start

## Evidence

- Published: `f93f7e9` on `main`, fast-forward from `06517fd`; CI passed ([run 46511860628](https://github.com/rubywwwilde/knowledge-os/actions/runs/46511860628), 2026-11-30).

Verifier (Sonnet), 2026-11-30, independent pass on the running app. Code state: the uncommitted working copy of `app/models-config` on base `06517fd`. Recorded scenario with expected and observed per criterion: [T-082-one-models-file-per-instance.md](../../scenarios/T-082-one-models-file-per-instance.md). Raw evidence (logs per run, store reads, stub records, screenshots) was kept outside the repository with the stand.

Verdict: **accepted**; all 15 criteria passed, with the findings and limits below. Module test run `uv run --locked pytest`: no failure; web `noteContents.test.ts`: 24 passed (auxiliary only).

Limits of what was run (not failures): (1) the stand has no describe-again or reprocess route at the app level, so for AC-9 (c), AC-10 and AC-12 a new file or a new version was placed after the configuration change instead of reprocessing; (2) AC-10 used the recording proxy in record mode, not a replay; (3) AC-3 used an unset name other than `STUB_KEY_A`, which the stand's `extra.env` sets; (4) most AC-4 and AC-6 refusals were read with `config check` (three AC-4 files and one AC-6 override also by server restart); (5) AC-11's "older `direct_terra_v1` note" could not be produced by this build, checked by the unit tests only; (6) a Keychain reference was not run (AC-1, AC-8, AC-3 name it as one option); (7) the `jobs_not_run` field of `GET /v1/notes/{sha256}` was read in the store, not over the pipeline's private HTTP; (8) a cloud search provider's reachability and OpenRouter itself were not called (no OpenRouter calls by instruction).

Findings (numbered, non-blocking):
1. A provider refused for `key_literal_refused` makes its rule's `to` read as unknown: the log shows `egress_rule_invalid` at `egress[0].to` beside it. The specification says a check whose input was already refused is skipped. First seen at AC-3's first start.
2. `config check` in words prints request parameters as compact JSON, not in words, and shows `summarize_speech: not configured` with no reason where the start log says `speech_text_not_authorized` (a file with only a `text` rule); the JSON has no reason field either.
3. The build also touches `converters/docling_dev.py` and `sheet_describe.py`, which the specification's list of files that may change does not name.
4. A PDF with unread pages still reads "Ready" in the column (the specification says so; the owner is to be told).

### Final re-check (2026-11-30, Verifier Sonnet), on the final code. Code state checked, commit-less: `git diff | shasum -a 256` = a73d40616a5d56bd66668f52aa1267fdfa497ae8e596dc9faeeec4b04477d334; `git status --short | shasum -a 256` = ff0fbfc6ee3c8b64ba84ec0136a505c388d951559117f2420700b60e18bc4875. Result: AC-1 pass (one real enrichment by gpt-6-luna, described, no key in log); AC-2 pass (all three layers exit 0; words now show "summarize_speech: not run - speech_text_not_authorized (no rule names transcripts)", request as "request dimensions 1024", JSON has `reason`); AC-3 first case pass (only `key_literal_refused` at providers.openai.key, no cascading `egress_rule_invalid`; recovered without restart); AC-4 pass (all 14 earlier files give the same reasons, plus a provider named `env_embed` gives `provider_name_invalid`); AC-9 b pass (owner listed rule: `egress_not_allowed` in store, MCP why and MODEL_JOB_NOT_RUN, no model request); AC-13 pass (probe answers identical to the first run, 44 lines); AC-14 pass (only key_missing twice). Findings 1 and 2 are closed; finding 3 not re-examined. No stub was needed; all servers stopped.

### ## Last re-run (2026-11-30, Verifier Sonnet), config check only. Hashes: diff a73d40616a5d56bd66668f52aa1267fdfa497ae8e596dc9faeeec4b04477d334, status ff0fbfc6ee3c8b64ba84ec0136a505c388d951559117f2420700b60e18bc4875 (unchanged from the final re-check; the diff does not cover untracked files such as model_config.py, so it cannot show these edits). AC-2: three layers exit 0, words and JSON; request now reads "request (dimensions 1024)". AC-4 customer files: customer_layer_cloud as before; new file customer layer + cloud provider with literal key gives key_literal_refused (providers.openai.key) and customer_layer_cloud (providers.openai) in one run. AC-14: only key_missing twice, no machine paths.

## Work log

- 2026-11-30 · Orchestrator: task created in the working copy `app/models-config` cut from
  `06517fd`. Numbers SPEC-064, DEC-064 and T-082 reserved in the sessions' shared notes. The
  read-only Models panel in the web app is a later step of this task, after the core is
  accepted.
- 2026-11-30 · Orchestrator: SPEC-064 and DEC-064 written by the Architect (Opus); one reading by
  a Verifier (Opus) found 5 blocking and 22 non-blocking points; revised by the Architect with the
  orchestrator's choices (key not obtainable → exit 6 = `invalid_model_config`; `direct_v1` with the
  Note panel accepting both values as the only web change; egress rules name models, required on
  the owner layer; a transcript reaches any model, local included, only by a rule naming
  transcripts; a closed table of reasons) and a new section on per-job request parameters (from
  the Flash measurement: reasoning off is needed for DeepSeek V4.1 Flash); the re-reading found no
  blocking point; status set to `ready`. Next: build by an Implementer (Sonnet).
- 2026-11-30 · Implementer (Sonnet), pipeline: built the pipeline half of SPEC-064 in `apps/mdfy-pipeline`:
  `src/memory_os/model_config.py` (the one reader: the closed table of reasons in four phases, keys by environment,
  file and Keychain through a stubbable `security` call, `Policy` for egress and transcript consent, the `config check`
  words and JSON, the log lines, `embed_job`), `not_run.py` (the ledger of units not read), `model_roles.py` (roles
  from the effective configuration, a key and request parameters per role merged in `Role.ask` under the pipeline's
  own keys, run-time egress and consent), `door_steps.py` (`MODEL_JOB_NOT_RUN`, `skipped / egress_not_allowed`, the
  direct job and its egress, `jobs_not_run` on the convert result), `door_store.py` (schema 7, column
  `convert_jobs_not_run`, migration from 6), `door.py` (start lines, the stage's `jobs_not_run`), `cli.py` (`config check`,
  exit status 6 for every refusal of `serve`), the readers' notes of unread units (PDF, DOCX, PPTX, XLSX, pictures,
  HTML and EPUB), `direct_summary.py` (`direct_v1`, the model that answered), the speech job and consent, Whisper's
  weights and GPU flag from the configuration, `scenarios/recording_provider_stub.py`, `scenarios/embed_job_probe.py`,
  `scenarios/service_env.py` (also strips `KOS_MODELS_CONFIG` and `OPENROUTER_API_KEY`), `docs/models.example.toml`
  at the repository's `docs/`, `tests/fixtures/host_vocabulary.json`, the module's `AGENTS.md` and map. New tests:
  `tests/test_model_config.py` (75 tests: every reason of the table, the three key sources, the check, overrides, the
  no-file mode, egress and consent, request parameters through the recording stub, `jobs_not_run` through a real Door
  with its migration, the direct job, `embed_job` and its isolated probe, the example file). Full run:
  `uv run --locked pytest -q -p no:cacheprovider`: 2,941 passed, 2 skipped, 1 deselected (baseline 2,863 passed).
  `python3 methodology/gm.py check .`: no errors. Existing tests changed only where the spec changes a value: schema
  version 6 to 7 (`test_unit_failures.py`, `test_door_models.py`), exit status 2 to 6 for a refused model setting
  (`test_door_http.py`), the allowed statuses (`test_host_vocabulary.py`, now with 6 and the `config_check` returns),
  `summary_method` `direct_v1` (`test_direct_summary.py`), and the count of `os.environ` readers in the recognizer
  (`test_speech_recognizer_reply.py`, 1 to 2: the GPU flag). Deviations: none from the spec's behaviour; choices where
  the spec was silent: (1) `customer_layer_cloud` is reported once per cloud provider on a customer instance and once
  per rule that names `customer` for a cloud provider on another layer; (2) a job whose provider already has another
  reason, or whose rule is refused for its form, is not refused a second time for `job_without_egress`; (3) a cloud
  `https` provider that a configured job uses with no `key` is `key_missing` (phase of key resolution), not part of
  validity; (4) in the no-file mode `config check --defer-env-keys` does not need `OPENAI_API_KEY` to be set (the host's
  check step runs without a key), and lists it under `env_names`; without `--defer-env-keys` a missing key for an
  `https` role is `override_invalid`, as `serve` refuses it today. Not built: nothing of the pipeline half. Not run:
  the live acceptance criteria that need the stand (AC-1 to AC-12 on a real server, Keychain and a real cloud model);
  the Verifier does them.

- 2026-11-30 · Implementer (Sonnet), fix round (pipeline): fixed the pipeline items of both reviews, each with a test in
  `tests/test_model_config_fixes.py` (or the changed ones of `test_model_config.py`). Machine path and names removed from the
  example test (generic checks: only `/Users/USER/` paths, only public API hosts and loopback, no secret-like string);
  placeholder ports are 9001 and 9002. `config check` of an invalid configuration prints "not valid" and `nothing_leaves: false`
  (AGENTS.md says so). `embed_job` with no file reads only `SEARCH_EMBEDDING_MODEL`. A page-limited item stays off the Docling
  route and a Docling base is not described beside a limit; `text_limit` returns an empty set for a refused item. Implicit
  `summarize_speech` is `origin=file`. `base_url` is stored without a trailing slash. `MEMORY_OS_WHISPER_GPU` alone configures
  nothing. A config file over 1 MiB is `config_file_too_large` (closed table, vocabulary). A native text item whose own direct
  job is allowed is no longer stopped by `enrich_text`'s gate. The key file is re-checked on the opened descriptor. Floats refused in
  `request`; no `direct_summary_needs_text_job` beside a refused text job; reserved names never in `env_names`; flags left at `0`
  are unset beside a file; Docling notes unread pictures; unused `LEGACY_METHOD` removed; tautological test lines removed; new
  tests for run-time `models` filtering and `forwards_to` egress. Full run: 2,959 passed, 2 skipped, 1 deselected. Not fixed:
  Opus B2, S7, N7 and Sonnet N8 (server and deployment doc: not my paths); Sonnet N6 (`--config` naming an absent file keeps the
  spec's no-file reading).
- 2026-11-30 · Implementer (Sonnet), amendments (pipeline): built the two dated amendments of SPEC-064 and the coordinator's
  addition. `rerank` is a job (local `sentence-transformers`, `SEARCH_RERANKER_MODEL` overrides its weights, local provider
  `env_rerank`). Cloud search for the synthetic layer: protocols `embeddings` and `rerank`, a provider declaring a list of
  1 to 3 distinct HTTP protocols, material `queries`, reasons `job_layer_not_allowed`, `search_rule_invalid`,
  `override_provider_mismatch`, per-protocol request parameters (`dimensions` 1 to 8192, `provider`; `top_n`, `input`, `query`
  and the like reserved; a key of another protocol is `field_not_for_protocol`), an https provider a job uses needs a key
  (`field_missing` at its `key`; this replaces my earlier `key_missing` choice for that case) and search's key only by file
  or Keychain (`key_reference_invalid`). `embed_job` and `rerank_job` return the local shape plus `locality`, or the HTTP
  shape; `resolve_key(job, environ)` returns a `ResolvedKey` (prints `<key>`, `value()` reads it) or a refusal; `serve` never
  looks a search key up, `config check` shows its state and it is no reason, and `env_names` lists the pipeline's names only.
  `config check` words and JSON show protocol and request of search jobs; `leaves` names `queries`. The example file now uses
  an OpenRouter provider (three protocols, key by file), `[jobs.embed]` with `dimensions`, `[jobs.rerank]`, a search rule,
  and the local runtime as comments; `scenarios/embed_job_probe.py` covers both calls, `resolve_key` and the cases of AC-13.
  Deviation (coordinator's instruction): `config check --config PATH` naming nothing is `config_file_missing` (closed
  table, vocabulary, exit 2), not the no-file mode; `KOS_MODELS_CONFIG` keeps the no-file reading. New tests:
  `tests/test_model_config_search.py`. Full run: 2,988 passed, 2 skipped, 1 deselected; `gm.py check`: no errors.
- 2026-11-30 · Implementer (Sonnet), fix round 2 (pipeline): `resolve_key` now matches the job on provider, protocol,
  base_url, model, locality and request (a stale job is `model_not_configured`); with a file a Docling item whose text is
  limited or refused ends `skipped / egress_not_allowed` with `MODEL_JOB_NOT_RUN` (no file keeps the old code); no search
  job in a no-file start; `SEARCH_RERANKER_MODEL` among the refused env names; `ResolvedKey.__getstate__` raises; one runtime
  provider serving both search jobs gets a job-specific provider under each variable; a test for `speech_text_of`; a test that
  parses the spec's reason table and compares it with the code's `REASONS`. Tests: `tests/test_model_config_round2.py`.
- 2026-11-30 · Implementer (Sonnet), last batch (pipeline): a rule naming `queries` applies to `embed`/`rerank` only (a chat job is judged by rules without it, at load and at run time); provider names `env_embed`, `env_rerank`, `env_whisper` and `legacy_*` are `provider_name_invalid`; AGENTS.md and the example say both. Tests in `tests/test_model_config_round2.py`.
- 2026-11-30 · Verifier (Sonnet): accepted AC-1 to AC-15 on the running stand (server, browser, MCP, log, read-only store, recording stubs on loopback ports 8791 to 8794, started and stopped around each check); four findings and eight limits in "Evidence"; recorded scenario `scenarios/T-082-one-models-file-per-instance.md`. Not done by me: moving the task to `tasks/done/`, a commit.
- 2026-11-30 · Implementer (Sonnet), acceptance findings (pipeline): a rule naming a provider refused for its form is no longer
  also `egress_rule_invalid` (only an unknown provider is); `config check` prints request parameters as words and shows a
  job's reason in words and in the JSON row (`reason`). Deviations from the spec's may-change list: `converters/docling_dev.py`
  (counts unread pictures into `jobs_not_run`, the same ledger the other readers feed) and `sheet_describe.py` (takes the page
  limit of a file's rule through `text_limit_of`, as the restricted mode's `allowed_pages` did); both were needed so that
  `jobs_not_run` and a listed rule's page limit hold for every reader.
- 2026-11-30 · Verifier (Sonnet): final re-check on the final code (see Evidence, "Final re-check"): AC-1, 2, 3 (first case), 4, 9b, 13, 14 pass; findings 1 and 2 closed.
- 2026-11-30 · Implementer (Sonnet), nits R5-N1, R5-N2: request words are wrapped `request (a | b)`; a customer-layer cloud provider refused for its form also yields `customer_layer_cloud` in the same pass (an invalid locality is not cloud). Tests in `tests/test_model_config_round2.py`.
- 2026-11-30 · Orchestrator: core accepted. All 15 criteria passed live (Verifier, Sonnet) and the
  criteria touched by later fixes were re-run on the final code. Two pre-commit reviewers (Opus and
  Sonnet) went six rounds; the last round of each found nothing. Two amendments were built on the
  owner's later words: a local `rerank` job, and the search jobs through a cloud provider on the
  invented layer only. Final checks: pytest 3,006 passed, 2 skipped, 1 deselected; `pnpm check` clean;
  Lake 131, web 125, server 562, browser 69; `gm.py check` 0 errors. SHA-256 over the changed and new
  files: `ee750f59…aba43`. Nothing committed: the commit, its push and the merge order with the
  search working copy wait for the owner's word. Not verified live: a Keychain key reference (covered
  by tests with the `security` call stubbed). Known by specification: a PDF with pages not read still
  shows "Ready" in the column; words for the new reasons and that state come with the Models panel.
  Next: the read-only Models panel in the web app, after the commit, with a notice to the app's author.
- 2026-11-30 · Orchestrator: after the search session's note, the `SEARCH_` prefix is reserved on both
  sides (no key reference may name one; the host refuses a check answer listing one; a test shows no
  step passes one). Both reviewers' seventh round found nothing. pytest 3,007 passed; server 563.
  SHA-256 over the changed and new files now `1129caf5…e41b5`.
- 2026-11-30 · Orchestrator: committed as `f93f7e9` and pushed to `main` as a fast-forward from
  `06517fd` on the owner's word (asked in the product session: "Yes, T-082 first"; the push allowed
  by him in this session). CI passed on `f93f7e9`
  ([run 46511860628](https://github.com/rubywwwilde/knowledge-os/actions/runs/46511860628)). Task done.
  The read-only Models panel in the web app is a separate task to be created, with a notice to the
  app's author.

