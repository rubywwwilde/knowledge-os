# The search child's interface (`kos-search/1`)

Inside the server only. It fixes the wire between `apps/server/src/Search.ts` and the Python child so the two sides can be built apart. Behaviour, ranking and logs are those of [SPEC-063](../../mdfy-pipeline/docs/specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md); where this file and the specification differ, the specification wins and this file is corrected.

What the server answers to its own callers (the MCP tool, the console and the web app) is not described here but in [docs/mcp-schema.md](../../../docs/mcp-schema.md#searching-the-notes).

## Commands

Run from `apps/search` with `uv run --locked --no-sync --no-env-file kos-search …`.

- `kos-search prepare --index DIR` creates `DIR` and `DIR/index.sqlite3` or opens them; empties the index when its `index_version` or `cut_version` differs, and the vectors when the model identity differs (that is decided again at `serve`). Takes the index lock like `serve`. Exit 0 done, 3 index in use, 5 failed. Logs `INDEX_PREPARED`. `--publisher-id ID` names the pipeline's stream: another value in the index empties it (`publisher_changed`), and no flag means the pipeline has none. `--keep-publisher` is for an ID that could not be read: the index keeps the stream it has and nothing is emptied for it (not known is not none; the host prepares again once the ID is read; the two flags exclude each other).
- `kos-search serve --index DIR --port 0` listens on `127.0.0.1` only. The token is in `KOS_SEARCH_TOKEN` (32–256 printable non-space ASCII); without it the command exits 2. When listening it writes exactly one line to stdout and nothing else ever:
  `{"ready":true,"url":"http://127.0.0.1:PORT","pid":PID,"contract":"kos-search/1"}`
  Exit 3 when the index is in use. On SIGTERM it finishes the request in hand and exits 0.
- The jobs and the key come from the instance's models file (SPEC-063, "Jobs"; SPEC-067). The environment names it and two overrides, each optional:
  - `KOS_MODELS_CONFIG`: the absolute path of the instance's `models.toml`. Unset, empty or naming nothing, it is the no-file mode. The child loads the pipeline's `model_config.py` from beside its own package (as it loads the readers) and calls `embed_job`, `rerank_job` and `resolve_key` of it, each with one dictionary of `KOS_MODELS_CONFIG`, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL`, each when set and not empty and nothing else: a `MEMORY_OS_*` variable never reaches the module. A job's answer is SPEC-064's, in one of three forms:
    - a job on an HTTP provider: `{"provider":"openrouter","protocol":"embeddings","base_url":"https://openrouter.ai/api/v1","model":"qwen/qwen3-embedding-8b","request":null,"locality":"cloud","origin":"file"}` (`"protocol":"rerank"` and `"model":"qwen/qwen3-reranker-8b"` for the rerank job). `request` is `null` or an object that may hold `dimensions` (the embed job only) and `provider`, OpenRouter's routing.
    - a job on a local runtime: `{"provider":"<name>","protocol":"sentence-transformers","weights":"<absolute folder>","locality":"local","origin":"file"}`, the embed job only here.
    - a refusal: `{"refused":"<code>"}`.
    
    The forms map to states (SPEC-063, "Jobs"):
    - `{"refused":"model_not_configured"}` is `not_configured`, with `reason=model_not_configured`; with a file there is always an answer.
    - Any other refusal is `failed` with that code.
    - A local rerank job, or an HTTP job with `"locality":"local"`, is `failed` with `job_not_run`.
    - Anything else is `failed` with `malformed_job`.
    - A module that cannot be loaded (the file is missing, raises while it loads or lacks one of the three functions) fails both jobs with `model_config_unloadable`.
    
    A job `failed` by its description stays so until the child restarts, with no probe.
  - The key: `resolve_key(answer, environment)` of the module, called at the start, before a call and before each probe of a `failed` job. It reads the file or Keychain item the provider's `key` names; any refusal (`key_missing`, `key_file_unsafe`, `key_not_referenced`, `model_not_configured` when the file no longer has the job, a validity reason, `config_unreadable`) leaves the cloud job `failed` with that reason and `purpose=key`; any other answer counts as `key_missing`. The key never travels in a variable, an argument or a request, and neither it, the key file's path, its variable name, a Keychain item's names nor the models file's path is logged or written to the index.
  - `SEARCH_EMBEDDING_MODEL`, `SEARCH_RERANKER_MODEL`: an absolute path of a local sentence-transformers folder, applied by the module as it applies its override (SPEC-064). With no file, or a file without the job, `SEARCH_EMBEDDING_MODEL` stands for `{"provider":"env_embed","protocol":"sentence-transformers","weights":<its value>,"locality":"local","origin":"env"}`. Beside a local description it replaces `weights`. Beside an HTTP description both jobs are `failed` with `override_provider_mismatch`. A refusal or a malformed description never brings it in. `SEARCH_RERANKER_MODEL` can make the rerank job local, which is `failed` `job_not_run`. Neither is logged or stored.
  - The retired `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` (DEC-067) are never read.
  The probes of the cloud jobs (`input: ["probe"]`; `query: "probe", documents: ["probe"], top_n: 1`; never note text) and the local model's load run after the ready line. Calls go through an opener with no proxy that follows no redirect, each with a deadline for the whole call; query-time calls send one hedge (embedding after 5.0 s, rerank after 5.0 s; deadlines 15.0 s and 10.0 s).
  - Routing (SPEC-063, "The hedge goes to the next provider"): a job's `request.provider` is sent as `provider` exactly as given with the probe, every filler batch and a query's first request; the child does not check its keys. When it holds an `order` of two or more entries, a query's hedge sends a copy whose `order` is rotated by one (`["A", "B"]` becomes `["B", "A"]`, `["A", "B", "C"]` becomes `["B", "C", "A"]`), every other key unchanged, so the hedge asks another upstream; otherwise the hedge's body is the first request's. The job's description itself never changes. An embed job answer with routing, for example: `{"provider":"openrouter","protocol":"embeddings","base_url":"https://openrouter.ai/api/v1","model":"qwen/qwen3-embedding-8b","request":{"provider":{"order":["Nebius","DeepInfra"],"allow_fallbacks":true}},"locality":"cloud","origin":"env"}`. The upstream that answered each request is `PROVIDER_CALL`'s `upstream`; it is not part of the index's model identity.
  - At start the child logs `JOBS_CONFIGURED` (`models_config` `given` or `absent`; `embed` and `rerank` as `configured`, `not_configured`, `refused`, `malformed_job`, `job_not_run`, `override_provider_mismatch` or `model_config_unloadable`; `embed_origin` and `rerank_origin` `file`, `env`, `none` or `-`; the providers, models and localities; `embed_key` and `rerank_key` `found`, a refusal's code or `-`; `offline_flags`), and for each job one of two events, once:
    - when the job is `not_configured`: `MODEL_NOT_CONFIGURED` or `RERANKER_NOT_CONFIGURED`, with `reason=model_not_configured`;
    - when the job is `failed` by its description: `MODEL_FAILED` or `RERANKER_FAILED`, with its `reason` and `purpose=config`.
- For a cloud embed job that is configured, once, after the index is opened and before `SERVICE_READY` (SPEC-120; level 9, function `embed_upstream`): `EMBED_UNPINNED` (`operation_id`, `provider`, `model`, `routing`: `none`, `several_upstreams`, `fallbacks_allowed` or `reserved_name`) when its `request.provider` is not an `order` of one name with `allow_fallbacks = false`, and `EMBED_UPSTREAM_MISMATCH` (`operation_id`, `provider`, `model`, `configured_upstream`, `index_upstream`, `index_vectors`) when the index holds vectors and `meta.embed_upstream` (`unknown` when absent, compared as `unpinned`) differs from the configured upstream word. The child keeps serving. `QUERY_ANSWERED` carries `vectors_upstream` (`pinned`, `unpinned`, `mismatch`, or `-` for a local or absent job). The pin rule applies to a router only: a cloud job whose `base_url` host is `openrouter.ai`, `127.0.0.1` or `::1` (a forwarding proxy is read as a router). Any other cloud embed job is held to its provider: its upstream word (the status's `upstream`, `meta.embed_upstream`) is the provider's name under the word rule, it never logs `EMBED_UNPINNED` unless its name is a reserved word, and its `request.provider`, if any, is sent but not read. `unpinned` and `unknown` are never an upstream word: a name that would give either is `routing=reserved_name`, word `unpinned`. In the index `meta.embed_upstream=unpinned` means the vectors do not come from one upstream: before the cloud filler sends a batch under an upstream other than the index's (an absent key included) the child sets it to `unpinned` (a plain write, no event), so a later pin logs `EMBED_UPSTREAM_MISMATCH index_upstream=unpinned`.
- Logs go to stderr, one event per line, in the pipeline's text form, which the server's relay already parses:
  `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value key=value` — `function` matches `[a-z_]{1,32}`, `BLOCK` `[A-Z_]{1,32}`, values have no spaces (counts, identifiers, reason codes, booleans). The operation ID field is `operation_id`.

## Requests

Every request carries `Authorization: Bearer <token>` (else 401 `{"error":"unauthorized"}`) and `X-Operation-Id` (32 lowercase hex or a UUID; the child makes one when it is absent or malformed and logs `operation_id` with it). Bodies are JSON, UTF-8. Errors are `{"error": "<code>"}` with these statuses: 400 `malformed`, 404 `not_found` (unknown route), 409 `note_digest_mismatch`, 413 `too_large` (a note over 16 MiB), 503 `stopping`, 500 `unexpected` (logged once with `error_class`, never the message).

Content IDs and note content IDs are the app's form, `sha256:` and 64 lowercase hex digits; the child stores them as given. File IDs are opaque strings of 1–200 characters.

### `GET /v1/status`

```
{ "contract": "kos-search/1", "started_at": ISO-8601,
  "index_version": int, "cut_version": int,
  "index": { "notes": int, "units": int, "cards": int, "pending_vectors": int },
  "vectors":  { "state": "not_configured" | "loading" | "ready" | "unavailable" | "failed",
                "reason"?: "model_not_configured" | "malformed_job" | "job_not_run" | "model_config_unloadable"
                         | "override_provider_mismatch" | <any other refusal code of SPEC-064>
                         | "key_missing" | "key_file_unsafe"
                         | "unreachable" | "timeout" | "rate_limited"
                         | "server_error" | "unauthorized" | "bad_answer"
                         | "model_unreadable" | "model_load_failed",
                "provider"?: string, "model"?: string, "locality"?: "cloud" | "local",
                "dims"?: int, "retry_after_ms"?: int,
                "upstream"?: string, "index_upstream"?: string,           // a cloud embed job only (SPEC-120): the configured upstream word
                "upstream_check"?: "pinned" | "unpinned" | "mismatch",    //   and the index's recorded one (`unknown` when absent)
                "model_id"?: string, "device"?: "mps" | "cpu" },          // the last two for the local provider only
  "reranker": { "state": "not_configured" | "loading" | "ready" | "unavailable" | "failed",
                "reason"?: as above, without the two local ones,
                "provider"?: string, "model"?: string, "locality"?: "cloud" | "local", "retry_after_ms"?: int } }   // "local" only for a local job, failed job_not_run
```

`status` also carries `answer` (the answer job's state) and `graph: { "state": "configured" | "not_configured" | "absent" | "unreadable" | "schema_mismatch" | "empty", "schemaVersion": int }`, read once at the start from the folder `KOS_GRAPH_DATA_DIR` names (SPEC-105); the server ignores it.

`retry_after_ms` is the time left in a job's cool-down, while `unavailable` or `failed`. `provider` is the job description's `provider` (`openrouter`), never an upstream. A cloud job has one state, shared by its probe, the filler and queries, and moved by the result of every call (SPEC-063, "One state per cloud job"); the cool-down gates queries only.

### `GET /v1/notes?after=<contentId>&limit=<1..1000>`

What the index holds, ordered by content ID, after `after` (exclusive; omitted = from the start); default limit 500.

```
{ "notes": [{ "content_id", "note_content_id", "epoch": int }], "next": contentId | null }
```

With `content_id=<contentId>` the reply holds that content's row or none, the row carries `without_vector` (its passages that have no vector yet), and `vectors` (the vector job's status) comes beside `notes`.

### `PUT /v1/notes/{contentId}`

Body `{ "note_content_id", "epoch": int, "markdown": string }`. The child checks that `sha256:` + SHA-256 of the UTF-8 bytes of `markdown` equals `note_content_id` (else 409). Then, by the rules of "Same note, new epoch":

```
{ "outcome": "indexed" | "unchanged" | "epoch_updated",
  "replaced": bool, "reader": "compact" | "pdf" | "speech" | "office" | "fallback",
  "reader_refusal": string | null, "units": int, "cards": int }
```

`indexed` commits words before answering; vectors follow in the background.

### `DELETE /v1/notes/{contentId}`

`{ "outcome": "removed" | "absent", "units": int }`. Holders and `note_files` rows of the content are kept.

### `PUT /v1/holders`

Body `{ "contents": [{ "content_id", "file_ids": [fileId, …], "in_trash"?: bool, "history_file_ids"?: [fileId, …] }] }`, 1–1,000 contents. Each file ID is a string of 1–200 characters. Unknown keys or malformed fields return `400`. The child commits one batch together and answers `{ "updated": int }`.

The child replaces each content's current `holders` with `file_ids` and adds the IDs to `note_files`. An empty list clears current holders. Optional `history_file_ids` adds associations only to `note_files`, idempotently. During full reconciliation the server reads the workspace's distinct file-version pairs and sends them for every corresponding pipeline note, including unchanged ones. A failed history read or unacknowledged batch leaves reconciliation incomplete and the server retries.

The live Lake determines current holders and trash (SPEC-094). The server sends `in_trash: true` when every file holding the content now is in the trash. The child excludes marked content from every search under both values of `versions` and with any filter. An omitted field clears the mark. The server sends changes to file lists and marks as well as every mark during full reconciliation. The notes stay indexed and restoring a file needs no new embedding.

Holders, file associations and marks may precede a note. They survive a same-publisher index or cut upgrade. The child rebuilds derived tables and version markers in one SQLite transaction (SPEC-348). A publisher change clears those associations in the same transaction. An index predating the trash table gains it empty on open and the next full send fills it.

### `POST /v1/search`

Body, already validated by the server (the child checks shape again and answers 400 when it is wrong):

```
{ "query": string, "limit": int, "units_per_note": int, "versions": "current" | "all",
  "filters": { "kinds"?: [..], "doc_types"?: [..], "people"?: [..], "organizations"?: [..],
               "places"?: [..], "tags"?: [..], "file_ids"?: [..], "content_ids"?: [..] } }
```

The child applies every filter and `versions` to the set of contents before ranking, and leaves out every content marked `in_trash` (`PUT /v1/holders`). The server drops the file IDs of files in the trash from `file_ids` first, and never sends an empty `file_ids`, which the child reads as no filter. `POST /v1/answer` does not reuse a cached search when any of its notes is marked `in_trash` now. The answer carries the MCP tool's `engines`, `notes` (camelCase, exactly the shape of the tool's answer in SPEC-063) and the index counts; the server adds `operationId`, `search` and `index.pendingNotes` / `index.complete`, which only it knows:

```
{ "engines": { "words", "exact", "vectors", "reranker", "vectorsUpstream"? },   // vectorsUpstream (SPEC-120, a cloud embed job only): pinned | unpinned | mismatch   // vectors: used | pending | loading | not_configured | timed_out | unavailable | failed
  "index": { "notes": int, "units": int, "pendingVectors": int },
  "notes": [ … ] }
```

`engines.reranker` is `used`, `not_needed` (fewer than 2 candidate passages in the whole ranking, see the order below; it wins over every other state), `loading`, `not_configured`, `timed_out` (this query's rerank call passed its deadline), `unavailable` or `failed`; `engines.vectors: "timed_out"` likewise says this query's embedding passed its deadline, and the query answered without vectors.

The order (SPEC-068 and its Amendment 1, steps 5 to 10; it replaces SPEC-063's "Ranking" steps 5 and 6): the **fused order** holds every unit any engine reached, across the notes by fused `score` from the highest, equal scores kept in the order of the notes, then of the units within a note. The **capped list** of a note is its units in score order up to `units_per_note` (with the last-slot rule), and the **capped fused order** is every note's capped list across the notes in the same way. Neither depends on `limit`. The **candidates** (Amendment 4, step 7) are the first 20 units of the fused order, whole (all units, when the fused order holds 20 or fewer), taken before the per-note cap, and on top the **added units**: for each note with a unit among the first 20 of the capped fused order, its first unit in the fused order, when that unit is not among the first 20; at most 10, the first in fused order. They are listed in fused order, at most 30 (`RERANK_MAX_DOCUMENTS` in `rerank.py`). With fewer than 2 candidates `engines.reranker` is `not_needed` and no call is made; with 2 or more it is the job's state, and when the job may be called all candidates go in one call. Without `relevance` each note keeps its capped list and the answer order is the capped fused order. With it, each note keeps its candidates by `relevance` (0..1) from the highest, equal values in fused order, then the units of its capped list that are not candidates, up to `units_per_note` (so a unit beyond the cap can lead its note, and a note can keep both the unit the last-slot rule left out and the one it put in its place); the answer order is the kept candidates by `relevance`, then every other kept unit in the capped fused order. The answer is the first `limit` notes in the order of their first unit, each with its kept units; its units are numbered by `rank` 1..N across notes with no gap, and `score` is the fused score. `relevance` is on exactly the returned units that were candidates, so an answer can hold fewer than the candidates. The answer at a smaller `limit` is the first notes of the answer at a larger one (same units, `score` and `relevance`; `rank` renumbered), given the same reranker scores. `notes` come in the order of their smallest `rank`, and each note's units in `rank` order. A rerank call that fails, passes its deadline or is in its cool-down gives `timed_out`, `unavailable` or `failed` and the capped fused order, never an error status, and so does the child's own rerank code raising. `QUERY_ANSWERED` carries these keys: `reranked` (returned units with `relevance`); `rerank_documents` (documents sent in the query's rerank call, `0` when none was sent); `rerank_digest` (SHA-256, 64 hex characters, of the lines `<content ID>:<unit ID>\n` of the candidates in order, `-` when no call was sent); `rerank_score_digest` (the same over each candidate's `relevance` printed with 6 decimals, `-` when the call gave no scores); `rerank_notes` (distinct notes among the candidates, `0` when no call was sent); `rerank_reserved` (the added units: the documents of the call beyond the first 20, 0 to 10, `0` when no call was sent); and `beyond_cap` (returned units that are not in their note's capped list, `0` without `relevance`). They hold no text, only identifiers and numbers.

Two lines name units by their note (SPEC-068, Amendment 2). Each entry is `<content ID>:<unit ID>` in one form that never drops a line at the server: the content ID as it is when it is `sha256:` and 64 lower-case hex digits, else `-`; the unit ID as it is when it is 1 to 64 of `A-Z`, `a-z`, `0-9`, `.`, `_`, `-` and starts with a letter or a digit, else `~` and the first 16 hex digits of the SHA-256 of its UTF-8 bytes (a unit ID can hold a table header's words, which never reach the log). `rank.py`'s `log_entry` writes every entry. `QUERY_UNITS`, right after `QUERY_ANSWERED` with the same `operation_id`, carries `part`, `parts` and `result_units`: the first 60 returned units in `rank` order, at most 24 entries a line (so at most 3 lines; `units` of `QUERY_ANSWERED` gives the total, and fewer entries than `units` means the list was cut); a search that returns no unit writes none. `ANSWER_PASSAGES`, right before every `ANSWER_WRITTEN` with the same `operation_id`, carries `sent_passages`: the answer's passages, the search's and the graph's, in `n` order, at most 14 entries, on every path (on the job gate it lists the search's passages and `ANSWER_WRITTEN` has `requests=0`: no call was made). Neither holds text.

The line budget: the server's relay drops a child line over 4,096 characters whole, timestamp included, with no report. An entry is at most 136 characters (71 for the content ID, a colon, 64 for the unit ID), so a `QUERY_UNITS` line is under 3,500 characters and an `ANSWER_PASSAGES` line under 2,100. A key added to either line, or a longer list, is measured against 4,096 first; `tests/test_review_fixes.py` mirrors the server's forms and these lengths.

### `POST /v1/answer`

Body: the search request's keys (`query`, `limit`, `units_per_note`, `versions`, `filters`), the optional `search_operation_id` of a search to reuse, and, since SPEC-105, `graph`: a JSON boolean; anything else (`null` included) is `400 malformed`. Absent, the graph is not read, as with `false` (SPEC-326 Amendment 2); `graph_decided_by` in the log is `request` for a given boolean and `default` when the field is absent. There is no router. It is taken off before the search request is compared, so both modes reuse one search. With the graph asked for the child reads the graph store (`KOS_GRAPH_DATA_DIR`) after the gate and the spend reservation, joins each current fact to the passage that holds its quote, sends the facts as a block of links after the passages and, for decisions, commitments, dates, sums, assignees and attributions, makes a second call of the answer job (`purpose=check`) and removes every statement that is not `supported`.

The answer adds, on every path (empty values when the graph or the check was not reached): `answer.statements[]` as `{id, text, cites, facts, kinds, check: "supported" | "not_needed", links: null}`, `answer.removedMeaning`, `answer.meaningCheck {state, version, checkable, supported, overstated, contradicted, unsupported, unchecked}`, `answer.passages[]` with `origin` (`search` | `graph`), `objects[]` and `author: null`, and `answer.graph {state, seeds {named, owner, passages}, objectsVisited, facts[]}`. `graph.state` is `used`, `none_found`, `off` (the request said `false` or sent no `graph`, also when the answer stopped early), `not_read` (a request with `graph: true` stopped before the read), `not_configured`, `absent`, `unreadable`, `schema_mismatch`, `empty`, `timed_out` or `too_large`; in every state but `used` the answer is written from the search passages alone. `links` and `author` are reserved and always `null`.

Faults of the answer job (SPEC-106 Amendment 4). A reply of `200` that fails validation keeps what is readable: its real cost is booked when its usage is readable (else the per-answer cap), and `PROVIDER_CALL` logs `finish_reason` (a code, `-` when absent), `reply_bytes` and `out_tokens`, never the text (every call also logs `in_tokens` and `cached_tokens`, from `usage.prompt_tokens` and `usage.prompt_tokens_details.cached_tokens`, `-` when absent); an answer whose reply is cut (`finish_reason` `length`) is `failed` with reason `answer_cut`, any other unreadable reply `failed`, `bad_answer`; a retry's cut reply logs `retry_result=answer_cut` and leaves the answer `rejected`, `wrong_language`. Such a reply fails its own answer only: the job stays `ready`, and a timeout of the answer, its retry, or its meaning check, or a `bad_answer` of the answer or its retry, counts in `faults_in_row` (a `bad_answer` of the meaning check counts for nothing); the third in a row makes the job `unavailable` (reason: the third fault's kind, 30 s cool-down), and a refused key (`401`) makes it `failed` at once. While the job is held an answer is refused at the gate with no call and no reservation: state `unavailable` (`failed` for a refused key), reason `job_held`, and `ANSWER_WRITTEN` says `held_by` (the job's own reason) and `retry_after_ms` (the time left in the hold). The answer, its meaning check and its retry share one provider session.
