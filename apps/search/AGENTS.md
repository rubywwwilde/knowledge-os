# kos-search

The search module of Knowledge OS: the child process the server starts and feeds. It cuts each note into units, indexes them by words, literal terms and meaning (an embed job), reranks the first 20 passages of an answer (a rerank job), and answers `POST /v1/search` on loopback. Contract: [docs/child-interface.md](docs/child-interface.md); behaviour, ranking and logs: SPEC-063 in `../mdfy-pipeline/docs/specs/`.

## Commands

Run from `apps/search` with Python 3.14 and uv.

- `uv sync --locked` installs the environment (torch is large: the first sync downloads it once). Never run `uv lock` or an unlocked sync without the owner's word.
- `uv run --locked --no-sync kos-search prepare --index DIR` creates or opens the index; empties it when its index or cutting version differs. Exit 0, 3 index in use, 5 failed.
- `KOS_SEARCH_TOKEN=<32-256 printable characters> uv run --locked --no-sync kos-search serve --index DIR --port 0` listens on 127.0.0.1 and writes one JSON ready line to stdout. Exit 2 without a token, 3 index in use. SIGTERM ends it after the request in hand.
- Tests: `uv run --locked pytest`.

## Environment

| Variable | Meaning |
|---|---|
| `KOS_SEARCH_TOKEN` | the bearer token (required by `serve`) |
| `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB` | a job's description as JSON in the shape of the models configuration (`provider`, `protocol`, `base_url`, `model`, `request`, `locality`, `origin`), in SPEC-064's three forms: an HTTP job (`request` may be `null`), a local `sentence-transformers` job with `weights`, or `{"refused": code}`; each optional. Only `model_not_configured` (or no variable) is `not_configured`; every other refusal is `failed` with its code, a malformed description is `failed` `malformed_job`, a valid one not run here (a local reranker, an HTTP job with `locality: local`) is `failed` `job_not_run`; each such job stays failed until restart, with no probe, logged once at start with `purpose=config`. `RERANKER_NOT_CONFIGURED` / `MODEL_NOT_CONFIGURED` are logged once at start for an absent job. A query's hedge sends `request.provider` with `order` rotated by one when `order` has two or more entries. A cloud job calls `<base_url>/embeddings` or `/rerank` through the standard library, with no proxy, no redirect, a deadline for the whole call and, for a query, one hedge (embedding 2.5 s, rerank 3.0 s; deadlines 6.5 s and 5.5 s) |
| `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME` | the key's file (absolute path) and the variable that holds it there. Read by `resolve_key`'s rule: a regular, user-owned file with no group or other bit (else `key_file_unsafe`), the first `NAME=value` line of that name only (else `key_missing`). The key is never in an environment variable, a log, a status or the index; neither are the path and the name |
| `SEARCH_EMBEDDING_MODEL` | absolute path of a local sentence-transformers folder (bge-m3): the local embed provider's weights. Stands for the `env_embed` local job when `SEARCH_EMBED_JOB` is unset or `model_not_configured`; replaces `weights` beside a local job; beside an HTTP job both jobs are `failed` `override_provider_mismatch`; ignored beside any other refusal or a malformed description. Never logged or stored |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` | bind the local provider's library only; the child sets any missing one and says so in `JOBS_CONFIGURED` (`offline_flags`) |
| `KOS_SEARCH_READERS_DIR` | another folder of the pipeline's offline readers (tests only) |
| `KOS_SEARCH_RECON_NOTES` | tests only: a folder of invented enriched notes outside the repository; the test is skipped when unset |

The three offline readers of `apps/mdfy-pipeline/scenarios/` are loaded by path (`readers.py`); nothing of them is copied. A cloud job sends text to its provider: only invented data (DEC-065). A cloud job is never replaced by a local model.

Each cloud job has one state (`loading`, `ready`, `unavailable`, `failed`) shared by its probe, the filler and queries (`jobs.py`); a failed call starts a 30 s cool-down that keeps queries off the job; the supervisor probes again without a query (1, 2, 4 ... 60 s; every 60 s while `failed`). The embed job's vectors carry the instruction prefix on queries only (Qwen3 models), 16 documents a request, 4 in flight. `rank.py` fuses, orders the answer across notes (`rank`) and reranks the first 20 units (`relevance`, `engines.reranker`).

## Log

Stderr, one event per line: `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value`, every event with `operation_id`. Only the keys the server relays are used. No query, note text, key, key path or name, URL path or query, or error message is ever logged; failures carry `reason` and `error_class`. Events: `JOBS_CONFIGURED`, `INDEX_PREPARED`, `SERVICE_READY`, `MODEL_NOT_CONFIGURED`, `MODEL_LOADING`, `MODEL_READY`, `MODEL_UNAVAILABLE`, `MODEL_FAILED`, `RERANKER_NOT_CONFIGURED`, `RERANKER_LOADING`, `RERANKER_READY`, `RERANKER_UNAVAILABLE`, `RERANKER_FAILED`, `PROVIDER_CALL` (one per request sent), `VECTORS_FILLED`, `NOTE_INDEXED`, `NOTE_EPOCH_UPDATED`, `NOTE_READER_REFUSED`, `NOTE_REMOVED`, `QUERY_ANSWERED`, `QUERY_FAILED`, `REQUEST_FAILED`. Stdout carries the ready line and nothing else.

## Layout

`src/kos_search/`: `cut.py` (units and cards), `store.py` (the SQLite index), `rank.py` (engines and fusion), `jobs.py` (job descriptions, the key, the HTTP calls, one state per cloud job), `embed.py` (local model, cloud and local vector filling), `rerank.py` (the rerank job), `server.py` (HTTP), `cli.py`. Tests in `tests/` use invented text and keys and, for the golden fixtures, read the pipeline's `tests/fixtures`; `tests/stub.py` is a stub provider on loopback (slow, 401/429/500/302, hanging); no test calls a real provider.

## Rules

Units are exact byte ranges of the note, at most 2,000 characters, without overlap; unit IDs are stable for the same note bytes. Fact and credit cards of at most 3 words are not indexed. Bump `CUT_VERSION` (`store.py`, 4) with any change to the cutting and `INDEX_VERSION` with any change to the tables. Fixtures and tests hold only invented text.
