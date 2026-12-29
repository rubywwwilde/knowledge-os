---
id: SPEC-064
title: One models file per instance names which model does which job, with keys by reference and declared egress, and every job not run says why
roadmap: R-06
status: ready
created: 2026-11-30
updated: 2026-12-15
---

> Amendment of 2026-12-15 ([SPEC-113](SPEC-113-the-describing-model-reads-the-files-names-beside-its-text.md)): the
> `text` material carries the file's names with its text: wherever an `[[egress]]` rule lets the file's text go, its
> names go too, and nowhere else (the owner's answer, Q-070). `config check` says so in words and in its JSON.

Task: [T-082](../../tasks/done/T-082-one-models-file-per-instance.md). Decision: [DEC-064](../decisions/DEC-064-one-stdlib-parser-in-the-pipeline-reads-the-models-file-for-every-reader.md) (one parser, the server learns from a check step, one model per job for now, egress bound to models, transcripts by consent whatever the locality, a closed set of request parameters, consent variables refused beside a file, the search call). The owner's decision of 2026-11-30 (translation): "The models.toml file"; keys "Keychain and file"; a read-only Models panel "Yes, read-only" (a later step); on fallback: "I choose never, but it must be logged when something is dropped because a model is not configured, so that we understand it explicitly and it is not hidden." The design memo of 2026-11-30, its inventory and its verification are outside the repository; where the verification corrects the memo, this specification follows the verification.

**Amendment of 2026-11-30 (after the build, in its fix round): `rerank`.** The owner approved on 2026-11-30 a second local model in search, a reranker (bge-reranker-v2-m3 through sentence-transformers' CrossEncoder, on MPS or the processor, reranking the top 20 passages; weights by path; never logged or stored; nothing leaves the machine; when not configured or failing to load, search keeps the fused order and says so). `rerank` therefore leaves the reserved names and becomes a local-only job like `embed`, with its own override `SEARCH_RERANKER_MODEL` (a provisional name: the search session sends the final one, which replaces it here without a new reading) and its own search call `rerank_job`. Every line this amendment touches names `rerank`; the Implementer adds it on top of the built code: the job list and its validity rules, the override, `rerank_job`, `config check`, the probe of AC-13 and the example of AC-14.

**Amendment of 2026-11-30, second: search on a cloud provider for the synthetic layer.** The owner decided on 2026-11-30 (translation): "Straight to Qwen"; "Both models, the reranker and the embedder, are on OpenRouter… we will use them"; data "Invented only". Only synthetic-layer passages and queries go to OpenRouter; the owner's layer and the customer's material never do (for the owner's layer, superseded by the third amendment of 2026-12-02); the customer rule stands; "embeddings local only" is relaxed for the synthetic layer alone; no fallback across locality (OpenRouter unreachable: meaning search and reranking are off and logged by search, word search keeps answering). This amendment supersedes the first one's "local-only" for `embed` and `rerank`. It adds: two HTTP protocols, `embeddings` and `rerank`, and a provider that declares several HTTP protocols with one key; the material `queries`; per-protocol request parameters; `job_layer_not_allowed`, `search_rule_invalid` and `override_provider_mismatch`; the cloud shape of `embed_job`/`rerank_job` and `resolve_key`; the matching lines of `config check`, AC-2, AC-13 and AC-14. The search session confirmed the shape the child takes, that it sets `top_n` itself, that `dimensions` is a configuration parameter, and that the child does not judge layer or rules: a returned cloud job means allowed for every passage and query of the instance. The Implementer adds it on top of the built code; every line it touches names `embeddings`, `rerank` as a protocol, `queries` or one of the three reasons.

**Amendment of 2026-12-03, fourth: `temperature` as a request parameter of chat jobs.** Agreed with the models-file session and the pipeline module's owner. `temperature` joins the closed set of `chat-completions` request parameters (the table under "Request parameters"), with one form: an integer, 0, 1 or 2. It is refused `request_param_invalid` when it is a float (`0.0` included), a bool (a bool is an integer in Python and is excluded explicitly), a string, or an integer outside 0 to 2; on `embeddings` and `rerank` it is refused `field_not_for_protocol`, like the other chat-only keys there (the models-file session's review). AC-8's later start that used `request = { temperature = 0 }` as its unknown key is read with `top_p = 1` in its place. It is merged like the other keys into every request of that job only, counts in `request_params` and in `request_sha256`, and adds no log field. Floats stay refused in `request` values (the line "floats are not allowed in `request` values" under the non-blocking notes stands, and so does the stability of `request_sha256`); a value such as 0.3 would be a decision about canonical floats, not a widening of this key. For that case only, this amendment supersedes the closed set of four chat keys in "Request parameters", and the pipeline's `AGENTS.md` sentence that lists them. Caveat: some chat models reject `temperature`, and a provider that refuses it fails every request of that job; the key is declared per job, as the others are, which is the right granularity. Tests: `tests/test_model_config_temperature.py`.

**Note of 2026-12-03 from the graph-module session (SPEC-069 amendment 27): `extract_graph_allows`.** An additive
public function beside `extract_graph_job`: `extract_graph_allows(job, source_digest, environ, material, also=())`
(`material` `"text"` or `"transcripts"`; for `"transcripts"` the answer is `Policy.transcript_consent`, the path Enrich
uses in `authorized_speech_role`, so a transcript reaches any model, local included, only by a rule naming
`transcripts`; a `source_digest` that is not 64 lowercase hex characters is `{"refused": "field_type_invalid"}`; the
customer layer is refused as by `extract_graph_job`; agreed with the models-file session) loads the file from
`environ` (keys skipped), checks that `job` is still configured on that provider and model, and answers by
`Policy(eff).decide(provider, "text", model, source_digest)`: `{"allowed": true, "scope": "all"|"listed", "also":
{digest: true|false}}` when a rule allows that source with no page limit (`scope` is `all` when an allowing rule has
`sources = "all"`; `also` judges each further digest given, in the same load, so the graph shows another note's names
only when that note's source is allowed too; both additive, SPEC-069 amendment 27's reading), `{"allowed": false, "reason": "egress_not_allowed"}` otherwise (no rule, or a listed entry limited to
pages), or `{"refused": REASON}` (`model_not_configured`, or the first reason of an invalid file); it never raises and
never logs. It lets the graph module honour a rule with `sources = "listed"` per note, which `extract_graph_job` alone
cannot. Nothing else of this specification changes; the models-file session reviews the change *[SPEC-069 amendment 27]*.

**Amended on 2026-12-02: `extract_graph`.** [SPEC-069](SPEC-069-the-graph-module-extracts-matches-and-writes-objects-into-a-test-lake.md) ("The `extract_graph` job") lifts the reservation of `extract_graph`: it is a known chat job of the graph module, and `job_not_built` is no longer produced for it. The line on `[jobs.NAME]` under "What we build" ("`extract_graph` is reserved and refused if present") and the `job_not_built` row of the reasons' table are superseded for that job; the reason code stays in the table for a name reserved later.

**Amendment of 2026-12-02, third: search on a cloud provider for the owner's layer, by a declared consent.** The owner decided on 2026-12-02 (product decision 336; translation): "Qwen3 together with recordings": in the deployed instance (product decision 335) search may send every note, the transcripts of his recordings included, to the Qwen3 embedder and reranker through OpenRouter; the consent covers that workspace and that recipient only; a recording's transcript to any other model, Terra for Enrich included, still needs his word per recording. The models file carries that consent as a search rule, so only an instance whose file declares it lifts the refusal: on `layer = "owner"` a cloud `embed` or `rerank` job is valid only when a rule for search (`queries`, `text`, `transcripts`, `sources = "all"`) to its provider (after `forwards_to`) names the layer `owner`, lists that job's model in `models`, and says in `recorded` which consent covers it (the decision and its date; code checks only that `recorded` is not blank, and naming the decision and its date is the duty of whoever writes the file). Each job is judged by itself: a rule that lists only the embedder's model allows `embed` and leaves `rerank` refused. With no such rule the job is refused `job_layer_not_allowed` as before. Nothing else changes: a search rule still applies to `embed` and `rerank` alone, so a chat job on the same provider gains no egress from it and `summarize_speech` gains no transcript consent from it (round 5 of the first build); the synthetic layer is as before; the customer layer is refused by `customer_layer_cloud`, which nothing lifts. `embed_job` and `rerank_job` return the cloud job on the owner's layer under the same condition, and `config check`'s line of what leaves shows the rule with its `recorded` text. No reason code and no field is added; a rule naming `owner` whose `recorded` is empty or blank is refused `field_missing` (it must say where the consent is written), for chat rules as well, and only a non-blank `recorded` counts as the declaration. For that case only, this amendment supersedes: the second amendment's "the owner's layer ... never do[es]"; under `[jobs.NAME]`, "on a `cloud` provider only when `layer = "synthetic"`"; the trigger of `job_layer_not_allowed` in the reasons' table; "`job_layer_not_allowed` cannot be lifted either" under "What code refuses whatever the file says"; in the search call, "a cloud job is returned only when the layer is `synthetic`"; and AC-13's owner-layer case, whose file (its rules naming `owner`, both models and `recorded`) now gets both jobs, while a variant whose search rule names only `synthetic` keeps `refused: job_layer_not_allowed`. "Search's jobs" under "Egress and transcript consent at run time" stands as written: a returned cloud job still means allowed for every passage and query of the instance. Each superseded line is marked in place.

**Amendment of 2026-12-04, fifth: a key on a local provider on loopback.** Agreed with the models-file session (its ~~five~~ six conditions of 2026-12-04 *[fifth amendment of 2026-12-04, reading]*), for product decision `DEC-341` ("The owner's local Qwen4 is measured beside Flash": a model served on this Mac, measured as the graph's extractor and beside Flash, on invented data only). A model server on this Mac may require a key of its own. Until now a `local` provider could not carry one (`key_on_local_provider`), so such a server could not be declared `local`; declared `cloud` on loopback it reads as a forwarding proxy and needs `forwards_to`, which it is not.

- **When a local provider may carry a key.** A `local` provider may carry `key` by reference, in the same three forms and under the same checks as a cloud provider's (`{ env }`, `{ file, var }`, `{ keychain }`; `key_literal_refused`, `key_reference_invalid`, `key_file_unsafe` and `key_missing` as written), only when its `base_url` is `http` or `https` on loopback by the module's existing `LOOPBACK` set (`127.0.0.1`, `::1`). Nothing widens that set: `localhost` is not in it, so `http://localhost…` stays `endpoint_invalid` (phase 2) and `https://localhost…` on a `local` provider stays `local_provider_not_loopback`, as today.
- **`key_on_local_provider` now means** (phase 3, `config_path` `providers.NAME.key`, the reason's place in the table unchanged): a `key` on a `local` provider that (a) is not on loopback: a local runtime (`whisper-cpp`, `sentence-transformers`, which has no `base_url`) included, and a local HTTP provider off loopback, which also gets `local_provider_not_loopback` as today; or (b) whose key reference equals the key reference of any `cloud` provider of the same file (a loopback proxy included; a provider refused for its own form carries no reference and is not compared), or whose reference names, as `{ env }` or as `{ file, var }`'s `var`, `OPENAI_API_KEY` or `OPENROUTER_API_KEY` (the cloud keys the launcher and `clean_environment` know; held in one named constant `CLOUD_KEY_NAMES` beside `RESERVED_PROVIDERS`, a floor for a file with no cloud provider to compare against, not the rule: the next cloud account is one line there *[fifth amendment of 2026-12-04, review by the models-config session]*), and an `{ env = N }` equals a `{ file, var = N }` of a cloud provider *[fifth amendment of 2026-12-04, reading]*. Equal means: `{ env }` by its name; `{ file, var }` by `var` and by the path after `os.path.normpath` and `casefold()` (text only, no file-system access; a macOS volume may ignore case, and refusing too much here is harmless) *[fifth amendment of 2026-12-04, reading]*; `{ keychain }` by service and account. So the OpenRouter or OpenAI key that a cloud provider references can never ~~also~~ be given to a provider declared `local` by the same reference or under the launcher's names *[fifth amendment of 2026-12-04, reading]*. The comparison is of references, not of values: the same value under another name, or a path reached through a directory link (`/tmp`, `/var` and `/etc` are links to `/private/…`), is not detected (an open question below) *[fifth amendment of 2026-12-04, reading]*.
- **Locality stays the owner's declaration.** The sentence of "What code refuses whatever the file says" stands: code cannot prove that a server on this Mac keeps data here, and a key proves nothing more. A key changes nothing else of a local provider: its egress is `local` (no rule is needed, nothing leaves), a transcript still reaches it only by a rule naming `transcripts`, the customer layer may use it, and `local_provider_not_loopback` still holds. A server on loopback that forwards to a cloud is declared `cloud` with `forwards_to`; a key on it does not make it local, and declaring it `local` skips every egress rule *[fifth amendment of 2026-12-04, reading]*. On the owner's layer a local provider needs no rule; which model may receive his text is his word, kept by whoever writes his file; code does not check it *[fifth amendment of 2026-12-04, reading]*.
- **The pipeline sends the key** (wired; no job is refused for it). `serve` resolves at its start the key of every keyed local provider that a pipeline job uses, as it resolves a cloud provider's ("Keys and weights"): `_resolve_keys` no longer skips a `local` provider that references a key; a key not obtained refuses the start (`MODEL_CONFIG_REFUSED reason=key_missing` or `key_file_unsafe`, exit 6); an `{ env }` name enters `env_names`, so the server passes that variable to `serve` and to no other step. The role built from the job carries the key (`ModelRoles._from_file` takes `eff.keys`, unchanged), and the transport child sends `Authorization: Bearer <key>`, one header per request, with every request of that provider's jobs and no other provider's (the existing rule that each provider's key goes only with its own requests; the transport already sends a non-empty key over `http`). `MODEL_ROLE_CONFIGURED` then reads `recipient=loopback key_sent=True`. A local provider with no key reference is sent no `Authorization`, as before. `resolve_key` gives a keyed local provider's key, as a `ResolvedKey`, to the graph module's `extract_graph` and to search's `embed` and `rerank` (whose key is still `file` or `keychain` only, `key_reference_invalid` otherwise); `key_not_referenced` stays for a provider with no key reference. Search's child does not run a local HTTP job today (it answers `job_not_run`); that is search's and is not changed here.
- **`config check` and the log.** The job row says `stays here` and `key from file: found` (or `env`, `keychain`; `missing`, `deferred` as for any key); the JSON row has `locality: "local"`, `egress: "local"`, `key_source` and `key`. Neither ever shows the key file's path, the variable's name (an `{ env }` name appears only in the top-level `env_names`, which the host needs, as for a cloud key) *[fifth amendment of 2026-12-04, reading]*, the Keychain service or account, the `base_url` or the value, as for every key. The line of what leaves is unchanged: a keyed local provider adds nothing to `leaves`, and a file whose configured jobs are all local still says "Nothing leaves this Mac." (`nothing_leaves: true`). `MODEL_JOB_CONFIGURED` logs `locality=local key_source=<env|file|keychain> egress=local`.
- **What this amendment supersedes**, each marked in place: the trigger of the `key_on_local_provider` row; "a `local` provider never" under `key`; in the search call, `key_not_referenced`'s gloss "a local provider"; AC-7's title and last case, which read as an unkeyed local provider. AC-7 gains case (d) below. No-file mode is unchanged: a legacy loopback role still gets no key (`parse_pair` gives a key to `https` roles only).
- **Tests**, in a new `tests/test_model_config_local_key.py`, on invented files and invented key values only: (1) a keyed `local` chat provider at `http://127.0.0.1:<port>/v1` with `{ file, var }` is accepted, `config check` exits 0 and its row is local with `key from file: found`; (2) the same at `http://[::1]:<port>/v1` and at `https://127.0.0.1/v1` is accepted; (3) the same at `https://api.example.invalid/v1` gives `local_provider_not_loopback` and `key_on_local_provider`, and a keyed local `whisper-cpp` runtime gives `key_on_local_provider`; (4) `http://localhost:<port>/v1` gives `endpoint_invalid`, and `https://localhost:<port>/v1` keyed gives `local_provider_not_loopback` and `key_on_local_provider`; (5) a cloud `openrouter` provider with `{ file = F, var = "OPENROUTER_API_KEY" }` and a local provider with the same reference give `key_on_local_provider` at `providers.<local>.key`, and so do the same `{ env = "OPENAI_API_KEY" }` on a cloud and a local provider, the same Keychain item, and `F` written with `/./` or `//` in it, or in other letter case *[fifth amendment of 2026-12-04, reading]*; and so do a local `{ env = "OPENAI_API_KEY" }` in a file with no cloud provider, and a local `{ env = "STUB_SHARED" }` beside a cloud `{ file = F, var = "STUB_SHARED" }`, each `key_on_local_provider` at `providers.<local>.key` *[fifth amendment of 2026-12-04, reading]*; the same file with another `var` is accepted (the rule as agreed); (6) a key file named `local-qwen.env` holding `LOCAL_QWEN_API_KEY` (mode 600, invented value, in the test's temporary directory) is accepted and found, and the same file at mode 644 is `key_file_unsafe`; (7) `enrich_text` on a keyed local provider with `{ env = "LOCAL_QWEN_API_KEY" }` puts that name in `env_names`, and `serve` without the variable exits 6 with `key_missing`; (8) a stub server on loopback, started by the test, records for every request the number of `Authorization` headers and the SHA-256 of the value: a description run on an invented Markdown through `ModelRoles` and the transport child gives exactly one header per request, equal to the SHA-256 of `Bearer <invented key>`, and with the key removed from the provider every request records none; (9) `resolve_key(extract_graph_job(…))` on a keyed local provider is a `ResolvedKey` printing `<key>`, and on an unkeyed local provider stays `key_not_referenced` (the existing test stands); (10) ~~`config check`, in words and in JSON, holds neither the key file's path nor the variable's name nor the invented value (searched literally)~~ `config check`, searched literally: with `{ file, var }`, neither words nor JSON hold the path, the `var` or the value; with `{ env }`, the name appears in JSON only under `env_names` and in no job row, and the words hold it nowhere *[fifth amendment of 2026-12-04, reading]*. Every test and AC-7 (d) use stubs only: no model call, no cost *[fifth amendment of 2026-12-04, reading]*. The existing case `key_on_local_provider` of `tests/test_model_config.py` (a keyed local provider on `127.0.0.1`, now accepted) is replaced by case (5)'s shared reference and case (3)'s runtime; `tests/test_model_config_graph.py`, `tests/test_model_config_search.py` and `apps/search/tests/test_model_config_contract.py` otherwise pass unchanged.
- **Scope.** May change: `src/memory_os/model_config.py` (the `key_on_local_provider` check in `_build_jobs`, `_resolve_keys`, `resolve_key`); the tests above; the module's `AGENTS.md` sentence "a local provider never has one" in "The models file"; `docs/models.example.toml` (a commented keyed local provider with a placeholder path); the module's map where it states the rule. Not expected to change, and a change there is a finding for the reading: `model_roles.py`, `door_steps.py`, `model_transport.py`, `cli.py`, `door.py`. Must not change: everything this specification lists under "Must not change", the no-file mode, and the shape of every answer of `embed_job`, `rerank_job`, `extract_graph_job`, `extract_graph_allows` and `resolve_key`.

## Current state (checked in the code on 2026-11-30 at `06517fd`)

`P` = `apps/mdfy-pipeline/src/memory_os`, `S` = `apps/server/src`, `W` = `apps/web/src`.

- No configuration file exists. 24 variable names are read in 9 files. `P/model_roles.py:194-232` reads `MEMORY_OS_{PAGE,TEXT}_{MODEL,ENDPOINT}` (pair rule `:78-96`), one `OPENAI_API_KEY` (`:196`) that goes with every `https` role (`:92,96`; sent as Bearer, `P/model_transport.py:49-50`), the speech recipient a second time (`MEMORY_OS_SPEECH_TEXT_*`, compared byte for byte, `:198-202,244-252`), `MEMORY_OS_SPEECH_TEXT_AUTO`, `MEMORY_OS_DIRECT_TERRA_SUMMARY`, `MEMORY_OS_VISUAL_LANGUAGE` and the restricted mode (`MEMORY_OS_RESTRICT_MODEL_ACCESS`, `_ALLOWED_SHA256`, `_ALLOWED_PAGES`, `_ALLOWED_MODEL`), bound to `OPENAI_BASE` and to one model (`:26,215-232,258-273`). Whisper's weights and GPU flag are read per recording (`P/speech/recognizer.py:32`, `P/speech/runtime.py:339`); an unset path is `media_not_configured`, a path that does not open or does not match the pinned file is `media_dependency_unavailable` (`P/speech/recognizer.py:33-61`). `pptx_reader.py:105-106` and `sheet_reader.py:121-122` fall back to `ModelRoles.from_env()`.
- Every model request body is built in one place, `Role.ask` (`P/model_roles.py:107-110`): `model`, `messages`, `response_format` (strict JSON schema). No `temperature`, `max_tokens`, `stream` or reasoning field is sent. The transport child posts the body unchanged (`P/model_transport.py:51-52`).
- Transcript consent is checked for every recipient, loopback included (`P/model_roles.py:239-243`; the module's `AGENTS.md`, "Read watched speech").
- The recipient label of `MODEL_ROLE_CONFIGURED` (`P/door.py:172-174`) is inferred from the URL: `openai`, `loopback` or `other`. A loopback proxy to the cloud reads `recipient=loopback key_sent=False`.
- The direct summary runs only when the text role is exactly `gpt-6.1-terra` at `https://api.openai.com/v1` (`P/model_roles.py:187-191`); the flag is otherwise silently inert. Its note records `enriched_by` from the constant `MODEL`, not from the role (`P/direct_summary.py:175`), and `summary_method: direct_terra_v1`. Its prompt is frozen by SPEC-058 and asks for Russian (`:17-19`). The web app's Note panel builds Contents for a direct note only when `summary_method` is `direct_terra_v1` (`W/noteContents.ts:621-622`). A description with no text role is skipped before the direct route is tried (`P/door_steps.py:405-407`).
- The server reads the four role variables (`S/Pipeline.ts:29-35`) only for the queue's document limit (`:69`, fixed at construction, `S/PipelineQueue.ts:231`) and the relay's model names (`:116`; the speech model is not among them). It gives its whole `process.env` to `uv sync --locked`, `migrate` and `serve` (`S/PipelineProcess.ts:462,493,591`); `docs/deployment.md` puts the key there with `node --env-file`. A `serve` that exits before ready is `child_exited` unless its status is 3 (`S/PipelineProcess.ts:606`); `serve` refuses a model setting with status 2 (`P/cli.py:73-75`). Statuses in use: 2, 3, 4 (`serve`), 5 (`migrate`).
- The relay (`S/PipelineProcess.ts:117-160`) drops a whole line with any field outside its sets. `source` is reserved (`:39`). `origin` already exists as a closed media fact (`format`, `stream`, `sample_clock`, `opus_packet_clock`, `:103-107`). `model=` passes only if it is in the configured set (`:150-151`). The step relay of `migrate` uses an empty model set (`:501`).
- What is recorded today when a model job does not run: a description with no text role ends `skipped / model_not_configured` (`P/door_steps.py:406-407`), shown in the "Processing" column as "Not enriched" ("no text model is set", `W/processingWords.ts:52,158`). A recording with no consent ends `speech_text_not_authorized` ("the recording isn't approved for the text model", `:55`); with no Whisper, conversion fails `media_not_configured`. Page reading that did not run is recorded only per page or picture: `PAGE_FINISHED reason=…` at importance 8 and the PDF's `visual_unread` count (`P/converters/pdf_text.py:247,334-338`; reasons include `model_not_configured`, `page_call_limit`, `model_output_limit`, `render_failed`, `invalid_page_answer`, `model_refused`, `model_answer_invalid`, `invalid_language`, `:262-269,306,314-316`), the per-picture `unread` reasons of PPTX and XLSX provenance, the DOCX census `pictures_unread`, the shared visual session's refusals (`P/visual_input.py:232`). No item-level event names the job, and the column shows the version as "Ready". Restricted-mode refusals are `source_not_authorized`, `page_not_authorized`, `visual_unit_not_authorized`.
- `scenarios/service_env.py` `clean_environment` strips `OPENAI_API_KEY` and `MEMORY_OS_*`.

## What we build

Words. A **job** is one kind of model work: `read_pages`, `enrich_text`, `summarize_speech`, `direct_summary`, `recognize_speech`, `embed`, `rerank`. A **provider** is a named place a job's requests go. **Locality** is the owner's declaration that a provider is `local` (on this Mac) or `cloud`. **Material** is what a job sends: `pages` (page and picture images, and for HTML and EPUB the text near a picture), `text`, `transcripts`, `queries` (search queries a person or an agent types). **Egress** is what may leave this Mac, to which provider and model. **Transcript consent** is the owner's permission for a recording's transcript to reach a model, whatever its locality. The **data layer** of an instance is whose material it holds: `synthetic` (invented), `owner`, `customer`. An **origin** says where an effective setting came from: `file`, `env` or `built_in`.

### The file

`<DATA_DIR>/models.toml`. The server passes its absolute path to its pipeline children as `KOS_MODELS_CONFIG` (always that path, whatever the server's own environment holds); a standalone `memory-os serve` and `memory-os config check` read the same variable. No variable, or a `KOS_MODELS_CONFIG` path where nothing exists: the **no-file mode** below; an explicit `--config PATH` naming nothing is refused `config_file_missing`. A file over 1 MiB is refused `config_file_too_large`, never read cut short. Read once at start; a change takes effect at the next start.

A checked-in example, `docs/models.example.toml` at the repository's `docs/`, holds every section with comments, placeholder paths (`/Users/USER/...`), placeholder Keychain names, no host other than the providers' public API addresses, and no secret.

TOML read by the standard library's `tomllib`; no new dependency.

- `version = 1`.
- `[instance] layer = "synthetic" | "owner" | "customer"`.
- `[providers.NAME]`, `NAME` matching `[a-z][a-z0-9_]{0,29}` and none of the names reserved for the overrides and the no-file mode (`env_embed`, `env_rerank`, `env_whisper`, and any name starting `legacy_`):
  - `protocol`: `chat-completions`, `embeddings`, `rerank` (the three HTTP protocols), `whisper-cpp` or `sentence-transformers` (the local runtimes). Required. It may be a list of 1 to 3 distinct HTTP protocols, so that one provider (one account, one `base_url`, one key, one egress `to`) serves chat, embeddings and reranking: the simpler file for the owner, since separate providers sharing a key would each need the same key reference and their own egress rules. A job uses the provider for its own protocol: `embed` for `embeddings` (or a local `sentence-transformers`), `rerank` for `rerank` (or a local `sentence-transformers`), the four chat jobs for `chat-completions`. An HTTP request goes to `{base_url}/chat/completions`, `{base_url}/embeddings` (`{model, input: [...], dimensions?}`) or `{base_url}/rerank` (`{model, query, documents: [...], top_n, return_documents: false}`, answered by `results[{index, relevance_score}]`); the search child builds the last two.
  - `locality`: `local` or `cloud`. Required.
  - `base_url`: required for the HTTP protocols, not allowed for a local runtime. `https` on any host, or `http` on `127.0.0.1` or `::1`; no user, password, query or fragment; port not 0 (today's rule). A `local` provider must be on loopback. A `cloud` provider on loopback is a forwarding proxy and must name `forwards_to`.
  - `forwards_to`: the name of another provider in the file, declared `cloud` and not on loopback. The egress rules of that provider apply to the proxy's jobs.
  - `weights`: an absolute path, required for `whisper-cpp` and `sentence-transformers`, not allowed for an HTTP protocol. Whether it exists is not part of the file's validity (see "Keys and weights").
  - `gpu`: boolean, `whisper-cpp` only.
  - `key`: a reference, one of `{ env = "NAME" }`, `{ file = "/abs/path", var = "NAME" }`, `{ keychain = { service = "...", account = "..." } }`; `NAME` matches `[A-Za-z_][A-Za-z0-9_]{0,63}`. An `env` reference may not name `MEMORY_OS_*`, `KOS_*`, `UV_*`, `HF_*`, `PYTHON*`, `SEARCH_EMBEDDING_MODEL`, `SEARCH_RERANKER_MODEL` or a base variable of the table in "Named environments" (it would reach a step that must not hold a key, or send a token as a key). An `https` provider that a configured job uses must have a key; a loopback `cloud` proxy may have its own; ~~a `local` provider never~~ a `local` provider only when it is on loopback and its reference equals no cloud provider's *[fifth amendment of 2026-12-04]*.
- `[jobs.NAME]`, `NAME` one of the seven jobs; `extract_graph` is reserved and refused if present.
  - `use`: a list of `"provider:model"` (an HTTP protocol; split at the first `:`; the model matches today's form `[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}`) or `"provider"` (a local runtime). `[]` means off. `recognize_speech` must be on a `local` provider, and so must a local runtime. `embed` and `rerank` take a local `sentence-transformers` provider, or an HTTP provider with the `embeddings` or `rerank` protocol, local or cloud; on a `cloud` provider only when `layer = "synthetic"`, or `layer = "owner"` with the declared consent of the third amendment of 2026-12-02 (by code: `job_layer_not_allowed`; the customer layer is refused earlier by `customer_layer_cloud`).
  - **One entry for now.** A list of two or more entries whose providers differ in locality is refused `fallback_crosses_locality`; any other list of two or more is refused `fallback_not_built`. The format keeps room for fallback; the owner's rule is enforced from the first file.
  - `same_as = "enrich_text"`: allowed on `summarize_speech` and `direct_summary` only, instead of `use` and `request`. `summarize_speech` with neither `use` nor `same_as` is `same_as = "enrich_text"` (it replaces the `MEMORY_OS_SPEECH_TEXT_*` pair). `direct_summary` with neither is off. Every other job left out is not configured. A configured `direct_summary` needs a configured `enrich_text` (a description without a text job is skipped before the direct route is tried).
  - `language` (`read_pages` only): `ru`, `kk` or `en` (was `MEMORY_OS_VISUAL_LANGUAGE`).
  - `request` (jobs with `use` on an HTTP protocol only): extra request parameters, below.
- `[[egress]]`: `to` (a provider name), `layers` (a non-empty subset of `synthetic`, `owner`, `customer`), `material` (a non-empty subset of `text`, `pages`, `transcripts`, `queries`), `models` (a list of 1 to 16 model names; required when `layers` holds `owner`; absent means any model of `to`), `sources` (`all` or `listed`), `listed` (with `listed` only: 1 to 64 entries `{ sha256 = "<64 hex>", pages = [ordinals] }`, `pages` optional, at most 16 ordinals of 1 to 9999), `recorded` (free text up to 200 characters naming where the owner's consent is written; required when `layers` holds `owner`). A rule `to` a `cloud` provider not on loopback may name any material. A rule `to` a `local` provider is transcript consent, not egress: its `material` must be exactly `["transcripts"]`. A rule whose `material` holds `queries` is a rule for search: it must also hold `text` and `transcripts` and have `sources = "all"` (`search_rule_invalid` otherwise), because search sends every passage of every note (a speech note's passages are its transcript) and every query of the instance and does not judge rules itself. Such a rule is also the transcript consent for search's requests to that provider; it gives none to `summarize_speech` on another provider. A search rule applies only to the `embed` and `rerank` jobs: the chat jobs (`read_pages`, `enrich_text`, `summarize_speech`, `direct_summary`), on the same provider or not, are judged only by rules without `queries`, so a search rule never widens a chat job's rule, a listed one included (at load for `job_without_egress` and at run time alike).

#### Request parameters

A job on an HTTP protocol may carry `request = { ... }`, a table of extra top-level keys of its request body, so that a model that needs, for example, reasoning switched off, a pinned upstream or fewer dimensions is configured without a code change. Closed set, per protocol. `chat-completions`:

| Key | Value |
|---|---|
| `reasoning` | table of `enabled` (bool), `effort` (`low`, `medium`, `high`), `exclude` (bool); at least one |
| `reasoning_effort` | `none`, `minimal`, `low`, `medium` or `high` |
| `temperature` | the integer 0, 1 or 2 (amendment of 2026-12-03, fourth); never a float or a bool |
| `provider` | table of `order` (1 to 8 names matching `[A-Za-z0-9][A-Za-z0-9._/-]{0,63}`), `allow_fallbacks` (bool), `require_parameters` (bool), `quantizations` (1 to 8 names matching `[a-z0-9]{1,16}`); at least one |
| `chat_template_kwargs` | table of 1 to 16 keys matching `[a-z_][a-z0-9_]{0,63}`, each a bool, an integer or a string of at most 64 characters |

`embeddings`: `provider` (the table above) and `dimensions` (an integer of 1 to 8192; search measures the value and re-embeds its index when the dimensions or the model change). `rerank`: `provider` only.

The keys the caller sets itself are refused `request_param_reserved`: `model`, `messages` and `response_format` (chat, set by the pipeline); `model` and `input` (embeddings) and `model`, `query`, `documents`, `top_n` and `return_documents` (rerank), set by the search child, which owns `top_n` (20); any other key `request_param_unknown`; a known key with a value outside its form `request_param_invalid`. The table is merged, unchanged in content, into the body of every request of that job, retries included (by the pipeline for chat, by the search child for embeddings and rerank); a `same_as` job uses its source's. It holds no secret: `config check` shows it, and the log shows its count and digest.

#### Validity: the reasons, in the order they are checked

Loading has four phases; key resolution (`keys`) follows them where keys are read. The table has one row per reason, its code in the first column. Phase 1 stops at its first reason. Phases 2 to 4 all run and collect every reason, each phase in file order (tables and keys in the order they appear), skipping a check whose input was already refused. `config check` prints every reason; `serve` logs every reason; `embed_job` and `rerank_job` return the first.

| Reason | Phase | When | `config_path` |
|---|---|---|---|
| `config_file_missing` | 1 file | an explicit `--config PATH` names nothing (a `KOS_MODELS_CONFIG` path where nothing exists keeps the no-file reading) | none |
| `config_file_unsafe` | 1 | the path is not a regular file (a link included), is not owned by the process's user, or is writable by group or others | none |
| `config_file_too_large` | 1 | the file is larger than 1 MiB; it is refused, never read cut short | none |
| `config_unreadable` | 1 | it cannot be opened or read | none |
| `config_unparsable` | 1 | not UTF-8, or not TOML (with `line` when the parser gives one; never its text) | none |
| `unknown_key` | 2 shape | a key not named above | its path |
| `field_missing` | 2 | `version`, `instance.layer`, a provider's `protocol` or `locality`, a `base_url` or `weights` its protocol requires, an egress rule's `to`, `layers`, `material` or `sources`, `models` or `recorded` on an owner rule, `listed` with `sources = "listed"`, the `key` of an `https` provider that a configured job uses | the missing path (for the key, `providers.NAME.key`) |
| `field_type_invalid` | 2 | a value of the wrong TOML type | its path |
| `config_version_unsupported` | 2 | `version` is not 1 | `version` |
| `layer_invalid` | 2 | `instance.layer` outside the three | `instance.layer` |
| `provider_name_invalid` | 2 | a provider name outside its form, or reserved (`env_embed`, `env_rerank`, `env_whisper`, a `legacy_` prefix) | `providers.?` |
| `protocol_unsupported` | 2 | a protocol outside its list; a protocol list that is empty, repeats a value or holds a local runtime | its path |
| `locality_invalid` | 2 | a locality outside `local` and `cloud` | its path |
| `field_not_for_protocol` | 2 | a field or request parameter that does not belong to the provider's or the job's protocol: `base_url`, `weights` or `gpu` on a protocol that does not take it, `request` on a local runtime, a request key of another protocol than the job's (for example `dimensions` on a chat job) | its path |
| `endpoint_invalid` | 2 | a `base_url` outside its form | its path |
| `key_literal_refused` | 2 | a `key` given as a string | its path |
| `key_reference_invalid` | 2 | another shape; an `env` name refused above; an `{ env }` key on a provider that `embed` or `rerank` uses (the server passes no key variable to the search child, so search can resolve only `file` and `keychain` references) | its path |
| `job_unknown` | 2 | a job name outside the seven and `extract_graph` | `jobs.NAME` |
| `job_not_built` | 2 | `extract_graph` | `jobs.NAME` |
| `use_entry_invalid` | 2 | a `use` entry outside its form | its path |
| `language_invalid` | 2 | `language` outside the three | its path |
| `request_param_reserved` | 2 | a request key the caller sets itself (per protocol, above) | its path |
| `request_param_unknown` | 2 | a request key outside the closed set of every protocol | its path |
| `request_param_invalid` | 2 | a known request key with a value outside its form | its path |
| `egress_rule_invalid` | 2, 3 | phase 2: a rule's value outside its form; phase 3: `to` naming no provider in the file or a loopback proxy (a `to` naming a provider that is itself refused for its own form gives only that provider's reason, not this one), or a rule `to` a local provider whose material is not exactly `transcripts` | its path |
| `local_provider_not_loopback` | 3 policy | `local` on a host that is not loopback | its `base_url` |
| `proxy_without_forwards_to` | 3 | a `cloud` provider on loopback without `forwards_to` | its path |
| `forwards_to_invalid` | 3 | `forwards_to` naming no provider, a `local` one or a loopback one | its path |
| `key_on_local_provider` | 3 | ~~a `key` on a `local` provider~~ a `key` on a `local` provider that is not on loopback (a local runtime included), or whose reference equals a `cloud` provider's in the same file *[fifth amendment of 2026-12-04]*, or names `OPENAI_API_KEY` or `OPENROUTER_API_KEY` as `{ env }` or as `var` (an `{ env = N }` equals a `{ file, var = N }`) *[fifth amendment of 2026-12-04, reading]* | its path |
| `customer_layer_cloud` | 3 | `layer = "customer"` with any `cloud` provider, any job on one or any rule to one; or any rule to a `cloud` provider whose `layers` holds `customer` (this reason, not `egress_rule_invalid`) | the provider, job or rule |
| `job_provider_unknown` | 3 | a `use` naming an unknown provider | its path |
| `job_protocol_mismatch` | 3 | a `use` naming a provider without the job's protocol | its path |
| `job_must_be_local` | 3 | `recognize_speech` on a `cloud` provider, or a local runtime declared `cloud` | its path |
| `job_layer_not_allowed` | 3 | `embed` or `rerank` on a `cloud` provider with `layer = "owner"` and no search rule to that provider naming `owner` and the job's model (third amendment of 2026-12-02) | its path |
| `fallback_crosses_locality` | 3 | a `use` of two or more entries whose providers differ in locality | `jobs.NAME.use` |
| `fallback_not_built` | 3 | any other `use` of two or more entries | `jobs.NAME.use` |
| `same_as_invalid` | 3 | `same_as` on another job, with `use` or `request`, or naming another job | its path |
| `direct_summary_needs_text_job` | 3 | `direct_summary` configured with `enrich_text` not configured | `jobs.direct_summary` |
| `search_rule_invalid` | 3 | a rule whose material holds `queries` without `text` or `transcripts`, or with `sources = "listed"` | its path |
| `job_without_egress` | 3, 4 | a job other than `summarize_speech` whose `use` names a cloud provider (directly or through `forwards_to`) with no rule that could ever match it: `to` that provider, `layers` holding the instance's layer, `material` holding the job's material (`text`, `transcripts` and `queries` for `embed` and `rerank`), `models` absent or holding its model; in phase 4, the same for a job after its override | `jobs.NAME.use` |
| `legacy_variable_with_file` | 4 environment | a variable of that list (below) is set beside a file; `MEMORY_OS_RESTRICT_MODEL_ACCESS`, `MEMORY_OS_SPEECH_TEXT_AUTO` and `MEMORY_OS_DIRECT_TERRA_SUMMARY` set to `0` count as unset | none; `variable` names it |
| `override_invalid` | 4 | an override variable outside its form (today's `invalid_model_config` cases: half a pair, a bad model name or endpoint, a bad language or GPU flag) | none; `variable` |
| `override_provider_unknown` | 4 | an endpoint override that equals no provider's `base_url` | none; `variable` |
| `override_provider_mismatch` | 4 | `SEARCH_EMBEDDING_MODEL` or `SEARCH_RERANKER_MODEL` set while its job uses an HTTP provider (these variables override a local runtime's weights only) | none; `variable` |
| `key_missing` | keys | at key resolution (`serve`, `config check`, `resolve_key`): a key not obtained (an unset or empty variable, a key file that does not exist or lacks the variable, a Keychain item not found in 5 s) | none; the job and provider are named. *[2026-12-28]* With a models file it refuses nothing: the jobs of that provider wait ("Keys and weights") |
| `key_file_unsafe` | keys | at key resolution: a key file that is not a regular file, not owned by the process's user, or has a permission bit for group or others | none; the job and provider are named |

`config_path` is rendered with tables and keys joined by `.`, a list index as `[N]`, any segment outside `[a-z][a-z0-9_]{0,29}` replaced by `?`, and cut to 100 characters, so it always has the form `[a-z?][a-z0-9_.?\[\]]{0,99}` and never carries a value.

**What code refuses whatever the file says.** The customer's material never goes to a provider declared `cloud`: `customer_layer_cloud` cannot be lifted by any other entry of the file. Search's passages and queries go to a provider declared `cloud` only on the synthetic layer, or on the owner's layer when the file's search rule declares his consent for that provider and model (third amendment of 2026-12-02); otherwise `job_layer_not_allowed`, which no other entry lifts. Locality itself is the owner's declaration: code refuses the impossible (`local` on a remote host, an undeclared loopback treated as cloud) but cannot prove that a server on this Mac keeps data here; a proxy to the cloud declared `local` is a false declaration the file cannot detect.

#### Egress and transcript consent at run time

Every request of a job on a `cloud` provider is checked against the rules: a rule matches when `to` (after `forwards_to`), the instance's layer, the job's material and the model (when the rule lists `models`) match, and with `sources = "listed"` the item's raw SHA-256 is listed and, for `pages`, the page or picture ordinal is in that entry's `pages` (no `pages`: every ordinal). No match: the request is not sent; the unit is not read (`read_pages`) or the description is `skipped / egress_not_allowed`, not retried, like `model_not_configured`. An entry with `pages` in a rule whose `material` holds `text` also limits that item's text to its native text and the transcriptions of those pages, and refuses HTML and EPUB text for that item, as today's restricted mode does; an entry in a rule without `text` does not.

**Transcripts** reach a model, local or cloud, only by transcript consent: a rule `to` the `summarize_speech` provider (after `forwards_to`) with `transcripts` in its material, the instance's layer, the model when listed, and the recording's digest when `sources = "listed"` (per recording; `all` is today's `MEMORY_OS_SPEECH_TEXT_AUTO=1`). With no match the recording keeps its transcript and its description ends `speech_text_not_authorized` (today's code and words). This keeps today's rule for every recipient; relaxing it for the customer's local model is a later decision of the owner. A transcript rule `to` a local provider may name the `customer` layer.

**Search's jobs.** The search child does not judge layers or rules. A cloud `embed` or `rerank` job that `embed_job` or `rerank_job` returns means "allowed for every passage and query of this instance": validity guarantees it (`job_layer_not_allowed`, `search_rule_invalid`, `job_without_egress`), and the calls refuse otherwise. When the provider cannot be reached, search turns meaning search or reranking off for that time and logs it; word search keeps answering; nothing falls back to another provider.

With a file, `egress_not_allowed` replaces today's `source_not_authorized`, `page_not_authorized` and `visual_unit_not_authorized`; `speech_text_not_authorized` stays for transcripts. With no file the old codes stay.

#### Keys and weights

`serve` resolves keys at its start, only for the providers that the pipeline's configured jobs use (not `embed` or `rerank`, whose keys the search child resolves with `resolve_key`): `env` from its own environment; `file` by reading only the named variable from a file that is regular (not a link), owned by the process's user and with no permission bit for group or others (`key_file_unsafe` otherwise; a file that does not exist is `key_missing`); its lines are `NAME=value` or `NAME="value"`, the first line for `NAME` counts, an empty value is missing, nothing is expanded; `keychain` through `/usr/bin/security find-generic-password -s SERVICE -a ACCOUNT -w`, its output read from a pipe, in a child with only `PATH=/usr/bin:/bin`, `HOME` and `USER`, ended after 5 s (a time-out, a failure or an access prompt left unanswered is `key_missing`). *[2026-12-28]* A key is a dependency of its jobs, not a condition of the start. With a models file, a key not obtained stops only the jobs of its provider: they wait with `key_missing`, `key_file_unsafe` or `model_key_refused`, and the log has `MODEL_KEY_WAITING`. A key that is missing or unsafe, and a refused key in a file, is looked at again every recheck interval, by default a minute (`MODEL_KEY_CHECKED`); a Keychain entry that may not be read or was refused only at the next start. When the models file has changed meanwhile, the key is not taken until the next start. `models_file_changed`, `key_unreadable` and `key_refused` exist only in `GET /v1/keys`, which names the place of each key that is waited for. Without a models file a key not obtained refuses the start: `MODEL_CONFIG_REFUSED reason=key_missing` naming job and provider, then `START_REFUSED reason=invalid_model_config` and **exit status 6**, which the server maps to `invalid_model_config` as it maps 3 to `instance_in_use`. Every refusal of `serve` for its model configuration, a file reason included, exits 6.

Each provider's key goes only with that provider's requests; a provider without a key sends no `Authorization` header. A key is never logged, printed, stored, put on a command line or in a child's environment (the transport child keeps `env={}` and reads its request on stdin, as today).

A `weights` path is not checked for validity. `config check` says `weights: found` or `missing` (a regular file or directory that exists; never the path). At run time a Whisper path that does not open or match the pinned file ends the recording `media_dependency_unavailable` as today; the embedder's load failure is search's own (`model_unreadable`).

### Variables beside the file, and no file

**No-file mode** is today's behaviour on today's variables, unchanged, plus the start lines below. Its effective configuration is built by the same module, origin `env`: providers `legacy_page` and `legacy_text` from the pairs, `legacy_speech` from the `MEMORY_OS_SPEECH_TEXT_*` pair with today's consent and recipient check, `env_whisper` (local) from `MEMORY_OS_WHISPER_MODEL`; locality `undeclared` for the chat-completions providers (treated as cloud by anything that judges egress); key source `env` for `https` and `none` for loopback; `egress=unrestricted`; restricted mode, speech consent and the direct-summary flag as today. When `MEMORY_OS_DIRECT_TERRA_SUMMARY=1` and the text role is not exactly Terra at OpenAI, the start log says so (`MODEL_JOB_NOT_CONFIGURED job=direct_summary reason=legacy_pair_mismatch`) instead of nothing. With no variable at all, origin is `built_in` and every job is not configured. `embed` and `rerank` are search's jobs: the pipeline's start lines report them from the file only.

**With a file**, these variables override one job each and are logged `origin=env`:

| Variable | Overrides |
|---|---|
| `MEMORY_OS_TEXT_MODEL` + `MEMORY_OS_TEXT_ENDPOINT` (both or neither) | `enrich_text` |
| `MEMORY_OS_PAGE_MODEL` + `MEMORY_OS_PAGE_ENDPOINT` | `read_pages` |
| `MEMORY_OS_VISUAL_LANGUAGE` | `read_pages.language` |
| `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU` | `recognize_speech`'s weights and GPU flag (a local provider `env_whisper` when the file has none) |
| `SEARCH_EMBEDDING_MODEL` | `embed`'s weights, in `embed_job` and in a `config check` run where it is set (a local provider `env_embed` when the file has none) |
| `SEARCH_RERANKER_MODEL` (provisional name) | `rerank`'s weights, in `rerank_job` and in a `config check` run where it is set (a local provider `env_rerank` when the file has none) |

An endpoint override must equal the `base_url` of a provider declared in the file, and the job takes that provider's key, locality and the job's `request`. An override is then judged by the file's egress like any job: a model not listed by the rules that could match is `job_without_egress`, so an override cannot widen what leaves to another provider or, where a rule lists models, to another model. These variables, set together with a file, refuse the start `legacy_variable_with_file`: `MEMORY_OS_RESTRICT_MODEL_ACCESS`, `MEMORY_OS_ALLOWED_SHA256`, `MEMORY_OS_ALLOWED_PAGES`, `MEMORY_OS_ALLOWED_MODEL`, `MEMORY_OS_SPEECH_TEXT_MODEL`, `MEMORY_OS_SPEECH_TEXT_ENDPOINT`, `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`, `MEMORY_OS_SPEECH_TEXT_AUTO`, `MEMORY_OS_DIRECT_TERRA_SUMMARY` (the file's rules and jobs replace them); `MEMORY_OS_RESTRICT_MODEL_ACCESS`, `MEMORY_OS_SPEECH_TEXT_AUTO` and `MEMORY_OS_DIRECT_TERRA_SUMMARY` set to `0` count as unset, as in the no-file mode. Other `MEMORY_OS_*` settings (Pandoc, text encoding, Docling, `MEMORY_OS_FAULT`, the door token) are not model settings and keep working.

### The direct summary as a job

`direct_summary` runs for a native TXT or Markdown item (the conditions of SPEC-058: one eligible run of at most 160,000 code points) when the job is configured and its provider's egress allows `text` for this item and model; otherwise the item takes the standard route, and when the job is configured but egress refuses it, `MODEL_JOB_NOT_RUN job=direct_summary reason=egress_not_allowed` is logged first. It is no longer bound to Terra at OpenAI. New notes carry `summary_method: direct_v1` and `enriched_by` the model that answered; notes already written keep `direct_terra_v1`. The web app's Note panel builds the Contents of both (`W/noteContents.ts`, the only change to the web app). The prompt stays as SPEC-058 froze it, Russian output included: running it on another model is allowed and is a measurement, not an accepted route.

### One parser, three readers

`P/model_config.py`, standard library only and with no import from the package, so that it can be loaded by path. It turns the environment and the file into one effective configuration (`ModelRoles.from_env` becomes a loader over it; the two reader fallbacks use the same loader), and it is the only code that reads `models.toml` or the model variables.

- **The pipeline** uses it in `serve`, `config check` and the readers.
- **The server** never parses the file and never resolves a key. It stops reading the four role variables. It learns what it needs from a new start step, `uv run --locked --no-sync memory-os config check --json --defer-env-keys`, run after `uv sync --locked` and before `migrate`, every start, with a limit of 60 s: `models_configured` (a `read_pages` or `enrich_text` job is configured: the queue's document limit, now taken after the step instead of at construction), `models` (the relay's model names: every configured job's model, the speech job's included) and `env_names` (the variables `serve` must receive). The step logs `CONFIG_CHECK_STARTED`, then `CONFIG_CHECKED` or `CONFIG_CHECK_EXIT` (10) with the exit, and its stderr is relayed. Exit 2 ends the start `invalid_model_config`; another exit, the time limit, or stdout that is not the JSON below ends it `model_config_check_failed`. Before spawning `serve`, *[2026-12-28]* and only without a models file, the server checks that each name in `env_names` is set and not empty in its own environment; one that is not ends the start `invalid_model_config` after a server line `MODEL_CONFIG_REFUSED reason=key_missing variable=NAME` (a name, never a value), with no `SPAWN`. `serve`'s exit 6 is also `invalid_model_config`. In every case the supervisor's phase is `down` with that reason and its usual backoff (1 s doubling to 60 s) starts again, so a corrected file is taken without restarting the app. The ready line is unchanged.
- **Search** (the search module, specified in its own working copy and not yet merged) loads the module by path and calls `embed_job(environ)`: it returns either `{"provider", "protocol": "sentence-transformers", "weights", "origin"}` or `{"refused": REASON}`, and never raises. `REASON` is `model_not_configured` (no `embed` job and no `SEARCH_EMBEDDING_MODEL`; search's vectors state `not_configured`) or the first reason of the validity table (vectors `failed` with that reason; words keep answering). The whole file must be valid, not only `jobs.embed`: a half-applied file is the hidden state the owner refused. Key presence and weights existence are not part of validity here; a weights path that does not exist is returned and search reports its own load failure. `SEARCH_EMBEDDING_MODEL`, when set, overrides `jobs.embed`'s weights (`origin: env`). `rerank_job(environ)` has the same contract for the `rerank` job: the job (`"protocol": "sentence-transformers"`, its `weights` and `origin`) or `{"refused": REASON}`, never raising; `model_not_configured` when there is no `rerank` job and no `SEARCH_RERANKER_MODEL` (search keeps the fused order and says so), the first reason of the validity table for an invalid file, and a weights path that does not exist returned as is (search reports its own load failure, keeps the fused order and says so); `SEARCH_RERANKER_MODEL` overrides `jobs.rerank`'s weights (`origin: env`). For a job on an HTTP provider, both calls return `{"provider", "protocol": "embeddings"|"rerank", "base_url", "model", "request": {…}|null, "locality": "local"|"cloud", "origin"}` (for a local runtime, `locality: "local"` joins the earlier shape); a cloud job is returned only when the layer is `synthetic`, or `owner` with the declared consent of the third amendment of 2026-12-02, and a rule to its provider (after `forwards_to`) with `text`, `transcripts` and `queries`, `sources = "all"` and its model (or no `models`) matches, which validity already ensures. `resolve_key(job, environ)` gives the search child the key of that job's provider as a `ResolvedKey`: a small standard-library class with `__slots__`, whose `__repr__` and `__str__` print `<key>` and whose value is read only by its explicit method `value()`; or `{"refused": REASON}`: `key_not_referenced` (the provider has no key reference: ~~a local provider~~ an unkeyed local provider *[fifth amendment of 2026-12-04]*, which is sent no `Authorization`), `key_missing`, `key_file_unsafe`, `model_not_configured` (the configuration loaded from `environ` no longer has that job on that provider and model), or the first reason of the validity table when that configuration has become invalid. It reads the reference by the rules of "Keys and weights", never raises, never logs, and keeps the key out of any returned job. A provider that `embed` or `rerank` uses on an HTTP protocol must reference its key by `file` or `keychain` (`key_reference_invalid` at its `key` path otherwise), so the search child resolves it with nothing from the server and no key ever enters a child's environment. The search child never logs or stores the answer of `resolve_key`, nor a job's `base_url` or `weights`. `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` beside a job on an HTTP provider refuse both calls `override_provider_mismatch`. In no-file mode neither call is refused by the chat-completions role variables, the consent variables or a missing key: only `SEARCH_EMBEDDING_MODEL` or `SEARCH_RERANKER_MODEL` (each in its own call) can configure the job, and a variable that only `serve` judges is not judged here. With a file, both calls judge the whole configuration of the file and the environment they are given, phase 4 included: a variable refused beside a file (`legacy_variable_with_file`, for example a consent or restricted-mode variable) or an override outside its form (`override_invalid`, `override_provider_unknown`) in `environ` refuses both calls with that reason, as it refuses `serve`. (The search child receives no `MEMORY_OS_*`, so in practice only its own override variables reach it.) The search child may receive `KOS_MODELS_CONFIG`; it keeps its three offline flags and receives no key from the server. Wiring search to these calls is a follow-up after both changes land.

### Named environments for the server's children

The server gives each step an environment built by one function from its own environment (`options.env ?? process.env`), never the whole of it:

| Step | Variables |
|---|---|
| base (every step) | `PATH`, `HOME`, `USER`, `LOGNAME`, `TMPDIR`, `LANG`, `LC_ALL`, `LC_CTYPE`, and every `UV_*` (uv's own settings) except names holding `PASSWORD` or `TOKEN` and `UV_PUBLISH_*`, each when set; `PYTHONDONTWRITEBYTECODE=1` |
| `uv sync --locked` | base, and `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY` (either case), `SSL_CERT_FILE`, `SSL_CERT_DIR` when set: no model key, no `MEMORY_OS_*`, no `KOS_MODELS_CONFIG` |
| `migrate` | base only |
| `config check` | base, `KOS_MODELS_CONFIG`, every `MEMORY_OS_*` that is set; no key (env references are listed, not checked: `--defer-env-keys`) |
| `serve` | base, `MEMORY_OS_DOOR_TOKEN`, `KOS_MODELS_CONFIG`, every `MEMORY_OS_*` that is set (the transition's overrides and the non-model settings), `HF_HUB_CACHE` when set, and exactly the names in the check's `env_names` |

**Amended 2026-12-04 by [DEC-082](../decisions/DEC-082-uv-settings-reach-only-the-sync-step-and-no-uv-run-reads-an-env-file.md):** `UV_*` leaves the base row and reaches only `uv sync --locked`, without `UV_ENV_FILE` and `UV_PROJECT_ENVIRONMENT`; `config check`, `migrate` and `serve` get none, and every `uv run` the server starts passes `--no-env-file`. Where this table or the quoted check command differs, the decision holds.

`env_names` holds the names of the file's `{ env = … }` references for providers that configured jobs use; in no-file mode, `OPENAI_API_KEY` when a role has an `https` endpoint. So an operator who still exports `OPENAI_API_KEY` with no file keeps today's behaviour, and with a file the key reaches `serve` only if the file references it. An install that needs a private package index's credentials in `uv sync` is not supported by this slice. Before each spawn the server logs `STEP_ENVIRONMENT step=<sync|config_check|migrate|serve> names=[…]`: the variable names, sorted, never a value.

### `memory-os config check [--config PATH] [--json] [--defer-env-keys]`

Loads exactly what `serve` would (the file of `--config`, else `KOS_MODELS_CONFIG`, plus the environment's overrides), sends nothing over the network, resolves no key value: an `env` key is `found` when the variable is set and not empty, a `file` key when the file passes the `key_file_unsafe` checks and holds the named variable not empty, a `keychain` key when `security find-generic-password -s … -a …` (without `-w`, same child limits) finds it; with `--defer-env-keys` an `env` key is `deferred`. *[2026-12-28]* A key that is `missing` or `unsafe` is no reason: it is shown with a `WAITING` line that names the provider, the place where the key is expected and the jobs that wait. Without a models file a missing key is still a reason (`key_missing`). Exit 0 when valid, 2 when not, with one reason per line. It prints:

- the file's name (not its directory), its `config_sha256` (SHA-256 of its bytes), the layer, and the overriding variables' names;
- one row per job: provider, protocol, model, locality, key source and presence (`found`, `missing`, `deferred` or none), `weights: found|missing` for a local runtime, the request parameters in words (for example "reasoning off; upstream order x, no fallbacks"), the egress that applies (`all`, `listed N`, `stays here` for local, `none`, `unrestricted` in no-file mode), origin; `same_as` jobs say so; a job that is off, not configured or will not run says "not run — REASON (explanation)", with the same reason as its start line `MODEL_JOB_NOT_CONFIGURED` (`off`, `model_not_configured`, `egress_not_allowed`, `speech_text_not_authorized`, `legacy_pair_mismatch`) and a short explanation in words;
- what leaves this Mac: one line per egress rule to a cloud provider, with the material, the layers, the models or "any model", `all` or the number of listed sources, and `recorded`; the transcript consents to local providers on a line of their own; or, when no configured job uses a cloud or undeclared provider, the sentence "Nothing leaves this Mac.";
- never a key, a key file's path, a Keychain service or account, a weights path or a base URL.

`--json` prints one object, the shape the later Models panel reads:

```
{ "version": 1, "valid": bool, "origin": "file|env|built_in", "config_sha256": "<64 hex>"|null,
  "layer": "synthetic|owner|customer"|null,
  "jobs": [ { "job", "state": "configured|off|not_configured", "provider"|null, "model"|null, "protocol"|null,
              "locality": "local|cloud|undeclared"|null, "key_source": "env|file|keychain|none"|null,
              "key": "found|missing|deferred|none"|null, "weights": "found|missing"|null,
              "request": {…}|null, "request_sha256": "<64 hex>"|null,
              "egress": "all|listed|local|none|unrestricted"|null, "listed": int|null,
              "same_as": "enrich_text"|null, "reason": "<code>"|null, "origin": "file|env|built_in" } ],
  "leaves": [ { "to", "material": [...], "layers": [...], "models": [...]|null, "sources": "all|listed",
                "listed": int|null, "recorded"|null } ],
  "consents": [ { "to", "layers": [...], "models": [...]|null, "sources": "all|listed", "listed": int|null, "recorded"|null } ],
  "nothing_leaves": bool, "env_overrides": [variable names], "env_names": [names], "models": [names],
  "models_configured": bool,
  "errors": [ { "reason", "path"|null, "variable"|null, "line"|null } ] }
```

`leaves` has one entry per rule to a cloud provider (a search rule's entry names `queries`, `text` and `transcripts`); `consents` one per transcript rule to a local provider. A job's `protocol` is the protocol it uses on its provider. A job's `reason` is the code its `MODEL_JOB_NOT_CONFIGURED` line gives when it is off, not configured or will not run, and `null` for a configured job that runs. `env_names` holds the `{ env }` names of the pipeline's jobs (search's providers cannot use one); `models` holds every configured job's model, search's included, because `serve`'s start lines name them.

### The log

At the start of `serve` (in `door.start()`, after `STORE_OPENED`) and of `config check` (on stderr; stdout holds only its answer):

- `MODEL_CONFIG_LOADED` (8): `origin`, `config_sha256` (`-` without a file), `config_version` (with a file), `layer` (`-` without a file), `jobs` (configured jobs), `cloud_jobs`, `env_overrides` (the number of jobs an override changed; the JSON lists the variables).
- `MODEL_JOB_CONFIGURED` (8), `serve` only, one per configured job: `job`, `provider`, `model` (`-` for a local runtime), `locality`, `key_source`, `egress`, `same_as` (`enrich_text` or `-`), `request_params` (the number of top-level request keys, 0 when none), `request_sha256` (SHA-256 of the request table as canonical JSON: keys sorted, no spaces, UTF-8; `-` when none), `origin`.
- `MODEL_JOB_NOT_CONFIGURED` (8), `serve` only, one per job that is off or not configured: `job`, `reason` (`model_not_configured`, `off`, `egress_not_allowed` for a `same_as` job no rule can match, `speech_text_not_authorized` for a `summarize_speech` no transcript rule can match, `legacy_pair_mismatch`).
- `MODEL_CONFIG_REFUSED` (10), once per reason, before `START_REFUSED reason=invalid_model_config` (serve, exit 6) or exit 2 (check): `reason`, and `config_path`, `variable` or `line` where the table gives one.
- `MODEL_ROLE_CONFIGURED` stays as today during the transition.

During work, `MODEL_JOB_NOT_RUN` (9): `job`, `reason`, `sha256` (the item's raw digest), `units`, with the operation identifiers the item's other events carry.

- `read_pages`: once per conversion and reason, counting every unit (page or picture) that the page job was due to read and did not, for whatever reason the reader records (`model_not_configured`, `egress_not_allowed`, `model_unreachable`, `model_timeout`, `model_budget`, `page_call_limit`, `model_output_limit`, `render_failed`, `invalid_page_answer`, `model_refused`, `model_answer_invalid`, `invalid_language`, `visual_unit_not_authorized` with no file, and any later one). The per-page events stay as they are.
- `enrich_text`, `summarize_speech`, `direct_summary`: for `model_not_configured`, `egress_not_allowed` and `speech_text_not_authorized`, `units=1`. A call that fails (`model_unreachable`, `model_timeout`) keeps its existing failure event and stage reason and is not repeated.
- `recognize_speech` not configured keeps its stage reason `media_not_configured` and adds this event with that reason.

Never logged anywhere: a key, a key file's path, a Keychain service or account, a weights path, a base URL. Every new field is added in the same change to the relay's set of its form, as a plain list the search branch's `pipelineFields` can carry: `job`, `provider`, `locality`, `key_source`, `egress`, `layer`, `same_as` to `codes`; `config_sha256`, `request_sha256` to `digests`; `config_version`, `jobs`, `cloud_jobs`, `env_overrides`, `request_params`, `line` to `counters` (`units` and `reason` are there); `config_path` (`[a-z?][a-z0-9_.?\[\]]{0,99}`) and `variable` (`[A-Za-z_][A-Za-z0-9_]{0,63}`) as forms of their own; `file`, `env` and `built_in` to the closed value set of `origin`, not `origin` to the open `codes`. The same keys and reasons enter `tests/fixtures/host_vocabulary.json` and the server's vocabulary test.

### Recorded in the processing state

- An item-level job not run ends the description stage with its reason, which `GET /v1/notes/{sha256}`, the "Processing" column (`ready_base`, "Not enriched") and MCP `processing` already show: `model_not_configured`, `egress_not_allowed`, `speech_text_not_authorized`, `model_unreachable`, `model_timeout`. The column shows a code it has no words for as the code itself ("Not enriched: egress_not_allowed."); words for it come with the Models panel.
- `read_pages` not run on some units: the convert stage of the pipeline's `GET /v1/notes/{sha256}` gains `jobs_not_run: [{ "job", "reason", "units" }]`, one entry per reason, stored durably with the stage (a schema change goes through the existing migration with its `MIGRATION_*` events) and absent when every unit was read. The server's view ignores the field; the column and MCP keep SPEC-050's mapping in this slice, so a PDF with unread pages still reads "Ready" there until the Models panel (the owner is told).
- Start refused for the configuration: the pipeline is `down` with reason `invalid_model_config`; the app keeps serving files, folders and the Lake, its "Processing" column shows "Pipeline not running" with the reason in the hover, and MCP `processing` answers `unavailable` / `pipeline_down`.

### Documents

`docs/deployment.md` drops `--env-file` and the model variables from the plist in favour of `models.toml` with Keychain or file references: a Keychain item created so that `/usr/bin/security` may read it without a prompt (on a Mac with a logged-in user), a mode-600 file on a Mac that runs without one; its "start empty" recipe keeps `<DATA_DIR>/models.toml`; its start-check section names the new lines, `invalid_model_config` (no longer `child_exited`) and `model_config_check_failed`. The module's `AGENTS.md` ("Read visual pages and enrich the header", "Read watched speech", the direct summary), `docs/development.md` and the module's map describe the file, the command, the request parameters and the overrides. `scenarios/service_env.py` `clean_environment` also strips `KOS_MODELS_CONFIG` and `OPENROUTER_API_KEY`.

## Acceptance criteria

The stand: a Knowledge OS server with the bundled pipeline and its web app, on the stand's own ports, its own `DATA_DIR` holding the `models.toml` of each criterion, started from a launch entry kept outside the repository; invented files only; a real browser for the app. A real cloud call uses OpenAI `gpt-6.1-terra` or `gpt-6-luna` with the key referenced as `{ env = "OPENAI_API_KEY" }` or as `{ file, var }` on a mode-600 file. A key for another cloud provider may be referenced for `config check`; no criterion calls a provider other than OpenAI and the stubs.

The **recording stub** is `scenarios/recording_provider_stub.py` (in scope): a loopback Chat Completions server that answers 503 or, when started with a recording of `scenarios/replay_provider.py`, replays it, and appends per request one JSON line: the path, the model, the sorted top-level keys of the body, the canonical JSON of each body key outside `model`, `messages` and `response_format`, and the SHA-256 of the `Authorization` header value (or `none`), never the value or the messages. Stub keys are invented strings. The Verifier reads the server's log and `<DATA_DIR>/mdfy-pipeline/door.sqlite3` itself, read-only. "No key in the log" is checked without printing the key: the real key is read from its source into a shell variable and `grep -cF` prints only the count of log lines holding it, which must be 0; the stub keys, the key file's path, the Keychain account, the weights path and every `base_url` are searched for literally. No step prints an environment value.

### AC-1 · A stand configured by the file enriches an invented document with a real cloud model, and the start log names each job without a key, a path or an address

- **Verified by:** a `models.toml` with `layer = "synthetic"`, provider `openai` (`https://api.openai.com/v1`, `cloud`, key by reference), `jobs.enrich_text.use = ["openai:gpt-6.1-terra"]`, an egress rule to `openai` for `synthetic` `text` `all`; no `MEMORY_OS_*` model variable in the launch environment; place an invented Markdown file of a few paragraphs in a watched folder; watch the "Processing" column in the browser.
- **Passes when:** the row reaches "Ready"; the note has a Brief and Contents and `enriched_by: gpt-6.1-terra`; the store's row for its digest has `describe = done` and `describe_model = gpt-6.1-terra`; the log has `MODEL_CONFIG_LOADED origin=file` with a 64-hex `config_sha256` equal to `shasum -a 256 models.toml`, `layer=synthetic`, and `MODEL_JOB_CONFIGURED job=enrich_text provider=openai model=gpt-6.1-terra locality=cloud key_source=<env|file|keychain> egress=all same_as=- request_params=0 request_sha256=- origin=file`; `MODEL_JOB_NOT_CONFIGURED` for each other job; no dropped-line report names these blocks; the log holds no key, key path, Keychain account or base URL.
- **Trace:** `CONFIG_CHECK_STARTED`, `CONFIG_CHECKED`, `MODEL_CONFIG_LOADED` (from the check and from `serve`), `MODEL_JOB_CONFIGURED`, `MODEL_JOB_NOT_CONFIGURED`, `MODEL_ROLE_CONFIGURED role=text`, then the item's description events.

### AC-2 · `config check` tells, in words and in JSON, which model does each job and what leaves this Mac, on the synthetic, owner and customer layers

- **Verified by:** `uv run --locked memory-os config check --config F` and the same with `--json`, on three invented files: (a) synthetic with `read_pages` and `enrich_text` on `openai`, `recognize_speech` on a local `whisper-cpp` provider whose weights exist, rules for `pages` and `text`, and a provider `openrouter` (`https://openrouter.ai/api/v1`, `cloud`, `protocol = ["chat-completions", "embeddings", "rerank"]`, key `{ file = <an invented mode-600 file>, var = "OPENROUTER_API_KEY" }`) with `embed` on `openrouter:qwen/qwen3-embedding-8b` (`request = { dimensions = 1024 }`), `rerank` on `openrouter:qwen/qwen3-reranker-8b` and a rule to `openrouter` for `text`, `transcripts` and `queries`, `synthetic`, `all`; (b) owner with `enrich_text` on `openai` and one rule with `models = ["gpt-6.1-terra"]`, `sources = "listed"` of one invented digest and `recorded`; (c) customer with only a `local` chat-completions provider on `127.0.0.1`, a local Whisper, a local embedder whose weights path does not exist, and no rule.
- **Passes when:** each exits 0; the words and the JSON agree; (a) lists the cloud jobs with `key: found`, `embed` and `rerank` with their protocols, models and (for `embed`) `dimensions`, the Whisper job `stays here` with `weights: found`, and one "leaves" entry per rule, the search rule's saying `queries`, `text` and `transcripts` of the synthetic layer go to `openrouter`; (b) shows `egress: listed`, `listed: 1`, the model and the `recorded` text; (c) says "Nothing leaves this Mac.", `nothing_leaves: true`, `leaves: []`, and the embedder `weights: missing`; no output holds a base URL, key path, Keychain account or weights path; `models` and `models_configured` match the jobs; the same file (a) with its key variable unset gives `key: missing`, reason `key_missing` and exit 2, and with `--defer-env-keys` gives `deferred` and exit 0.
- **Trace:** `MODEL_CONFIG_LOADED` on stderr; stdout holds only the answer.

### AC-3 · A file that would expose a key or that others can change, or a key that cannot be obtained, refuses the start with a named reason, and the app stays up without the pipeline

- **Verified by:** restart the stand with each in turn: a `key = "sk-invented"` string; `models.toml` made group- or world-writable (`chmod 666`); a `{ file, var }` key whose file is mode 644; a provider key `{ env = "STUB_KEY_A" }` with `STUB_KEY_A` not set in the server's environment. Open the app in the browser and call MCP `processing` for a watched file. Separately, run a standalone `memory-os serve` on an empty instance with the last file and no `STUB_KEY_A`.
- **Passes when:** for the first three, the log has `MODEL_CONFIG_REFUSED` with `key_literal_refused`, `config_file_unsafe` or `key_file_unsafe` respectively (with its `config_path` where the table gives one), then `STARTUP_FAILED reason=invalid_model_config`, and no `MIGRATE` or `SPAWN` for that start; for the fourth, the server's own `MODEL_CONFIG_REFUSED reason=key_missing variable=STUB_KEY_A`, `STARTUP_FAILED reason=invalid_model_config` and no `SPAWN`; the literal value does not appear in the log; the app's pages load, the "Processing" column shows "Pipeline not running" with `invalid_model_config` in the hover, MCP `processing` answers `unavailable` with `why: pipeline_down`; after each file is fixed, the first start that begins after the fix reaches `READY_VALIDATED` with no server restart. The standalone `serve` logs `MODEL_CONFIG_REFUSED reason=key_missing` and `START_REFUSED reason=invalid_model_config` and exits 6.
- **Trace:** `CONFIG_CHECK_EXIT` with exit 2 (the first three), `MODEL_CONFIG_REFUSED`, `STARTUP_FAILED`, `CHILD_RESTART_SCHEDULED`.

### AC-4 · A file that does not parse, breaks locality, consent or the customer rule refuses the start with a named reason

- **Verified by:** `config check --json` and a restart of the stand on each: TOML that does not parse; a provider named `Open-AI`; a provider without `locality`; a `local` provider at `https://api.openai.com/v1`; `use = ["mac_llm:m", "openai:gpt-6.1-terra"]` with `mac_llm` local and `openai` cloud; `use` of two local providers; `layer = "customer"` with `enrich_text` on `openai` and a rule; `layer = "customer"` with a cloud provider declared and no job on it; a rule to `openai` whose `layers` names `customer` on an owner instance; an owner rule without `models`; a rule to a local provider whose material is `text`; `direct_summary` configured with no `enrich_text`; a job on a cloud provider with no rule; a file with two of these faults.
- **Passes when:** the reasons are, in order, `config_unparsable` (with `line`), `provider_name_invalid` (`config_path=providers.?`), `field_missing`, `local_provider_not_loopback`, `fallback_crosses_locality`, `fallback_not_built`, `customer_layer_cloud` (three times), `field_missing` (`egress[0].models`), `egress_rule_invalid`, `direct_summary_needs_text_job`, `job_without_egress`, each with its `config_path`; the two-fault file reports both, in the order of the validity table; each start ends as in AC-3; every `MODEL_CONFIG_REFUSED` line reaches the server log (no dropped-line report names it).
- **Trace:** as AC-3.

### AC-5 · With no file, today's variables give today's behaviour, and the start log describes it

- **Verified by:** a stand whose `DATA_DIR` has no `models.toml`, with today's variables (`MEMORY_OS_TEXT_MODEL=gpt-6.1-terra`, `MEMORY_OS_TEXT_ENDPOINT=https://api.openai.com/v1`, `OPENAI_API_KEY` exported in the launch environment); the invented Markdown of AC-1; then the same stand with `MEMORY_OS_TEXT_MODEL=gpt-6-luna` and `MEMORY_OS_DIRECT_TERRA_SUMMARY=1`; then with no model variable at all.
- **Passes when:** the first reaches "Ready" with `enriched_by: gpt-6.1-terra`, `MODEL_JOB_CONFIGURED job=enrich_text provider=legacy_text locality=undeclared key_source=env egress=unrestricted origin=env` and `MODEL_CONFIG_LOADED origin=env config_sha256=-`; the second logs `MODEL_JOB_NOT_CONFIGURED job=direct_summary reason=legacy_pair_mismatch` and enriches by the standard route; the third logs `origin=built_in`, `MODEL_JOB_NOT_CONFIGURED` for every job, and the row ends "Not enriched" ("No text model is set"); `MODEL_ROLE_CONFIGURED` appears as before in the first two; the module's existing regressions pass.
- **Trace:** as named.

### AC-6 · An override is logged as coming from the environment and cannot widen what leaves

- **Verified by:** a synthetic file as AC-1 (its rule without `models`) plus a second cloud provider `other_cloud` (`https://example.invalid/v1`) with no rule; set in turn `MEMORY_OS_TEXT_MODEL`/`_ENDPOINT` to `gpt-6-luna` at `https://api.openai.com/v1`; to a model at `https://example.invalid/v1`; to a model at `https://unknown.invalid/v1`. Then an owner file whose rule to `openai` lists `models = ["gpt-6.1-terra"]`, with the override to `gpt-6-luna`. Then the synthetic file with `MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, then `MEMORY_OS_SPEECH_TEXT_AUTO=1`.
- **Passes when:** the first starts with `MODEL_JOB_CONFIGURED job=enrich_text provider=openai model=gpt-6-luna origin=env`, `env_overrides=1`, `config check` names both variables, and the invented Markdown is enriched by `gpt-6-luna`; the second refuses `job_without_egress`; the third `override_provider_unknown`; the owner file `job_without_egress`; the last two `legacy_variable_with_file` with `variable=` naming each; no request reaches any provider from a refused start.
- **Trace:** `MODEL_CONFIG_REFUSED` with `variable` or `config_path`.

### AC-7 · Each provider's key goes only to its own provider, and ~~a local provider receives none~~ an unkeyed local provider receives none, a keyed one on loopback its own *[fifth amendment of 2026-12-04]*

- **Verified by:** two recording stubs on loopback ports A and B; providers `stub_a` (`http://127.0.0.1:A/v1`, `cloud`, `forwards_to = "upstream_a"`, key `{ env = "STUB_KEY_A" }`), `stub_b` (`http://127.0.0.1:B/v1`, `cloud`, `forwards_to = "upstream_b"`, key `{ file = <a mode-600 file of the stand>, var = "STUB_KEY_B" }`), `upstream_a` and `upstream_b` (`https://…invalid/v1`, `cloud`, no job), egress rules for `pages` to `upstream_a` and `text` to `upstream_b`, `read_pages` on `stub_a`, `enrich_text` on `stub_b`; then `enrich_text` moved to a `local` provider on stub B's port (with no key *[fifth amendment of 2026-12-04]*). Place an invented DOCX with one picture and two paragraphs. (d) *[fifth amendment of 2026-12-04]* Then that `local` provider given `key = { file = <a second mode-600 file of the stand>, var = "LOCAL_STUB_KEY" }` (an invented value), reprocess the DOCX's description; then give it stub B's own reference (`STUB_KEY_B`'s file and variable) and restart.
- **Passes when:** stub A recorded only picture requests, each with the SHA-256 of `Bearer <STUB_KEY_A>`; stub B only text requests, each with the SHA-256 of `Bearer <STUB_KEY_B>`; neither ever saw the other's digest; after the change stub B's requests carry `none`; `serve`'s `STEP_ENVIRONMENT` names `STUB_KEY_A` and not `STUB_KEY_B`; neither key appears in the log or the store. (d) stub B's requests carry the SHA-256 of `Bearer <LOCAL_STUB_KEY>` and stub A's carry no such digest; `config check` shows the job `stays here` with `key from file: found` and no path, variable name or value; the shared reference refuses the start `key_on_local_provider` with `config_path=providers.<local>.key`, and no request reaches either stub from that start.
- **Trace:** `MODEL_JOB_CONFIGURED job=read_pages provider=stub_a key_source=env`, `job=enrich_text provider=stub_b key_source=file`, then `key_source=none locality=local`; (d) `key_source=file locality=local egress=local`, then `MODEL_CONFIG_REFUSED reason=key_on_local_provider`.

### AC-8 · The install steps receive no key and no model setting; `serve` receives only what it needs

- **Verified by:** the AC-1 stand started with `OPENAI_API_KEY`, `STUB_KEY_A` and an invented `UNRELATED_SECRET` exported in the server's environment and the file referencing `{ env = "OPENAI_API_KEY" }`; read the `STEP_ENVIRONMENT` lines of one start; then, for the `worker_pid` of `READY_VALIDATED` and its launcher, count names only: `ps eww -o command= -p "$PID" | tr ' ' '\n' | grep -c '^NAME='` for each name, never printing a line.
- **Passes when:** `sync` and `migrate` name no `OPENAI_API_KEY`, `STUB_KEY_A`, `UNRELATED_SECRET`, `KOS_MODELS_CONFIG` or `MEMORY_OS_*`; `config_check` names `KOS_MODELS_CONFIG` and no key; `serve` names `OPENAI_API_KEY`, `KOS_MODELS_CONFIG` and `MEMORY_OS_DOOR_TOKEN`, and neither `STUB_KEY_A` nor `UNRELATED_SECRET`; the counts on the two processes agree with that line (1 for each name it holds, 0 for the others); with the file switched to a Keychain or file reference, `serve` names no `OPENAI_API_KEY` either.
- **Trace:** four `STEP_ENVIRONMENT` lines per start, names only.

### AC-9 · A job not run because its model is not configured or egress refuses it is logged with job, reason and item, and recorded

- **Verified by:** (a) a synthetic file with `enrich_text` on `openai` and no `read_pages`: place an invented PDF whose pages 1 and 3 are scans (text only in pixels) and page 2 is text. (b) An owner file whose only rule is `listed` with another digest: place an invented Markdown. (c) A file with `read_pages` on `openai` and a `pages` rule listing the PDF's digest with `pages = [1]`: reprocess the PDF with `"step": "full"`; then place a second PDF of the same layout and different bytes.
- **Passes when:** (a) the log has `MODEL_JOB_NOT_RUN job=read_pages reason=model_not_configured sha256=<its digest> units=2`, and a read-only query of the store shows its convert stage's `jobs_not_run` with that job, reason and units; (b) the Markdown ends "Not enriched" with `egress_not_allowed` in the hover and in MCP `processing`'s `why`, the log has `MODEL_JOB_NOT_RUN job=enrich_text reason=egress_not_allowed`, the store has `describe = skipped`, `describe_reason = egress_not_allowed` and one attempt, and no description request was made; (c) page 1 of the listed PDF is read and page 3 is counted `egress_not_allowed` (units 1) in the event and the store, while both visual pages of the second PDF are `egress_not_allowed` (units 2). The module's HTTP test shows `jobs_not_run` on `GET /v1/notes/{sha256}`.
- **Trace:** `MODEL_JOB_NOT_RUN`, `DESCRIPTION_SKIPPED`, `PAGE_FINISHED` per visual page as before.

### AC-10 · A local model that cannot be reached shows its reason, and nothing goes to the cloud in its place

- **Verified by:** a customer file whose `enrich_text` uses a `local` chat-completions provider on a loopback port where nothing listens (a cloud provider is impossible there, AC-4); place an invented Markdown; then start the recording stub on that port replaying a recording (made with `scenarios/replay_provider.py`) of the same invented Markdown and model name, and reprocess the item.
- **Passes when:** the row ends "Not enriched" with the reason `model_unreachable` ("the model couldn't be reached") and the store's `describe_reason` agrees; the log has the description's failure event with `model_unreachable` and the transport error class, and no request to any other address; after the stub starts, the reprocessed item is described.
- **Trace:** the existing description failure event, `SECTION_MODEL_RETRY` as today.

### AC-11 · The direct summary runs on a configured model other than Terra, and the note and its Contents show it

- **Verified by:** a file with `enrich_text` on `openai:gpt-6.1-terra` and `direct_summary.use = ["openai:gpt-6-luna"]` with a `text` rule; place an invented Markdown with headings, under 160,000 characters; open its Note panel in the browser; then the same with `direct_summary.use = []`.
- **Passes when:** the first note has `summary_method: direct_v1` and `enriched_by: gpt-6-luna`, the store's `describe_model` is `gpt-6-luna`, the log has the direct route's events (`DIRECT_SUMMARY_VALIDATED`), and the Note panel shows its Contents with working links to the headings; the second takes the standard route; a note written earlier with `direct_terra_v1` still shows its Contents in the panel.
- **Trace:** `MODEL_JOB_CONFIGURED job=direct_summary`, `DIRECT_SUMMARY_VALIDATED`.

### AC-12 · A transcript reaches a model, cloud or local, only by a rule that names transcripts, and the speech summary follows the text job

- **Verified by:** (a) a synthetic file with `enrich_text` on `openai:gpt-6-luna`, no `summarize_speech` section, a local Whisper provider (the pinned weights), and a rule for `text` only; place an invented short recording; then add a rule for `transcripts` with `sources = "listed"` naming the recording's digest and reprocess its description (`"step": "describe"`). (b) A customer file with `enrich_text` on a `local` provider at the recording stub's port and no transcript rule; place another invented recording; then add a rule to that local provider with `material = ["transcripts"]`, `layers = ["customer"]`, `sources = "listed"` of its digest, restart and reprocess its description.
- **Passes when:** (a) first ends with the transcript only, reason `speech_text_not_authorized`, `MODEL_JOB_NOT_CONFIGURED job=summarize_speech reason=speech_text_not_authorized` at start and `MODEL_JOB_NOT_RUN job=summarize_speech reason=speech_text_not_authorized` for the item; then its Brief comes from `gpt-6-luna`, with `MODEL_JOB_CONFIGURED job=summarize_speech same_as=enrich_text origin=file`; (b) first ends `speech_text_not_authorized` and the stub recorded no request for that recording; after the rule the start is not refused (no `customer_layer_cloud`), `config check` lists it under `consents` and says "Nothing leaves this Mac.", and the stub recorded the transcript request; no `MEMORY_OS_SPEECH_TEXT_*` variable was set.
- **Trace:** as named, and the speech guide's events as today.

### AC-13 · Search gets the embed and rerank jobs, local or on the synthetic layer's cloud provider (or the owner's, with his declared consent: third amendment of 2026-12-02), from two calls that never raise

- **Verified by:** `scenarios/embed_job_probe.py` (in scope), which loads `src/memory_os/model_config.py` by path in a Python started with `-I` and nothing of the package on its path, and calls `embed_job` and then `rerank_job` for: a file with a local `sentence-transformers` provider and `embed`; the same with `SEARCH_EMBEDDING_MODEL` set; the first file with a `rerank` job added on a local `sentence-transformers` provider; that file with `SEARCH_RERANKER_MODEL` set; the first file with a `rerank` job on a `sentence-transformers` provider declared `cloud`; the first file with a weights path that does not exist; the file with a local `rerank` whose weights path does not exist; a file without `embed`; a file made invalid by an unrelated `key = "literal"`; a file with an unknown key before that literal; an unsafe file; no file; no file with an invalid `MEMORY_OS_TEXT_MODEL` pair and no `OPENAI_API_KEY`; the `openrouter` file of AC-2 (a); that file with `layer = "owner"` (its rules given `owner`, `models` and `recorded`); that owner-layer file with its search rule naming only `synthetic` (third amendment of 2026-12-02); that file with its search rule `sources = "listed"`; that file with `transcripts` left out of its search rule; that file with `SEARCH_EMBEDDING_MODEL` set; that file with `rerank.request = { top_n = 5 }`. For the `openrouter` file it also calls `resolve_key` on each returned job, and once more after the file has been made invalid. It also runs that file with the key as `{ env = "OPENROUTER_API_KEY" }`. It prints, per case and call, the answer with `weights` replaced by whether it is set, and for `resolve_key` only `key: present` or the refusal, never a value.
- **Passes when:** `embed_job` answers the job with `origin: file`; with `origin: env`; the job with `origin: file` for the two files with a local `rerank`, `refused: job_must_be_local` for the file with a cloud `rerank` (the whole file is invalid); the job (weights set) for the first file with missing weights; the job with `origin: file` for the local `rerank` file with missing weights; `refused: model_not_configured`; `refused: key_literal_refused`; `refused: unknown_key` (the first in the table's order); `refused: config_file_unsafe`; `refused: model_not_configured` (no file); `refused: model_not_configured` (no file, invalid chat pair). `rerank_job` answers in the same way for its job: the job with `origin: file` and with `origin: env` in the two rerank cases, `refused: job_must_be_local` for the cloud one, the job (weights set) for the local `rerank` file with missing weights, `refused: model_not_configured` where the file has no `rerank` job, and the same refusals as `embed_job` for the invalid, unsafe and no-file cases. For the `openrouter` file both calls return the HTTP shape (`base_url`, the model, `locality: cloud`, `origin: file`, `request: {"dimensions": 1024}` for `embed` and `null` for `rerank`) and `resolve_key` gives `key: present` for both, its answer printing `<key>` when passed to `repr` and `str`; that file with the OpenRouter key as `{ env = "OPENROUTER_API_KEY" }` gives `refused: key_reference_invalid`; the owner-layer file gives both jobs in the HTTP shape (third amendment of 2026-12-02) and its variant whose search rule names only `synthetic` gives `refused: job_layer_not_allowed`, the listed rule and the rule without `transcripts` `refused: search_rule_invalid`, the override `refused: override_provider_mismatch`, `top_n` `refused: request_param_reserved`, to both calls. No case raises; the module imports nothing outside the standard library. `resolve_key` on the file made invalid gives that file's first reason. Behaviour when the cloud provider is unreachable is search's and is accepted with search's wiring.
- **Trace:** none (a library call; it logs nothing).

### AC-14 · The checked-in example holds no secret and is valid apart from its placeholder keys

- **Verified by:** read `docs/models.example.toml`; copy it to a temporary directory and run `config check --config` and `--json` on the copy; grep it with the repository's rules on names and paths.
- **Passes when:** it has every section of the file, request parameters included, with comments; its `layer` is `synthetic`; `[jobs.embed]` and `[jobs.rerank]` use an OpenRouter provider declaring `chat-completions`, `embeddings` and `rerank` with `{ file = "/Users/USER/...", var = "OPENROUTER_API_KEY" }` and a search rule (`text`, `transcripts`, `queries`, `all`), and the local `sentence-transformers` alternative is shown in comments; its paths are `/Users/USER/...` placeholders and its only hosts are public provider API addresses; it holds no key value; `config check` reports only `key_missing` as errors, and `weights: missing` for its local runtimes; the repository rule's search finds no machine name, user name or real path.
- **Trace:** none.

### AC-15 · A job's request parameters reach every request of that job and no other, and an unknown or reserved parameter refuses the start

- **Verified by:** two recording stubs as in AC-7; `read_pages` on `stub_a` with no `request`; `enrich_text` on `stub_b` with `request = { reasoning = { enabled = false }, provider = { order = ["x"], allow_fallbacks = false } }`; place the invented DOCX of AC-7. Then restart with `request = { temperature = 0 }`, then `request = { model = "m" }`, then `request = { reasoning = { effort = "max" } }`.
- **Passes when:** every request stub B recorded has the top-level keys `messages`, `model`, `provider`, `reasoning`, `response_format`, exactly, with `reasoning` equal to `{"enabled":false}` and `provider` to `{"allow_fallbacks":false,"order":["x"]}`; every request stub A recorded has only `messages`, `model`, `response_format`; the log has `MODEL_JOB_CONFIGURED job=enrich_text request_params=2 request_sha256=<the SHA-256 of {"provider":{"allow_fallbacks":false,"order":["x"]},"reasoning":{"enabled":false}}>` and `job=read_pages request_params=0 request_sha256=-`; `config check` shows the parameters in words and JSON; the three later starts are refused `request_param_unknown`, `request_param_reserved` and `request_param_invalid` with `config_path=jobs.enrich_text.request.temperature` (and the matching paths).
- **Trace:** `MODEL_JOB_CONFIGURED`, `MODEL_CONFIG_REFUSED`.

## Scope of change

May change (pipeline): new `src/memory_os/model_config.py`; `model_roles.py` (roles from the effective configuration, per-provider keys, request parameters merged in `Role.ask`, per-job egress and transcript consent replacing the restricted mode with a file), `direct_summary.py`, `door_steps.py`, `section_models.py`, `door.py` (start lines), `cli.py` (`config check`; `serve` loads through the module; exit status 6), `pptx_reader.py`, `sheet_reader.py`, `visual_input.py`, `converters/pdf_text.py`, `converters/docx.py`, `converters/local_document.py`, `image_reader.py` (where page reading counts units not run), `door_store.py` (the stored `jobs_not_run`, with a migration), `speech/recognizer.py`, `speech/runtime.py`, `speech/guide.py` (job and consent for speech), `scenarios/service_env.py`, new `scenarios/recording_provider_stub.py` and `scenarios/embed_job_probe.py` (both search calls), `tests/fixtures/host_vocabulary.json`, tests. `model_roles.py`, `door_steps.py` and `door.py` are shared with the formats and app sessions: they are reserved before the build.

May change (server): `apps/server/src/PipelineProcess.ts` in separable hunks described by intent so that the search branch can carry them into its `ChildKind.environment` and `pipelineFields`: (1) `environment()` (`:462`) calls one pure function, in a new file `apps/server/src/PipelineEnvironment.ts`, that builds a step's named environment and logs `STEP_ENVIRONMENT`; (2) the new relay keys and values as a plain list added to the existing sets; (3) the `config check` step between sync and migrate (a `check` command and limit in `Launch`), its stdout bounded and decoded by a new `apps/server/src/ModelConfigCheck.ts`, its stderr relayed, its `models` given to `serve`'s relay, the `env_names` presence check before spawning `serve`; (4) `serve`'s exit 6 mapped to `invalid_model_config`. `Pipeline.ts` stops reading the four variables; `PipelineQueue.ts` takes the document limit after the check. Tests: `PipelineProcess.test.ts`, `Pipeline.test.ts`, `PipelineQueue.test.ts`, `PipelineVocabulary.test.ts`.

May change (web), the only change there: `apps/web/src/noteContents.ts` and `noteContents.test.ts`, so that the Note panel builds Contents for `summary_method` `direct_terra_v1` and `direct_v1`. The app's author gets the notice the product session sends.

Docs: `docs/deployment.md`, `docs/development.md`, `docs/models.example.toml`, the module's `AGENTS.md`, map and state.

Must not change: the ready line and contract of `serve`; the transport child's empty environment and stdin request; the body keys the pipeline sets itself; Whisper's pinned weight identity; SPEC-058's prompt; SPEC-050's state mapping and the rest of the web app; the `PipelineView` and MCP shapes; the behaviour of every route with no file and today's variables.

Out of scope, named for later: the read-only Models panel in the web app (from `config check --json`, through the pipeline, after this core is accepted); words for the new reason codes and a column state for pages not read; fallback at call time (lists of more than one entry, same locality, on `model_unreachable` or `model_timeout` only); relaxing transcript consent for the customer's local model (an owner decision); wiring search to `embed_job`, `rerank_job` and `resolve_key` (after the search specification and this both land; that specification gets one sentence: `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` override `jobs.embed` and `jobs.rerank`, and the child may receive `KOS_MODELS_CONFIG`); private package-index credentials for `uv sync`; control of MCP clients, through which note text reaches whatever agent connects; retiring the variables after the customer's first install; launch entries and stand files (kept outside the repository).

## Open questions

- [non-blocking] Between the check step and `serve` the file may change; `serve` then logs another `config_sha256` and its model names may be dropped by the relay (counted in the dropped-line report). Accepted for this slice; a ready-line digest can close it later.
- [non-blocking] A Keychain item that needs an access prompt ends `key_missing` after 5 s at every start until the item allows `/usr/bin/security`; `docs/deployment.md` creates it that way and recommends a file reference on a Mac that runs without a logged-in user.
- [non-blocking, from the reading] With no file, a configuration refusal now exits 6 and shows as `invalid_model_config` instead of today's exit 2 and `child_exited`: an accepted change of no-file behaviour, the only one.
- [non-blocking, from the reading] The closed table of reasons also holds `key_missing` and `key_file_unsafe` (phase of key resolution); the list of exit statuses in use includes 1.
- [non-blocking, from the reading] `request_sha256` is the SHA-256 of the UTF-8 bytes of `json.dumps(request, sort_keys=True, separators=(",", ":"), ensure_ascii=False)`; floats are not allowed in `request` values.
- [non-blocking, from the reading] A parameter the provider rejects shows as `model_refused` on every call of that job; `config check` cannot know it. Reasoning returned with `exclude = false` counts against the 512 KiB reply limit.
- [non-blocking, from the reading] AC-3's standalone `serve` is a process started outside a launch entry, on the stand's data copy, and stopped after the check.
- [later] OpenRouter's privacy routing keys (`data_collection`, `zdr`) may join the closed set of `provider` keys.
- [non-blocking] 2026-11-30: amended for the local reranker (`rerank` job, `SEARCH_RERANKER_MODEL`, `rerank_job`, AC-13 and AC-14 extended) on the owner's approval of that day; status kept `ready`, the amendment adds a job without changing the built behaviour of the others. The override's final name comes from the search session. Changing built code, the amendment was read once more on 2026-11-30 (the "Rerank amendment" reading: no blocking finding, five non-blocking fixes applied), which keeps `ready`; the later rename of `SEARCH_RERANKER_MODEL` changes code too and is recorded in the task's work log when it comes.
- [non-blocking] 2026-11-30: second amendment for search on the synthetic layer's cloud provider (owner's decision of that day). It changes built code and validity, so it needs a reading of what changed before the build continues; the search session confirmed the job shape, `top_n`, `dimensions` and that the child trusts a returned job.
- [non-blocking] 2026-11-30: the second amendment was read once (the "Cloud search amendment" reading: one blocking finding, answered: a search rule names `text`, `transcripts` and `queries` with `sources = "all"`; seven non-blocking fixes applied: `ResolvedKey` hides its value, `key_not_referenced`, `file`/`keychain` only for search's keys so no `search_env_names`, `field_missing` for an `https` key, `resolve_key` returns a validity reason, no floats in `chat_template_kwargs`). Not checked by that reading: that OpenRouter serves `POST {base_url}/rerank` in the shape given and the two Qwen model IDs; one probe on invented text before the search wiring, its result recorded in the task.
- [non-blocking] 2026-11-30: the reason table was brought in line with the built code after the pre-commit reviews (`config_file_missing`, `config_file_too_large`, `field_missing` for an `https` key, `field_not_for_protocol` for a request key of another protocol, `key_reference_invalid` for an `{ env }` key on a search provider, legacy flags at `0` count as unset) and rewritten as one row per reason, its code first, for a test that compares it with the code.
- [non-blocking] 2026-11-30: two last precisions: a search rule (naming `queries`) applies only to `embed` and `rerank`, never to a chat job on the same provider; the provider names `env_embed`, `env_rerank`, `env_whisper` and the `legacy_` prefix are reserved and refused `provider_name_invalid` in a file.
- [non-blocking] 2026-11-30: synced after the live acceptance: `config check` prints request parameters in words; a job that is off, not configured or will not run shows "not run — REASON (explanation)" and the JSON job row has `reason` (its `MODEL_JOB_NOT_CONFIGURED` code, `null` otherwise); a rule naming a provider refused for its own form no longer also gives `egress_rule_invalid`.
- [non-blocking] 2026-12-04: fifth amendment (a key on a local provider on loopback, product decision `DEC-341`). It changes built code and validity, so it needs one reading of what changed before the build. Open for that reading: (a) the shared-key rule compares references, not values, so a cloud key reached by another reference (the same value under another variable or in another file) is not detected; comparing values would mean reading every key at load, which `config check --defer-env-keys` and search's and the graph's calls (keys skipped) do not do; (b) as agreed, the same key file with another `var` is not refused; a stricter rule (one file per locality) is a change the models-file session may ask for; (c) a keyed local provider is accepted on any layer, as every local provider is; the owner's word for the measured model covers invented data only, which the instance's file, not code, keeps (now stated in the amendment's body *[fifth amendment of 2026-12-04, reading]*). The reading of 2026-12-04 found two blocking points, applied word for word (the launcher's key names refused on a local provider, `{ env = N }` equal to `{ file, var = N }`; an `{ env }` name only under `env_names`), and nine notes, taken in or answered in the Architect's notes; ready without a second reading *[fifth amendment of 2026-12-04, reading]*.

## Amendment of 2026-12-12, sixth: a provider declares its session header and the cost figure that settles, the Messages protocol, and one user agent

The owner moved DeepSeek V4.1 Flash to the OpenCode Go subscription on 2026-12-12 (product decision 392; translated:
"I would like to move the inference of DeepSeek V4.1 Flash to another provider through OpenCode ... Leave everything
else on OpenRouter, that is the reranker and the embedder"). The jobs that move are every Flash job: Harness Enrich,
picture and page reading, object extraction on both routes, and search's `answer` with its query; `embed` and `rerank`
stay on OpenRouter. [DEC-085](../decisions/DEC-085-flash-jobs-follow-the-provider-the-models-file-declares-and-caps-settle-on-its-declared-cost.md)
records the choice: the provider declares what differs, and every client takes it from this file. This amendment is
the file's part and the pipeline's chat transport. The Enrich broker is
[SPEC-099's amendment of 2026-12-12](SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md); the graph's
two routes are [SPEC-096 amendment (j)](SPEC-096-object-extraction-is-a-harness-draft-from-the-enrich-header-then-review-passes.md);
search's `answer` is [SPEC-091's Amendment 2](SPEC-091-search-gets-a-short-answer-written-from-the-found-passages.md).
Facts about Go below were measured with the owner's key on invented text on 2026-12-12 (DEC-085, "Context").

Architect's corrections of 2026-12-12, after the Verifier's reading of the draft:
- Blocking 1 (`answer` moves to Go too, by the orchestrator's answer): search's `answer` is in scope through SPEC-091's Amendment 2.
  Here, `answer_job` gains the three provider keys. The owner's block gains the job and its `queries` rule.
- Blocking 2: one signature, `harness_route(environ, name)`; AC-16 calls it by job name.
- Blocking 3: OpenRouter's refusal handling stays as today. The new 403 and 429 rules apply only to a recipient without
  the upstream pin (SPEC-099's E4).
- Blocking 4: the `opencode_go_chat` rule names `transcripts`; AC-19 is corrected.
- Non-blocking:
  - 5: the pinned branch keeps OpenRouter's exact base URL.
  - 13: the scope names the relay forms and the owner's words as the exceptions.
  - 15: AC-17's wording.
  - 18: a declared zero with tokens is unknown.
  - 19: AC-16 (e) uses a key file no cloud provider references.
  - 20: what `drawn_allowance` switches is said plainly.
- Live check: `extract_graph` and `answer` on Go carry `reasoning_effort = "none"`. With `"low"`, a 2.8 KB note's
  extraction spent all 8,192 output tokens on reasoning; `"none"` was measured to give 0. `read_pages` keeps `"low"`.
  AC-20's Harness press uses `app_spend_cap = 0.30`.
- Second reading:
  - point 3: `PipelineResult.ts` and `inboxWords.ts` join the named exceptions;
  - point 4: a file without `drawn_allowance` gets the rate-limit handling;
  - point 5: AC-16 names the job of each refused call.
- Pre-commit review: the route rule is a pure function of a loaded configuration. `serve` computes each Harness
  job's recipient once at start, from the load that resolved keys and egress, and a changed file takes effect only
  at the next start. This keeps "the file is read once at each start", and keeps one provider's key from going to
  another address.

Checked in the code at `d95d090`:
- `model_config.py`: `HTTP_PROTOCOLS`, `CHAT_JOBS`, `REQUEST_KEYS`, `CLOUD_KEY_NAMES`, `_shape_providers`, `_fits`,
  `_job_request_protocol`, `extract_graph_job`, `answer_job`;
- `model_roles.py`: `Role.ask`, `ModelRoles.page_reader`;
- `model_transport.py`: `exchange`;
- `harness_enrich.authorize`; the graph's `harness/config.route_ok` and `pins.py`.

Not checked: the server's and the web's decoders of `config check --json` beyond `ModelConfigCheck.ts` reading
`protocol` as a code, which `messages` satisfies.

### What changes in the file

- **A protocol value `messages`** (Anthropic Messages: `POST {base_url}/messages`, header `anthropic-version:
  2023-06-01`).
  - It joins the HTTP protocols, so it may stand alone or in a provider's protocol list.
  - Only the three Harness jobs use it: `harness_generate`, `harness_review` and the graph's `extract_graph_harness`.
    They fit a provider that speaks `messages` or, as today, `chat-completions` (whose Messages endpoint is then
    `{base_url}/messages`, OpenRouter's convention).
  - Every other chat job on a provider that speaks only `messages` is `job_protocol_mismatch`.
  - A Harness job's request protocol is `messages` when its provider speaks it, else `chat-completions`.
  - `REQUEST_KEYS["messages"]` is `provider` only (the table of "Request parameters").
  - `REQUEST_RESERVED["messages"]` is `model`, `messages`, `system`, `tools`, `tool_choice`, `max_tokens`, `stream`,
    `thinking`.
- **Three optional provider fields.** They are allowed on an HTTP provider only (`field_not_for_protocol` on a local
  runtime). Each is a string; a value outside its form is `field_type_invalid` (no new reason code).
  - `session_header`: the header a unit's session goes in, of the form `x-[a-z0-9-]{1,40}`. Absent: the Harness
    brokers keep OpenRouter's body field `session_id`, and the chat clients send no session.
  - `settled_cost`: the field of the answer's `usage` whose number is the request's spend in USD, written as a dotted
    path `usage(\.[a-z_]{1,32}){1,3}`. Default `usage.cost`. Go: `usage.opencode.list_cost`.
  - `drawn_allowance`: a dotted path of the same form to the USD an answer drew from a subscription's allowance.
    - **It does two things:** its figure is logged beside the cost and never caps anything; and its presence makes
      the provider an **allowance provider**, which changes how a 429 is read (SPEC-099's E4, SPEC-096's j3 and j4).
    - A file that drops it keeps the figure out of the log, and its 429s get the rate-limit handling, never the
      allowance stop. Without the upstream pin a 403 still latches. Both effects are deliberate: only a subscription
      has an allowance to exhaust.
- **A declared figure that reads zero is unknown.**
  - When a provider declares `settled_cost` other than `usage.cost`, every client treats the figure as unknown, never
    as free, when it is 0 while the answer's output (completion) tokens are above 0.
  - It then charges what it charges for a missing figure.
  - `usage.cost` on a provider that does not declare the field is read as today.
- **`CLOUD_KEY_NAMES`** gains `OPENCODE_API_KEY`, so a local provider can never be given that key under its usual
  name (`key_on_local_provider`, fifth amendment). `scenarios/service_env.py` `clean_environment` also strips
  `OPENCODE_API_KEY`.
- **The Harness route rule** is two functions of the module, standard library only, never raising, never logging.
  - **The rule.** `harness_recipient(eff, name)` is a pure function of a loaded configuration (`eff`, what `load`
    returns): it reads no file and no variable. `name` is the job: `harness_generate`, `harness_review` or
    `extract_graph_harness`; any other name is `{"refused": "route_refused"}`.
  - **The wrapper.** `harness_route(environ, name)`, beside `extract_graph_job`, is for callers outside `serve`: the
    graph, `config check` and the probes. It loads the instance's models file from `environ` once, as
    `extract_graph_job` does (`keys="skip"`), and answers `harness_recipient` of that load.
  - **In `serve`.** At start, from the same load that resolved the keys and judged the egress, `serve` computes the
    recipient (or refusal) of `harness_generate` and of `harness_review` once and stores it with that configuration.
    - A description uses the stored recipient. The key sent to it is the key of that recipient's provider from that
      same load.
    - Nothing re-reads the file per description, so the module rule "the file is read once at each start" holds.
    - A file changed after the start takes effect only at the next start.
  - **The pinned table, by name:**
    - Enrich's jobs: `{"provider": {"order": ["Wafer", "DeepInfra"], "allow_fallbacks": true}}` (today's
      `harness_enrich.ROUTE`);
    - `extract_graph_harness`: `{"provider": {"order": ["wafer", "deepinfra"], "allow_fallbacks": false}}` (today's
      graph `pins.FILE_PROVIDER`).
    - Both live in `model_config.HARNESS_PINNED_REQUEST`. The graph's `test_harness_runtime.py` compares its
      `FILE_PROVIDER` with that entry.
  - **Admitted when** the job is configured, its provider is `cloud` with no `forwards_to`, the job has one `use`
    entry, and one of two branches holds; else `{"refused": "route_refused"}`.
  - **The pinned branch (OpenRouter, exactly today's route).** All of these hold:
    - `base_url` with its trailing `/` removed equals `https://openrouter.ai/api/v1`;
    - the provider declares none of `session_header`, `settled_cost` and `drawn_allowance`;
    - the model is `deepseek/deepseek-v4.1-flash`;
    - the job's `request` equals the name's pinned table.

    Then `upstream_pin` is true.
  - **The declared branch.** All of these hold:
    - `base_url` is `https` and its host is not `openrouter.ai`;
    - the provider declares `settled_cost` other than `usage.cost`;
    - the job has no `request`;
    - the model is `deepseek-v4.1-flash` or `deepseek/deepseek-v4.1-flash`.

    Then `upstream_pin` is false.
  - **Not admitted.** Anything else is refused: today's table on another host, an OpenRouter job without its table,
    a declared provider on OpenRouter's host, or a provider that settles on `usage.cost` with no table.
  - **The answer:** `{"provider": <the provider's name>, "scheme": "https", "host", "port": 443, "path":
    <base_url's path> + "/messages", "model", "upstream_pin": true|false, "session_header": <name>|null,
    "settled_cost": [segments after usage], "drawn_allowance": [segments]|null}`. It holds no key and no address
    beyond the provider's own `base_url`.
  - **Not judged here.** Egress, consent and key are judged as today by their own calls, on the same load; this rule
    judges only the route.
- **`extract_graph_job`'s and `answer_job`'s answers** gain, additively, `session_header`, `settled_cost` and
  `drawn_allowance`.
  - The values are the provider's: `settled_cost` is defaulted to `usage.cost`, the other two are `null` when absent.
  - `extract_graph_job`'s `protocol` is the job's request protocol (`messages` possible for `extract_graph_harness`).
  - Every other key and every refusal of both is unchanged. The search child reads `answer_job`'s new keys
    (SPEC-091's Amendment 2).
- **`config check`** words and JSON are unchanged: no new key, so the server's and the web's decoders need nothing.
  A `messages` provider shows its protocol as any other.
- **Unchanged.**
  - `listed_prices` stays a table per pinned upstream, so it cannot be declared for a Harness job with no
    `request` (any row is `unknown_key`); the broker then reserves at its ceiling price, as it does today without the
    table.
  - Egress, consent, layers and keys are as written.

### Every model client sends the client's own user agent, and the provider's session header

- **User agent.** Each of these sends `User-Agent: knowledge-os/1.0`, one header, to every provider:
  - every request of the pipeline's chat transport;
  - every request of both brokers;
  - every request of the graph's chat client;
  - every request of search's `answer` job (SPEC-091's Amendment 2).

  Search's `embed` and `rerank` keep their `kos-search/1`. The value names the product; it never carries a machine,
  user, path or version of a library. (Go answers a request with a default library user agent with HTTP 403,
  Cloudflare 1010; OpenRouter accepts any.)
- **Session.** When the job's provider declares `session_header`, every request of one unit carries that header
  with one random UUID (version 4, lower-case), never derived from content. The units:
  - `read_pages`: one session per `ModelRoles.page_reader`, that is one item's conversion: all its pages and
    pictures, retries included;
  - the Harness units: a pass (SPEC-099's amendment);
  - the graph's chat unit: a note run (SPEC-096 amendment (j));
  - search's answer unit: one answer (SPEC-091's Amendment 2).

  Without `session_header` no session header is sent.
- **The transport child.**
  - The envelope gains `session_header` and `session` (both or neither). The child checks their forms with the
    request (`RequestInvalid` otherwise), adds the two headers (`User-Agent` always), and keeps `env={}` and its stdin
    request.
  - Its answers are unchanged. Any status other than 200 is `model_refused`, a 403 and a 429 alike, not retried. A
    page or picture so refused stays unread `model_refused` and is counted in `MODEL_JOB_NOT_RUN job=read_pages
    reason=model_refused`, as today.
  - `read_pages` has no cost settlement today and gains none.
- **Reasoning.** A chat job on a model that reasons by default bounds it in its own `request`: `reasoning_effort`
  (the closed values of "Request parameters") or `reasoning`.
  - **What was measured** on Go's chat on 2026-12-12, with the owner's key on invented input:
    - an invented 64×32 PNG sent as an `image_url` data URL with `reasoning_effort: "low"` was read correctly,
      spending 217 reasoning tokens with `max_tokens` 400;
    - without a bound, one text call with `max_tokens` 200 spent all 200 on reasoning and returned empty content;
    - two answers of `extract_graph` on an invented 2.8 KB note with `reasoning_effort: "low"` spent all 8,192 and
      8,018 of their output tokens on reasoning, ended `finish=length` and failed the schema;
    - switching reasoning off, per form tried: `reasoning_effort: "none"`, `thinking: {type: "disabled"}` and
      `chat_template_kwargs: {thinking: false}` each gave 0 reasoning tokens and `finish=stop`; `"minimal"`,
      `reasoning: {enabled: false}` and `chat_template_kwargs: {enable_thinking: false}` spent 33 to 35.
  - **The rule.** A Flash chat job on Go bounds its reasoning in its `request`:
    - `extract_graph` and `answer` carry `reasoning_effort = "none"`, which mirrors OpenRouter's reasoning off
      (`reasoning = { enabled = false }` there). Their answer caps, 8,192 and 1,200 tokens, then hold the answer
      alone.
    - `read_pages` keeps `reasoning_effort = "low"`, measured to read a picture right, and sends no `max_tokens` (the
      provider's own bound applies, as today).
  - The other forms that gave 0 are not used: `thinking` is a reserved key, and `chat_template_kwargs.thinking`
    depends on the serving template. No code change depends on the choice.

### What the owner's layer needs (his own file, kept outside the repository)

With placeholders, the providers, jobs and rules for the five Flash jobs on Go. Search's `embed` and `rerank`, their
provider and their rules stay as they are.

```toml
[providers.opencode_go_chat]
protocol = "chat-completions"
locality = "cloud"
base_url = "https://opencode.ai/inference/go/openai/v1"
key = { file = "/path/to/opencode.env", var = "OPENCODE_API_KEY" }
session_header = "x-opencode-session"
settled_cost = "usage.opencode.list_cost"
drawn_allowance = "usage.opencode.allowance"

[providers.opencode_go_messages]
protocol = "messages"
locality = "cloud"
base_url = "https://opencode.ai/inference/go/anthropic/v1"
key = { file = "/path/to/opencode.env", var = "OPENCODE_API_KEY" }
session_header = "x-opencode-session"
settled_cost = "usage.opencode.list_cost"
drawn_allowance = "usage.opencode.allowance"

[jobs.harness_generate]
use = ["opencode_go_messages:deepseek-v4.1-flash"]      # no [jobs.harness_generate.request]
[jobs.harness_review]
use = ["opencode_go_messages:deepseek-v4.1-flash"]
[jobs.extract_graph_harness]
use = ["opencode_go_messages:deepseek-v4.1-flash"]
[jobs.read_pages]
use = ["opencode_go_chat:deepseek-v4.1-flash"]
[jobs.read_pages.request]
reasoning_effort = "low"   # measured 2026-12-12: a picture read right with 217 reasoning tokens; read_pages sends no max_tokens
[jobs.extract_graph]
use = ["opencode_go_chat:deepseek-v4.1-flash"]
[jobs.extract_graph.request]
reasoning_effort = "none"  # measured 2026-12-12: "low" spent all 8,192 tokens on reasoning; "none" gives 0
[jobs.answer]
use = ["opencode_go_chat:deepseek-v4.1-flash"]
spend_cap_per_answer = 0.02
spend_cap_per_day = 1.00
[jobs.answer.request]
reasoning_effort = "none"  # as extract_graph: the 1,200-token cap holds the answer alone

[[egress]]
to = "opencode_go_messages"
layers = ["owner"]
material = ["text", "transcripts"]
models = ["deepseek-v4.1-flash"]
sources = "all"
recorded = "product decision 392 of 2026-12-12"

[[egress]]
to = "opencode_go_chat"
layers = ["owner"]
material = ["pages", "text", "transcripts"]
models = ["deepseek-v4.1-flash"]
sources = "all"
recorded = "product decision 392 of 2026-12-12"

[[egress]]
to = "opencode_go_chat"
layers = ["owner"]
material = ["text", "transcripts", "queries"]
models = ["deepseek-v4.1-flash"]
sources = "all"
recorded = "product decision 392 of 2026-12-12"
```

- **Two providers**, because Go's chat and Messages roots differ (`/openai/v1` and `/anthropic/v1`). One provider
  at `https://opencode.ai/inference/go/v1` would serve Messages (measured), but its chat path is not measured.
- **The key.** The key file is the one the owner placed, mode 600; the key is referenced, never written or printed.
  Both providers may reference the same file and variable (both are `cloud`).
- **The rules.**
  - The second rule names `transcripts` because the graph's direct route and its second look read a speech note as
    `transcripts`. Without it those notes would end `skipped / transcripts_not_allowed` on Go, while his consent
    covers them.
  - The third rule is search's answer rule (SPEC-091's form: `text`, `transcripts` and `queries`, `sources = "all"`,
    the model named). It matches `answer` only, by `_answer_rule_matches`. `embed` and `rerank` are on another
    provider, so it widens nothing.
- **`recorded` names the consent.** Product decision 392 names the jobs that move:
  - Harness Enrich;
  - object extraction;
  - pictures and scanned pages;
  - search's answer with its query.

  It covers his natural-layer text, transcripts included, his pictures and page images (`pages`) and his search
  queries going to OpenCode Go for them. All three rules name `owner` and the same `recorded` value. A transcript
  goes only by a rule that names `transcripts`, as written.
- **The caps.** The day's ceiling `MEMORY_OS_DSH_PILOT_CAP_USD` and the answer's two caps keep their meaning,
  settled on the declared figure (list price).

`docs/models.example.toml` gains the same two providers and the jobs' alternative as a commented block with
`/Users/USER/...` placeholders. Its Harness comment ("must say exactly ... `https://openrouter.ai/api/v1`") states
the route rule above instead.

### Acceptance criteria of the sixth amendment

The stand is AC-1's, synthetic layer.
- **Real calls.** A real call to Go uses the owner's Go key referenced by file (`{ file = "/path/to/opencode.env",
  var = "OPENCODE_API_KEY" }`, mode 600), read by the module, never printed. This amendment lifts "no criterion calls
  a provider other than OpenAI and the stubs" for Go and OpenRouter on invented data.
- **Spend.** All real calls of these criteria together spend at most USD 0.30 at list price, estimated before the run.
- **The stub.** The recording stub of AC-7 also records, per request, each request header's name and the SHA-256 of
  its value (never a value).

### AC-16 · The new provider fields and the `messages` protocol are validated, `harness_route` admits exactly the two branches, and today's files load as before

- **Verified by:** `config check --json` on invented files, then `harness_route` on some of them.
  - (a) the owner's block above with layer `synthetic` (rules' `layers` changed to match, `recorded` kept) and a key
    file of an invented value;
  - (b) the same with, in turn: `session_header = "X-Session"`; `settled_cost = "cost"`; `settled_cost =
    "usage.a.b.c.d"`; `drawn_allowance = 3`; `session_header` on a local `whisper-cpp` provider;
  - (c) `read_pages` on `opencode_go_messages`;
  - (d) `harness_generate` on `opencode_go_messages` with `request = { thinking = { type = "enabled" } }`;
  - (e) a local provider with `{ file = G, var = "OPENCODE_API_KEY" }`, where G is an invented key file that no cloud
    provider of the file references;
  - (f) today's `docs/models.example.toml` copy with `extract_graph_harness` uncommented, and an invented copy of an
    owner-shaped OpenRouter file (Harness jobs with today's pinned tables).

  Then `model_config.harness_route(environ, name)`, called through `scenarios/embed_job_probe.py`'s loader on:
  - (a) and (f) for each of `harness_generate`, `harness_review` and `extract_graph_harness`;
  - (a) for `read_pages`;
  - (a) with `opencode_go_messages`'s `settled_cost` removed, for each of the three Harness jobs;
  - (a) with the three Harness jobs' model set to `deepseek-v4.2`, for each of the three Harness jobs;
  - (a) with `opencode_go_messages`'s `base_url` set to `https://openrouter.ai/api/v1`, for each of the three
    Harness jobs;
  - (f) with `harness_generate`'s `request` removed, for `harness_generate`;
  - (f) with `harness_generate`'s table replaced by the graph's lower-case table, for `harness_generate`;
  - (f) with `openrouter`'s `base_url` set to `https://openrouter.example/api/v1`, for each of the three Harness
    jobs;
  - (f) with `session_header = "x-opencode-session"` added to `openrouter`, for each of the three Harness jobs.
- **Passes when:**
  - (a) exits 0 with no error.
  - (b) gives `field_type_invalid` four times, at `providers.<name>.session_header`, `.settled_cost` (twice) and
    `.drawn_allowance`, and `field_not_for_protocol` at the local runtime's `session_header`.
  - (c) gives `job_protocol_mismatch` at `jobs.read_pages.use`.
  - (d) gives `request_param_reserved` at `jobs.harness_generate.request.thinking`.
  - (e) gives `key_on_local_provider`.
  - (f): both exit with the same errors and the same JSON as on `d95d090` (compared byte for byte).
  - `harness_route` on (a) admits all three jobs with `provider` `opencode_go_messages`, `host` `opencode.ai`,
    `path` `/inference/go/anthropic/v1/messages`, `model` `deepseek-v4.1-flash`, `upstream_pin` false,
    `session_header` `x-opencode-session`, `settled_cost` `["opencode","list_cost"]` and `drawn_allowance`
    `["opencode","allowance"]`.
  - On (f) it admits all three with `provider` `openrouter`, `host` `openrouter.ai`, `path` `/api/v1/messages`,
    `model` `deepseek/deepseek-v4.1-flash`, `upstream_pin` true, `session_header` null, `settled_cost` `["cost"]`
    and `drawn_allowance` null.
  - Every call of the eight altered cases answers `{"refused": "route_refused"}`: 18 calls in all.
  - No output holds the key, the key file's path or a variable's value.
- **Trace:** `MODEL_CONFIG_REFUSED` with each `config_path`.

### AC-17 · Every chat request carries the client's user agent, and the provider's session header with one session per item

- **Verified by:** two recording stubs as in AC-7. First `read_pages` on `stub_a` declared with `session_header =
  "x-opencode-session"`, then on `stub_a` without it. Place two invented DOCX files of two pictures each; then
  reprocess the first with `"step": "full"`.
- **Passes when:**
  - With the header declared, every request carries exactly one `User-Agent`, whose SHA-256 is that of
    `knowledge-os/1.0`, and exactly one `x-opencode-session`.
  - The two pictures of one file share one value (equal SHA-256), the two files differ, and the reprocessed file has a
    value of its own.
  - No request carries `session_id` in its body.
  - Without the header, no `x-` header is recorded, and every request still carries exactly one `User-Agent` whose
    SHA-256 is that of `knowledge-os/1.0`.
  - The key's SHA-256 is as in AC-7.
- **Trace:** `MODEL_JOB_CONFIGURED job=read_pages`, `PAGE_FINISHED` per picture as today.

### AC-18 · Live on Go: a picture is read through `read_pages`, and its reasoning bound holds

- **Verified by:** the synthetic stand with the owner's block (layer `synthetic`, `read_pages.request` =
  `{ reasoning_effort = "low" }`) and the owner's Go key by file. Place one invented PNG with a printed table of
  three rows whose cells are three invented words, recorded in the evidence. That Go's chat reads a picture under this
  bound was measured on 2026-12-12 ("Reasoning" above); this criterion checks it through the built route.
- **Passes when:**
  - the picture's reading is stored: the store's convert stage shows it read, with no `jobs_not_run` for `read_pages`;
  - the note holds each of the three invented words;
  - the log has no `model_refused` or `model_answer_truncated` for it;
  - a transport test shows the request body carrying `reasoning_effort` `low` and no `max_tokens`.
- **Trace:** `MODEL_JOB_CONFIGURED job=read_pages provider=opencode_go_chat model=deepseek-v4.1-flash`,
  `PAGE_FINISHED` with the reading's outcome.

### AC-19 · The owner's layer sends to Go only by a rule that names it, the model and the recorded consent

- **Verified by:** `config check` on the owner's block with layer `owner` (invented key file):
  - as written;
  - with the `opencode_go_messages` rule removed;
  - with its `recorded` blank;
  - with its `models` naming another model;
  - with the third (answer) rule removed;
  - with `transcripts` removed from the `opencode_go_messages` rule, then a description of an invented short
    recording under profile and layer `owner` on a stand copy (stubbed broker: nothing leaves).
- **Passes when:**
  - As written exits 0, and its `leaves` holds three entries with the `recorded` text:
    - `opencode_go_messages` with `text`, `transcripts`;
    - `opencode_go_chat` with `pages`, `text`, `transcripts`;
    - `opencode_go_chat` with `text`, `transcripts`, `queries`.
  - Without the rule: `job_without_egress` at `jobs.harness_generate.use` (and at the review and graph Harness jobs).
  - Blank `recorded`: `field_missing`.
  - Another model: `job_without_egress`.
  - Without the answer rule: `job_without_egress` at `jobs.answer.use` only.
  - Without `transcripts`: the recording ends `skipped / speech_text_not_authorized`, and the stub saw no request.
- **Trace:** `MODEL_CONFIG_REFUSED`; `HARNESS_NOT_PUBLISHED reason=egress_not_allowed harness_reason=source_refused`.

### AC-20 · Switching the Flash jobs between OpenRouter and Go is a change of the models file only

- **Verified by:** on one built revision of the synthetic stand:
  1. Record `git rev-parse HEAD` and `git status --porcelain` of the working copy.
  2. With the Flash jobs on Go, run four things:
     - one invented Markdown description;
     - one invented picture;
     - one "Update graph" press on the resulting note by each route (the Harness route by `app_spend_cap = 0.30`;
       below 0.10 the graph's pass minimum of 0.09 plus its 0.01 margin refuses it `harness_budget`);
     - one answer to an invented question over that note.
  3. Replace the providers, jobs and rules of the Flash jobs with today's OpenRouter ones (`docs/models.example.toml`'s,
     layer `synthetic`), restart, and run the same four on a second invented Markdown.
  4. Switch back to Go, restart once more, and record the two git outputs again.
- **Passes when:**
  - The git outputs are identical at the start and the end.
  - On Go the Enrich outcome rows name `provider=-`, `cost_usd` above 0 and `allowance_usd` above 0. On OpenRouter
    they name `provider=wafer` or `deepinfra`, `cost_usd` above 0 and `allowance_usd=-`.
  - Both pictures are read.
  - All four graph presses end `done`.
  - Both answers are written, with `PROVIDER_CALL job=answer` cost above 0, and `allowance` above 0 on Go and `-` on
    OpenRouter.
  - The last restart starts clean (`READY_VALIDATED`).
  - Spend is within this amendment's USD 0.30.
- **Trace:** `MODEL_JOB_CONFIGURED` per job with each provider; `ANSWER_JOB_CONFIGURED`; then SPEC-099's, SPEC-096's
  and SPEC-091's outcome lines.

### Scope of change of the sixth amendment

**May change:**
- `src/memory_os/model_config.py`: the protocol, the three fields, the zero rule, `CLOUD_KEY_NAMES`,
  `harness_recipient`, `harness_route`
  and `HARNESS_PINNED_REQUEST`, the additive keys of `extract_graph_job` and `answer_job`;
- `model_roles.py`: `Role` carries the provider's `session_header`; `page_reader` makes the session;
- `model_transport.py`: the user agent, the session header, the request check;
- `scenarios/service_env.py`;
- `scenarios/recording_provider_stub.py`: header names and digests;
- `scenarios/embed_job_probe.py`: the `harness_route` cases;
- `docs/models.example.toml`;
- the module's `AGENTS.md` ("The models file") and its map;
- tests: `tests/test_model_config*.py` and a new `tests/test_model_config_provider_wire.py`.

`harness_recipient` and `harness_route` are shared with SPEC-099's and SPEC-096's amendments.

**Must not change:**
- everything under "Must not change" above;
- the answers of `embed_job`, `rerank_job`, `resolve_key` and `extract_graph_allows`;
- `answer_job`'s and `extract_graph_job`'s existing keys and refusals;
- `config check`'s output for a file that uses none of the new fields;
- the transport child's empty environment;
- this amendment's own reasons (no new code here; SPEC-099's amendment adds `model_allowance`).

**Named exceptions elsewhere.** The other three amendments change these, and nothing else in search, the server and
the web:
- search's answer path (SPEC-091's Amendment 2);
- the server, under `apps/server/src/`:
  - the relay forms: `PipelineProcess.ts` for `allowance_usd`; `GraphRun.ts` for `allowance`, `allowance_usd`,
    `cause` and the allowance stop; `Search.ts` for `allowance`;
  - the reasons: `PipelineResult.ts` for `model_allowance`;
- the owner's words, under `apps/web/src/`: `processingWords.ts` for `model_allowance`; `graphRunWords.ts` for
  `allowance_exhausted`; `inboxWords.ts`, which words an apply's `allowance_exhausted` through `graphRunWords.ts`.

### Open questions of the sixth amendment

- [non-blocking] 1. Closed 2026-12-12. Product decision 392 names the jobs that move, "pictures and scanned pages"
  among them, so the owner's consent covers `pages`; his `read_pages` rule names `owner` with the same `recorded`
  value. Measured the same day: Go's chat reads a picture with `reasoning_effort: "low"` ("Reasoning" above).
- [non-blocking] 2. On pages, an exhausted allowance or a 403 shows as `model_refused`, as any refusal does today.
  - The transport child answers only `model_refused` for every non-200. Naming the allowance on pages would need the
    child to pass the status and a fourth owner-facing reason.
  - Enrich and the graph name it (SPEC-099's `model_allowance`, SPEC-096's `allowance_exhausted`), and every job on
    Go draws from one allowance, so the owner learns it from them. Left for later.
- [non-blocking] 3. Go's chat path under `https://opencode.ai/inference/go/v1` is not measured. If it answers, the
  owner's file can use one provider for both roots.

## Amendment of 2026-12-14: a unit read with text left out is counted (SPEC-108)

The ledger of units not run also counts a picture or a PDF page that was read but whose completed text left lines out
by the answer's size bound: reason `text_incomplete`, job `read_pages`, one unit per reading (a reused reading counts
again). Its log line is `MODEL_JOB_NOT_RUN reason=text_incomplete`, with `PAGE_TEXT_INCOMPLETE` before it.
[SPEC-108](SPEC-108-a-picture-reading-keeps-the-text-the-model-quoted-and-says-when-text-is-missing.md).

## Amendment of 2026-12-14, second: a picture beside the page is counted, the Docling web route counts, the row shows it (SPEC-110, SPEC-111)

- The ledger also counts a picture of a local HTML page that refers to a separate file beside the page (reason
  `picture_beside`, job `read_pages`, one unit per picture slot): the page job could not be given it, since the reader
  opens only the file it is given (the owner's answer of 2026-12-14).
- The Docling web route (HTML and EPUB) counts each picture it left unread, for any reason outside `NOT_DUE`, once its
  conversion succeeded, as the earlier reader does; before, it counted none. A failed attempt counts nothing; the
  earlier reader it falls back to counts.
- The server's view now carries `jobs_not_run` (`jobsNotRun`, the row's `notRead`), and the web app shows it: this
  replaces the sentence "The server's view ignores the field; the column and MCP keep SPEC-050's mapping in this
  slice". [SPEC-110](SPEC-110-a-picture-beside-a-local-html-page-is-named-and-counted.md),
  [SPEC-111](SPEC-111-the-web-app-says-when-a-pictures-text-was-left-out-and-when-the-key-was-refused.md).


## Amendment of 2026-12-15: `harness_generate` gains two keys ([SPEC-114](SPEC-114-enrich-again-from-the-stored-base.md))

- The job `harness_generate` takes two more optional keys: `mcp_enrich_again` (a boolean, default `false`) and
  `mcp_spend_per_day` (USD 0.50 to 10, default 2.00 when the switch is on; given without the switch, or out of range, it is
  `field_type_invalid`). Both are unknown on any other job.
- `config check --json` carries them in that job's row (`mcp_enrich_again` boolean, `mcp_spend_per_day` number or `null`)
  whatever the job's state, as `app_spend_cap` travels in its job's row.
