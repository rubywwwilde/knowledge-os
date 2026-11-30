# T-082 · One models file per instance: acceptance scenario (SPEC-064, AC-1 to AC-15)

Run on 2026-11-30 by an independent Verifier on the uncommitted working copy of branch `app/models-config`
(base `06517fd`), through the running Knowledge OS server with its bundled pipeline and web app, with invented data
only. Placeholders: `<DATA_DIR>`, `<STAND>` (the stand's folder), `<MODELS>` (the folder of the Whisper weights),
`<KEY>` (a key never printed). Evidence files were kept outside the repository.

## The stand

- One server at a time, started from a launch entry that sets `PORT`, `DATA_DIR`, `BLOB_DIR`, `WEB_DIR`, exports
  `OPENAI_API_KEY` (read from its source inside the entry's own command) and sources an optional `<STAND>/extra.env`
  for the invented variables of a criterion. No `MEMORY_OS_*` variable unless a criterion names it.
- Each criterion's `models.toml` was written to `<DATA_DIR>/models.toml` (mode 600 unless the criterion says
  otherwise); the server was restarted for each change, except where "no restart" is stated (the supervisor's backoff).
- Watched folder `<STAND>/watched/ac1`, registered through the app (`POST /folders`); files placed with `cp`.
- Observation: the app's "Processing" column in a real browser (title attributes read from the page), the MCP tools
  `list_objects`, `processing`, `read_note`, the server log, and `<DATA_DIR>/mdfy-pipeline/door.sqlite3` opened
  read-only (`items`, `attempts`: `describe`, `describe_reason`, `describe_model`, `convert_jobs_not_run`).
- Doubles, loopback only, invented keys: recording stubs (`recording_provider_stub.py`) on ports 8791, 8792 and 8794,
  one recording proxy (`replay_provider.py record`, forwarding invented text to the real model) on 8793; each started
  and stopped around its check.
- Inputs: short invented Markdown files with headings; two invented three-page PDFs (pages 1 and 3 are pictures of text,
  page 2 has text); three invented DOCX files with one picture and two paragraphs; four invented speech recordings
  made with the system voice.

## Scenarios, expected and observed

**AC-1.** File: layer synthetic, provider `openai` (cloud, `key = { env = "OPENAI_API_KEY" }`), `enrich_text` on
`openai:gpt-6.1-terra`, one `text` rule, `all`. Place a Markdown file. Expected: "Ready"; `enriched_by: gpt-6.1-terra`;
store `describe = done`, `describe_model = gpt-6.1-terra`; start lines. Observed: as expected. `MODEL_CONFIG_LOADED
origin=file` with `config_sha256` equal to the file's SHA-256 (checked), `layer=synthetic`; `MODEL_JOB_CONFIGURED
job=enrich_text provider=openai model=gpt-6.1-terra locality=cloud key_source=env egress=all same_as=- request_params=0
request_sha256=- origin=file`; `MODEL_JOB_NOT_CONFIGURED` for the six other jobs; `MODEL_ROLE_CONFIGURED role=text`;
`CONFIG_CHECK_STARTED`, `CONFIG_CHECKED`. No dropped-line report. The log holds the real key 0 times, and no key path
and no base URL (counted by `grep -cF`).

**AC-2.** `config check --config F` and `--json` on three files. (a) synthetic: `read_pages` and `enrich_text` on
`openai`, a local Whisper with existing weights, an `openrouter` provider with three protocols and a file-referenced key,
`embed` (`dimensions = 1024`), `rerank`, rules for `pages`+`text` and for `text`+`transcripts`+`queries`; (b) owner:
`enrich_text`, one rule with `models`, `listed` of one digest and `recorded`; (c) customer: a local chat provider, a local
Whisper, a local embedder with missing weights, no rule. Observed: all exit 0; words and JSON agree; (a) `key: found` on
the cloud jobs, `embed`/`rerank` with protocols, model and `request {"dimensions":1024}`, Whisper `stays here`, `weights:
found`, two "leaves" entries, the search entry naming `text, transcripts, queries`; (b) `egress: listed`, `listed: 1`, the
model and the `recorded` text; (c) "Nothing leaves this Mac.", `nothing_leaves: true`, `leaves: []`, `weights: missing`.
No output holds a base URL, key path or weights path. File (a) with `OPENAI_API_KEY` unset: `key: missing`,
`key_missing`, exit 2; with `--defer-env-keys`: `deferred`, exit 0. stdout holds only the answer; `MODEL_CONFIG_LOADED`
is on stderr.

**AC-3.** Four starts of the stand: `key = "<literal>"`; `models.toml` mode 666; a `{ file, var }` key whose file is mode
644; `{ env = "<NAME>" }` with `<NAME>` not set in the server's environment (an unset name other than `STUB_KEY_A`, as
`STUB_KEY_A` was set by the stand's `extra.env`). Observed: `MODEL_CONFIG_REFUSED` with `key_literal_refused
config_path=providers.openai.key`, `config_file_unsafe` (no path), `key_file_unsafe config_path=providers.openai.key
job=enrich_text provider=openai`, and the server's own `key_missing variable=<NAME>`; each followed by
`CONFIG_CHECK_EXIT exit_code=2` (first three) and `STARTUP_FAILED reason=invalid_model_config`, then
`CHILD_RESTART_SCHEDULED` with the doubling delay; no `MIGRATE_STARTED` and no `SPAWN` for those starts; the literal never
in the log. App stays up: file list loads; the "Processing" column shows "Pipeline not running" with the title "The
pipeline isn't running (invalid_model_config). The server starts it again by itself."; MCP `processing` answers
`state: unavailable`, `why: pipeline_down`, pipeline `down / invalid_model_config`. After the file was fixed the next
scheduled start reached `READY_VALIDATED` with no server restart. Standalone `memory-os serve` on an empty instance
with that file and the name unset: `MODEL_CONFIG_REFUSED reason=key_missing`, `START_REFUSED reason=invalid_model_config
status=6`, exit 6.

**AC-4.** `config check --json` on 14 files (one per case of the criterion, plus a two-fault file). Observed reasons, in
order: `config_unparsable` (`line=2`), `provider_name_invalid` (`providers.?`), `field_missing`
(`providers.openai.locality`), `local_provider_not_loopback`, `fallback_crosses_locality`, `fallback_not_built`,
`customer_layer_cloud` three times (provider with a job, provider declared, rule naming `customer`), `field_missing`
(`egress[0].models`), `egress_rule_invalid` (`egress[0].material`), `direct_summary_needs_text_job`,
`job_without_egress`; the two-fault file: `provider_name_invalid`, `job_unknown`, `job_provider_unknown`. All exit 2.
Server restarts on the two-fault file and on the unparsable file: every reason reached the server log, then
`STARTUP_FAILED invalid_model_config`.

**AC-5.** No `models.toml`. (1) `MEMORY_OS_TEXT_MODEL=gpt-6.1-terra`, endpoint at the model's public API address,
`OPENAI_API_KEY` exported: "Ready", `enriched_by: gpt-6.1-terra`, `MODEL_JOB_CONFIGURED job=enrich_text
provider=legacy_text locality=undeclared key_source=env egress=unrestricted origin=env`, `MODEL_CONFIG_LOADED origin=env
config_sha256=-`, `MODEL_ROLE_CONFIGURED`. (2) `gpt-6-luna` and `MEMORY_OS_DIRECT_TERRA_SUMMARY=1`:
`MODEL_JOB_NOT_CONFIGURED job=direct_summary reason=legacy_pair_mismatch`, standard route, `describe_model =
gpt-6-luna`, no direct-summary event. (3) No model variable: `origin=built_in`, `MODEL_JOB_NOT_CONFIGURED` for all five
chat and speech jobs plus `direct_summary off`; the row reads "Not enriched" with the title "No text model is set, so it
isn't enriched."; `MODEL_JOB_NOT_RUN job=enrich_text reason=model_not_configured units=1`. Module test run
(`uv run --locked pytest`): no failure.

**AC-6.** File as AC-1 plus a second cloud provider with no rule. Override `MEMORY_OS_TEXT_MODEL=gpt-6-luna` at the
first provider's address: start with `MODEL_JOB_CONFIGURED ... model=gpt-6-luna origin=env`, `env_overrides=1`,
note enriched by `gpt-6-luna`; `config check` names both variables. By `config check` with the variable set:
a model at the second provider `job_without_egress`; an unknown address `override_provider_unknown`
(`variable=MEMORY_OS_TEXT_ENDPOINT`); an owner file whose rule lists `gpt-6.1-terra` with the override to `gpt-6-luna`
`job_without_egress`; `MEMORY_OS_RESTRICT_MODEL_ACCESS=1` and `MEMORY_OS_SPEECH_TEXT_AUTO=1` each
`legacy_variable_with_file` with `variable=` naming it. The server start with the second provider's override was refused
(`job_without_egress`, `STARTUP_FAILED`, no `SPAWN`) and that address is not in the log.

**AC-7.** Two stubs (A, B); providers `stub_a` and `stub_b` (cloud on loopback, `forwards_to` an `upstream_*` that has no
job, keys `{ env }` and `{ file, var }`), rules for `pages` to `upstream_a` and `text` to `upstream_b`; `read_pages` on
`stub_a`, `enrich_text` on `stub_b`; an invented DOCX with a picture. Observed: stub A recorded one picture request with
the digest of `Bearer <key A>`; stub B one text request with the digest of `Bearer <key B>` (both digests recomputed by the
Verifier); neither saw the other's. `serve`'s `STEP_ENVIRONMENT` names the key-A variable and not the key-B variable
(the key file is read by `serve`); no key, key path or loopback address in the log or in the store. Then `enrich_text`
moved to a `local` provider on stub B's port and a second DOCX: stub B recorded `authorization_sha256: none`;
`MODEL_JOB_CONFIGURED job=enrich_text key_source=none locality=local egress=local`.

**AC-8.** Server environment holding `OPENAI_API_KEY`, `STUB_KEY_A` and `UNRELATED_SECRET` (counted on the server
process: 1 each). `STEP_ENVIRONMENT` names: `sync` and `migrate`: base only; `config_check`: base and
`KOS_MODELS_CONFIG`; `serve`: base, `KOS_MODELS_CONFIG`, `MEMORY_OS_DOOR_TOKEN` and `OPENAI_API_KEY`; four lines per
start. Counts on the `serve` launcher and worker processes (`ps eww ... | grep -c '^NAME='`): `OPENAI_API_KEY` 1,
`KOS_MODELS_CONFIG` 1, `MEMORY_OS_DOOR_TOKEN` 1, `STUB_KEY_A` 0, `UNRELATED_SECRET` 0. With the key moved to a file
reference: `serve` names no `OPENAI_API_KEY`; counts 0 on both processes. (A Keychain reference was not run.)

**AC-9.** (a) File with `enrich_text` only; an invented PDF (pages 1 and 3 pictures of text): `MODEL_JOB_NOT_RUN
job=read_pages reason=model_not_configured sha256=<digest> units=2`; the store's `convert_jobs_not_run` holds
`[{"job": "read_pages", "reason": "model_not_configured", "units": 2}]`; per-page `PAGE_FINISHED` events kept. (b) Owner
file whose only rule lists another digest; a Markdown file: row "Not enriched", title "Not enriched: egress_not_allowed.",
MCP `processing` `ready_base` with `why: egress_not_allowed`; `MODEL_JOB_NOT_RUN job=enrich_text
reason=egress_not_allowed units=1`, `DESCRIPTION_SKIPPED`; store `describe = skipped`, `describe_reason =
egress_not_allowed`, one describe attempt, no model request for that digest in the log. (c) `read_pages` with a `pages`
rule listing a PDF's digest with `pages = [1]`: page 1 read, page 3 `PAGE_FINISHED outcome=unread
reason=egress_not_allowed`, event and store `units: 1`; a second PDF of the same layout and other bytes: both pages
`egress_not_allowed`, `units: 2`. The PDFs were placed after the restart rather than reprocessed (no HTTP route for it
at the app level).

**AC-10.** Customer file: `enrich_text` on a local chat provider at a loopback port with nothing listening; a Markdown
file. Observed: row "Not enriched"; title "Enrichment failed (the model couldn't be reached). The note without
enrichment is shown."; store `describe = failed`, `describe_reason = model_unreachable`; `SECTION_MODEL_FAILED
reason=model_unreachable transport_error=refused`, `SECTION_MODEL_RETRY`, `DESCRIPTION_FAILED`. Then the recording
proxy was started on that port and a new version of the same file was saved: described by `gpt-6.1-terra`. (The proxy
was used in recording mode and the file got a new version; no recording was replayed.)

**AC-11.** File with `enrich_text` on `openai:gpt-6.1-terra`, `direct_summary` on `openai:gpt-6-luna` and a `text`
rule; an invented Markdown with headings. Observed: note `summary_method: direct_v1`, `enriched_by: gpt-6-luna`; store
`describe_model = gpt-6-luna`; `MODEL_JOB_CONFIGURED job=direct_summary`, `DIRECT_SUMMARY_VALIDATED`. In the browser's
Note panel the Contents shows its rows as "Source N" buttons; clicking one focuses the matching source line
("## Glaze"). With `direct_summary.use = []`: standard route (`describe_model = gpt-6.1-terra`, no direct-summary
event, `MODEL_JOB_NOT_CONFIGURED job=direct_summary reason=off`). A note already written as `direct_terra_v1` could not
be produced by this build; the web change was checked in code and by its unit tests only.

**AC-12.** (a) Synthetic file, `enrich_text` on `openai:gpt-6-luna`, local Whisper with the pinned weights, a `text` rule
only; recording 1: transcript kept, description `speech_text_not_authorized`, `MODEL_JOB_NOT_CONFIGURED
job=summarize_speech reason=speech_text_not_authorized` at start, `MODEL_JOB_NOT_RUN job=summarize_speech
reason=speech_text_not_authorized units=1`. A `transcripts` rule listing recording 2's digest added and the server
restarted: `MODEL_JOB_CONFIGURED job=summarize_speech provider=openai model=gpt-6-luna egress=listed
same_as=enrich_text origin=file`; recording 2 described by `gpt-6-luna`. (b) Customer file, `enrich_text` on a local
provider (stub), local Whisper, no transcript rule; recording 3: `speech_text_not_authorized`, the stub recorded nothing.
After a rule to the local provider (`transcripts`, `customer`, `listed` of recording 4's digest) and a restart: no
refusal, `config check` lists it under consents and says "Nothing leaves this Mac.", the stub recorded one request for
recording 4 (answered 503, so the description ended `model_refused`). No `MEMORY_OS_SPEECH_TEXT_*` variable was set.
Different recordings were used before and after the rule because the stand has no describe-again route.

**AC-13.** `scenarios/embed_job_probe.py` run in an isolated interpreter: 44 answers, none raised; every case as the
criterion lists (the two cloud-shaped answers, `resolve_key` printing `<key>` for `repr` and `str`, `key_present`, the
refusals in the order of the table); no import outside the standard library.

**AC-14.** The example read, copied and checked: `layer = "synthetic"`, all sections, an OpenRouter provider with three
protocols, a `{ file, var }` key with `/Users/USER/...`, `embed`, `rerank` and the search rule; the local embedder
alternative in comments; `config check` reports only `key_missing` (twice) and `weights: missing`; a search for machine,
user and real paths found none.

**AC-15.** Stubs as AC-7; `enrich_text` on `stub_b` with `request = { reasoning = { enabled = false }, provider = {
order = ["x"], allow_fallbacks = false } }`. Observed: stub B's request keys `messages, model, provider, reasoning,
response_format`, `reasoning` `{"enabled":false}`, `provider` `{"allow_fallbacks":false,"order":["x"]}`; stub A's
`messages, model, response_format`; `MODEL_JOB_CONFIGURED job=enrich_text request_params=2 request_sha256=` equal to the
SHA-256 of the canonical JSON (recomputed), `job=read_pages request_params=0 request_sha256=-`; `config check` words and
JSON show it. `config check` on the three bad files: `request_param_unknown`
(`jobs.enrich_text.request.temperature`), `request_param_reserved` (`...request.model`), `request_param_invalid`
(`...request.reasoning`).
