# The search child's interface (`kos-search/1`)

Inside the server only. It fixes the wire between `apps/server/src/Search.ts` and the Python child so the two sides can be built apart. Behaviour, ranking and logs are those of [SPEC-063](../../mdfy-pipeline/docs/specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md); where this file and the specification differ, the specification wins and this file is corrected.

What the server answers to its own callers (the MCP tool, the console and the web app) is not described here but in [docs/mcp-schema.md](../../../docs/mcp-schema.md#searching-the-notes).

## Commands

Run from `apps/search` with `uv run --locked --no-sync kos-search …`.

- `kos-search prepare --index DIR` creates `DIR` and `DIR/index.sqlite3` or opens them; empties the index when its `index_version` or `cut_version` differs, and the vectors when the model identity differs (that is decided again at `serve`). Takes the index lock like `serve`. Exit 0 done, 3 index in use, 5 failed. Logs `INDEX_PREPARED`.
- `kos-search serve --index DIR --port 0` listens on `127.0.0.1` only. The token is in `KOS_SEARCH_TOKEN` (32–256 printable non-space ASCII); without it the command exits 2. When listening it writes exactly one line to stdout and nothing else ever:
  `{"ready":true,"url":"http://127.0.0.1:PORT","pid":PID,"contract":"kos-search/1"}`
  Exit 3 when the index is in use. On SIGTERM it finishes the request in hand and exits 0.
- The environment names the jobs, each optional (SPEC-063, "Jobs"):
  - `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`: a job description as JSON, verbatim from the host. It is exactly what `embed_job` / `rerank_job` of the pipeline's `model_config.py` return (SPEC-064), in one of three forms:
    - a job on an HTTP provider: `{"provider":"openrouter","protocol":"embeddings","base_url":"https://openrouter.ai/api/v1","model":"qwen/qwen3-embedding-8b","request":null,"locality":"cloud","origin":"file"}` (`"protocol":"rerank"` and `"model":"qwen/qwen3-reranker-8b"` for the rerank job). `request` is `null` or an object that may hold `dimensions` (the embed job only) and `provider`, OpenRouter's routing.
    - a job on a local runtime: `{"provider":"<name>","protocol":"sentence-transformers","weights":"<absolute folder>","locality":"local","origin":"file"}`, the embed job only.
    - a refusal: `{"refused":"<code>"}`.
    
    The forms map to states (SPEC-063, "Jobs"):
    - `model_not_configured` is `not_configured`, and so is an unset variable.
    - Any other refusal is `failed` with that code.
    - A local rerank job, or an HTTP job with `"locality":"local"`, is `failed` with `job_not_run`.
    - Anything else is `failed` with `malformed_job`.
    
    A job `failed` by its description stays so until the child restarts, with no probe.
  - `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME`: the absolute path of `<key file>` and the name `<KEY_NAME>` of the variable that holds the key in it, each passed only when set. The child reads the key by the rule of the models configuration's `resolve_key` (SPEC-063, "Jobs"): only a regular file (not a symbolic link; `lstat`, then `O_NOFOLLOW` and `fstat`) owned by its own user with no group or other permission bit, else `key_file_unsafe`; `SEARCH_KEY_NAME` set and a variable name, else `key_missing`; only lines `NAME=value` or `NAME="value"` for that name count, the first of them gives the key, and no other line is ever taken for a key; a missing or unreadable file, no line for the name or an empty value is `key_missing`. Each leaves the cloud job `failed` with that reason. The key never travels in a variable, an argument or a request, and neither it, the path nor the name is logged or written to the index.
  - `SEARCH_EMBEDDING_MODEL`: an absolute path of a local sentence-transformers folder, applied as `embed_job` applies its override. With `SEARCH_EMBED_JOB` unset it stands for `{"provider":"env_embed","protocol":"sentence-transformers","weights":<its value>,"locality":"local","origin":"env"}`. Beside a local description it replaces `weights`. Beside an HTTP description the embed job is `failed` with `override_provider_mismatch`. A refused or malformed description never brings it in. It is never logged or stored.
  The probes of the cloud jobs (`input: ["probe"]`; `query: "probe", documents: ["probe"], top_n: 1`; never note text) and the local model's load run after the ready line. Calls go through an opener with no proxy that follows no redirect, each with a deadline for the whole call; query-time calls send one hedge (embedding after 2.5 s, rerank after 3.0 s). When search is wired to the models configuration, only where these descriptions, the override and the key come from changes; this interface does not.
  - Routing (SPEC-063, "The hedge goes to the next provider"): a job's `request.provider` is sent as `provider` exactly as given with the probe, every filler batch and a query's first request; the child does not check its keys. When it holds an `order` of two or more entries, a query's hedge sends a copy whose `order` is rotated by one (`["A", "B"]` becomes `["B", "A"]`, `["A", "B", "C"]` becomes `["B", "C", "A"]`), every other key unchanged, so the hedge asks another upstream; otherwise the hedge's body is the first request's. The job's description itself never changes. A stand's embed job, for example: `{"provider":"openrouter","protocol":"embeddings","base_url":"https://openrouter.ai/api/v1","model":"qwen/qwen3-embedding-8b","request":{"provider":{"order":["Nebius","DeepInfra"],"allow_fallbacks":true}},"locality":"cloud","origin":"env"}`. The upstream that answered each request is `PROVIDER_CALL`'s `upstream`; it is not part of the index's model identity.
  - At start the child logs `JOBS_CONFIGURED`, and for each job one of two events, once:
    - when the job is `not_configured`: `MODEL_NOT_CONFIGURED` or `RERANKER_NOT_CONFIGURED`, with `reason=model_not_configured`, or no `reason` when the job was not given;
    - when the job is `failed` by its description: `MODEL_FAILED` or `RERANKER_FAILED`, with its `reason` and `purpose=config`.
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
                "reason"?: "model_not_configured" | "malformed_job" | "job_not_run"
                         | "override_provider_mismatch" | <any other refusal code of SPEC-064>
                         | "key_missing" | "key_file_unsafe"
                         | "unreachable" | "timeout" | "rate_limited"
                         | "server_error" | "unauthorized" | "bad_answer"
                         | "model_unreadable" | "model_load_failed",
                "provider"?: string, "model"?: string, "locality"?: "cloud" | "local",
                "dims"?: int, "retry_after_ms"?: int,
                "model_id"?: string, "device"?: "mps" | "cpu" },          // the last two for the local provider only
  "reranker": { "state": "not_configured" | "loading" | "ready" | "unavailable" | "failed",
                "reason"?: as above, without the two local ones,
                "provider"?: string, "model"?: string, "locality"?: "cloud" | "local", "retry_after_ms"?: int } }   // "local" only for a local job, failed job_not_run
```

`retry_after_ms` is the time left in a job's cool-down, while `unavailable` or `failed`. `provider` is the job description's `provider` (`openrouter`), never an upstream. A cloud job has one state, shared by its probe, the filler and queries, and moved by the result of every call (SPEC-063, "One state per cloud job"); the cool-down gates queries only.

### `GET /v1/notes?after=<contentId>&limit=<1..1000>`

What the index holds, ordered by content ID, after `after` (exclusive; omitted = from the start); default limit 500.

```
{ "notes": [{ "content_id", "note_content_id", "epoch": int }], "next": contentId | null }
```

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

Body `{ "contents": [{ "content_id", "file_ids": [fileId, …] }] }`, 1–1,000 contents. For each content the child replaces its `holders` rows with `file_ids` (an empty list: no holder now) and adds them to `note_files`. A content not indexed yet keeps its holders for when its note arrives. Answer `{ "updated": int }`.

### `POST /v1/search`

Body, already validated by the server (the child checks shape again and answers 400 when it is wrong):

```
{ "query": string, "limit": int, "units_per_note": int, "versions": "current" | "all",
  "filters": { "kinds"?: [..], "doc_types"?: [..], "people"?: [..], "organizations"?: [..],
               "places"?: [..], "tags"?: [..], "file_ids"?: [..], "content_ids"?: [..] } }
```

The child applies every filter and `versions` to the set of contents before ranking. The answer carries the MCP tool's `engines`, `notes` (camelCase, exactly the shape of the tool's answer in SPEC-063) and the index counts; the server adds `operationId`, `search` and `index.pendingNotes` / `index.complete`, which only it knows:

```
{ "engines": { "words", "exact", "vectors", "reranker" },   // vectors: used | pending | loading | not_configured | timed_out | unavailable | failed
  "index": { "notes": int, "units": int, "pendingVectors": int },
  "notes": [ … ] }
```

`engines.reranker` is `used`, `not_needed` (fewer than 2 units; it wins over every other state), `loading`, `not_configured`, `timed_out` (this query's rerank call passed its deadline), `unavailable` or `failed`; `engines.vectors: "timed_out"` likewise says this query's embedding passed its deadline, and the query answered without vectors.

The order (SPEC-063, "Ranking", step 6, and "The answer's order and `rank`"): the **fused order** is every unit of the answer, after the `limit` of notes and the cap of `units_per_note`, across all notes, by fused `score` from the highest, equal scores kept in the order of step 5 (the earlier note, then the earlier unit within it). Every unit carries `rank`, its place in the answer's order across notes, 1..N, and `score` (the fused score). Without the reranker `rank` is the place in the fused order. With it, the first 20 units of the fused order are reranked: those units first, by `relevance` (0..1, carried only on them) from the highest, equal values in fused order, then every other unit in fused order. `notes` come in the order of their smallest `rank`, and each note's units in `rank` order, so a note's units stay together while `rank` runs across notes. A rerank call that fails, passes its deadline or is in its cool-down gives `timed_out`, `unavailable` or `failed` and the fused order, never an error status, and so does the child's own rerank code raising.
