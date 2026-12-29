---
id: SPEC-092
title: A read-only Models page shows which model does each stage, where it runs, and what may leave the machine
roadmap: R-02
status: ready
created: 2026-12-08
updated: 2026-12-08
---

## What we build

**The owner's need.** He asked (product decision 368, marked translation): "I need to see explicitly
somewhere what is configured for each stage right now. Maybe just show some screen where I can see
what is responsible for what, because for me this is hidden information now." He chose "Page in the
app". So Knowledge OS gets a read-only **Models** page. For each stage of processing, it shows:
- the model;
- the provider;
- whether the model runs on this machine or in the cloud;
- which material may leave the machine, and under which egress rule (layer, material, sources).

The page changes nothing: it has no control, and it writes nothing.

**One source: the pipeline's own check.** At every start the server already runs
`memory-os config check --json --defer-env-keys` (`PipelineProcess.ts`, line 496). The pipeline's
`model_config.py` reads the models file, and the host never parses it (SPEC-064). The page shows
that check's answer, as read at the pipeline's last start. A models file edited since that start is
flagged, because the running processes still use the file as it was at their start.

**The code this is built on.** It is built on the test stand's code, the code that the deployed
instance switches to (product decision 368). This module's working copy and the graph module's
copy differ from it in what matters here:

| What | Chain | This working copy | Graph copy |
|---|---|---|---|
| `model_config.JOBS` | the Harness jobs and the graph jobs (`extract_graph`, `extract_graph_harness`) | the Harness jobs; `extract_graph` is reserved | the graph jobs; no Harness jobs |
| `ModelConfigCheck.ts` | 149 lines: decodes `jobs` (the `extract_graph` and `extract_graph_harness` rows) and `layer` | 63 lines: neither | as the main copy |
| `PipelineProcess.ts` `configured` | `(modelsConfigured, { row, models })` (line 855) | `(modelsConfigured)` | — |
| `apps/graph` | present | absent | present |

A copy without a stage's jobs simply has no rows for it: the page lists what the check lists.

### The stages and their jobs

The server maps each job of the check's `jobs` to a stage with one fixed table. Each stage is shown
in this order:

| Stage (`stage`) | Shown as | Jobs | Material that leaves when the job is in the cloud |
|---|---|---|---|
| `page_reading` | Reading pages and pictures | `read_pages` | pages |
| `speech_recognition` | Speech recognition | `recognize_speech` | none: the runtime is local (`whisper-cpp`) |
| `speech_summary` | Speech summary | `summarize_speech` | transcripts |
| `enrich` | Enrich (the note's description) | `harness_generate`, `harness_review` (the Harness); `enrich_text`, `direct_summary` (the earlier route) | text |
| `graph` | Graph extraction | `extract_graph`, `extract_graph_harness` | text |
| `search` | Search | `embed`, `rerank` | text, transcripts, queries |
| `answer` | Answers | `answer`, when the check lists it | as the check's row says |
| `other` | Other jobs | any other job the check lists | as the check's row says |

The `answer` row exists only for the answer job that another specification is writing now. Until
the check lists a job of that name, the stage is not shown. A job the table does not name is shown
under `other` by its name, so a new job is visible before this page learns about it.

**Which jobs a stage uses now.** Within a stage, each job says whether the running code uses it
(`inUse`). The pipeline decides the route, and the check reports it (see "The check's additions"):
A job is `inUse` only when its route is the stage's current route and the job is configured.
- **Enrich.**
  - When `routes.text` is `harness`, the route's jobs are `harness_generate` and `harness_review`.
    Unconfigured Harness jobs show "Not set", and then no job is in use.
  - When `routes.text` is `enrich_text`, the route's jobs are `enrich_text` and `direct_summary`.
  - When `routes.text` is `none`, no Enrich job is in use.
- **Speech summary.** `summarize_speech` is in use when `routes.media` is `speech_guide` and the job
  is configured. When `routes.media` is `harness`, media goes to the Harness under Enrich, and the
  speech summary stage says so.
- **Graph.** `extract_graph_harness` is in use when its row holds an `app_spend_cap` that is not
  null, which is the rule the graph button already follows (`ModelConfigCheck.ts`, `chosen`).
  Otherwise `extract_graph` is in use.
- **Every other job** that is configured is in use.

A job not in use is still shown, greyed, with "not used now".

### The check's additions (in `model_config.py`)

The check keeps every field it has, and adds three:
- **Each job row gains `material`**: the list of materials the job sends (`MATERIAL_OF`, as a
  list), or `[]` for `recognize_speech`.
- **Each job row gains `rules`**: the positions, in the check's `leaves`, of the egress rules that
  could match the job, by the pipeline's own `_rule_could_match` over the job's provider, the
  instance's layer, the job's material and its model. It is `[]` for a job that is local, not
  configured or off. `summarize_speech` uses its `transcripts` match, as `_consent_summary` does.
  `leaves` leaves out the rules whose target is loopback or local (`consents`), so a cloud job on a
  loopback provider, such as a forwarding proxy, also has `rules: []`. Its `egress` still says what
  the pipeline allows.
- **The answer gains `routes`**: `{"text": "harness" | "enrich_text" | "none", "media": "harness"
  | "speech_guide" | "none"}`. A new function `describe_routes(eff, environ)` computes it, mirroring
  today's `door_steps.describe` exactly:
  - **Text.** It is `harness` when `MEMORY_OS_DSH_PROFILE` is present in the environment (`is
    not None`, an empty value included), whatever the Harness jobs' state. Otherwise it is
    `enrich_text` when `enrich_text` is configured, and `none`.
  - **Media.** It is `harness` when the variable is present, the instance is in file mode, and
    the layer is `synthetic`. Otherwise it is `speech_guide` when `summarize_speech` is
    configured, and `none`.

  `describe` takes the Harness branch exactly when the route is `harness`. For any other value it
  runs today's code unchanged. A job is `inUse` only when its route is the stage's route and the
  job is configured. So under `harness` with unconfigured Harness jobs, Enrich shows them "Not
  set", and no job is in use.

  **One place for the media layer test.** The text route needs no authorisation test: it is
  `harness` whenever the profile is present, as in `describe`. Whether the Harness then sends is
  `harness_enrich.authorize`'s decision per item, which this page does not repeat.
  - The media layer test (today file mode and `synthetic`, amendment 10 part 4 of SPEC-081) moves
    into one function, `model_config.harness_media_allowed(eff)`.
  - `describe_routes` and `_harness_media` both call it, so the media route and the worker cannot
    disagree.
  - When SPEC-081 amendment 11 widens that function, the page's media route widens with it.
    `authorize`'s own layer test is that amendment's to align.

  `door_steps.describe` and `_harness_media` call `describe_routes`, so the page and the worker
  cannot disagree. Their behaviour does not change.

The check's step already receives every `MEMORY_OS_` variable (`PipelineEnvironment.ts`,
`isPipelineSetting`), so `describe_routes` sees the profile as `serve` does.

### The route

`GET /configuration/models`. Only the owner's devices reach it (`LocalOnly.ts`), as with
`/processing`. It reads only what the server holds in memory, plus the hash of the models file
(below). It writes nothing. Every answer says `Cache-Control: no-store` and carries
`X-Operation-Id`.

The path is not a page of the app: the page is `/models`, and `apps/web/vite.config.ts` passes
`/configuration` to the server in development.

```text
{
  "operationId": string,
  "state": "read" | "not_checked" | "check_failed" | "disabled",
  "checkedAt": ISO 8601 time | null,          // when the pipeline's last check was read
  "file": {
    "origin": "file" | "env" | "built_in" | null,
    "sha256": 64 hex | null,                  // the check's config_sha256
    "changedSinceCheck": boolean | null       // the file's bytes now differ from that digest
  },
  "layer": "synthetic" | "owner" | "customer" | null,
  "routes": { "text": "harness" | "enrich_text" | "none", "media": "harness" | "speech_guide" | "none" } | null,
  "nothingLeaves": boolean | null,
  "stages": [
    { "stage": code, "jobs": [
      { "job": name,
        "state": "configured" | "not_configured" | "off",
        "reason": code | null,                 // why it is not configured or off
        "inUse": boolean,
        "provider": name | null, "model": model name | null,
        "locality": "local" | "cloud" | "undeclared" | null,
        "protocol": code | null,
        "order": [provider name, ...] | null,  // the request's provider.order, when given
        "key": { "source": "env" | "file" | "keychain" | "none", "state": "found" | "missing" | "deferred" | "unsafe" | "none" } | null,
        "egress": "all" | "listed" | "local" | "none" | "unrestricted" | null,
        "listed": integer | null,              // the count of listed sources, for "listed"
        "material": [code, ...],
        "rules": [integer, ...] } ] } ],
  "rules": [
    { "to": provider name, "layers": [code, ...], "material": [code, ...], "models": [model name, ...] | null,
      "sources": "all" | "listed", "listed": integer | null, "recorded": date | null } ]
}
```

- **`state`:**
  - `read` once a check has been read;
  - `not_checked` before the first check of this server's life;
  - `check_failed` when the last start's check failed or did not decode (`invalid_model_config`,
    `model_config_check_failed`), in which case `reason` is added with that code and `stages` is
    empty. This includes a start refused after a check that decoded: `PipelineProcess.ts` calls
    `configured` (line 855) before it refuses a start for a missing key variable
    (`MODEL_CONFIG_REFUSED reason=key_missing`, line 860). That refusal is passed on as
    `check_failed` with `invalid_model_config`, so the page never shows `read` for a refused start;
  - `disabled` with `PIPELINE_DISABLED`.

  The fields after `file` are null or empty unless `state` is `read`.
- **`changedSinceCheck`** comes from the SHA-256 of `realpath(DATA_DIR)/models.toml`, the path the
  check was given, read on each request with the same 1 MiB bound as `_read_file`. The server
  hashes the bytes and does not parse them. A missing file is `true` when the check had a digest,
  and `null` when the check's `origin` was not `file`.
- **What is never in the answer:**
  - a key or any part of it;
  - a key's variable name or file path, except the place of a key that is waited for, on the owner's own page (`waitingKeys`; an
    agent's answer names no place) *[2026-12-28]*;
  - a provider's base URL;
  - a weights path;
  - any request field other than `provider.order`;
  - the check's `errors`;
  - any text of a note.

  The check itself holds no base URL, key reference or path in the fields used here: rows give
  `key_source` and `key` as codes, `weights` as `found` or `missing`, and `leaves` give the provider
  name. The server takes only the fields listed above, each checked against its form: a job and a
  provider name `[a-z][a-z0-9_]{0,29}`, a model name `modelNamePattern`, codes
  `[a-z][a-z0-9_]{0,39}`, `order` entries `[A-Za-z0-9][A-Za-z0-9._/-]{0,63}`, and `recorded` as
  `YYYY-MM-DD`. A field that does not fit is dropped, and a row whose `job` does not fit is dropped.
- **Stages** come in the table's order. Only stages with at least one row appear, except
  `page_reading`, `speech_recognition`, `speech_summary`, `enrich` and `search`, which always
  appear: a stage whose jobs the check lists as not configured shows them as such.

### The page

`/models`, linked as "Models" in the side list beside "Search" and "Library" (`Layout.tsx`). It
fetches the route once on opening and again on "Refresh". It is read-only.

- **The head.**
  - "The instance's layer: owner (your own data)", "synthetic (invented data)" or "customer".
  - "Read from the models file at the pipeline's start, <time>."
  - When `changedSinceCheck` is true: "The models file changed after this start. The pipeline uses
    it as shown here until it restarts."
  - When `nothingLeaves` is true: "Nothing leaves this machine."
- **One block per stage**, each job a line:
  - "<model> · <provider> · in the cloud" or "on this machine", and for a routed job
    "providers in order: A, B". The locality `undeclared`, which the no-file mode's providers have,
    reads "in the cloud (locality not declared)";
  - "May leave: <material> of layer <layer> to <provider>", then each matching rule: "rule:
    layers …, material …, sources all" or "sources: <n> listed", and "recorded <date>";
  - `egress` `local`: "Stays on this machine";
  - `egress` `unrestricted`: "No egress rule: the instance is set from the environment";
  - `egress` `none`: "No rule lets it leave: the job will not send";
  - the key, as "key from the environment, file or keychain: found", "missing" or "checked at
    start" (for `deferred`), never more;
  - a job not in use: greyed, with "not used now";
  - an unset job: "Not set", with its reason in words. `model_not_configured` reads "no model is
    set", `off` reads "turned off", and any other code is shown as the code. Search unset reads
    "Not set: search answers by words only", and the graph unset reads "Not set: the Graph button
    is unavailable".
- **The other states.**
  - `not_checked`: "The pipeline has not started yet."
  - `check_failed`: "The models file was refused at the last start (<code>). Run `memory-os config
    check` for the reason."
  - `disabled`: "The pipeline is turned off on this server."
  - A failed request: "The server didn't answer", with "Try again".

The words are the page's own table, kept beside the page with a unit test that every code of the
check's states, reasons, egress values and materials has words or is shown as the code.

### Log

- **Server:** one event per answer, `MODELS_PAGE_ANSWERED` (importance 8, function
  `ModelsRoutes`). Its keys are `operation_id`, `state`, `layer`, and the counts `stages`,
  `configured`, `cloud` and `rules`, plus the flag `changed`. No model, provider or job name is
  logged; the check's own lines already carry them.
- **A refusal by `LocalOnly`** is logged as today.
- **The pipeline:** no new log line. The check's additions travel in its stdout, which the server
  captures and does not relay. Its stderr goes through the relay as before, with the same field
  classifier, so no key is added to the relay or the fixture.

## Acceptance criteria

### AC-1 · The check reports each job's material, its matching rules and the describe routes

- **Verified by:** module tests of `model_config.py` and `door_steps.py`, with invented models files.
- **Passes when:**
  - Every row has `material` as listed in the table, and `rules` equals the positions in `leaves`
    of exactly the rules that `_rule_could_match` accepts for the job. Two files are checked: one
    with an `all` rule and one with a listed rule for text, plus a transcripts rule.
  - `routes` is checked over the whole matrix: `MEMORY_OS_DSH_PROFILE` set and unset, layer
    `synthetic` and `owner`, the Harness jobs configured or not, and `enrich_text` and
    `summarize_speech` configured or not. `routes` is as "The check's additions" says for each case.
  - On the same matrix, `door_steps.describe`, for a text item and a media item (with the Harness
    and the speech guide stubbed), takes the Harness branch exactly when `routes` says `harness`.
    For every other value it runs today's code, with the same outcome as before the change. This
    includes the case of the profile set with the Harness jobs not configured, which ends in the
    Harness branch's `skipped model_not_configured`.
  - Every field the check had before is unchanged, byte for byte, on the module's existing
    check fixtures.
- **Trace:** none new.

### AC-2 · The route answers each state, and its stages follow the check

- **Verified by:** server tests of `ModelsRoutes` with recorded check answers of invented files,
  and the route called on a stand.
- **Passes when:**
  - For a valid check, the answer has `state: "read"`, the layer, the routes, and every check row
    under its stage in the table's order, with `inUse` as the rules say.
  - The five fixed stages appear even when their jobs are not configured.
  - A row named `answer` shows under `answer`, and a row named `foo_bar` under `other`.
  - Before the first check the state is `not_checked`. After a refused check it is `check_failed`
    with `reason=invalid_model_config`. With `PIPELINE_DISABLED` it is `disabled`.
  - Editing the models file after the start gives `changedSinceCheck: true`, and restoring its
    bytes gives `false`.
  - A request from a device that `LocalOnly` keeps out is refused as `/processing` is.
  - The answer carries `Cache-Control: no-store` and `X-Operation-Id`.
- **Trace:** `MODELS_PAGE_ANSWERED` with `state`, `layer` and the counts.

### AC-3 · Nothing secret reaches the answer, the page or the log

- **Verified by:** a server test and a stand run with an invented models file. It holds:
  - a provider whose key is in a key file, at an invented path;
  - a provider whose key is an environment variable, with an invented value;
  - a local provider with an invented weights path;
  - a cloud provider whose base URL carries an invented user and password;
  - a request with `reasoning` and `chat_template_kwargs`.
- **Passes when:**
  - The route's answer, the page's rendered text and the server log hold none of these strings: the
    key value, the key file path, the variable's name and value, the base URL or its host, the
    weights path, the user and password, and the request's other fields.
  - The answer's `key` values are only the codes of the table.
  - A check row with a model name or provider name that does not fit its form is shown without
    that field. A recorded check answer with an extra field holding a path shows no path.
- **Trace:** `MODELS_PAGE_ANSWERED`.

### AC-4 · An unset or unused job says so

- **Verified by:** the page in a unit test, with recorded answers.
- **Passes when:**
  - A `not_configured` job shows "Not set" with "no model is set", and an `off` job shows "turned
    off".
  - Search with no `embed` and no `rerank` shows "Not set: search answers by words only".
  - Under `routes.text: "harness"`, `enrich_text` is greyed with "not used now". With the Harness
    jobs not configured, they show "Not set", and no Enrich job is in use.
  - Every code of the word table renders, and an unknown code renders as itself.
- **Trace:** none.

### AC-5 · On the test stand, the page matches the stand's check, in a real browser

- **Verified by:** a Verifier in a real browser on a local test stand (the main copy's
  code, `MEMORY_OS_DSH_PROFILE` set), after a restart of the stand from its launch entry. The
  Verifier compares the page with `memory-os config check` (words), run on the stand's models
  file.
- **Passes when:**
  - Every stage and job of the check's words appears on the page with the same provider, model,
    locality and egress.
  - The Enrich stage shows the Harness jobs in use and `enrich_text` "not used now", and the layer
    is the stand's.
  - Each cloud job lists the rule or rules that let its material leave.
  - After the models file is touched without a change of bytes, "Refresh" shows no change flag;
    after a change of bytes, it shows the flag. The file is restored after the check.
  - No key, path or URL is visible on the page or in its network answer.
  - The evidence keeps a screenshot of the page and the route's answer.
- **Trace:** `MODELS_PAGE_ANSWERED state=read`.

### AC-6 · On the deployed instance after the switch, the page shows Flash for Enrich

- **Verified by:** a Verifier in a real browser on the deployed instance , after its
  switch to the code and its new models file (product decision 368). The Verifier opens the
  Models page only, and no page that shows his files or notes. The instance's data is the natural
  layer: the evidence holds the page's configuration, which carries no content.
- **Passes when:**
  - The layer reads "owner".
  - Enrich shows `harness_generate` and `harness_review` in use, on DeepSeek V4.1 Flash, through
    OpenRouter, in the cloud. The model name is the one the instance's models file gives.
  - The speech summary, page reading and graph extraction show the same Flash model through
    OpenRouter.
  - Search shows the Qwen3 embedder and reranker through OpenRouter.
  - Speech recognition shows whisper.cpp "on this machine".
  - No job or rule names the local Qwen provider.
  - Each cloud job shows the egress rule its material leaves under, with the layer `owner`.
  - No key, path or URL is visible.
- **Trace:** `MODELS_PAGE_ANSWERED state=read layer=owner`.

## Scope of change

The build is made in the code.

- **May change:**
  - `apps/mdfy-pipeline/src/memory_os/model_config.py`: `_job_row` (`material`, `rules`), `report`
    (`routes`), and the new `describe_routes` and `harness_media_allowed`;
  - `apps/mdfy-pipeline/src/memory_os/door_steps.py`: `describe` and `_harness_media` call
    `describe_routes` and `model_config.harness_media_allowed`, with no change of behaviour;
  - `apps/mdfy-pipeline/tests/`: the cases of AC-1;
  - `apps/server/src/ModelConfigCheck.ts`: decode every row, `leaves`, `routes`, `origin` and
    `config_sha256`, field by field, beside today's `extractGraph`, which stays as it is;
  - `apps/server/src/PipelineProcess.ts`: `configured` also passes the whole decoded check and the
    time it was read. A failed check, and a start refused after it (`key_missing`), are passed on
    as `check_failed`;
  - `apps/server/src/Pipeline.ts`: keep the last check, and give it to the route;
  - `apps/server/src/ModelsRoutes.ts` (new), its test, and `main.ts` (one more route layer);
  - `apps/web/src/models.ts` (the fetch and the word table), `apps/web/src/modelsPage.tsx`,
    `paths.ts` (`MODELS_PATH`), `App.tsx` (the route), `Layout.tsx` (the link), and their tests;
  - `apps/web/vite.config.ts`: `/configuration` passed to the server;
  - this module's map: one row for the page.
- **Must not change:**
  - the models file's format and rules;
  - the fields the check already gives, and `render_words`;
  - the relay's classifier and the fixture;
  - the graph button's use of the `extract_graph` rows;
  - how keys are resolved, and which variables a step receives;
  - the search child;
  - the Harness and the describe routes' behaviour.
- **Has to keep working:**
  - a start with no models file (the no-file mode: rows with `egress` `unrestricted` or `local`);
  - a refused file (the start fails as today, and the page says `check_failed`);
  - `PIPELINE_DISABLED`;
  - the graph button and search, unchanged.
- **Size:**
  - pipeline: about 60 source lines and 120 test lines;
  - server: about 180 source lines and 200 test lines;
  - web: about 220 source lines and 150 test lines;
  - in all, about 460 source lines and 470 test lines.

## Verifier reading 2026-12-08

Read: against the code (`apps/`). The files read were `model_config.py`
(`JOBS`, `MATERIAL_OF`, `_rule_could_match`, `egress_summary`, `_job_row`, `_consent_summary`,
`report` and the key states), `door_steps.py` (`describe`, line 836, and `_harness_media`, line
689), `ModelConfigCheck.ts`, `PipelineProcess.ts` (lines 496 and 840–862),
`PipelineEnvironment.ts`, `LocalOnly.ts` and its users, `main.ts`, and the web app's `paths.ts`,
`App.tsx`, `Layout.tsx` and `vite.config.ts`. No model or server was run.

**Confirmed.**

- **The check holds what the page needs.** Rows give `key_source` and `key` as codes, and
  `weights` as `found` or `missing`. `request` is whole, so the server must take only
  `provider.order`, as the spec says. `leaves` give the provider name. `env_names` and `errors`
  exist and are left out by the field-by-field decoding.
- **Nothing secret passes** with the whitelist and forms given. AC-3 checks it with invented
  strings.
- **`material` and `rules`.** `material` can be taken from `MATERIAL_OF`, with `[]` for
  `recognize_speech`. `rules` can be computed with `_rule_could_match` as `egress_summary` and
  `_consent_summary` do.
- **The check sees the profile.** `config_check` receives every `MEMORY_OS_` variable
  (`PipelineEnvironment.ts`, line 53), so the check sees `MEMORY_OS_DSH_PROFILE` as `serve` does.
- **The owner's devices.** `LocalOnly.layer` is how the other owner routes are limited. A
  `ModelsRoutes` layer under it is limited the same way.
- **The graph choice.** `chosen` (`ModelConfigCheck.ts`, line 123) is the `app_spend_cap` rule the
  spec uses.
- **ACs and size.** The ACs can be checked, and the size is plausible.

**Blocking.**

1. **`describe_routes` as written changes describe.** Today `door_steps.describe` (line 838) takes
   the Harness whenever `MEMORY_OS_DSH_PROFILE` is not `None`, whether or not the Harness jobs are
   configured, and media whenever `_harness_media` also holds. The spec makes the text route
   `harness` only when both Harness jobs are configured, and the media route `harness` only when
   the text route is `harness`. With the profile set and the Harness jobs not configured,
   `describe` would then fall to the earlier route. It would use `enrich_text` when that is
   configured, where today it ends in the Harness branch's `skipped model_not_configured`. This
   breaks "Their behaviour does not change" and AC-1's third bullet.

   **Fix.** In "The check's additions", replace the two route rules with:

   "- **Text.** It is `harness` when `MEMORY_OS_DSH_PROFILE` is present in the environment (`is
     not None`, an empty value included), whatever the Harness jobs' state. Otherwise it is
     `enrich_text` when `enrich_text` is configured, and `none`.
   - **Media.** It is `harness` when the variable is present, the instance is in file mode, and
     the layer is `synthetic`. Otherwise it is `speech_guide` when `summarize_speech` is
     configured, and `none`.

   `describe` takes the Harness branch exactly when the route is `harness`. For any other value it
   runs today's code unchanged. A job is `inUse` only when its route is the stage's route and the
   job is configured. So under `harness` with unconfigured Harness jobs, Enrich shows them 'Not
   set' and no job in use."

   In AC-1's third bullet, read "takes the Harness branch exactly when `routes` says `harness`".

**Non-blocking.**

2. `locality` can also be `undeclared`. The no-file mode's providers are `undeclared`
   (`model_config.py`, lines 1301 and 1317). Add it to the answer's form, shown as "in the cloud
   (locality not declared)", so that the no-file rows keep their locality.
3. `PipelineProcess.ts` calls `configured` (line 855) before it refuses a start for a key variable
   that is missing (`MODEL_CONFIG_REFUSED reason=key_missing`, line 860). Pass that refusal on as
   `check_failed` with `invalid_model_config`, so the page does not show `read` for a start that
   was refused.
4. The scope's line saying that `door_steps.py` waits for the SPEC-081 implementer is stale. Those
   corrections are built and copied to the main copy, so drop it.
5. `rules` holds positions in `leaves`, which leaves out rules to a loopback or local target
   (`consents`). Say that a cloud job on a loopback provider then has `rules: []`.

Verdict: one blocking defect. Status stays `draft`.

### Answer to the reading 2026-12-08

Blocking 1 is applied word for word: `describe_routes` mirrors today's `describe`, and `inUse`
needs the stage's route and a configured job. AC-1 and AC-4 are reworded to match. The routes call
the same authorisation as `harness_enrich.authorize` and the one media layer test, so SPEC-081
amendment 11 widens them in one place. Notes 2 to 5 are applied: the locality `undeclared`, a
refused start shown as `check_failed`, the stale scope line dropped, and `rules: []` for a loopback
provider.

## Verifier check of the answer 2026-12-08

Blocking 1's wording and notes 2 to 5 are applied correctly. The added paragraph "One place for the
authorisation" breaks blocking 1.

**Blocking.**

1. **Calling `harness_enrich.authorize` would make the text route stop mirroring `describe`.**
   `authorize` (main copy `harness_enrich.py`, lines 260–294) refuses unless all of these hold:
   - `profile == "synthetic"`;
   - file mode, the layer `synthetic` and a policy;
   - both Harness jobs on the fixed route, model and request;
   - an egress that lets this item's `digest` go;
   - a key present in `eff.keys`.

   `describe` enters the Harness branch before `authorize` whenever the profile is present, and a
   refusal ends inside that branch. So a route derived from `authorize` would not be `harness` in
   cases where `describe` takes the Harness. The page would also read it wrongly:
   - the check runs with `--defer-env-keys`, so `eff.keys` is empty and `authorize` always fails;
   - a page has no digest to pass.

   **Fix.** Replace the paragraph "One place for the authorisation" and its bullets with:

   "**One place for the media layer test.** The text route needs no authorisation test: it is
   `harness` whenever the profile is present, as in `describe`. Whether the Harness then sends is
   `harness_enrich.authorize`'s decision per item, which this page does not repeat. The media
   layer test (today file mode and `synthetic`, amendment 10 part 4 of SPEC-081) moves into one
   function, `model_config.harness_media_allowed(eff)`. `describe_routes` and `_harness_media` both
   call it, so the media route and the worker cannot disagree. When SPEC-081 amendment 11 widens
   that function, the page's media route widens with it. `authorize`'s own layer test is that
   amendment's to align."

   In the scope, read for `door_steps.py`: "`describe` and `_harness_media` call `describe_routes`
   and `model_config.harness_media_allowed`, with no change of behaviour".

Status stays `draft`.

### Answer to the check 2026-12-08

The paragraph is replaced word for word by "One place for the media layer test". The scope line for
`door_steps.py` reads as given, and `model_config.py` gains `harness_media_allowed`.

## Verifier closing check 2026-12-08

The text route is `harness` whenever the profile is present, and the media test is in
`model_config.harness_media_allowed(eff)`, shared by `describe_routes` and `_harness_media`. Both
mirror `describe`, and the scope names the function. Status `ready`.

## Open questions

- [non-blocking] The page shows the configuration as read at the pipeline's last start. The search
  child reads the models file at its own start, and a graph run reads it at each run. When only
  one of them restarts after an edit, it may use the new file while the page shows the old one; the
  change flag says so. Live states of the jobs (`ready`, `unavailable`) are not shown; search's are
  in its answers.
- [non-blocking] The answer job's name is taken as `answer`. If its specification names it
  otherwise, the stage table here gains that name, and nothing else changes.
- [non-blocking] Whether the provider's host may be shown is left out: the check does not give it,
  and the owner asked for the provider, which the provider's name shows.
