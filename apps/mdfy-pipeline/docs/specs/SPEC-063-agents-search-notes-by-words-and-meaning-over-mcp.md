---
id: SPEC-063
title: An agent finds notes by words and by meaning over the app's MCP, each hit a citable unit of a note, from a search module the server starts and feeds
roadmap: R-07
status: ready
created: 2026-11-30
updated: 2026-12-21
---

Task: [T-081](../../tasks/done/T-081-search-notes-by-words-and-meaning-over-mcp.md). Decisions: [DEC-063](../decisions/DEC-063-search-is-a-python-module-that-indexes-note-units-by-content.md) (the module's place, the units, the index, the hand-off, the fusion) and [DEC-065](../decisions/DEC-065-search-reranks-the-first-twenty-passages-and-drops-bare-value-cards.md) (after the first live acceptance: the embed and rerank jobs through OpenRouter, the local embedding provider kept, bare-value cards, the order of ties, the filling's batches). Builds on [SPEC-030](SPEC-030-a-pipeline-view-for-other-server-code.md) and [SPEC-031](SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) (`PipelineView`) and on [SPEC-061](SPEC-061-agents-read-processing-and-the-note-over-mcp.md) and [DEC-061](../decisions/DEC-061-mcp-reads-notes-by-content-in-byte-pages-without-the-feed.md) (T-079: `processing` and `read_note` on `/mcp`; their words, error shapes and log conventions are kept here). The search tool registers beside their tools in `Mcp.ts`.

## Current state (checked in the code on 2026-11-30 at `f0611d8`; the MCP tools at `06517fd`)

- No search code exists in the app or in this module. The note of a content is in this module's store and is read through `PipelineView.note(contentId)`, which checks the note's digest. `PipelineView.items` lists every content with its item ID, note digest and epoch (`ServiceRow`); `PipelineView.changes` gives the feed, whose `note_written` events name the item ID, the epoch and the note digest, not the content ID (`PipelineResult.ts:81-95`). `PipelineView.reprocess` has no HTTP route: server code and the diagnostics channel `knowledge-os.pipeline.driver` reach it (`Pipeline.ts:17,96-125`).
- The offline readers `scenarios/compact_note_reader.py`, `scenarios/pdf_note_reader.py` and `scenarios/speech_note_reader.py` recover fragments (in unmarked-body coordinates), PDF sections (the body and `section_toc`'s ranges over it) and transcript segments (in transcript coordinates), without a model; they need PyYAML, markdown-it-py and `scenarios/literal_rule.py`. None gives offsets in the note itself. A PDF note without `fact_version: 1` is refused by its reader. Marker prefixes take the smallest unused number (`mdfy-v3-N-`, `mdfy-smap-N-`, `mdfy-pptx-N-`, `mdfy-xlsx-N-`), usually 0.
- Base spreadsheet notes (`converters/sheet_render.py`): a sheet opens with `## Sheet N · name <a id>`; a table's header is `| # | A | B … |` (column letters); a table is cut into blocks of about 8 KiB, each with its own header and rule lines; a sheet wider than 64 columns is written as one table per column group, each after a `**Columns X–Y**` line and repeating the same row numbers; a large sheet adds a `**Shape**` line and profile tables without a `#` column; long cells follow as `**A12** · …` paragraphs; kept rows follow a `*Rows kept below …*` line.
- `PipelineProcess.ts` supervises one child, the pipeline: `uv sync --locked`, a migration step, `serve` with a bearer token on loopback, 30 s to a valid status, restart with backoff from 1 s. Its instance directory, contract, status shape and relayed trace fields are fixed in the file; the relay accepts only lines `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value` with an operation ID of UUID or 32-hex form (`PipelineProcess.ts:40-41`).
- `processing` resolves a content ID to the files whose current version holds it (T-079, `apps/server/src/McpPipeline.ts`); a file has `gone`, its object `trashed`. `LakeStore.subscribe` runs a query again whenever a Lake table changes (`packages/lake/src/LakeStore.ts:54-68`); `Queries.allFiles` lists every file with its current version.
- `doc_type`'s enum is `DOC_TYPES` in `src/memory_os/description.py:3`.
- Amended on 2026-11-30 after the first live acceptance ([the recorded scenario](../../scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md): 14 of 18 criteria passed; AC-7, AC-16, AC-17 and AC-18 did not). The working copy at the amendment already orders ties by stable keys and sizes the filling's batches for the local model as written below; the jobs, the reranker and the card rule are not built yet (`embed.py` loads bge-m3 from `SEARCH_EMBEDDING_MODEL` only; `searchEnvironment` in `Search.ts` passes that variable and the offline flags; no rerank code exists; `CUT_VERSION` is 3; `cli.py` logs `NETWORK_GUARD` with `key_present`, whether `OPENAI_API_KEY` is set; `rank.py` groups the answer by note, notes by their best unit, and has no order across notes).
- Measured on 2026-11-30 in a lab that ran AC-16's question sets on a copy of the model stand's index (DEC-065 has every variant's figures): fact and credit cards of at most 3 words were 37 of 767 cards (34 facts, 3 credits). Through OpenRouter, `qwen/qwen3-embedding-8b` (`POST <base>/embeddings`, `{model, input: [texts], dimensions?}`; answer `data[{index, embedding}]`, `usage{prompt_tokens, cost}`, `provider`, the upstream rotating) embeds one query in 1.0 to 2.8 s (4 samples) and 32 long documents in 6.15 s, 4,096 dimensions by default; `qwen/qwen3-reranker-8b` (`POST <base>/rerank`, `{model, query, documents: [texts], top_n?, return_documents}`; answer `results[{index, relevance_score 0..1}]`, `usage{total_tokens, cost}`, `provider`) scores 20 long units in a median of 1.4 s, p95 3.7 to 6.4 s over 83 queries in each of four runs, $0.0036 to $0.0057 a call for 20 long units. Both need a bearer key. With the card rule, 4,096 dimensions, the query instruction below and the reranker over the first 20 units of the answer's order (step 6 of "Ranking"): stand MRR 0.874, cross 0.806, chat 0.709, quoted 0.819.
- Measured the same day end to end, without caches, over 60 of the stand's questions (the query's embedding, the engines and fusion, a rerank of 20 units, called one after the other, no hedge): in all a median of 3.51 s, p90 8.05 s, p95 21.53 s, max 24.66 s; the tail is the embedding (median 1.45 s, p90 5.68 s, p95 20.1 s), not the rerank (median 1.64 s, p95 3.38 s, max 10.6 s) or the local work (median 0.01 s); the rerank cost $0.0016 a question. Both embedding upstreams spike to 12 to 20 s, pinned or not (DeepInfra pinned: median 1.65 s, max 20.6 s; Nebius pinned: median 2.26 s, max 12.8 s), so pinning one does not help. A hedge, a second identical request sent when the first has not answered within a delay, the first answer taken: the query's embedding hedged at 2.5 s gave a median of 2.16 s, p95 5.95 s, max 6.17 s, with 57 requests for 40 queries; the rerank hedged at 3.0 s, a median of 1.59 s, p95 4.67 s, max 5.30 s, with 28 requests for 25 queries. The lab's runs of 40 and 25 are small; they bound the tail, they do not fix it.
- Amended again on 2026-11-30 after the second live acceptance ([the recorded scenario](../../scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md), rewritten: 16 of 19 criteria passed; AC-16, AC-17 and AC-19 did not). The working copy at this amendment passes each job's `request.provider` to every request of the job unchanged, and a query's hedge sends the very body of its first request; the child logs `MODEL_NOT_CONFIGURED` but never `RERANKER_NOT_CONFIGURED`. Measured after the acceptance, through OpenRouter, on the acceptance's notes (DEC-065, "Amendment after the second live acceptance", has the figures, each with its evidence file in the search evidence folder of 2026-11-30, outside the repository): the rerank upstreams score the same 20 documents differently (Fireworks coarser, saturating for M5 at `1, 1`; PrimeIntellect fine), enough to move the right unit by one place in 3 of the stand's questions (`openrouter/rrvar.out`); a request whose `provider` names `order: [X]` and `allow_fallbacks: false` gets the same scores on every call (`openrouter/pin.out`); vectors of the same text from the two embedding upstreams have a cosine of 0.9968 to 0.9981 (`openrouter/pin.out`); the embedding upstreams' latency changes from hour to hour (`openrouter/embprov.out`, `pinned/upstream-latency.txt`); a hedge that asks another upstream than its first request (40 query embeddings) gave 0 of 40 past the 6.5 s deadline, against 9 of 40 when both went by OpenRouter's own routing (`openrouter/hedge2.out`).
- Measured on the development machine (2026-11-30, one run, warm file cache; not measured on the customer's machine): bge-m3 through sentence-transformers 6.3.0 and torch 2.15.0 loads in 2.1 s on the GPU (MPS), encodes about 34 units of 1,500 characters a second on MPS and about 12 on the processor, embeds one short query in 0.27 s; a vector is 1,024 float32, 4 KiB. The earlier engine indexed 253 fragments in 13.7 s including the model load.

## What we build

Words. A **unit** is a passage of one note that search returns and an agent can cite: a fragment, a section, a window of speech, a slide, a block of rows, or a heading section, whose `text` is at most 2,000 UTF-8 bytes (Amendment 2026-12-21). A **card** is an item of the note's guide (a summary point, which is the Brief of earlier versions and is still called `brief` in a card's `type` and `via`; a Contents topic; a fact; an outcome; a credit; a PDF section entry) indexed beside the units, unless it is a bare value ("Cutting"); a card's hit counts for the unit it cites. A **job** is one model task search hands to a provider: `embed` (vectors) or `rerank`. The **reranker** is the model of the rerank job, which scores how well a unit answers the query; the **fused order** is the answer's order of step 6 of "Ranking": all the units the answer holds, across notes, by fused score from the highest. A **hedge** is a second identical request sent when the first has not answered within a delay, the first valid answer of the two being taken. The **note card** is the note's `topic`, `summary` and `tags`. A content's **holders** are the files that have it as their current version and are neither gone nor in the trash. **Content ID**, **note content ID** and **epoch** are those of SPEC-061.

### The module and its child process

A new Python project `apps/search/` (package `kos_search`, command `kos-search`, its own `pyproject.toml` and `uv.lock`, Python 3.14) with `snowballstemmer`, `sentence-transformers` and torch (for the local embedding provider only), and PyYAML and markdown-it-py at the pipeline's pins. It calls cloud providers with the standard library's `urllib`; its dependencies do not change. It loads the pipeline's three offline readers from `apps/mdfy-pipeline/scenarios/` by path (DEC-063). Nothing of it enters `apps/mdfy-pipeline`'s environment.

The server starts it through the pipeline's supervisor, given options for this child: `uv sync --locked` in `apps/search`, then `kos-search prepare --index <DATA_DIR>/search` (creates or opens the index, empties it when its index or cutting version differs; exits 0, 3 when the index is in use), then `kos-search serve --index <DATA_DIR>/search` with a bearer token, answering on `127.0.0.1` only, contract `kos-search/1`, ready within the same 30 s window. `SEARCH_DISABLED=true` starts no child. The server starts the child with this environment and nothing else of its own: `PATH`, `HOME`, the token, and each of `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME` and `SEARCH_EMBEDDING_MODEL` that is set and not empty; `HF_HUB_OFFLINE=1`, `TRANSFORMERS_OFFLINE=1`, `HF_HUB_DISABLE_TELEMETRY=1`, which bind the local provider's library only; `PYTHONDONTWRITEBYTECODE=1`. So no key, no `OPENAI_API_KEY`, no `MEMORY_OS_*`. It logs `SEARCH_JOBS`, saying which of the five are set, never their values.

### Jobs

A job's description is exactly what the instance's models configuration returns for it: `embed_job(environ)` or `rerank_job(environ)` of the pipeline's `model_config.py` ([SPEC-064](SPEC-064-one-models-file-per-instance-with-keys-by-reference-and-declared-egress.md), "Search"). It has one of three forms:

```
// a job on an HTTP provider
{ "provider": string,                    // the provider's name in the configuration: "openrouter" on the stands
  "protocol": "embeddings" | "rerank",
  "base_url": string,                    // "https://openrouter.ai/api/v1"
  "model": string,                       // "qwen/qwen3-embedding-8b", "qwen/qwen3-reranker-8b"
  "request": { "dimensions"?: integer, "provider"?: object } | null,   // null: no request parameters; routing sent as given (a hedge's rotated copy aside)
  "locality": "cloud" | "local",
  "origin": string }                     // where the description came from ("file", "env"); never logged
// a job on a local runtime
{ "provider": string,                    // the provider's name: "env_embed" for the one SEARCH_EMBEDDING_MODEL makes
  "protocol": "sentence-transformers",
  "weights": string,                     // the absolute path of a sentence-transformers folder; never logged or stored
  "locality": "local",
  "origin": string }
// a refusal
{ "refused": string }                    // a reason code: "model_not_configured", or the first reason of SPEC-064's validity table
```

Until search is wired to that configuration (a follow-up; DEC-065), the server passes each description verbatim from the host's `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB`, and the key's place from `SEARCH_KEY_FILE` (the absolute path of a file holding the key) and `SEARCH_KEY_NAME` (the name of the variable that holds it in that file), as a `file` reference of the models configuration names them; it passes each only when it is set and not empty. The child reads the key itself by the rule of the models configuration's `resolve_key`, and by no other:
- it `lstat`s the path, opens it with `O_NOFOLLOW` and checks the opened descriptor with `fstat`: only a regular file (not a symbolic link, a directory or a device) owned by the child's own user and with no group or other permission bit (`mode & 0o077 == 0`, so `0600` and `0400` pass) is read; otherwise the job is `failed` with `key_file_unsafe`, and nothing is read from it;
- `SEARCH_KEY_NAME` must be set and be a variable name (`[A-Za-z_][A-Za-z0-9_]{0,63}`); otherwise the job is `failed` with `key_missing`, and the file is not opened;
- a line counts when the text before its first `=`, with spaces around it removed, is that name (so `NAME=value`, `NAME = value` and `NAME="value"` count, and `export NAME=value` does not); its value is the rest with spaces around it removed, and with one pair of surrounding double quotes removed; the first such line gives the key, exactly as `resolve_key` reads it; the child never takes the file's first line, or any other line, for a key whatever its name;
- a missing file, one it cannot read, no line for the name, or an empty value: `failed` with `key_missing`.

The two reason codes are those of `resolve_key` (`key_file_unsafe`, `key_missing`). Its other refusals have no interim form: `key_not_referenced` belongs to a provider without a key, which this slice never reads a key for (below); `model_not_configured` or a validity reason means the configuration changed under the job. When the child calls `resolve_key`, any refusal it gives makes the job `failed` with that refusal as `reason` and `purpose=key`, as the interim codes do now.

It holds the key in a value that never prints itself. The key never reaches an environment variable (its own or another process's), an argument, a request to the child, the log, an error text or the index; neither does the file's path. The name is not secret, but it is not logged either (`SEARCH_JOBS` and `JOBS_CONFIGURED` say only whether it is given). When the configuration is wired in, three things change, and nothing else. The descriptions come from `embed_job` and `rerank_job` instead of the two variables. The key comes from `resolve_key` instead of `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME`, behind the same function. The override of `SEARCH_EMBEDDING_MODEL` below is applied by `embed_job` instead of by the child. The descriptions' three forms, the key rule, the mapping of refusals to states, the child's behaviour, its states, its reasons and its log stay. The child accepts every answer `embed_job` and `rerank_job` give, and the module's tests check that against the real module ("Scope of change").

How the child reads a description:
- **A job on an HTTP provider** is accepted with `protocol: "embeddings"` for the embed job and `"rerank"` for the rerank job, `locality: "cloud"`, and a `base_url` that is `https://` without user, query or fragment (or `http://127.0.0.1:<port>`, a stand's stub provider). `provider`, `protocol`, `base_url`, `model` and `origin` must be non-empty strings. `request` is an object or `null`, and `null` is read as `{}`. Its fields may be only `dimensions` (1 to 8,192, the embed job only) and `provider` (an object). Any other field is `malformed_job`, `top_n` included: the child sets it.
- **A job on a local runtime** is accepted for the embed job only: `protocol: "sentence-transformers"`, `locality: "local"`, and non-empty strings `provider`, `weights` and `origin`. A `weights` that is not an absolute path, or a folder the provider cannot load, makes the job `failed` with `model_unreadable` or `model_load_failed` ("The local embedding provider").
- **Not built in this slice:** a local `rerank` job (a local reranker) and a job on an HTTP provider declared `locality: "local"` (SPEC-064 allows one on loopback, without a key). Each is a valid description the child does not run. The job is `failed` with `job_not_run`.
- **A refusal.** `{"refused": "model_not_configured"}` makes the job `not_configured`, with `reason: "model_not_configured"`. Any other refusal makes the job `failed` with that code as its `reason`, for example `job_layer_not_allowed` or `override_provider_mismatch`. A refusal code must match `[a-z_]{1,64}`.
- **Anything else is `malformed_job`, and the job is `failed`:** text that is not a JSON object, a missing or mistyped field, a refusal code of another form, or a protocol that does not fit its job. Unknown top-level fields are ignored.
- **No description:** the variable is unset or empty. The job is `not_configured`, with no reason.
- **The override, applied as `embed_job` applies it** (SPEC-064). `SEARCH_EMBEDDING_MODEL` set with `SEARCH_EMBED_JOB` unset stands for the description `{"provider": "env_embed", "protocol": "sentence-transformers", "weights": <its value>, "locality": "local", "origin": "env"}`, which is what `embed_job` returns without a file. Beside a local description, its value replaces `weights`, and `origin` becomes `env`. Beside a description on an HTTP provider, the embed job and the rerank job are both `failed` with `override_provider_mismatch`, as the configuration refuses both. Beside `{"refused": "model_not_configured"}` it stands for the `env_embed` description above, as `embed_job` returns it when no job is configured. Beside any other refusal or a malformed description, it is ignored and the refusal or `malformed_job` stands, so a refused or broken description never brings in a local model.

A job made `failed` by its description (a refusal, `malformed_job`, `job_not_run`, `override_provider_mismatch`) is `failed` from the child's start until it is restarted: no probe, no key read, no call, no cool-down to wait out. Every answer states `failed` at once, and its `MODEL_FAILED` or `RERANKER_FAILED` is logged once at start with `purpose=config`. Only a job on an HTTP provider reads the key. The child logs `JOBS_CONFIGURED` once at start.

**Calls.** `POST <base_url>/embeddings` with `{model, input: [texts], dimensions?}` or `POST <base_url>/rerank` with `{model, query, documents: [texts], top_n, return_documents: false}`, each with the job's `request.provider` as `provider` when given, exactly as given, `allow_fallbacks` and every other key included (a query's hedge alone sends a copy with its `order` rotated, below). The child does not check the routing object's keys or values; OpenRouter judges them. The child sets only the headers `Authorization: Bearer <key>`, `Content-Type: application/json` and `User-Agent: kos-search/1`; `urllib` adds its own transport headers. The child calls through its own `urllib` opener, built with an empty `ProxyHandler({})`, so that no system or environment proxy is used, and a redirect handler that follows nothing: a 3xx answer ends the call as `bad_answer`. Certificates are verified as `urllib` does by default. Each call has a **deadline for the whole call**, from the first byte sent to the last byte read, enforced by the child (each socket operation is given the time left, and the body is read in pieces until the deadline), not `urllib`'s per-operation timeout, so a body that trickles in still ends at the deadline: 6.5 s for a query's embedding, 5.5 s for a query's rerank, 30 s for a filling batch or a probe. Each request sent is one `PROVIDER_CALL` event.

**Hedging, at query time only.** A query's embedding call sends its request and, when no answer has come 2.5 s after it was sent, one hedge; a query's rerank call likewise after 3.0 s. The call takes the first valid answer of the two and closes the other request (`PROVIDER_CALL status=abandoned`; its cost, which the provider may still bill, is unknown to the child). An answer that fails before the hedge's delay ends the call at once, with no hedge: the hedge is never a retry. When both requests fail, the call fails with the reason of the one that failed last. No call has more than one hedge; the filler and the probe never hedge. In the lab the hedge sent 1.43 embedding requests and 1.12 rerank requests a query (DEC-065).

**The hedge goes to the next provider.** When the job's `request.provider` has an `order` that is a list of two or more entries, the first request sends the routing as given, and the hedge sends a copy of it in which only `order` is rotated by one, its second entry first and its first entry last (`["A", "B", "C"]` becomes `["B", "C", "A"]`), every other key unchanged; so the hedge asks another upstream than the first request did, and when that upstream errors OpenRouter skips it as `allow_fallbacks` says. With no `request.provider`, no `order`, an `order` that is not a list or a list of one entry, the hedge's body is the first request's. The job's description is never changed: the copy is made for the hedge's body alone, and `request.provider` stays an object passed through, as the models configuration agreed (DEC-065). The probe and the filler send the order as given. A hedge's answer is taken like the first request's; for the rerank job a hedge answered by another upstream may order the passages differently from the first provider (the upstreams' scores differ, DEC-065), and the `upstream` of that call's `PROVIDER_CALL` events names which one answered.

**When a query's call passes its deadline.** The query answers without that job's part, for that query alone: an embedding past its deadline leaves the query without vectors (`engines.vectors: "timed_out"`; words and exact terms answer, and the reranker still runs over their fused order); a rerank past its deadline leaves the fused order (`engines.reranker: "timed_out"`). The job's state does not change for one such call: the measured tail is single spikes of the provider, and a cool-down would take meaning search away from the next 30 s of queries. Three query calls of one job in a row that pass their deadline make the job `unavailable` (`timeout`), as below; a query call of that job that answers in time resets the count.

**Embedding.** Documents (units and cards, each its indexed text) are sent as they are. A query sent to a model of the Qwen3 embedding family (`model` holding `qwen3-embedding`, casefolded) is prefixed with the child's constant `Instruct: Given a question, retrieve passages of personal notes that answer it`, a line break and `Query: `; another model gets the query alone. The dimension is `request.dimensions`, or, when absent, none is sent and the model's own is used (4,096 for `qwen/qwen3-embedding-8b`). An answer must give one vector per input, each index once, all of one length (equal to `dimensions` when sent); the child normalises them to unit length and stores them as float32. The index's `meta.model_id` is, for a cloud job, `cloud:` with its `provider`, the base URL's host and its `model` joined by `:` (so a stub serving the same model name never mixes its vectors into an index filled by the provider), and for the local provider its identity; the upstream that served a vector and the job's routing are not part of it, so an index filled through several upstreams of one model, or a change of `request.provider`, keeps its vectors: vectors of the same text from two upstreams of `qwen/qwen3-embedding-8b` were measured at a cosine of 0.9968 to 0.9981, interchangeable for ranking (DEC-065, `openrouter/pin.out`); `meta.dims` is the dimension. When a job that becomes ready has another `model_id` or dimension, the vectors are emptied and filled again. A job absent, refused, unavailable or failed leaves stored vectors in place, unused.

**One state per cloud job.** Each cloud job has one state, shared by its probe, the filler and queries: `not_configured`, `loading`, `ready`, `unavailable` or `failed`, with a reason in the last two. Every result of a call of that job, whatever its purpose, moves it, in the order the results arrive:

| Result of a call (probe, filler batch or query) | The job becomes | Cool-down |
|---|---|---|
| a valid answer | `ready` (from any state) | ends at once |
| 429 | `unavailable`, `rate_limited` | 30 s, or `Retry-After` |
| a 5xx | `unavailable`, `server_error` | 30 s, or `Retry-After` |
| no connection, refused, or a TLS failure | `unavailable`, `unreachable` | 30 s |
| the deadline passed: a probe or a filler batch, or the third query call of the job in a row | `unavailable`, `timeout` | 30 s |
| the deadline passed: a query call before the third in a row | unchanged (that query says `timed_out`) | unchanged |
| 401 or 403 | `failed`, `unauthorized` | 30 s |
| a 3xx, another 4xx, or an answer of the wrong shape | `failed`, `bad_answer` | 30 s |
| the key cannot be read (at start, or before a call after `failed`) | `failed`, `key_missing` or `key_file_unsafe` | 30 s |

- **`loading`** is the state from the child's start until its probe's first result. After ready the child sends the job's probe, which holds no note text: for the embed job `{model, input: ["probe"], dimensions?}` (no instruction), which also checks the key and learns the dimension; for the rerank job `{model, query: "probe", documents: ["probe"], top_n: 1, return_documents: false}`; each with the job's `request.provider` when given. No query calls a job while it is `loading`, and the filler starts only once the embed job has been `ready`.
- **The cool-down** gates query calls only. Every failed call of any purpose starts it again: it then ends 30 s after that failure, or after the answer's `Retry-After` when given, read as a number of seconds and held to at most 60 s (a `Retry-After` given as an HTTP date counts as 30 s). A valid answer of any call ends it. While it lasts, no query calls the job and every answer states the job's state at once; when it has ended and the job is still `unavailable` or `failed`, the next query calls the job, and its result moves the state as any other.
- **Recovery without a query.** While the embed job is `unavailable`, the filler retries its batch, and while either job is `unavailable` with no batch to retry the child sends its probe, waiting 1, 2, 4 … up to 60 s between attempts (the answer's `Retry-After` when given, at most 60 s); so a probe that failed at start is retried with no query. While a job is `failed`, the filler sends nothing and the child sends the probe every 60 s, reading the key file again first (a key that still cannot be read is no call). A job `failed` by its description is the exception: it has no probe and stays `failed` until the child restarts ("Jobs"). The backoff starts again at 1 s after the next valid answer. Recovery lasts for as long as the job stays configured; the next valid answer of any call makes the job `ready`, ends the cool-down, and the filler resumes.
- **A batch the provider always refuses.** One filler batch answered as a bad answer 6 times in a row stops the filler until the child restarts (`FILL_STOPPED reason=batch_rejected`). Each of those answers makes the job `failed` by the table, so the batch is retried after each recovery, about every 60 s. The job's probe goes on, its state keeps following the table, queries use the vectors already filled, and the stopped documents stay pending, so `engines.vectors` says `pending` while the job is `ready`. A module test covers it; no live criterion does.
- **Queries.** A query's call is never retried; its hedge is not a retry. A query uses a job only when it is `ready`, or after its cool-down while `unavailable` or `failed`.
- The events `MODEL_*` and `RERANKER_*` are logged when the state or its reason changes, never per call. A job that is `not_configured` at the child's start (absent, or refused with `model_not_configured`) logs its `MODEL_NOT_CONFIGURED` or `RERANKER_NOT_CONFIGURED` once then, each job its own, as the table of "Log" says.

There is no fallback across locality: a cloud job that cannot answer is never replaced by a local model. The local provider has its own states, below (`loading`, `ready`, `failed`), and no cool-down.

### The local embedding provider

Built and accepted before the jobs, and kept (DEC-065). Its weights are a local job's `weights`, the absolute path of a sentence-transformers folder (bge-m3 on the stands that use it). They come from the description, or from `SEARCH_EMBEDDING_MODEL` by the override rule of "Jobs". The child imports sentence-transformers and torch only for this provider, after checking the three offline flags (setting any that is missing, `offline_flags` in `JOBS_CONFIGURED`). After ready it loads the model (on MPS when present, else the processor) and fills the vectors of what is indexed; a load that fails leaves vectors `failed` with a reason (`model_unreadable`, `model_load_failed`) and words keep answering. The path is never logged or stored. Its identity is the first 16 hex digits of the SHA-256 of its `config.json`, its `modules.json`, and the names and sizes of its weight files (`*.safetensors`, `*.bin`); weights replaced by others of exactly the same names and sizes are not noticed (accepted). A query's vector comes from the model's own `encode_query`.

### Whose data reaches a cloud job

Only the synthetic layer: invented notes and invented queries. The owner's own data and the customer's material never do. The child cannot know an instance's layer and does not check it. Until the models configuration lands the rule rests on where a cloud job is set: the server passes a job only when the host's variables name it; nothing in the repository sets one; the only entries that do are the model stand's, outside the repository, over the invented corpus; `docs/deployment.md` says a cloud job is for an instance of invented data only. Once the configuration lands, it answers for the rule: it gives a cloud job only to an instance whose layer is `synthetic` and whose rule names text, transcripts and queries for all sources, and refuses it otherwise (`{"refused": "job_layer_not_allowed"}` or another validity reason, then `failed` here with that reason).

### The index

One SQLite file `<DATA_DIR>/search/index.sqlite3` (WAL), never inside the blob store, derived: deleting the `search` directory while the server is stopped and starting again rebuilds it from the pipeline's notes and the Lake. It holds, at least, these tables, which a Verifier reads read-only:

- `meta`: `index_version`, `cut_version`, `model_id` (or null), `dims`.
- `notes`: `content_id`, `note_content_id`, `epoch`, `kind`, `doc_type`, `topic`, `reader` (`compact`, `pdf`, `speech`, `office`, `fallback`), `reader_refusal` (a reason code or null), `units`, `cards`, `indexed_at`.
- `holders`: `content_id`, `file_id`: the content's holders now, as the server last sent them.
- `note_files`: `content_id`, `file_id`: every file the server has ever named as a holder of the content.
- `note_terms`: `content_id`, `field` (`people`, `organizations`, `places`, `tags`), `value` (casefolded, NFC, whitespace collapsed).
- `units`: `content_id`, `unit_id`, `ordinal`, `family` (`fragment`, `section`, `speech`, `slide`, `sheet`, `rows`, `heading`, `lead`), `anchor`, `note_start`, `note_end` (UTF-8 byte range in the note), `source_start`, `source_end` (the range in the family's own coordinates: the unmarked body of a compact note, the section body of a PDF note, the transcript of a speech note; null for the others), `decoding` (`none`, `backslash`, `entities`), `page_first`, `page_last`, `start_ms`, `end_ms`, `segment_first`, `segment_last`, `slide`, `sheet`, `sheet_name`, `columns` (`X-Y` or null), `row_first`, `row_last`, `context`, `text`.
- `cards`: `content_id`, `card_id` (the row's own ID, such as `b1`, `t3`, `k2`, `o1`, `credit-title`, `section-4`, `note`), `type` (`brief`, `contents`, `fact`, `outcome`, `credit`, `section`, `note`), `text`, `unit_id` (null for the note card).
- the words, exact and vector data of units and cards, in tables of the implementer's choosing.

### Cutting a note into units

No model call. The note's family gives the outer unit; the kind's structure and the size bound give the inner split. Every inner split falls back, in this order, to blank lines, line ends and finally a character boundary, so that no unit's `text` passes 2,000 UTF-8 bytes (Amendment 2026-12-21). Inside a line the cut falls after white space that follows punctuation, else after white space, else after punctuation, and only then on a character boundary. Marker prefixes are matched with any number (`mdfy-v3-N-` and so on).

| Note | Outer unit | Inner split | Location |
|---|---|---|---|
| Compact (`section_map_version` 3 or 4): text, DOCX, picture, HTML, EPUB, enriched PPTX/XLSX/CSV | fragment `§N` | inside the fragment, the office rules below where it holds slides, sheets or tables; else the fallback | anchor `mdfy-v3-N-fK`, or the slide or sheet anchor the unit starts under; slide; sheet; columns; rows |
| PDF section map with `fact_version: 1` | section | the fallback | anchor `mdfy-smap-N-K`; pages `first_page..last_page` of the section |
| Speech, base or guide v1–v3 | window of consecutive segments, closed before its span (first start to last end) would pass 60,000 ms or its text 2,000 UTF-8 bytes; a window holds at least one segment | a single segment over 2,000 UTF-8 bytes by the fallback | anchor `speech-sK` of the first segment; `start_ms` of the first, `end_ms` of the last; segment numbers |
| Base PPTX | slide, from its `## Slide N` line to the next | the fallback | `mdfy-pptx-N-sK`; slide |
| Base XLSX, CSV | sheet (XLSX), from its `## Sheet N` line to the next; the whole body (CSV) | the office rules below | `mdfy-xlsx-N-sK` / none; sheet number and name; columns; rows |
| Any other note, a PDF note without facts, or a note its reader refuses | ATX heading sections of the body after the YAML header | the fallback | none |

The office rules, inside a sheet, a slide, the CSV body or a compact fragment that holds them:
- A **table** is a Markdown table whose header's first cell is `#`. Its rows are cut into **row blocks** of at most 2,000 UTF-8 bytes. The first block of each table in the note holds the table's header and rule lines in its byte range; a later block of the same table holds only rows, and its indexed text repeats the header, the rule and the table's first row (which often holds the column names) in front of its rows. Each block records `columns` (the first and last column letters of the header) and `row_first`, `row_last` (the `#` values of its first and last rows).
- Every other piece of a sheet or of the CSV body (the `## Sheet` line, the `**Shape**` line, profile tables without `#`, `**Columns X–Y**` lines, `**A12** · …` long-cell paragraphs, the kept-rows line, and the `<!--mdfy-xlsx-N-rows-K-->` / `more-K` markers once removed) is cut by the fallback into **lead** units, consecutive pieces joined up to 2,000 UTF-8 bytes.
- Content of a PPTX or XLSX note before its first `## Slide` or `## Sheet` line is cut by the fallback into lead units too.

Text, coverage and identifiers:
- Note offsets are found from the note's own marker lines, each of which occurs once; the readers' ranges give the family coordinates.
- A unit's `text` is the note's bytes `[note_start, note_end)`, decoded, with the pipeline's own markup removed: fragment, section and guide markers, `<a id="…"></a>` anchors, the `mdfy-xlsx` row markers, the speech row's `- `, link and timecode prefix. `decoding` says what was decoded: `entities` (`&#NN;` of an ASCII punctuation character or `·`, in speech rows), `backslash` (a backslash before ASCII punctuation, in the notes of base converters other than text and in compact fragments of those kinds), `none` (a text note's own Markdown, and PDF section bodies, kept verbatim). A speech window's text is its segments' texts, as the speech reader returns them, joined by one space.
- Units of a note do not overlap. Together they cover every byte of the fragments of a compact note, the sections of a PDF note, the transcript rows of a speech note, the slides and sheets (lead units and row blocks) of a base office note, the CSV body, and the body of a fallback note, except the markup named above, blank lines and the line breaks between transcript rows. Repeated header lines are indexed text, never byte range. The guide, Time Contents, the visible PDF Contents, the evidence index and the speech timeline are not units.
- A unit's indexed text for words and vectors is its `context` line, then (for a later row block) the repeated header lines, then its `text`. `context` is the note's `topic` when it has one, then the title of the section, of the Contents topic that links the fragment first, of the Contents topics that reach the window's segments, the sheet's name, or the heading path, joined by ` · `.
- `unit_id` names the place: `f3`, `f3.2` (second piece of fragment 3), `s4`, `s4.1`, `w12-19` (segments 12 to 19), `slide4`, `slide4.2`, `sheet2.lead1`, `sheet2.cA-BL.r10-58`, `csv.cA-F.r2-120`, `lead1`, `h3`, `h3.1`; inside a compact fragment the fragment's ID comes first (`f3.sheet2.cA-F.r2-40`). An ID that would repeat within a note takes `.2`, `.3` in note order. The same note bytes give the same units and IDs.
- Cards: a compact or speech note's summary point (type `brief`), Contents topic (title, description, keywords), fact (statement and values), outcome (statement and qualifiers) and credit items — in a note of compact version 6 or speech version 5 they come from the header's `summary_points`, `topics`, `facts` and `outcomes` through the readers' entries (SPEC-073), in earlier versions from the visible rows; a PDF note's section entries (title, summary, keywords), facts and `document_credits`. Their text is the reader's decoded values. A card's `unit_id` is the unit holding the first byte of its first evidence span; a PDF section entry's is the section's first unit. The note card exists for a note with `topic`, `summary` or `tags`.
- A **bare value** is a fact or credit card whose text has at most 3 words, a word being a whitespace-separated run that holds at least one letter or digit (so the ` · ` between values is not one): a name, a date, a quarter. It is not a card: it is not in `cards`, no engine ranks it, and `notes.cards` and `NOTE_INDEXED.cards` do not count it. A fact with a statement, or with values of 4 words or more, and a credit such as a document's title of 4 words or more, stay cards. The cutting's version (`meta.cut_version`, 3 at the amendment) is raised with this rule, so an index of the earlier cutting is emptied and rebuilt at the next start.

### Following the notes and their files

The server feeds the child; the child reads nothing of the pipeline or the Lake.

- **Reconciliation**, at every start of the child and at every start of the pipeline's worker: the server pages through `PipelineView.items` (every content with a note: content ID, note digest, epoch), lists what the index holds (`GET /v1/notes`), and for each content whose note content ID or epoch differs or that is missing, reads the note (`PipelineView.note`) and sends it; a content the pipeline no longer has a note for, after a walk that completed without a read failure, is removed. A content with no note (an item `skipped / unsupported_source`, a failed conversion) is never indexed. It ends by sending the holders of every content (below).
- **Following**: between reconciliations the server reads `PipelineView.changes` at least every 2 s while both children are ready. It keeps a map from item ID to content ID, filled from the `items` pages; for an item it does not know, it reads the `items` pages after its last receipt. It sends each content a `note_written` event names. A feed whose position went back (a new store) starts a reconciliation.
- **Same note, new epoch**: a note sent with the indexed note content ID and another epoch updates the stored epoch only, without cutting again (`NOTE_EPOCH_UPDATED`); with the same epoch too, it changes nothing (`unchanged`). Another note content ID replaces the content's units and cards in one transaction.
- **Holders**: the server keeps every content's holders from its copy of the Lake (`Queries.allFiles` with `LakeStore.subscribe`, or a re-read at most every 2 s), and sends the contents whose holders changed, at most 1 s after the change is seen; the child replaces their `holders` rows and adds the file IDs to `note_files`. A Lake commit reaches the child's `holders` within 5 s.
- Notes are indexed one at a time. Words are searchable when the note's transaction commits; vectors are filled after, while the embed job is ready. Through a cloud job: at most 16 documents a request and at most 4 requests in flight; a query's calls are sent at once, never queued behind the filler's. Through the local provider: batches of at most 8 documents, sized by their characters with a seconds-per-character rate learnt while filling so that a batch takes about 0.5 s (the first batch, one document, measures the rate); the filler starts no batch while a query wants the model ("Sharing the local model").

### The `search` tool

A toolkit tool on the existing `/mcp`, in a toolkit of its own beside `processing` (answer in `structuredContent`), in a new file `apps/server/src/McpSearch.ts`; hints read-only, not destructive, idempotent, not open world; strict input.

Input:

```
{
  query: string,                          // 1–1,000 characters after trimming
  limit?: integer,                        // notes, 1–50, default 8
  unitsPerNote?: integer,                 // 1–10, default 3
  versions?: "current" | "all",           // default "current"
  filters?: {
    kinds?: [string],                     // the note header's kind: text pdf media image docx pptx xlsx csv html epub
    docTypes?: [string],                  // DOC_TYPES of src/memory_os/description.py
    people?: [string], organizations?: [string], places?: [string], tags?: [string],   // 1–20 values each, 1–200 characters
    fileIds?: [string],                   // 1–200
    contentIds?: [string]                 // 1–200, sha256: and 64 lowercase hex digits
  }
}
```

A field present with no value, a value out of range, an unknown kind or doc type, a malformed content ID or an unknown field is malformed: `-32602`. A file ID that names no file of the server's copy of the Lake, or an object that is not a file, refuses the call (`isError: true`, naming its place in the list and the operation ID), as `processing` does. The server's list of doc types is a copy of `DOC_TYPES`; a server test reads `description.py` and requires the two to be equal.

Filters, all applied by the child to the set of contents **before** any engine ranks, so that a filtered answer is never emptied by the engines' cut: within a field any value matches, fields combine by all; `people`, `organizations`, `places` and `tags` match a member of the note's header list exactly after casefolding, NFC and collapsing whitespace, so a base note without these lists never matches them; `fileIds` keeps the contents these files hold now (`holders`) and, with `versions: "all"`, those `note_files` names for them; `versions: "current"` keeps a content only when it has a holder; `"all"` keeps every indexed content.

Ranking, over the units and cards of the allowed contents. Each engine ranks up to 50 documents (units and cards): words (FTS5 BM25 over Russian and English Snowball stems), exact literal terms, vectors (cosine to the query's vector from the embed job). The exact-term rules, the min-max normalisation and the flat-list rule are the earlier engine's (`src/memory_os/search.py` at its tag `last-with-graph-and-search`: `exact_terms`, `by_exact`, `merge`, `is_flat`); its lift of a quoted phrase and its joining of twin fragments are not taken. Then:
1. Within one engine, each document's score is brought to 0..1 by min-max over that engine's list.
2. Within one engine, a unit's level is the **best** (not the sum) of its own document's level and the levels of the cards that point to it.
3. A unit's fused score is the sum over the engines of weight × level, with weights words 1, exact 1, vectors 2; an engine that cannot take part (no terms, vectors not ready) is left out.
4. The note card counts, under the same best-of rule in each engine, for one unit only: the note's unit with the highest fused score of step 3, or its first unit when no engine ranked any of its units. That unit's fused score is then computed again. So a note's score is never a sum over its cards, and a note with many cards gains nothing from their number.
5. **Selection.** A note ranks by its best unit; its units are taken in score order, up to `unitsPerNote`; the first `limit` notes, each with its taken units, form the answer's set of units. This step chooses units; it does not give the answer's order.
6. **The fused order.** Every unit of the answer's set, across all its notes, sorted by fused score from the highest. Units of equal fused score keep the order of step 5: the earlier note first, then the earlier unit within its note. This is the order the lab measured and the one the reranker reads.

Equal scores, so that a rebuilt index answers in the same order (AC-7): each engine orders documents of equal score by the document's stable key (content ID, kind, then the unit or card ID), never by a row number, which a rebuild changes; the vector engine weighs every document whose score equals the 50th's before it cuts at 50. In step 4, units of the note with equal fused scores are taken by their best place in any engine's list, then by unit ID. In step 5, units of equal fused score are ordered by their best place in any engine's list, then by unit ID; notes whose best units tie, by content ID. Step 6 is a stable sort over the order of step 5.

The answer's order and `rank`:
- **Without the reranker**, `rank` is the unit's place in the fused order, 1..N across all notes; it never rises as `score` falls.
- **With the reranker** (the rerank job is ready, the answer holds at least 2 units, and the call answers in time), the child sends the first 20 units of the fused order (all of them when fewer) in one rerank call: `query` is the query as the tool received it after trimming (the same text the engines get), without the embedding instruction; each document is the unit's indexed text, as embedded: its `context`, the repeated header lines of a later row block, its `text`, joined by line breaks; `top_n` is their count. The answer must score every document exactly once, else the call is `bad_answer`. A unit's `relevance` is its `relevance_score`, clamped to 0..1 and rounded to 6 digits. `rank` then runs over the scored units first, by `relevance` from the highest, equal values in fused order, and then every other unit in fused order.
- **The `notes` list** follows the smallest `rank` among each note's units, and each note's units are listed by `rank`. So a note's units are grouped together while `rank` runs across notes: the third unit of the first note may hold `rank` 5 while the second note's first unit holds `rank` 2. An agent that wants one flat list of passages sorts by `rank`. Without the reranker the notes' order is that of step 5.
- Reranking changes neither which notes nor which units the answer holds; it changes only `rank`, the order of `notes` and the order of units within a note.
- When the reranker does not run, the answer keeps the fused order, nothing is dropped, the call is not an error, and `engines.reranker` says why: `not_needed` (fewer than 2 units; it wins over every other state, so no call is made), `not_configured` (no rerank job, or `{"refused": "model_not_configured"}`), `loading` (its probe has not answered), `timed_out` (this query's rerank call passed its deadline), `unavailable` (rate-limited, a provider error, no connection, or three deadlines in a row, now or within the cool-down of "One state per cloud job"), `failed` (any other refusal, a malformed description, a job not built, no readable key, unauthorized, a bad answer, or the child's own code raised while reranking).
- `engines.vectors` says the same of the embed job: `used`, `pending` (the job is ready and some documents have no vector yet; those found are used), `loading`, `not_configured`, `timed_out` (this query's embedding passed its deadline), `unavailable`, `failed`. When it is anything but `used` or `pending`, no vector takes part and words and exact terms answer.

Sharing the local model. With the local provider, its model and the filler use the device under one lock. A query claims it for its query vector and goes before the filler: the filler starts no batch while a query waits, waiting up to about 2 s each time, so a stream of queries cannot stop the filling; a query waits at most about one batch (0.5 s) for a batch in hand. A cloud job takes no lock.

Answer:

```
{
  operationId: string,
  search: { state: "ready" } | { state: "starting" | "down" | "stopping", reason? },
  index: { notes, units, pendingNotes, pendingVectors, complete },   // complete: the first reconciliation finished and nothing is pending
  engines: { words: "used" | "no_terms", exact: "used" | "no_terms",
             vectors: "used" | "pending" | "loading" | "not_configured" | "timed_out" | "unavailable" | "failed",
             reranker: "used" | "not_needed" | "loading" | "not_configured" | "timed_out" | "unavailable" | "failed" },
  notes: [{
    contentId, note: { contentId, epoch, bytes },
    current: boolean, fileIds: [string],     // the content's holders, as the child holds them
    kind, docType: string | null, topic: string | null, score: number,   // the highest score of its units; notes come by their smallest rank
    units: [{
      unitId, family, anchor: string | null,
      range: { offset, bytes },              // UTF-8 bytes of the note: read_note's offset, and its page size
      page?: { first, last }, time?: { startMs, endMs }, segments?: { first, last },
      slide?, sheet?: { number, name }, columns?, rows?: { first, last },
      context, text, truncated,              // text: at most 800 characters of the unit's text
      rank,                                  // the unit's place in the answer's order, 1..N across all notes (see "The answer's order and rank")
      score,                                 // the fused score of steps 1-4, 0..4, comparable within the answer
      relevance?,                            // the reranker's 0..1, only on the units it scored
      matched: ["words" | "exact" | "vector"],
      via: ["unit" | "brief" | "contents" | "fact" | "outcome" | "credit" | "section" | "note"]
    }]
  }]
}
```

- A child that is not ready is an answer, not an error: `search.state` says so, `notes` is empty, `isError: false`.
- `rank` gives the order across notes; `score` keeps its meaning whether or not the reranker ran, so with `engines.reranker: "used"` a unit of lower `score` may come first, and without it `rank` follows `score`. `relevance` is never compared with `score`.
- `read_note` with a hit's `contentId`, `offset` = `range.offset`, `maxBytes` = max(`range.bytes`, 1,024) and `noteContentId` = `note.contentId` returns the unit's bytes first.
- An error nobody foresaw: `isError: true`, message naming the operation ID, never the error's text; logged once.
- `instructions` gains one part: `search` finds notes by words and meaning, returns the best passages grouped by note, each with its place in the note, readable with `read_note` from that offset; by default only the current versions of files are searched; results may be incomplete while `index.complete` is false; `rank` is a passage's place in the answer across notes, so sorting by `rank` gives one list from best to worst; when a reranker is configured it orders the best passages, and `engines.reranker` says whether it did; when meaning search or the reranker is unavailable, `engines` says so and words still answer.

### The child's interface (inside the server only)

On loopback with the bearer token; every request carries the server's operation ID in `X-Operation-Id`, which the child uses in its events. `GET /v1/status` (contract, index counts, each job's state, reason, provider, model and locality, and the local model's identity and device), `GET /v1/notes?after=&limit=` (content ID, note content ID, epoch), `PUT /v1/notes/{contentId}` (note content ID, epoch, the Markdown; answer `indexed` with counts, `epoch_updated` or `unchanged`), `DELETE /v1/notes/{contentId}`, `PUT /v1/holders` (for 1–1,000 contents, each content's holders, possibly none), `POST /v1/search` (query, filters, the allowed versions, file IDs, depth; answer ranked units by content, with `rank`, `relevance` and `engines.reranker`). A note that does not match its note content ID is refused (`note_digest_mismatch`).

### Log

Server: through `pipelineTrace`, functions `Search` (supervisor, follower) and `McpSearch` (the tool), with the rules of SPEC-061 on fields. Child: the module's text form `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value` on stderr, function names in lower case, every event with `operation_id` (UUID): the server's for work it asked for, the child's own for its start, `prepare`, each job's probe or model load and each vector-filling pass. The server relays them with this child's own list of fields. No event holds a query, note text, a file name, a path, a key, a key file's path, the key's variable name, a URL's path or query string, a job's `origin` or an error's message; values hold no spaces; the query is counted (`query_chars`, `query_terms`), never hashed, since a short query's hash can be guessed.

| Event | Imp. | Where | When, and its fields besides `operation_id` |
|---|---|---|---|
| `SEARCH_DISABLED` | 8 | server | `SEARCH_DISABLED=true` |
| supervisor events (`SPAWN`, `READY_VALIDATED`, `CHILD_EXIT`, …) | as the pipeline's | server | the child's start, exit, restart, with `child=search` |
| `SERVICE_READY` | 8 | child | listening: `port`, `index_notes`, `index_units`, `index_version`, `cut_version` |
| `INDEX_PREPARED` | 8 | child | `prepare`: `action` (`created`, `opened`, `emptied`), `reason` when emptied |
| `SEARCH_JOBS` | 8 | server | at each start of the child: `embed_job`, `rerank_job`, `key_file`, `key_name`, `embedding_model`, each `set` or `unset` |
| `JOBS_CONFIGURED` | 9 | child | at start: `embed`, `rerank` (`configured`, `not_configured` (no description, or `model_not_configured`), `refused` (any other refusal), `malformed_job`, `job_not_run`, `override_provider_mismatch`), `embed_provider`, `embed_model`, `embed_locality`, `rerank_provider`, `rerank_model`, `rerank_locality` (`-` when none), `key_file` (`named`, `absent`), `key_name` (`named`, `absent`), `key_readable` (`true`, `false`, or `-` when no cloud job), `key_reason` (`key_missing`, `key_file_unsafe`, or `-`), `offline_flags` (`given`, `set_by_child`) |
| `MODEL_NOT_CONFIGURED` / `MODEL_LOADING` / `MODEL_READY` / `MODEL_UNAVAILABLE` / `MODEL_FAILED` | 8/8/9/10/10 | child | the embed job's: `provider`, `model`, `locality`, `dims`, `load_ms` (to ready: the probe, or the local load), and for the local provider `model_id`, `device`; `UNAVAILABLE` and `FAILED`: `reason`, `retry_after_ms` (the cool-down left), `purpose` (of the call whose result moved the state, `key` when the key could not be read, or `config` when the description made the job `failed`), and `error_class` for a local load. Logged when the state or its reason changes, not per call. `NOT_CONFIGURED`: exactly once, at the child's start, when the embed job is `not_configured`; `reason=model_not_configured` for that refusal, and no `reason` when no job was given. A description that makes the job `failed` ("Jobs") logs `MODEL_FAILED` once at start with that `reason` and `purpose=config` |
| `RERANKER_NOT_CONFIGURED` / `RERANKER_LOADING` / `RERANKER_READY` / `RERANKER_UNAVAILABLE` / `RERANKER_FAILED` | 8/8/9/10/10 | child | the rerank job's, likewise: `provider`, `model`, `locality`, `load_ms`; `reason`, `retry_after_ms`, `purpose`. `NOT_CONFIGURED`: exactly once, at the child's start, when the rerank job is `not_configured`, with `reason` as for the embed job's; `FAILED` with `purpose=config` likewise; never per query (the answer's `engines.reranker: "not_configured"` says it per query) |
| `PROVIDER_CALL` | 8, 10 when it fails | child | every request sent to a cloud job: `job` (`embed`, `rerank`), `purpose` (`probe`, `query`, `fill`), `provider`, `model`, `host` (the base URL's host), `upstream` (the answer's `provider`, letters, digits and `_` only, at most 32, or `-`), `status` (the HTTP status, `timeout`, `unreachable` or `abandoned`, the hedge's loser), `attempt` (for a query call 1, or 2 for its hedge; for a filler batch or a probe, its attempt since the last valid answer), `documents`, `tokens`, `cost` (the answer's `usage.cost`, written with at most 10 significant digits, for example `4.8e-07`; a sum of costs the same way; or `-`), `elapsed_ms` |
| `RECONCILE_STARTED` / `RECONCILE_FINISHED` | 8/9 | server | `trigger` (`search_ready`, `pipeline_ready`, `feed_reset`); `pipeline_notes`, `indexed_before`, `sent`, `epoch_updated`, `unchanged`, `removed`, `failed`, `holders_sent`, `elapsed_ms` |
| `NOTE_SENT` | 8 | server | `digest`, `epoch`, `note_sha256`, `outcome` (`indexed`, `epoch_updated`, `unchanged`), `elapsed_ms` |
| `NOTE_SEND_FAILED` | 10 | server | `digest`, `reason` (`note_unavailable`, `note_digest_mismatch`, `search_unavailable`, `refused`), `retryable` |
| `HOLDERS_SENT` | 8 | server | `contents`, `files`, `elapsed_ms` |
| `NOTE_INDEXED` | 9 | child | `digest`, `epoch`, `note_sha256`, `reader`, `units`, `cards`, `replaced` (bool), `elapsed_ms` |
| `NOTE_EPOCH_UPDATED` | 9 | child | `digest`, `from_epoch`, `epoch`, `note_sha256` |
| `NOTE_READER_REFUSED` | 9 | child | `digest`, `reader`, `reason` (the reader's code or error class); followed by the fallback |
| `NOTE_REMOVED` | 8 | child | `digest`, `units` |
| `VECTORS_FILLED` | 8 | child | `count`, `pending`, `elapsed_ms`, `per_second`, and for a cloud job `requests`, `retries`, `cost` |
| `FILL_STOPPED` | 10 | child | `reason` (`batch_rejected`), `documents`, `attempts`: one cloud batch refused as a bad answer 6 times in a row (each refusal makes the job `failed`, so the batch is retried after each recovery, about every 60 s); the filler stops until the child restarts; the job's probe goes on, and queries use the vectors already filled |
| `QUERY_ANSWERED` | 9 | child | `query_chars`, `query_terms`, `allowed_contents`, `words`, `exact`, `vector` (candidates each), `notes`, `units`, `elapsed_ms`, `vectors` (the answer's `engines.vectors`), `vector_ms` (the query's vector and the vector ranking), `embed_ms` (the query's embedding call, 0 when none), `embed_requests` (0, 1 or 2), `reranker` (the answer's `engines.reranker`), `reranked` (units scored), `rerank_ms` (0 when not called), `rerank_requests` (0, 1 or 2), `cost` (the query's calls together, or `-`) |
| `MCP_SEARCH_READ` | 9 | server | `query_chars`, `filters` (count of fields), `versions`, `notes`, `units`, `vectors`, `reranker`, `complete`, `elapsed_ms` |
| `MCP_SEARCH_UNAVAILABLE` | 9 | server | `state`, `reason` |
| `MCP_SEARCH_REFUSED` | 9 | server | `reason` (`unknown_file`, `not_a_file`), `index` |
| `MCP_SEARCH_FAILED` / `QUERY_FAILED` | 10 | server / child | `reason`, `error_class`; the child's `reason` when its own code raised inside an answer it still gives: `vector_failed`, `rerank_failed` (a provider's failure is its `PROVIDER_CALL` and the job's state, not this) |

A `cost`, a single answer's `usage.cost` or a sum of several, is written with at most 10 significant digits (Python's `format(x, ".10g")`, for example `0.0051366`, `4.8e-07` or `0.00320048`). A hedge's loser has `cost=-`.

### Performance (targets; the stand measures them)

- Ready window: the child is ready within the server's 30 s window on every start; the jobs' probes and the local model's load run after ready and are reported, not bounded.
- Indexing: words searchable within 2 s of a note of up to 100 kB arriving (`NOTE_INDEXED.elapsed_ms`). Vectors through the cloud job at the measured rate (the lab's 1,036 documents in 71.1 s at 16 a request and 4 requests in flight, about 15 a second); through the local provider as measured before (about 34 a second on MPS, 12 on the processor, on a quiet machine).
- Query, the child's `QUERY_ANSWERED.elapsed_ms`, with both cloud jobs ready, nothing pending and the hedges of "Jobs": median at most 4.0 s, 95th percentile at most 10.0 s, and no answer above 13.0 s (the two deadlines, 6.5 and 5.5 s, plus the local work); at most 3 answers of 50 that lack a job's part, that is whose `engines.vectors` is not `used` or whose `engines.reranker` is neither `used` nor `not_needed` (`timed_out`, and the `unavailable` that the third deadline in a row brings, count alike: counting `timed_out` alone would hide a run of deadlines behind its cool-down; the two runs of the real child in DEC-065's amendment had 9 and 12 answers `unavailable` for vectors beside their `timed_out` ones, `pinned/child---PrimeIntellect.log` and `pinned/child-DeepInfra-PrimeIntellect.log`). While vectors fill: 95th percentile at most 11.0 s (not measured: a margin for the filler's local writes and the provider's load). With no job configured, or with both jobs within their cool-down: 95th percentile at most 1.0 s. The basis: without a hedge the lab measured a median of 3.51 s and a p95 of 21.5 s end to end, the tail being the embedding's (p95 20.1 s), on both upstreams, pinned or not; with hedges at 2.5 s and 3.0 s the embedding's p95 was 5.95 s (max 6.17 s) and the rerank's 4.67 s (max 5.30 s), so with both hedged a query should take about 2 s plus 1.6 s in the median and stay under 10 s at the 95th percentile. These are the provider's times, not the machine's. A miss is reported with `embed_ms`, `rerank_ms`, the requests per call and the upstreams that served it.
  - The second live acceptance missed two of these with both jobs routed by OpenRouter alone (`acceptance2/ac17-both.out`, `acceptance2/ac17-both2.out`): run 1 a median of 5.17 s, p95 8.86 s, max 11.49 s, 11 answers of 50 `timed_out` (10 vectors, 1 reranker); run 2 a median of 4.10 s, p95 7.74 s, max 12.01 s, 10 `timed_out` (7 vectors, 3 reranker); `embed_ms`'s p95 was the 6.5 s deadline itself in both, so the embedding's tail decided both. The targets are kept: the hedge to the next provider (above) is the measured answer to that tail, 0 of 40 query embeddings past the deadline against 9 of 40 routed by OpenRouter, in one interleaved window (`openrouter/hedge2.out`). The measurement is small and the providers vary: earlier that day, routed by OpenRouter, DeepInfra's embedding median was 0.94 s (n=8) and Nebius's 2.91 s (n=16) (`openrouter/embprov.out`); in the evening DeepInfra's was 2.56 s routed (n=29) and 3.93 s pinned (n=57), Nebius's 1.15 s (n=34) (`pinned/upstream-latency.txt`); that is why the stands' embed order puts the provider that was faster in the last measurement first and the other second, and why an order is a stand's setting, changed without a code change. Every timed run with a cloud job therefore reports its local hour and the upstreams that answered, first requests and hedges apart, beside its load average.
- Load. Every timed run records the machine's 1-minute load average at its start and end beside its figures. A words-only or local run during which it is above the machine's number of logical processors is reported and repeated, not judged.
- Cost, from the answers' `usage.cost`; reported, not bounded. A rerank of 20 units cost $0.0016 a question on the stand's questions and $0.0036 to $0.0057 for 20 long units; a query's embedding about $0.0000005; the lab's 1,036 vectors were estimated at about $0.0003 (not recorded in the lab's output). Hedging is paid: in the lab the hedge sent 1.43 embedding requests and 1.12 rerank requests a query, and the provider may bill a request the child abandons, so a query's rerank costs up to about 12% more (about $0.0018 on the stand's questions) and its embedding a negligible amount more.
- Index size: measured and reported in bytes per unit or card; a vector of 4,096 dimensions is 16 KiB.

## Acceptance criteria

The stand. A server of this change, started from its worktree by entries of the outside `.claude/launch.json` (not in the repository), on free ports, with a new empty `DATA_DIR` and `BLOB_DIR` outside the repository, and a new watched folder outside both, added with `POST /folders`. The entries load the stand's preload with `node --import <repository>/apps/mdfy-pipeline/scenarios/search_stand_preload.mjs src/main.ts`: a test-only file added with this change that subscribes to `knowledge-os.pipeline.driver` (`Pipeline.ts:17,120-125`), takes `reprocess` commands as JSON files from the directory named by `KOS_SEARCH_STAND_COMMANDS` and writes each answer beside it; it opens no port and is loaded by the stand only. The variables' values live in the launch entries, never in the repository.

- **Model stand:** `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB` naming `qwen/qwen3-embedding-8b` (no `dimensions`, so 4,096) and `qwen/qwen3-reranker-8b` at `https://openrouter.ai/api/v1`, `provider: "openrouter"`, `locality: "cloud"`, with the routing `request: {"provider": {"order": ["Nebius", "DeepInfra"], "allow_fallbacks": true}}` for the embed job and `request: {"provider": {"order": ["PrimeIntellect", "Fireworks"], "allow_fallbacks": true}}` for the rerank job (DEC-065's amendment: the first rerank provider fixed so that answers repeat, the second provider of each order taking the hedge so that the tail is bounded; with fallbacks allowed a provider that errors is skipped, and OpenRouter may then serve a request from another upstream of the model, which `upstream` names), and `SEARCH_KEY_FILE` naming the owner's key file with `SEARCH_KEY_NAME` naming the variable that holds the key in it (the entry holds the path and the name only, never the key); no `SEARCH_EMBEDDING_MODEL`; the pipeline's text role (`MEMORY_OS_TEXT_MODEL`, `MEMORY_OS_TEXT_ENDPOINT`, `gpt-6.1-terra` at the OpenAI endpoint, invented data only) and `OPENAI_API_KEY`; `MEMORY_OS_WHISPER_MODEL` (and `MEMORY_OS_WHISPER_GPU` as wanted), `MEMORY_OS_LOCAL_DOCUMENT_PANDOC`; the speech roles with `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` naming only the invented recording.
- **Model stand without the reranker:** a second entry, the model stand's in every variable, data directory and port, except that it does not set `SEARCH_RERANK_JOB`; AC-16 and AC-19 restart the model stand with it for their runs without the reranker, and then with the model stand's own entry again.
- **Base stand:** `MEMORY_OS_WHISPER_MODEL` (and `MEMORY_OS_WHISPER_GPU`), `MEMORY_OS_LOCAL_DOCUMENT_PANDOC`, both local; no `SEARCH_*` job, key file or model, no `OPENAI_API_KEY`, no text, page or speech-text role: notes stay base, vectors and the reranker `not_configured`. AC-13 and AC-19 restart it with the variables they name, through an entry of the base stand that can set each of `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME` and `SEARCH_EMBEDDING_MODEL` (the last naming the local bge-m3 folder, or an empty directory, as a case asks), each from a value the Verifier writes outside the repository before the restart.
- **Stub provider:** for AC-13 and AC-19, a small HTTP server of the Verifier's own, outside the repository, on `127.0.0.1`, that answers `/embeddings` and `/rerank` in the provider's shape with invented vectors and scores, or, as the Verifier switches it, with 429 and `Retry-After`, 500, a slow answer (its status and headers at once, its body trickled over the given time), 401, a 302 to another path of its own, or an answer that misses an index; it records the method, path, headers' names and bodies it receives, and whether the `Authorization` value equals the invented key it expects. A job naming it has `base_url` `http://127.0.0.1:<port>` and the model of the stand's job. A case that names the stub gets an invented key file made for the test, never the owner's, since the key travels to the stub in plain HTTP: a regular file of the Verifier's user, mode `0600`, outside the repository, whose first line names another variable with another invented value and whose second line is `SEARCH_TEST_KEY=<invented key>`, with `SEARCH_KEY_NAME=SEARCH_TEST_KEY`.
- **The corpus**, invented and kept outside the repository: the earlier engine's 30 stand files (tag `last-with-graph-and-search`, `tests/stand/corpus`: 18 Markdown, 3 DOCX, 2 CSV, 6 JSON, 1 ICS) and the invented chat page `messages.html` of its search measurement; plus at least one invented PDF of three or more pages with a text layer, the invented meeting recording of `scenarios/speech_fixtures.py`, one PPTX of three or more slides, one XLSX of two sheets (one with at least 60 rows, one wider than 64 columns), and one CSV of at least 200 rows. The stand corpus and its question sets hold a name on the repository's list of forbidden strings, so they, their notes and every output quoting them stay outside the repository; committed tests use other invented text.

The Verifier calls `/mcp` as the Verifier of SPEC-061 does, takes file IDs from `list_objects` (`system:file`), reads the pipeline's store (`<DATA_DIR>/mdfy-pipeline/door.sqlite3`) and the index (`<DATA_DIR>/search/index.sqlite3`) read-only with SQLite, reads the server's stderr, finds the child's process with `ps`, and reprocesses through the stand's preload.

### AC-1 · The server starts, supervises and restarts the search child without waiting on the model

- **Verified by:** start the model stand; read the log; `kill -9` the child's Python process and at once place a new invented Markdown file; wait for `index.complete`.
- **Passes when:** `READY_VALIDATED` for `child=search` comes within 30 s of its `SPAWN` on each start, and `MODEL_READY` and `RERANKER_READY` after it, each with `provider=openrouter`, its `model`, `locality=cloud` and `load_ms`, `MODEL_READY` with `dims=4096`; after the kill the supervisor logs the exit and a new start within its backoff; the index's `notes` rows survive; the new file's note is indexed exactly once (by the reconciliation, `sent` = 1, or by the follower) and no other note is sent; `search` answers again.
- **Trace:** `SPAWN`, `SEARCH_JOBS`, `JOBS_CONFIGURED`, `READY_VALIDATED`, `SERVICE_READY`, `MODEL_LOADING`, `PROVIDER_CALL job=embed purpose=probe`, `MODEL_READY`, `RERANKER_LOADING`, `PROVIDER_CALL job=rerank purpose=probe`, `RERANKER_READY`, `CHILD_EXIT`, `RECONCILE_STARTED`, `RECONCILE_FINISHED`.

### AC-2 · Nothing leaves the machine but the two jobs' calls to their base URL, and no key or text is exposed

- **Verified by:** on the model stand, during the indexing and during 20 queries, `lsof -nP -i -a -p <child pid>` every second, beside the addresses the base URL's host resolves to during the run; `ps eww -p <child pid>`; the child's start events and `PROVIDER_CALL` events; a search of the server's stderr for the 20 queries' texts, for the key (read from the key file inside the Verifier's own command and never printed), for the key file's path, and for `openrouter.ai/api`; on the base stand, the same `lsof` during 10 queries.
- **Passes when:** on the model stand the child holds no socket but its listener on `127.0.0.1`, connections from loopback, and TCP connections to port 443 of the base URL host's addresses; every `PROVIDER_CALL` has `host=openrouter.ai`; its start environment has `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME`, and no `OPENAI_API_KEY`, no `MEMORY_OS_*`, no proxy variable and no variable whose value holds the key; `JOBS_CONFIGURED` says both jobs `configured`, `locality` `cloud`, `key_file=named`, `key_name=named`, `key_readable=true`, `key_reason=-`; none of the searched strings, nor the key's variable name, is in the log; on the base stand the child holds no socket but its listener and loopback connections, and logs no `PROVIDER_CALL`.
- **Trace:** `SEARCH_JOBS`, `JOBS_CONFIGURED`, `PROVIDER_CALL`.

### AC-3 · Without the child, search says so and the rest of the app is unchanged

- **Verified by:** start the base stand with `SEARCH_DISABLED=true`; call `search`, `processing`, `read_note`; then start it without the flag and call `search` within the child's first second (before `READY_VALIDATED`).
- **Passes when:** each `search` answer has `isError: false`, `notes: []` and `search.state` `down` with `reason: disabled`, then `starting`; the pipeline converts the corpus as without search; `processing` and `read_note` answer as SPEC-061 says.
- **Trace:** `SEARCH_DISABLED`; `MCP_SEARCH_UNAVAILABLE`.

### AC-4 · Every note the pipeline holds is indexed, and a new note becomes searchable

- **Verified by:** on the model stand after the corpus is final: compare `door.sqlite3` (contents with a note: `sha256`, `note_sha256`, `epoch`) with the index's `notes`; then place a new invented Markdown file of about 10 kB holding an invented marker word and call `search` with that word every second.
- **Passes when:** the index holds exactly the pipeline's contents with a note, with the same note content IDs and epochs; the 6 JSON and 1 ICS files (`skipped / unsupported_source`) have no `notes` row; `index.complete` is true; the new file's note is in the answer at most 30 s after its `note_written` event's time, first in `notes`, its unit holding the marker, `matched` containing `words`.
- **Trace:** `RECONCILE_FINISHED` with `pipeline_notes` equal to the count of `notes` rows; `NOTE_SENT`, `NOTE_INDEXED` for the new note, carrying the same `operation_id`.

### AC-5 · A new note of a content replaces the old one; the same note in a new epoch only moves the epoch

- **Verified by:** through the stand's preload: on the model stand, `reprocess` of an enriched corpus content with `step: describe`; on the base stand, `reprocess` of a base text content with `step: full`. Search a word of each note before and after.
- **Passes when:** model stand: after the new `note_written`, the hit's `note.contentId` and `note.epoch` are the new note's, and the content's `units` rows are all of the new cutting, their count equal to `NOTE_INDEXED`'s `units`. Base stand: the note's bytes are unchanged, the index's `notes.epoch` is the new epoch, the `units` rows are byte for byte the same rows as before, and the hit's `note.epoch` equals `read_note`'s for the same content.
- **Trace:** `NOTE_INDEXED replaced=true`; `NOTE_EPOCH_UPDATED`.

### AC-6 · Versions and files: current by default, older kept and marked, one content in several files

- **Verified by:** copy one corpus file under a second name in the folder; then overwrite the first file with new invented text; search a word only the old text holds, with `versions` omitted and with `"all"`, and with `filters.fileIds` naming the first file; move the copy to the trash in the app and search again. Each search at least 5 s after the Lake change it follows.
- **Passes when:** before the overwrite one note answers with both file IDs in `fileIds`; after it, the default search still finds the old content through the copy only (`fileIds` = the copy); after the copy is trashed, the default search does not return the old content and `"all"` returns it with `current: false` and `fileIds: []`; the new text is found with the first file's ID; the `fileIds` filter with `"all"` returns both contents of the first file.
- **Trace:** `HOLDERS_SENT` after each Lake change; `QUERY_ANSWERED` with `allowed_contents` one fewer in the default call after the trash.

### AC-7 · The index is derived and rebuilds the same units

- **Verified by:** on the base stand, save `select content_id, unit_id, note_start, note_end, sha256(text)` of `units` (the digest computed by the Verifier) and the answers of 10 fixed queries; stop the server; delete `<DATA_DIR>/search`; start; wait for `index.complete`; repeat. Then stop the server, set `meta.cut_version` to another value with SQLite, and start.
- **Passes when:** the rows are equal and the 10 answers list the same notes and units in the same order; with the other `cut_version` the index is emptied and rebuilt to the same rows.
- **Trace:** `INDEX_PREPARED action=created`, then `action=emptied reason=cut_version`; `RECONCILE_FINISHED` with `sent` equal to the pipeline's notes.

### AC-8 · Every unit is an exact, bounded, non-overlapping passage of its note

- **Verified by:** a Verifier's own script over both stands: for every `units` row, read the note from `door.sqlite3`, take its UTF-8 bytes `[note_start, note_end)`, remove the markup named in "Cutting", decode by `decoding`; check coverage against the readers' own output and the office rules.
- **Passes when:** for every unit the decoded slice equals `text` (whitespace runs compared as one space); `text` has at most 2,000 UTF-8 bytes; for `entities` units, `text` equals the speech reader's segment texts joined by one space; a note's units are in byte order without overlap and their IDs are unique; every byte of the parts named in "Cutting" lies in some unit, except markup, blank lines and the line breaks between transcript rows; every hit returned by AC-4 to AC-13's calls has `range` equal to its unit's row; `read_note` with the hit's `range.offset`, `maxBytes` and `noteContentId` returns a page that starts with the unit's bytes.
- **Trace:** `NOTE_INDEXED` per note with `units` equal to its rows.

### AC-9 · Each kind is cut by its own structure and keeps its location

- **Verified by:** the index rows of these notes, one each, read on the stand where it exists: an enriched text note with several fragments and one of more than 2,000 UTF-8 bytes (model stand); the PDF note; the speech note on both stands; the PPTX, XLSX and CSV notes on both stands (base, and enriched where the text role enriched them); a base Markdown note with headings (base stand).
- **Passes when:** text: one unit per fragment of at most 2,000 UTF-8 bytes, the long fragment split into `fK.1`, `fK.2`… with the fragment's anchor; PDF: units per section with `page_first..page_last` equal to the section's pages in `section_toc` and the section's anchor; speech: windows of at most 60,000 ms between the first segment's start and the last one's end (or a single longer segment), `start_ms` and `segment_first` equal to the first segment's timeline values, anchor `speech-sK`, and the same windows on both stands when the two notes' `transcript_sha256` are equal; PPTX: units per slide with the slide number and its `mdfy-pptx-N-sK` anchor; XLSX: lead units per sheet and row blocks with `columns`, `row_first..row_last` equal to the `#` values of the block's first and last rows, the sheet's name, the wide sheet's column groups in distinct unit IDs, and in every later block's indexed text the header, the rule and the table's first row; CSV: row blocks likewise; Markdown: units per heading section with the heading path in `context`.
- **Trace:** `NOTE_INDEXED` with `reader` `compact`, `pdf`, `speech`, `office` and `fallback` respectively.

### AC-10 · A hit on a guide row returns the body unit the row cites

- **Verified by:** on the model stand, for 6 guide rows (a Brief, a Contents topic, a fact with a statement and an outcome of a compact note; a section entry and a fact with a statement of the PDF note; one row of the speech note), search the row's own text with `unitsPerNote: 10`; then a Verifier's script counts, with the pipeline's readers, the fact and credit rows of at most 3 words of every note and reads the index's `cards`.
- **Passes when:** each answer includes the unit holding the first byte of the row's first evidence span (the section's first unit for a section entry), with the row's type in `via`; that unit's `range` lies in the same fragment, section or window the row's link names; the readers give at least one bare value on the model stand, and no `cards` row of type `fact` or `credit` has at most 3 words; `meta.cut_version` is the raised one.
- **Trace:** `QUERY_ANSWERED`.

### AC-11 · The note card finds a note by its topic and tags

- **Verified by:** on the model stand, search a note's `tags` value and a phrasing of its `topic` that shares no stem with its body (chosen by the Verifier from the header).
- **Passes when:** the note is in the first 3 `notes`, with `note` in `via` of its first unit; on the base stand the same note's units have no `note` in `via`.

### AC-12 · Filters narrow the answer and never empty it while matching notes exist

- **Verified by:** on the model stand, search one common word with each filter alone and in pairs: `kinds` (`pdf`; `docx`, `csv`), `docTypes`, `people`, `organizations`, `places`, `tags` (values taken from a header, given in another letter case), `fileIds`, `contentIds`; one value that no note has; a `fileIds` value that is no file. Also `kinds: ["pdf"]` with a word that more than 50 units of other kinds hold.
- **Passes when:** every returned note satisfies every given filter (checked against its header and the Lake); each filter returns at least one note where the corpus has a matching note holding the word, including the last case; the absent value returns `notes: []` with `isError: false`; the unknown file ID is refused with `isError: true` naming its place in the list.
- **Trace:** `QUERY_ANSWERED` with `allowed_contents` equal to the matching contents; `MCP_SEARCH_REFUSED reason=unknown_file`.

### AC-13 · Meaning and words work together, and each state of the embed job is stated without text

- **Verified by:** on the model stand, 3 Russian questions about the English README of the corpus (from the cross-language set), and one query while `VECTORS_FILLED` reports `pending` above 0 (a freshly emptied index). On the base stand, a query whose words are in a note; then the base stand restarted in turn with (a) `SEARCH_EMBEDDING_MODEL` naming the local bge-m3 folder beside, in turn, `SEARCH_EMBED_JOB` = `{"refused":"model_not_configured"}`, `{"refused":"job_layer_not_allowed"}` and `{"provider":"openrouter"}` (malformed); then `SEARCH_EMBEDDING_MODEL` beside the stub's embed job (below, case (d)); then the stub's embed job with `"request": null` and no `SEARCH_EMBEDDING_MODEL`; (b) the model stand's embed job with, in turn: `SEARCH_KEY_FILE` naming a missing file; an invented key file of mode `0644`; a symbolic link to an invented key file of mode `0600`; an invented key file of mode `0600` holding only a line for another variable; the stub's invented key file with `SEARCH_KEY_NAME` unset; (c) an embed job whose `base_url` is `http://127.0.0.1:<a closed port>`; (d) an embed job on the stub provider, with the stub's invented key file and `request: {"provider": {"order": ["StubA", "StubB"], "allow_fallbacks": true}}`, its filling finished, switched while queries run to 429 with `Retry-After: 5`, to 500, to answers trickled over 35 s, to 302, to 401, to a wrong-length answer, each kept until the cool-down has been seen to hold, and back to valid answers; (e) no job and `SEARCH_EMBEDDING_MODEL` naming the local bge-m3 folder, then an empty directory; then, with no `SEARCH_EMBEDDING_MODEL`, a local job in `SEARCH_EMBED_JOB` in SPEC-064's form (`{"provider":"<a name>","protocol":"sentence-transformers","weights":"<the bge-m3 folder>","locality":"local","origin":"file"}`), then the same with `weights` naming an empty directory, then with a relative `weights`; then the first local job beside `SEARCH_EMBEDDING_MODEL` naming an empty directory. Each case is searched with the same query at least twice, 2 s apart; in (d) every 2 s.
- **Passes when:** the cross-language questions find the README's unit in the first 3 notes with `vector` in `matched`; while vectors are pending `engines.vectors` is `pending` and `index.complete` is false. On the base stand `engines.vectors` is `not_configured` and the note is found by words.
  - (a) In turn:
    - `used`, with `JOBS_CONFIGURED embed=configured embed_locality=local`, the local model loaded (`MODEL_LOADING`, then `MODEL_READY`) and no `PROVIDER_CALL`: beside `{"refused":"model_not_configured"}` the override stands for the `env_embed` description of "Jobs";
    - `failed`, with `embed=refused` and `MODEL_FAILED reason=job_layer_not_allowed purpose=config` once;
    - `failed`, with `embed=malformed_job` and `MODEL_FAILED reason=malformed_job purpose=config` once;
    - `failed`, with `MODEL_FAILED reason=override_provider_mismatch purpose=config` once.
    
    In the last three cases there is no `PROVIDER_CALL` and no `MODEL_LOADING`: the local model is never loaded, and every answer says the state at once. With `"request": null` the job turns `ready` and the answer says `used`; the stub recorded requests with no `provider` field and no `dimensions`.
  - (b) `failed` each time, with `MODEL_FAILED reason=key_missing`, `key_file_unsafe`, `key_file_unsafe`, `key_missing` and `key_missing` in that order; no `PROVIDER_CALL`.
  - (c) `unavailable`, `MODEL_UNAVAILABLE reason=unreachable` once; the second answer within 1 s and without a `PROVIDER_CALL purpose=query`; `PROVIDER_CALL purpose=probe` repeats at growing intervals of at most 60 s with no query.
  - (d) The states follow the table of "One state per cloud job": `unavailable` with `rate_limited` and `server_error`; with the trickled answers, each query answers within 7.5 s with `engines.vectors: "timed_out"` and a hedge (`PROVIDER_CALL attempt=2`) sent about 2.5 s after the first request, and the job's state unchanged by the first two, until the third in a row makes it `unavailable` with `timeout`; `failed` with `bad_answer` (302, and the stub recorded no request to the redirect's path), `unauthorized`, and `bad_answer`. While the stub keeps failing, no `PROVIDER_CALL purpose=query` comes within 30 s of the job's last failed call (5 s after the 429 with `Retry-After: 5`) and every answer in that time states the job's state at once; probes go on at the intervals of "Recovery without a query", every 60 s while `failed`. Once the stub answers again, the first valid answer of any call makes the job `ready` (`MODEL_READY`), the next answer says `used` and `pending_vectors` stays 0. The stub recorded queries beginning with the instruction, documents and the probe without it, no `dimensions`; `provider` equal to the job's routing in every probe, filler batch and first request of a query, and `{"order": ["StubB", "StubA"], "allow_fallbacks": true}` in every hedge (`PROVIDER_CALL attempt=2`); the `Authorization` value equal to the invented key of the file's second line, and, besides `Authorization`, `Content-Type` and `User-Agent`, only the headers the transport adds itself (`Host`, `Content-Length`, `Connection`, `Accept-Encoding`).
  - (e) Through the base stand's entry that sets `SEARCH_EMBEDDING_MODEL`; the second acceptance could not run its first two cases for want of one. In turn:
    - `used`, with `JOBS_CONFIGURED embed_locality=local embed_provider=env_embed` and no `PROVIDER_CALL`;
    - `failed`, with `MODEL_FAILED reason=model_unreadable` once;
    - `used`, with `embed_provider` the description's name and the same `model_id` as in the first case;
    - `failed`, `model_unreadable`;
    - `failed`, `model_unreadable`, with no model load;
    - `failed`, `model_unreadable` (the override replaced the description's weights).
  - In every case words answer, `isError` is false, and no query or note text, key, key name or path is in the log.
- **Trace:** `JOBS_CONFIGURED`, `MODEL_NOT_CONFIGURED`, `MODEL_UNAVAILABLE`, `MODEL_FAILED`, `MODEL_READY`, `PROVIDER_CALL` (`attempt=2` for a hedge, `status=abandoned` for its loser), `QUERY_ANSWERED` (`vectors`, `embed_requests`), `VECTORS_FILLED`.

### AC-14 · The tool's contract: strict input, stated failures, its description

- **Verified by:** `tools/list`; calls with no `query`, an empty or 1,001-character query, `limit: 0` and `51`, `unitsPerNote: 11`, an unknown kind or doc type, a malformed content ID, an unknown field. An unforeseen error is reached in the server's own test of the tool, with a child client that throws (no fault switch is added to the running app). The doc-type test of the server.
- **Passes when:** `search` is listed with the four hints and an input schema matching "What we build"; each malformed call is `-32602` and writes no `MCP_SEARCH_*` event; `instructions` holds the search part and names no reason code; the unforeseen error answers `isError: true` with the operation ID and no error text, logged once as `MCP_SEARCH_FAILED reason=unexpected` with `error_class`; the server's doc types equal `DOC_TYPES`.
- **Trace:** `MCP_SEARCH_FAILED`.

### AC-15 · The log tells one call's story across server and child, and holds no text

- **Verified by:** from the log alone, for one search on the model stand (its two `PROVIDER_CALL` events included), one note sent, one note refused by its reader (a PDF note without facts, made on the base stand) and one failed send (on the base stand, empty the index as in AC-7 and `kill -9` the child while the reconciliation is sending): reconstruct the stages and the outcome; then compare with the answers and the index.
- **Passes when:** the server's and the child's events of each operation share its `operation_id`; the account matches the answers and the rows; the failed send is `NOTE_SEND_FAILED reason=search_unavailable` and its note is indexed after the restart; every event has a timestamp, importance, function and block; no event holds query or note text, a file name, a path or an error message.
- **Trace:** as the table of "Log".

### AC-16 · Retrieval on the earlier engine's question sets is at least as good as measured there

- **Verified by:** the earlier engine's question sets (`stand25`: 23 answerable; `cross`: 18; `chat`: 24; and `quoted` of its second measurement), kept outside the repository with the corpus, over the model stand's rebuilt index with both jobs ready and nothing pending, each question sent once with `limit: 50, unitsPerNote: 3`; then the same sets once on the model stand without the reranker (its second entry, over the same index, the embed job ready and nothing pending), for comparison (units of the reranked answers sorted by `score`, the second acceptance's proxy, are reported only beside it). For each question the rerank `upstream` of its query's `PROVIDER_CALL` events is recorded, and whether a hedge answered. A right unit is one whose `context` and full `text`, read from the index, hold all strings of one `must` fact, or the anchor, as that measurement defined a right fragment. A question's place is the `rank` of its first right unit in the answer (the order across notes, not by note), so the places compare with the earlier flat lists. For `stand25`, a question none of whose `must` facts is held by any unit of the index (a fact only in a JSON or ICS file) is reported apart as not indexable; the earlier engine's places for the same questions come from its per-question results (V0 and V14).
- **Passes when:** a table per set gives MRR, @1, @8 and @50 beside the earlier engine's (stand: MRR 0.895, @1 19, @8 22 of 23 in both V0 and V14, and both variants' figures over the same indexable subset; cross: 0.261 in V0, 0.750 in V14; chat: 0.562 and 0.747); on the indexable stand subset the MRR is at least 0.85 and @8 misses at most one question more than V14 on that subset; on `cross` the MRR is at least 0.70; `chat` and `quoted` are reported, beside the lab's figures (DEC-065); every answer of 2 or more units has `engines.reranker: "used"` and `engines.vectors: "used"` (a question whose answer says `timed_out` or `unavailable` is asked once more and both answers are reported). The comparison without the reranker and the `unknown` set's answers (how many return a note) are reported, with no threshold; so is the count of questions whose rerank was answered by an upstream other than the first of the job's order (the answers count as given; such a question is not asked again).
- **Trace:** `QUERY_ANSWERED` for each question.

### AC-17 · The performance figures are measured and meet their targets

- **Verified by:** the log and timed calls on the model stand, with the jobs' routing of "The stand": the stand's first indexing; 50 queries with both jobs ready and nothing pending, sent one at a time from a fixed list, each as soon as the previous answer came, with no pause (so a cool-down catches as many answers as it would in use, and runs compare); 20 queries while vectors fill (a freshly emptied index); 50 queries after a restart with no job; 20 queries with both jobs in their cool-down (the base stand with the jobs of AC-13 (c) and AC-19 (c)); the size of `index.sqlite3` after `VACUUM` on a copy; the 1-minute load average at the start and end of every run, and its local hour.
- **Passes when:** `NOTE_INDEXED.elapsed_ms` is at most 2,000 for every note up to 100 kB; the child's `QUERY_ANSWERED.elapsed_ms` with both jobs has a median of at most 4.0 s, a 95th percentile of at most 10.0 s and a maximum of at most 13.0 s, with at most 3 of the 50 answers lacking a job's part (`engines.vectors` other than `used`, or `engines.reranker` other than `used` and `not_needed`); while filling, a 95th percentile of at most 11.0 s; with no job and in the cool-down, a 95th percentile of at most 1.0 s (these last two in runs whose load average stayed at or below the machine's number of logical processors). Reported in the task's evidence: the median, 95th percentile and maximum of `embed_ms` and `rerank_ms`; the requests per query of each job (`embed_requests`, `rerank_requests`), that is the hedges sent, and the `abandoned` requests; the answers with `timed_out` and with `unavailable`; the upstreams seen with their counts, for first requests and for hedges apart, and for each job how often a hedge's upstream differed from its first request's; the cost per query (`QUERY_ANSWERED.cost`, the answers taken; the abandoned requests' cost is not known to the child and is estimated from their count) and of the first filling; `VECTORS_FILLED` rates and retries; both jobs' `load_ms`; the load averages and bytes per unit or card.
- **Trace:** `NOTE_INDEXED`, `VECTORS_FILLED`, `QUERY_ANSWERED`, `PROVIDER_CALL`, `MODEL_READY`, `RERANKER_READY`.

### AC-18 · The pipeline's environment, lock and behaviour do not change

- **Verified by:** `git diff --stat` of the change; `apps/mdfy-pipeline/.venv/bin/python -c "import torch"`; `uv run --locked pytest` in `apps/mdfy-pipeline`; the search module's tests and its `pyproject.toml`; `pnpm check` and `pnpm test` at the root, on a machine whose load average is at or below its number of logical processors, recorded beside the result.
- **Passes when:** no file under `apps/mdfy-pipeline/src`, `apps/mdfy-pipeline/scenarios` (except the new recorded scenario, its driver and `search_stand_preload.mjs`), `apps/mdfy-pipeline/pyproject.toml` or `apps/mdfy-pipeline/uv.lock` changes; torch does not import in the pipeline's environment; all those tests pass, including the supervisor's tests for the pipeline unchanged in what they assert and the search module's test that reads the pipeline's golden compact, PDF and speech fixtures through its loader; `apps/search/pyproject.toml` and `apps/search/uv.lock` are unchanged by the amendment (the cloud calls use the standard library); the search module's test shows that a child with only cloud jobs never imports torch or sentence-transformers; the module's tests of the hedge's rotation and of the descriptions against the real `model_config.py`, named in "Scope of change", pass.

### AC-19 · The reranker orders the answer's first 20 units; when it cannot, the fused order stands and the answer and the log say so

- **Verified by:** on the model stand with both jobs ready, 10 questions of the stand and cross-language sets with `limit: 8, unitsPerNote: 3`, and 3 with `limit: 1, unitsPerNote: 1`; the same 10 after a restart through the model stand's entry without the reranker. On the base stand with the local bge-m3 embedding of AC-13 (e), whose query vectors do not vary between calls: the same 10 questions with the rerank job unset, then with a rerank job on the stub provider answering valid scores (the stub's invented key file); then restarted in turn with a rerank job that is (a) `{"refused":"model_not_configured"}`, then `{"refused":"job_layer_not_allowed"}`, then a local rerank job in SPEC-064's form (`"protocol":"sentence-transformers"`, any `weights`), (b) the model stand's with `SEARCH_KEY_FILE` naming a missing file, (c) on a closed port, (d) on the stub provider with `request: {}` (no routing), switched to 429, 500, answers trickled over 35 s, 401, an answer missing one index, and back to valid scores, and (e) on the stub delaying its first answer by 20 s, with one query sent before `RERANKER_READY`; each case asked the same 3 questions. The search module's own test of a rerank step whose code raises (no fault switch is added to the running app).
- **Passes when:**
  - With both jobs ready on the model stand: `engines.reranker` is `used`; exactly min(20, the answer's units) units carry a `relevance` in 0..1; `rank` runs 1..N without a gap over the answer; the units with `relevance` hold ranks 1..k in non-increasing `relevance`, and the other units follow in fused order (non-increasing `score`); `notes` come in the order of their smallest `rank` and each note's units in `rank` order. The one-unit answers say `not_needed`, carry no `relevance` and make no rerank call. The `upstream`s of the rerank `PROVIDER_CALL` events are reported, first requests and hedges apart (reported, no threshold). Without the reranker: `not_configured`, no `relevance`, `rank` in non-increasing `score`, `notes` in the order of their best unit, and `RERANKER_NOT_CONFIGURED` logged once at the child's start, without `reason`.
  - On the base stand, the stub's scores against the rerank job unset, question by question: the answer holds the same (content ID, unit ID) pairs; the units carrying `relevance` are exactly the first min(20, N) units by `rank` of the answer without the reranker; the others keep their order from that answer.
  - (a) In turn:
    - `not_configured`, with `RERANKER_NOT_CONFIGURED reason=model_not_configured`;
    - `failed`, with `RERANKER_FAILED reason=job_layer_not_allowed purpose=config`;
    - `failed`, with `RERANKER_FAILED reason=job_not_run purpose=config` and no model load.
    
    Each event is logged once at the child's start and not again with the queries.
  - (b) `failed`, `RERANKER_FAILED reason=key_missing`; (c) `unavailable`, `reason=unreachable`; (d) `unavailable` with `rate_limited` and `server_error`; with the trickled answers, `timed_out` within 7.5 s each, a hedge sent about 3.0 s after the first request, until the third in a row makes the job `unavailable` with `timeout`; then `failed` with `unauthorized` and `bad_answer`; then, once the stub answers again, `used` after the first valid answer of a probe or a query; (e) `loading`, with no rerank call for that query. In (a) to (e), apart from `used`, the answers equal those with the rerank job unset, order included, with `isError: false`. The stub recorded `top_n` equal to the documents sent, `return_documents: false`, the query without the instruction, no `provider` field in any request, each hedge's body equal to its first request's, and a probe of `query: "probe"`, `documents: ["probe"]`, `top_n: 1`.
  - The raising rerank step: the fused order with `failed`, and `QUERY_FAILED reason=rerank_failed` logged once with `error_class`.
  - `QUERY_ANSWERED` carries `reranker` equal to the answer's state, `reranked` equal to the count of units with `relevance`, `rerank_ms`, `rerank_requests` and `cost`; `MCP_SEARCH_READ` carries `reranker`; no query or unit text, key, key name or path is in the log.
- **Trace:** `RERANKER_NOT_CONFIGURED`, `RERANKER_LOADING`, `RERANKER_READY`, `RERANKER_UNAVAILABLE`, `RERANKER_FAILED`, `PROVIDER_CALL job=rerank` (`purpose=probe` and `purpose=query`), `QUERY_ANSWERED`, `MCP_SEARCH_READ`.

## Scope of change

May change or be added:

- New: `apps/search/` (`pyproject.toml`, `uv.lock`, `AGENTS.md`, `src/kos_search/`, `tests/`); `apps/server/src/Search.ts` (the child's layer: supervision options, client, follower, holders), `apps/server/src/McpSearch.ts` and their tests; in `apps/mdfy-pipeline/scenarios/`, the recorded scenario `T-081-search-notes-by-words-and-meaning-over-mcp.md`, a driver that takes the question sets by path, and `search_stand_preload.mjs`.
- Amended after the second live acceptance (DEC-065's amendment): in `apps/search/src/kos_search/` (`jobs.py`, `embed.py`, `rerank.py` and their tests), the hedge's body with the rotated `order`, `RERANKER_NOT_CONFIGURED` at the child's start, and the descriptions read in SPEC-064's three forms (a `null` `request`, the mapping of refusals, the local job with its `weights`, the override, `job_not_run`, `purpose=config`). The module's tests cover, with the stub or a fake transport:
  - for the hedge: an `order` of three entries (`["A","B","C"]` hedged as `["B","C","A"]`), of one entry, an `order` that is not a list, and no `request.provider` (each hedged with the first request's body); the rerank job's hedge rotated like the embed job's; the probe and the filler sending the order as given; the job's description unchanged after a hedge;
  - for the descriptions: a test that loads the pipeline's `model_config.py` by path, as the readers are loaded, writes invented `models.toml` files (a local embed job, the OpenRouter jobs with `request` `{"dimensions": 1024}` and `null`, a local rerank job, an owner-layer file, a file without `embed`, an invalid file, `SEARCH_EMBEDDING_MODEL` beside the OpenRouter job), gives each answer of `embed_job` and `rerank_job` to the child's parser, and checks the state and reason "Jobs" assigns; it imports nothing of the pipeline's environment and sends nothing. `apps/search/docs/child-interface.md`; the recall driver may record each question's rerank upstream. Nothing on the wire between server and child changes, and nothing in `apps/server`.
- Amended by DEC-065: the jobs, the key rule, the cloud calls with their opener, deadlines and hedges, one state per job, the cloud embedding beside the kept local provider, and the reranker (in `apps/search/src/kos_search/`, its tests with a stub provider and invented key files, `apps/search/AGENTS.md` for the variables and the new events); the answer's order across notes (`rank.py`: step 6); `cli.py` loses `NETWORK_GUARD` and its `key_present` field (the offline flags are reported in `JOBS_CONFIGURED`); the card rule and the raised cutting version; `apps/server/src/Search.ts` (passes `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME` and `SEARCH_EMBEDDING_MODEL` when set, logs `SEARCH_JOBS`, reads the new status shape, relays the new fields: `provider`, `model`, `locality`, `host`, `upstream`, `job`, `purpose`, `status`, `attempt`, `documents`, `tokens`, `cost`, `retry_after_ms`, `requests`, `retries`, `embed_ms`, `embed_requests`, `vectors`, `reranker`, `reranked`, `rerank_ms`, `rerank_requests` and the `JOBS_CONFIGURED` fields) and `apps/server/src/McpSearch.ts` (`engines` with `timed_out` and `unavailable`, `rank`, `relevance`, `MCP_SEARCH_READ`'s `reranker`, `instructions`) with their tests; `apps/search/docs/child-interface.md`; the recall driver, which reads places from `rank`. `apps/search/pyproject.toml` and `uv.lock` do not change.
- Modified: `apps/web/e2e/childEnv.ts` and `childEnv.spec.ts`: the end-to-end servers run with `SEARCH_DISABLED=true`, and `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME` and `SEARCH_EMBEDDING_MODEL` are not passed on to them from the runner's environment, so no web test syncs the search environment, loads a model or calls a provider.
- Modified: `apps/server/src/PipelineProcess.ts` (options for the instance directory, the contract, the status check, the relayed fields and the child's environment, with the pipeline's values as defaults); `apps/server/src/main.ts` (provides the search layer); `apps/server/src/Mcp.ts` (registers the toolkit, `instructions`); `apps/server/src/Mcp.test.ts`, `apps/server/src/WebApp.test.ts` (a fake search service where they build `McpRoutes`); `docs/mcp-schema.md`, `docs/architecture.md`, `docs/development.md` (`SEARCH_DISABLED`, `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME`, `SEARCH_EMBEDDING_MODEL`, with the placeholders `<key file>` and `<KEY_NAME>`), `docs/deployment.md` (a cloud job only for an instance of invented data; the key file outside the repository, a regular file of the server's user with mode `0600`, holding `<KEY_NAME>=<key>`; the local weights' path; the second environment and its first `uv sync`); this module's `AGENTS.md` (search commands and logs), `docs/architecture/MAP.md`, `docs/STATE.md`, `docs/ROADMAP.md` by their writers.

Must not change: anything in `apps/mdfy-pipeline/src`, `scenarios` (but the new files named above), `pyproject.toml`, `uv.lock`; the Lake (`packages/lake`); `processing` and `read_note`; the web app (its end-to-end environment helper aside).

Has to keep working: the pipeline under the server, with search enabled, disabled, starting or down; `PIPELINE_DISABLED=true` (search then answers from what it indexed); search with no job, with either job absent, refused, timed out, unavailable or failed, by words and in the fused order; the local embedding provider.

## Out of scope

- The graph, entity resolution, relative dates; a document-date filter (notes hold dates as literal text).
- The web app's search box and its server route.
- Reranking before the per-note cap, or reranking cards or whole notes (an open question below); a local reranker; a fallback from a cloud job to a local model or back; joining equal units of different contents; lifting a unit that holds a quoted phrase; a "not found" signal.
- Message windows for chats (the earlier measurement's cutting C4) and any change to a note's bytes.
- Reading the note from a Lake record of its source version (a product-level backlog task); pruning old versions from the index.
- Kazakh stemming (Kazakh words go through exact terms and vectors only).
- The choice of the customer's local models for both jobs (the Qwen3 weights are open) and measurement on the customer's machine.
- Wiring search to the models configuration (`models.toml`, `embed_job`, `rerank_job`, `resolve_key`; SPEC-064, on `main`): a follow-up. This slice reads the interim variables, and reads them in SPEC-064's forms, so the follow-up changes only their source ("Jobs").

## Amendment 2026-12-08 · Search waits longer for its models (product decision 366)

**Why.** On a deployed instance a Russian question about a note that holds a Spanish PDF could be found
only by meaning. The query's embedding through OpenRouter did not answer within 6.5 s, even with a
hedge at 2.5 s, so the search answered with words only, and the PDF was missing. The same query 90 s
later embedded in 1.8 s and put the PDF first. The owner said (marked translation): "We should
raise the timeouts, because 6.5 seconds seems too little." Where this section differs from
"Jobs", "Performance", AC-13, AC-17, AC-19 or the open questions, it holds.

The code was read in this module's working copy (`apps/`) and compared with the test stand's copy.
Every file named below is byte for byte the same in both, so the line numbers hold for both.

### The new figures of the child

`Timing` in `apps/search/src/kos_search/jobs.py` (lines 33–40):

| Call | Hedge (`*_hedge`) | Deadline for the whole call (`*_deadline`) |
|---|---|---|
| A query's embedding | 5.0 s (was 2.5) | 15.0 s (was 6.5) |
| A query's rerank | 5.0 s (was 3.0) | 10.0 s (was 5.5) |
| A filling batch, a probe | none, as now | 30.0 s, as now |

Nothing else of "Jobs" changes:
- The deadline still runs from the first byte sent to the last byte read. It also counts the wait
  for a free request slot, since the call's end is set when it starts (`_run`, line 538).
- A query's hedge is still never a retry, and it still goes to the next provider.
- **The words-only fallback stays.** An embedding past its deadline answers without vectors
  (`engines.vectors: "timed_out"`): words and exact terms answer, and the reranker runs over their
  fused order. A rerank past its deadline keeps the fused order (`engines.reranker: "timed_out"`).
- **Three deadlines in a row.** Three query calls of one job in a row that pass their deadline still
  make the job `unavailable` (`timeout`), with the 30 s cool-down (`jobs.py`, lines 391–394). The
  count stays 3, a deliberate choice:
  - a call that now answers between 6.5 and 15 s no longer counts, so the rule fires less often;
  - when the provider stalls, the rule now ends a run of stalled queries after at most 3 × 15 s of
    waits for the embed job (3 × 10 s for rerank), not 3 × 6.5 s;
  - a count of 2 would take meaning search away after two spikes, which the measured tail shows
    are single.

  Neither the cool-down (30 s), nor the backoff of probes (1 s to 60 s), nor the probe and batch
  deadlines change.

**The child's longest answer.** A query calls the embedding, then fuses, then calls the rerank, one
after the other (`rank.py`, lines 169 and 276). With both jobs ready, its `QUERY_ANSWERED.elapsed_ms`
is at most 15.0 + 10.0 s plus the local work. "Performance" allowed 1.0 s for that work (13.0 s
against 6.5 + 5.5 s). So the child's longest answer is 26.0 s. A query whose embedder stalls answers
with words only in about 15 s, or in about 25 s when its rerank stalls too.

### Every outer limit on the search path, made to nest

Each limit that waits on the child must be longer than the child's 26.0 s. The server's limit must
end before the limits of the web app and the console, so that a child that hangs past its own bound
is reported as the search state ("Search is down (unreachable)"), not as silence.

| # | Limit | File and line | Today | New | Why |
|---|---|---|---|---|---|
| 1 | The child's HTTP handler `timeout` | `apps/search/src/kos_search/server.py`, line 251 | 30 s | 30 s, unchanged | A socket timeout for idle reads (`BaseHTTPRequestHandler.timeout`). It bounds each read and write of the connection, not the handler's work, so a 26 s query is not cut. |
| 2 | The server's call of `POST /v1/search` | `apps/server/src/Search.ts`, lines 1003–1006 (`call(…, 60_000)`) | 60 s | **40 s** | 26.0 s plus 14 s of margin, and below 3 and 4. Past it, the tool and the route answer `search: {state: "down", reason: "unreachable"}`, as now. |
| 3 | The web app's `answerLimit` | `apps/web/src/search.ts`, line 125 | 30 s | **45 s** | Above 2 by 5 s, for the server's own work after the child (holders and the answer's shape) and the request itself. With 30 s, a 26 s child answer left 4 s. |
| 4 | The console's `callTimeoutMs` | `apps/server/src/SearchCommand.ts`, line 306 | 30 s | **45 s** | The same reason. It bounds each MCP request of the console (`initialize`, `tools/call`, `get_object`) and the one deadline for the names (line 493). `closeTimeoutMs` (5 s, line 307) does not change. |
| 5 | The server's MCP handling of `search` | `apps/server/src/McpSearch.ts` (line 286), `Mcp.ts` | none | none | The tool sets no limit of its own: limit 2 bounds it. |
| 6 | The server's HTTP route `/notes/search` | `apps/server/src/SearchRoutes.ts` | none | none | It calls the same search function, so limit 2 bounds it. No request timeout of the Node server is set in the code. |
| 7 | An agent's MCP client | outside the app | the client's own | at least 45 s | `docs/mcp-schema.md` says the tool may take up to 45 s, so that a client is set to wait that long. |
| 8 | Three query deadlines in a row | `apps/search/src/kos_search/jobs.py`, lines 391–394 | 3 | 3, unchanged | Not a limit on a call: see above. |

The other server limits (the child's start window, 30 s; holders and notes, 120 s by default in
`Search.ts` line 527; the backoffs) are not on a query's path and do not change.

**Risk, measured by AC-17.** The p95 target (10.0 s) was set with hedges at 2.5 and 3.0 s. A first
request that stalls now waits 5 s before its hedge, so the tail grows. The lab measured the
embedding's p95 at 20.1 s without a hedge and 5.95 s with one at 2.5 s. With the hedge at 5 s,
AC-17's p95 may pass 10.0 s.
- AC-17 keeps the median (4.0 s) and p95 (10.0 s) targets, and the limit of 3 answers in 50 that
  lack a job's part.
- A miss of the p95 alone, with the other targets met, is reported with the hedges sent,
  `embed_ms`, `rerank_ms` and the upstreams. It goes to the owner as the price of the later hedge,
  not as a defect of the build. The owner set these figures and may change them.

### The figures elsewhere, and their new values

| Where | Today | Reads |
|---|---|---|
| This spec, "Calls" (line 80) | deadlines 6.5 s and 5.5 s | 15.0 s and 10.0 s |
| This spec, "Hedging" (line 82) | hedges after 2.5 s and 3.0 s | after 5.0 s and 5.0 s |
| This spec, "Performance" (line 294) | "no answer above 13.0 s (the two deadlines, 6.5 and 5.5 s, plus the local work)" | "no answer above 26.0 s (the two deadlines, 15.0 and 10.0 s, plus the local work)" |
| This spec, AC-13 (d) (line 396) | "each query answers within 7.5 s", hedge "about 2.5 s" after the first request | within 16.0 s; hedge about 5.0 s after |
| This spec, AC-17 (line 428) | maximum at most 13.0 s | maximum at most 26.0 s |
| This spec, AC-19 (d) (line 448) | `timed_out` "within 7.5 s each", hedge "about 3.0 s" after | within 12.0 s each; hedge about 5.0 s after |
| This spec, the open question on the hedges' delays | 2.5 s and 3.0 s; 6.5 s and 5.5 s | 5.0 s and 5.0 s; 15.0 s and 10.0 s, set by product decision 366 and checked by AC-17 |
| SPEC-066, exit 4 (line 153) | "30 s passed" | "45 s passed" |
| SPEC-066, the web window's failures (line 169) | "no answer in 30 s" | "no answer in 45 s" |
| SPEC-068, its AC (line 110) | AC-17's maximum 13.0 s | 26.0 s |
| SPEC-068, "Must not change" (line 133) | deadlines and hedges | That spec's own build scope; this amendment changes them. |
| SPEC-067 | no figure | unchanged |
| `apps/search/docs/child-interface.md` (line 32) | hedges "embedding after 2.5 s, rerank after 3.0 s" | after 5.0 s and 5.0 s, adding "deadlines 15.0 s and 10.0 s" |
| `apps/search/AGENTS.md` (line 19) | "embedding 2.5 s, rerank 3.0 s; deadlines 6.5 s and 5.5 s" | "embedding 5.0 s, rerank 5.0 s; deadlines 15.0 s and 10.0 s" |
| `docs/mcp-schema.md` (the search tool's part) | no figure | one sentence: "An answer may take up to 45 s when a model is slow; past its models' deadlines search answers by words." |

The specs other than this one are aligned by their writer. Until then, this section holds for their
figures.

### Changes to the acceptance criteria

- **AC-13**, the module's tests, with a stub provider and the default `Timing` (not the tests'
  short `FAST`):
  - `Timing()` holds `embed_hedge` 5.0, `embed_deadline` 15.0, `rerank_hedge` 5.0,
    `rerank_deadline` 10.0, and `batch_deadline` and `probe_deadline` 30.0.
  - **An embedding that answers at 9 s.** The stub answers the first request after 9 s and the
    hedge never. The answer says `engines.vectors: "used"`, with `embed_ms` between 9,000 and
    9,500. A hedge (`PROVIDER_CALL attempt=2`) is sent 5.0 to 5.3 s after the first request. Under
    the old figures this query was `timed_out`.
  - **Both requests stall.** The answer comes 15.0 to 16.0 s after the call, with
    `engines.vectors: "timed_out"`, the words' units, and the job's state unchanged. The third such
    query in a row makes the job `unavailable` with `timeout`.
  - **A rerank that stalls.** The answer comes 10.0 to 11.0 s after the rerank call started, with
    `engines.reranker: "timed_out"` and the fused order.
  - Case (d)'s figures are those of the table above.
- **AC-19 (d)**: the figures of the table above.
- **AC-17**: the maximum is 26.0 s. A p95 miss is handled as "Risk" says, and the report adds the
  count of query embeddings that answered between 6.5 and 15.0 s, from `PROVIDER_CALL`.
- **A new AC-20 · The outer limits nest.** Tested with a child stub, on loopback, with invented data:
  - The stub answers `POST /v1/search` after 27 s. The MCP tool `search`, the route
    `/notes/search`, the web app's `ask` (with its default limit) and the console each return that
    answer: no timeout, and no `unreachable`.
  - The stub never answers. The tool and the route answer `search.state` `down` with
    `unreachable` 40 to 41 s after the call, logging `MCP_SEARCH_UNAVAILABLE`. The web app gets
    that answer and shows "Search is down (unreachable)", not "The server didn't answer". The
    console exits 1 with its state words, not 4.
  - The unit tests check the constants: `answerLimit` is 45,000 and `callTimeoutMs` 45,000, and
    `Search.ts` passes 40,000 for `/v1/search`.
- **The live check**, on a cloud stand with invented notes, after the build:
  - AC-17's 50 queries are run again.
  - A question whose answer only meaning can find (another language than the note's) is asked 10
    times. Each answer has `engines.vectors: "used"`, unless its embedding passed 15.0 s. Every
    `timed_out` is listed with its `embed_ms` and upstream.
  - The owner's own question on a deployed instance is the product session's check, recorded there
    with counts only.

### Scope of this amendment

- **May change:**
  - `apps/search/src/kos_search/jobs.py`: the four `Timing` defaults only;
  - `apps/search/tests/`: the default-timing cases of AC-13;
  - `apps/search/docs/child-interface.md` and `apps/search/AGENTS.md`: the figures of the table;
  - `apps/server/src/Search.ts`: the `/v1/search` limit only;
  - `apps/server/src/SearchCommand.ts`: `callTimeoutMs` only;
  - `apps/web/src/search.ts`: `answerLimit` only;
  - their tests, for AC-20;
  - `docs/mcp-schema.md`: the one sentence of the table.
- **Must not change:**
  - the rule of three deadlines in a row, the cool-down, the backoff, and the probe and batch
    deadlines;
  - the hedge's routing, the engines, fusion and ranking;
  - the answer's shapes and states, the log's keys, and the child's handler `timeout`;
  - the passages as they are shown: whether the web app hides anchors, entity codes and picture
    links is not decided (product decision 366).
- **Size:** about 6 changed constants, 3 lines of documents, and about 150 test lines.

Status: `ready` after one Verifier reading (below).

### Verifier reading of the amendment for product decision 366, 2026-12-08

Read against the other copy's code. No model or server was run.

**Confirmed.**

- **The line numbers hold:**
  - `jobs.py`: `Timing` 33–40, the rule of three deadlines 391–394, `_run`'s `end` 538;
  - `rank.py` 169 and 276; `server.py` 251;
  - `Search.ts`: the `/v1/search` call 1003–1006 with `60_000`, and `call`'s 120 s default 527;
  - `SearchCommand.ts` 306, 307 and 493; `web/src/search.ts` 125; `McpSearch.ts` 286;
  - this spec's lines 80, 82, 294, 396, 428 and 448; SPEC-066 153 and 169; SPEC-068 110 and 133;
  - `child-interface.md` 32, and `apps/search/AGENTS.md` 19 (the figures are at the end of that row).
- **The limits nest on every path.**
  - The child answers in at most 26.0 s. The embedding and the rerank run one after the other, and
    each deadline counts the wait for a slot.
  - The handler's `timeout = 30` is a socket timeout, so it does not bound the work.
  - The server's `fetch` gets `AbortSignal.timeout(40_000)`. On failure, the tool (`McpSearch.ts`)
    and the route (`SearchRoutes.ts`) both answer `down` / `unreachable` through the same
    `search.query`.
  - The web app's 45 s and the console's 45 s per request come after that.
  - `Mcp.ts` and `SearchRoutes.ts` set no limit of their own.
- **No other timeout was missed.**
  - `main.ts` builds the server with `createServer` and no options. Node's defaults do not bound a
    response: `requestTimeout` (300 s) and `headersTimeout` (60 s) bound receiving the request, and
    `server.timeout` is 0.
  - Node's `fetch` (undici) waits 300 s for headers and body.
  - Vite's dev proxy sets no `proxyTimeout`.
- **The ACs can be checked.** The AC-13 cases, AC-19 (d), AC-17's report and AC-20's stub cases are
  checkable with the figures given, and the console's exit 1 for a module that is not ready is
  `SearchCommand.ts` line 512.
- **SPEC-066 and SPEC-068.**
  - Treating SPEC-068's "Must not change" as that build's own scope is right.
  - Letting this section hold until their writer aligns the figures is right.

**Non-blocking.**

1. SPEC-066 line 123 also says the console "waits at most 30 s for the answer". Add it to "The
   figures elsewhere" as 45 s.
2. Row 6 could add that Node's own `requestTimeout` and `headersTimeout` bound only receiving the
   request, so they do not cut a 40 s answer.


## Amendment 2026-12-21 · A unit's text is bounded in UTF-8 bytes

A unit's `text` is at most 2,000 UTF-8 bytes, where it was at most 2,000 characters. Why: the short answer
([SPEC-091](SPEC-091-search-gets-a-short-answer-written-from-the-found-passages.md) Amendment 1) sends the writer 8
passages within 16,000 bytes, so 8 × 2,000 bytes. A unit of 2,000 Cyrillic characters is about 4,000 bytes, and the
budget cut the later passages after their first 800 characters. On ten long invented notes without an Enrich header,
122 of 320 passages reached the writer cut short. Most wrong answers there said "not found" for a fact the note holds,
which fits that cut but does not prove it. With the bound in bytes every passage of the 8 is sent whole. In text of one
byte a character the units keep their size, but a line over 2,000 bytes now breaks after punctuation or white space
rather than at exactly 2,000 characters, so its units move.

- The bound applies to every reader: heading sections, fragments, row blocks and speech windows.
- It bounds the unit's `text`. A speech unit's byte range in the note may be longer, because the note writes some
  characters as `&#NN;`.
- `CUT_VERSION` is 15. The first start after the update empties every index and rebuilds it: the whole corpus is cut
  and embedded again once.
- The budget of SPEC-091 is unchanged and still bounds a unit that passes 2,000 bytes.

## Open questions

- [non-blocking] Loading the readers by path ties `apps/search` to the repository layout; a shared readers distribution (backlog T-044) would replace the loader. Is this acceptable for the first slice? (DEC-063 says yes.)
- [non-blocking] AC-16's thresholds assume the pipeline's model-chosen fragments retrieve about as well as the earlier engine's heading chunks of 1,200 characters; if they do not, the per-question places decide whether the cutting or the threshold changes. Answered by the first acceptance and DEC-065: they did not (stand 0.821, cross 0.474); unit sizes of 800, 1,200 and 2,000 characters changed little, and the thresholds are kept with the reranker and the card rule; with Qwen3 through OpenRouter the lab gives stand 0.874 and cross 0.806 (DEC-065).
- [non-blocking] Reranking the first 20 units before the per-note cap, the reranked units leading and the rest following by fused score, measured in the lab with the card rule and the local bge pair only (not with Qwen): stand MRR 0.848 (@1 18, @8 22), cross 0.907 (@1 15, @8 18), chat 0.734, quoted 0.889, against 0.862, 0.741, 0.714 and 0.889 for reranking after the cap with the same pair. Stand loses one question, whose note's three sibling passages the reranker prefers to the right one; keeping the note's best fused unit did not change that. 23 stand questions are too few to choose on; a larger question set decides.
- [non-blocking] An index of every version a file ever had grows without bound; pruning waits for a measured need.
- [non-blocking] The second environment's first `uv sync --locked` downloads torch once; `docs/deployment.md` must say so.
- [non-blocking] The owner's word lifting the lock rule for `apps/search/uv.lock` is recorded in DEC-063 from the product records; an `OWNER.md` entry of this module may be wanted by its writer.
- [non-blocking] The request named "rank fusion"; this specification takes the measured min-max score fusion with vector weight 2 (cross-language MRR 0.750 against 0.261). The product session may want to confirm the word.
- [non-blocking] OpenRouter rotates the upstream that serves a model (embeddings: DeepInfra, Nebius). Vectors of one model from different upstreams are taken as interchangeable; the lab's figures were measured with the rotation. If AC-16 or AC-7 shows otherwise, the jobs' `request.provider` pins one upstream for the vectors' sake; pinning does not shorten the tail, which both upstreams show (the hedge does). Answered after the second acceptance (DEC-065's amendment): vectors of the same text from the two embedding upstreams have a cosine of 0.9968 to 0.9981, so they stay interchangeable and the model's identity holds no upstream (`openrouter/pin.out`); the reranker's upstreams are not interchangeable (their scores move the right unit by a place in 3 stand questions, `openrouter/rrvar.out`), so the rerank job's order fixes its first provider.
- [non-blocking] After the second acceptance the stand set's MRR rests on a thin margin. On a copy of the acceptance's index, with the real child: rerank ordered to PrimeIntellect (fallbacks on error) and embeddings routed by OpenRouter, stand 0.850 (on the threshold), cross 0.722, chat 0.639, quoted 0.819, 12 of 83 answers `timed_out` and 9 more `unavailable` for vectors, median 4.04 s, p95 8.55 s, max 9.59 s (`pinned/pinned---PrimeIntellect.out`, `pinned/child---PrimeIntellect.log`); with embeddings also ordered to DeepInfra alone (slow that evening, median 3.93 s, `pinned/upstream-latency.txt`), stand 0.853, cross 0.389, chat 0.667, quoted 0.819, 15 of 83 `timed_out` and 12 more `unavailable` for vectors, median 6.15 s (`pinned/pinned-DeepInfra-PrimeIntellect.out`, `pinned/child-DeepInfra-PrimeIntellect.log`): cross depends on the vectors, and lost them. The lab's design gave 0.874 on the same questions (`lab/places-g_c100_v20+qrr20.json`; the lab's index held 39 notes, the acceptance's 41, `pinned/*.out`); the acceptance's 0.826 (`acceptance2/ac16/recall.json`) differs from it at M5 and M18 (place 1 to 2), M7 (4 to 5) and M19 (9 to 17, its rerank past the deadline). The ordered first rerank provider does not win every question: on the same 20 documents M5 and M18 are at place 1 with PrimeIntellect and 2 with Fireworks, M7 at 4 with Fireworks and 5 with PrimeIntellect (`openrouter/rrvar.out`). The ordered routing with its hedge to the next provider was measured for query embeddings alone (40 queries, 0 past the deadline, `openrouter/hedge2.out`); its recall and time together with the rerank order are first measured by the next acceptance's AC-16 and AC-17. If the stand set then stays below 0.85, the gap is one or two questions in 23 and the choice (the threshold, a larger question set, or another order) goes to the owner, not to tuning.
- [non-blocking] With `allow_fallbacks: true` OpenRouter may serve a request from an upstream outside the job's order when those in it fail (the acceptance saw SiliconFlow for embeddings, `acceptance2/ac17-both.out`); its vectors are the same model's and are kept, and a rerank so served is one more way a passage's order may differ. `allow_fallbacks: false` would make every rerank answer come from the two named upstreams, at the cost of an error when both are down; the stands take `true`, and the choice stays a stand's setting.
- [non-blocking] AC-7 compares 10 answers after a rebuild, and AC-19 compares answers with and without the reranker; on the model stand a cloud query vector may differ between calls and upstreams, so both comparisons stand on the base stand with the local embedder.
- [non-blocking] The refusal shape `{"refused": code}` and the shape of the job description are taken from the agreement recorded in DEC-065; the key rule of "Jobs" is the models configuration's `resolve_key` as its owner restated it on 2026-11-30. The reason codes `key_file_unsafe` and `key_missing` are `resolve_key`'s own, and its owner confirmed the refusal shape `{"refused": "<code>"}` on 2026-11-30 (answered). After the fourth reading, "Jobs" follows SPEC-064 as merged: a `null` `request`, `model_not_configured` alone meaning `not_configured` and every other refusal `failed` with its code, and the local job's `protocol: "sentence-transformers"` with its `weights`; the earlier `job_refused` reason is gone (answered).
- [non-blocking] The hedge's delays (2.5 s and 3.0 s) and the deadlines (6.5 s and 5.5 s) rest on 40 and 25 hedged calls in one lab run; AC-17's run of 50 queries checks them, and its report of hedges sent, `timed_out` answers and cost per query is what a later change of them weighs.
- Amended 2026-11-30 by the Architect after the first live acceptance and the owner's decision on the reranker (DEC-065): the reranker and its states, bare-value cards and the raised cutting version, the order of ties, the filling's batches and the query's priority, AC-1, AC-2, AC-10, AC-16, AC-17 and AC-18 changed, AC-19 added. `draft` until a Verifier reads what changed.
- Amended again 2026-11-30 by the Architect after the owner's second decision (DEC-065 rewritten before any commit or build): the jobs `embed` and `rerank` through OpenRouter (`qwen/qwen3-embedding-8b` at 4,096 dimensions with the query instruction, `qwen/qwen3-reranker-8b`), their interim variables and the key read from a file, the calls, timeouts, retries, cool-down and states (`unavailable` added), the data rule, the local embedding provider kept and no local reranker, the device lock for the local provider only; "Sharing the device", `SEARCH_RERANKER_MODEL` and `NETWORK_GUARD` removed; the log (`SEARCH_JOBS`, `JOBS_CONFIGURED`, `PROVIDER_CALL`, `*_UNAVAILABLE`), the performance targets, the stands (a stub provider added), AC-1, AC-2, AC-13, AC-15, AC-16, AC-17, AC-18 and AC-19 changed. `draft` until a Verifier reads what changed.
- Read 2026-11-30 by a Verifier (Opus): corrected for 6 blocking and 15 of 17 non-blocking findings, then read again and set ready with 7 non-blocking notes. One of them binds the build: the child keeps the holders the server sends for a content it has not indexed yet, since the Lake usually names the holder before the pipeline writes the note.
- Corrected 2026-11-30 by the Architect after the third reading (of the OpenRouter amendment; 3 blocking, 17 non-blocking): the fused order is defined across notes (step 6), the order the lab measured, with `rank` and the order of `notes` stated on it; the key is read by the models configuration's `resolve_key` rule (a regular, user-owned, `0600` file; the named variable's first line only; `SEARCH_KEY_NAME`; reasons `key_file_insecure` and `key_name_missing`); one state per cloud job, shared by its probe, the filler and queries, with its events, cool-down, recovery without a query and the rerank probe; the HTTP opener (no proxy, no redirect), whole-call deadlines and query-time hedges after the lab's end-to-end and hedge measurements, `timed_out` in `engines`; AC-17's targets set from them (median 4.0 s, p95 10.0 s, max 13.0 s with both jobs); `cost` as given; the local embed job's weights, the jobs' required fields, `Retry-After` in seconds, `meta.model_id` with the provider and host; `not_needed` first; AC-19's comparisons on the base stand; invented key files for the stub; `NETWORK_GUARD` removed in scope. AC-1, AC-2, AC-13, AC-16, AC-17 and AC-19 changed. `draft` until a Verifier reads what changed.
- Read 2026-11-30 by a Verifier (Opus) after the third reading's corrections: the 3 blocking findings are answered (the fused order across notes, the `resolve_key` rule with `SEARCH_KEY_NAME`, one state per cloud job), the non-blocking fixes hold, and AC-17's targets agree with the lab's end-to-end and hedge measurements; set `ready` with 8 non-blocking notes, kept with the reading outside the repository.
- Aligned 2026-11-30 by the Orchestrator with the models configuration's `resolve_key`, as its owner stated it after the reading: no group or other bit instead of exactly `0600`, `O_NOFOLLOW` and `fstat`, and its reason codes `key_file_unsafe` and `key_missing` instead of the earlier three. No behaviour beyond the key file changes.
- Added 2026-11-30 by the Orchestrator after the second review: `FILL_STOPPED`, where the state table was silent on a batch the provider always refuses as a bad answer (it made the job flip between `ready` and `failed` for ever).
- Corrected 2026-11-30 by the Orchestrator after the second review's second round: the rerank `query` is the trimmed query (the server trims before the child sees it), `cost` is written with at most 10 significant digits, and `FILL_STOPPED`'s retry timing is the one the state table gives.
- Amended 2026-11-30 by the Architect after the second live acceptance (16 of 19; AC-16, AC-17 and AC-19 failed) and the measurements of providers that followed it (DEC-065, "Amendment after the second live acceptance"): a query's hedge sends the job's routing with its `order` rotated by one, so it goes to the next provider, while the first request, the probe and the filler send it as given; the stands' jobs order their providers (embed Nebius then DeepInfra, rerank PrimeIntellect then Fireworks, fallbacks allowed), and the sentence saying the stands send no routing is gone; the model's identity holds no upstream (vectors of two upstreams measured interchangeable); `MODEL_NOT_CONFIGURED` and `RERANKER_NOT_CONFIGURED` are each logged once at the child's start with their `reason`, so AC-19's trace stands and its missing event is a build fix; AC-17's targets are kept, and its count of answers past the target now takes every answer that lacks a job's part (`unavailable` after three deadlines in a row as well as `timed_out`), with the hour and the upstreams reported; a model stand without the reranker and a base-stand entry that sets `SEARCH_EMBEDDING_MODEL` are added for AC-16, AC-19 and AC-13 (e). AC-13, AC-16, AC-17 and AC-19 changed. `draft` until a Verifier reads what changed.
- Corrected 2026-11-30 by the Architect after the fourth reading (one blocking finding, B5, and seven non-blocking ones):
  - B5: "Jobs" now takes the descriptions in SPEC-064's three forms (on `main`). A `request` may be `null`. Only `model_not_configured` means `not_configured`; every other refusal, a malformed description, a job not built and `override_provider_mismatch` make the job `failed` at start, with `purpose=config` and no probe. A local job carries its `weights`, and `SEARCH_EMBEDDING_MODEL` is applied as `embed_job`'s override. So the wiring changes only the source of the descriptions and of the key. AC-13 (a) and (e) and AC-19 (a) are changed to match.
  - Non-blocking: AC-17's queries are paced one at a time, back to back. The module's tests of the other rotation cases, and of the parser against the real `model_config.py`, are named in the scope and AC-18. `FILL_STOPPED` is in "Recovery without a query". "The same notes" became "the same questions" (39 notes in the lab, 41 in the acceptance).
  - `draft` until a Verifier reads what changed.
- Read 2026-11-30 by a Verifier (Opus), fifth reading, after the alignment with SPEC-064: B5 is answered (`request: null`, the refusal mapping, the `sentence-transformers` local form and the override, checked against `model_config.py` on `main`), and the Architect's `job_not_run` and `malformed_job` as a failure hold; set `ready` with 6 non-blocking notes, kept with the reading outside the repository.
- Corrected 2026-11-30 by the Orchestrator after the fifth reading's notes: the key-file line rule is `resolve_key`'s (spaces around the name and value trimmed); `job_not_built`, a SPEC-064 code with another meaning, became `job_not_run`; an override beside an HTTP job fails both jobs, as the configuration refuses both; the override beside `model_not_configured` stands for `env_embed`; the start log of `*_NOT_CONFIGURED` names only absent jobs and `model_not_configured`.
- Corrected 2026-11-30 by the Orchestrator after the sixth review round: `JOBS_CONFIGURED`'s values for a job are `configured`, `not_configured`, `refused`, `malformed_job`, `job_not_run` and `override_provider_mismatch` (the state itself, `failed`, is in `MODEL_FAILED` / `RERANKER_FAILED`).
- Corrected 2026-11-30 by the Orchestrator after the third live acceptance: AC-13 (a)'s first case still expected `not_configured` for `SEARCH_EMBEDDING_MODEL` beside `{"refused":"model_not_configured"}`, against "Jobs", which makes the override stand for `env_embed` there. The case now expects `used` with the local model loaded, as "Jobs" and SPEC-064's `embed_job` say.
- Amended 2026-12-01 by the Orchestrator: [SPEC-067](SPEC-067-search-takes-its-models-from-the-models-file.md) retires the interim variables of "Jobs" (`SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME`). The child now takes both jobs and the cloud key from the instance's models file, through `model_config.py`'s `embed_job`, `rerank_job` and `resolve_key`. The per-job states and their table here stay. SPEC-067 adds the reason `model_config_unloadable`, drops the case of a job described by a variable, and maps this specification's variable cases of AC-13 and AC-19 to its own criteria. `JOBS_CONFIGURED`'s fields are SPEC-067's.
- Amended 2026-12-01 by the Orchestrator: [SPEC-068](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md) replaces "Ranking" steps 5 and 6 with its steps 5 to 10. The 20 reranked candidates are taken from the capped fused order of every reached note before the cut to `limit`, and the notes are chosen after reranking. So the glossary's **fused order** (line 28), the reranker paragraph (line 209), "Reranking changes neither which notes nor which units the answer holds" (now true only at `limit` 20 or more), `not_needed` (now fewer than 2 candidates), the `QUERY_ANSWERED` row of the Log table (line 282: `reranked` counts returned units carrying `relevance`; new fields `rerank_documents`, `rerank_digest` and `rerank_score_digest`) and AC-19's first two bullets read as SPEC-068's "What this replaces in SPEC-063" says.
- Amended 2026-12-15 by the Orchestrator: [SPEC-068 Amendment 1](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-1-2026-12-15) reranks the first 20 units of the fused order of every reached unit, before each note is cut to `units_per_note`. So "Reranking changes neither which notes nor which units the answer holds" no longer holds at any `limit`, and the `QUERY_ANSWERED` row of the Log table gains `rerank_notes` and `beyond_cap`.
- Amended 2026-12-15 by the Orchestrator: [SPEC-068 Amendment 2](SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md#amendment-2-2026-12-15) adds the `QUERY_UNITS` line after `QUERY_ANSWERED`: the first 60 returned units by ID only, at most 24 a line, with `part` and `parts`.
- Amended 2026-12-08 by the Architect after product decision 366 ("Amendment 2026-12-08 · Search waits longer for its models"): a query's embedding hedges at 5.0 s with a 15.0 s deadline, and a rerank hedges at 5.0 s with a 10.0 s deadline, so the child's longest answer is 26.0 s. The outer limits nest: the server's call of the child goes from 60 s to 40 s, and the web app's `answerLimit` and the console's `callTimeoutMs` go from 30 s to 45 s. The child's handler `timeout` and the rule of three deadlines in a row are kept. AC-13, AC-17 and AC-19 are changed and AC-20 is added. `draft` until a Verifier reads it.
- Read 2026-12-08 by a Verifier, for the amendment of product decision 366: the limits nest on the MCP tool, the route, the web app and the console (child 26.0 s, server 40 s, web and console 45 s); no Node, undici or proxy default cuts them; the line numbers and AC-13, AC-17, AC-19 and AC-20 hold; set `ready` with 2 non-blocking notes (SPEC-066 line 123's 30 s; Node's request timeouts in row 6).
- Amended 2026-12-14 by the Orchestrator: [SPEC-105](SPEC-105-a-question-is-answered-from-the-notes-and-the-graph-together.md) Amendment 2 applies "Text, coverage and identifiers" to the `fragment` units of a note the Harness described from a recording. Their text is cleaned like a speech row: the anchors, the row's `- ` and timecode link, the Time Contents link lines, the two section headings and the timeline block are removed, rows are joined by one space, and `decoding` is `entities`. Their byte ranges stay those of the raw source. A fragment with no words yields no unit, so no unit covers its bytes. `CUT_VERSION` is 13. A Verifier following this specification's "Verified by" line reads those units by that amendment.
- Amended 2026-12-14 by the Architect of T-119, to take effect when [SPEC-106](SPEC-106-the-answer-speaks-the-questions-language-a-picture-reads-as-text-and-the-graph-is-asked-for.md) is built: `decoding` no longer fully describes `text`. In a note whose header `kind` is present and is neither `text` nor `media`, outside fenced code, the lines of the Docling table renderer (SPEC-106 Part 2) are made rows of plain cells, whatever the unit's `decoding`, which keeps its meaning for the other lines; and a non-recording `fragment` unit of a described note of those kinds is decoded `backslash` outside fenced code and table runs, its `decoding` `backslash`. A text note's own Markdown stays verbatim; a PDF section body is verbatim except for those lines. `CUT_VERSION` is 14. A Verifier following this specification's "Verified by" line applies SPEC-106's `table_text` first and then decodes only the lines outside table runs and outside fenced code (a fenced line of a described unit keeps its backslashes).
- Amended 2026-12-21 by the Implementer of the cut fix ("Amendment 2026-12-21 · A unit's text is bounded in UTF-8 bytes"): a unit's `text` is at most 2,000 UTF-8 bytes, not 2,000 characters, so the answer's 8 passages of SPEC-091 fit its 16,000 bytes whole. `CUT_VERSION` is 15 and rebuilds every index. AC-8 and AC-9 now read bytes. `draft` until a Verifier reads it.
