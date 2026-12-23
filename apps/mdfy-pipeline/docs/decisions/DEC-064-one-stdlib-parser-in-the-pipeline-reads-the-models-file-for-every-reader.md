---
id: DEC-064
title: One standard-library parser in the pipeline is the only reader of models.toml; the server learns from a check step, a job has one model for now, egress binds models, transcripts need consent whatever the locality, and request parameters are a closed set
status: accepted
date: 2026-11-30
decided_by: architect
---

## Context

[SPEC-064](../specs/SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md) (task [T-082](../../tasks/done/T-082-one-models-file-per-instance.md)) moves the choice of models, keys and egress from 24 environment variables into one `models.toml` per instance. The owner decided on 2026-11-30 (translation): "The models.toml file"; keys "Keychain and file"; a read-only Models panel later; on fallback: "I choose never, but it must be logged when something is dropped because a model is not configured, so that we understand it explicitly and it is not hidden." The design memo of 2026-11-30 and its verification (outside the repository) proposed the shape. One reading of the draft found five gaps that change the code; the orchestrator settled them on 2026-11-30, and a measurement of DeepSeek V4.1 Flash the same day showed that it fits the pipeline's limits only with reasoning switched off, which the pipeline cannot ask for today.

Checked in the code on 2026-11-30 at `06517fd`: the server reads four role variables only for the document limit and the relay's model names (`apps/server/src/Pipeline.ts:29-35,69,116`) and gives its whole environment to `uv sync`, `migrate` and `serve` (`apps/server/src/PipelineProcess.ts:462,493,591`); a `serve` that exits before ready is `child_exited` unless its status is 3 (`:606`); the relay drops a whole line with an unknown field and accepts `model=` only from its configured set (`:117-160`), and `origin` is already a closed media fact there (`:103-107`); `serve` logs its start lines before it prints the ready line (`apps/mdfy-pipeline/src/memory_os/cli.py:108-113`); every request body is built in `Role.ask` with `model`, `messages` and `response_format` only (`model_roles.py:107-110`); today's restricted mode binds one model (`model_roles.py:226-229`) and transcript consent applies to every recipient (`:239-243`); the Note panel reads `summary_method` and accepts only `direct_terra_v1` (`apps/web/src/noteContents.ts:621-622`); the search module, specified in its own working copy, loads pipeline code by path and must not import the pipeline's dependencies.

## Options

Criteria: one truth for every reader; the server holds no key; nothing hidden; consent as narrow as today's; the smallest slice that honours the owner's words; the search branch, which rewrites `PipelineProcess.ts`, can merge with it.

**1. Who reads the file.**
- *(a) One stdlib module in the pipeline; the server runs `memory-os config check --json` as a start step; search loads the module by path.* Chosen. One parser, no new dependency, no lock change; the server gets only names and flags.
- *(b) The server parses TOML too.* Two parsers of one file drift, as the server's and the pipeline's parses of the pair rule already do (`Pipeline.ts:69` against `model_roles.py:84-85`), and TOML needs a new Node dependency.
- *(c) A separate shared configuration package.* A third project and lock for one file; search would still load it by path.

**2. How the server learns the configured models, and how a key refusal reaches it.**
- *(a) A check step between sync and migrate, its JSON on stdout; `serve` refuses its model configuration with a status of its own (6), mapped to `invalid_model_config`; the server checks `env_names` presence before spawning `serve`.* Chosen. The check runs before any key is needed, with `--defer-env-keys` so that it receives none; the presence check and status 6 make a key missing at `serve` read as a configuration fault, not `child_exited`.
- *(b) The ready line.* Arrives after `serve`'s start lines, whose `model=` fields the relay would already have dropped.

**3. Fallback.**
- *(a) One model per job now; a list of two or more is refused, with `fallback_crosses_locality` first when localities differ.* Chosen. The owner's rule ("never" across locality) is enforced from the first file, the format keeps room, and no call-time machinery is built before it is needed.
- *(b) Build call-time fallback within one locality now.* More code in the shared call path for a case no install has yet; no owner word asks for it.

**4. What an egress rule binds.**
- *(a) Provider, layer, material, sources, and models: `models` required on the owner layer, optional on the synthetic.* Chosen. The owner's consent for his own data names the model, as today's restricted mode does; an override to another model of the same provider is refused at start (`job_without_egress`), not at run time, so a wrong setting is seen before any item.
- *(b) Provider only.* Simpler, but an override to another model of the same company would pass on the owner's data.

**5. Transcript consent.**
- *(a) Keep today's rule for every recipient: a transcript goes to a model, local included, only by a rule naming `transcripts` for that provider; a rule to a local provider is consent, not egress, may name only `transcripts`, and is allowed on the customer layer; the reason stays `speech_text_not_authorized`.* Chosen. It is today's narrowest consent; whether the customer's local model may summarize every recording without per-recording consent is the owner's to decide later.
- *(b) No consent for local recipients.* Widens who receives transcripts without the owner's word.

**6. Request parameters.**
- *(a) A closed set per job (`reasoning`, `reasoning_effort`, `provider`, `chat_template_kwargs`), each value checked, merged unchanged into every request of the job; the keys the pipeline sets refused.* Chosen. Flash and a local OpenAI-compatible server are configured without code; a typo or an attempt to replace the schema or the model refuses the start.
- *(b) Free passthrough of any body key.* Could replace `response_format`, `model` or `messages`, or add unbounded content; nothing to check or explain.
- *(c) A code change per provider.* Each new model waits for a release.

**7. Today's consent and restriction variables beside a file.**
- *(a) Refused at start (`legacy_variable_with_file`); the model and weights variables stay as overrides judged by the file's egress.* Chosen. Mapped silently onto rules they could widen what leaves or contradict the file.
- *(b) Map each onto a rule or a job.* Two sources of one consent, the state the file exists to end.

**8. What search's call does with an invalid file, and what validity covers.**
- *(a) `embed_job` never raises; it returns the job or the first reason by a stated order; the whole file must be valid; key presence and weights existence are not validity.* Chosen. The search child keeps answering by words; a wrong weights path fails only the job that uses it, as today, instead of taking the pipeline down.
- *(b) Read only `jobs.embed` and ignore errors elsewhere.* Search would run on a file the pipeline refuses.

Amended 2026-11-30: the owner approved a local reranker in search the same day, so `rerank` is a local-only job beside `embed`, and `rerank_job(environ)` follows the same choice (a) and contract; in no-file mode neither call is refused by variables that only `serve` judges. Amended again 2026-11-30, on the owner's decision of that day (search models on OpenRouter, invented data only): `embed` and `rerank` may use a cloud provider on the synthetic layer only (`job_layer_not_allowed`, by code); one provider may declare several HTTP protocols (`chat-completions`, `embeddings`, `rerank`) with one key, which is simpler for the owner than separate providers repeating the key reference and the egress rules; a search rule must name `text`, `transcripts` and `queries` with `sources = "all"` (a speech note's passages are its transcript), so that a returned cloud job means allowed for every passage and query and the search child need not judge rules; the child resolves its key itself with `resolve_key`, from a `file` or `keychain` reference only, as a value that never prints itself, and the pipeline's start never fails for search's key.

**9. Where a page not read is recorded.** The convert stage records `jobs_not_run` and the log has one item-level event per job and reason; the "Processing" column keeps SPEC-050's mapping in this slice, because a second reason on a "Ready" version changes the interface MCP `processing` exposes. Words and a column state come with the Models panel.

**10. The direct summary's method name.** `direct_v1` for new notes, so the name no longer claims Terra; the Note panel's one-line check accepts both values (the only web change). Keeping `direct_terra_v1` would misname every non-Terra note.

## Decision

1a, 2a, 3a, 4a, 5a, 6a, 7a, 8a, 9 and 10 as stated. The relay field that says where a setting came from is `origin` (not `source`, which the relay reserves); its values `file`, `env` and `built_in` join the closed value set the key already has, so the speech field keeps its strict form.

## Amendment of 2026-12-22 (the product level's specification for local models only, part B5, and the owner's decision on how far a grant for a recording reaches)

Choice 5a stays: a transcript reaches a model only by a rule that names `transcripts` for that provider. What changes is how far a rule with listed
sources reaches. For a local recipient, the digests of the listed recordings go to the answer job, the reranker job and the graph's passages, and each
passage is judged by its own recording, for the same provider and the same model only. A rule for all sources keeps its present meaning, a cloud answer or
reranker job still needs `sources = "all"`, and every present refusal stays. The loader gives a local answer or rerank job `transcripts_listed`, the sorted
digests that this recipient, model and layer may take.

The meaning index that runs inside the search process needs no rule, for recordings too: the text does not leave that process. A cloud `embed` job keeps its rule.

## Consequences

- `apps/mdfy-pipeline/src/memory_os/model_config.py` must stay standard-library only and import nothing from its package; a test guards it.
- The server's children get named environments from one function; the search branch carries that function into its child kinds. `serve` gains exit status 6.
- `egress_not_allowed` replaces three restricted-mode codes when a file is used; `speech_text_not_authorized` stays for transcripts; with no file the old codes stay.
- A new request parameter, a call-time fallback, the Models panel, words for the new reasons, relaxed transcript consent for local models and search's wiring are later slices; each needs its own specification, amendment or owner word.
- A file changed between the check step and `serve` is not detected in this slice (named in SPEC-064's open questions).
