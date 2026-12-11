# kos-search

The search module of Knowledge OS: the child process the server starts and feeds. It cuts each note into units, indexes them by words, literal terms and meaning (an embed job), reranks the first 20 passages of the whole ranking, chosen before the notes are cut to `limit` (a rerank job), and answers `POST /v1/search` on loopback. Contract: [docs/child-interface.md](docs/child-interface.md); behaviour, ranking and logs: SPEC-063 in `../mdfy-pipeline/docs/specs/`.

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
| `KOS_SEARCH_EXIT_WITH_HOST` | `1`: `serve` ends (logs `HOST_GONE`, then stops like SIGTERM) when its stdin closes; the server sets it and keeps a pipe on that stdin |
| `KOS_MODELS_CONFIG` | the absolute path of the instance's `models.toml` (the server passes `<DATA_DIR>/models.toml` to `serve`, as to the pipeline); unset or naming nothing is the no-file mode. The child loads `../mdfy-pipeline/src/memory_os/model_config.py` by its path beside this package (as the readers are loaded; `models.py`) and calls `embed_job`, `rerank_job` and `resolve_key` only, with one dictionary of this variable, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` (each when set and not empty, nothing else: a `MEMORY_OS_*` variable never reaches the module). A job's answer has SPEC-064's three forms: an HTTP job, a local `sentence-transformers` job with `weights`, or `{"refused": code}`. Only `model_not_configured` is `not_configured` (always with that reason); every other refusal is `failed` with its code, a malformed answer is `failed` `malformed_job`, a valid one not run here (a local reranker, an HTTP job with `locality: local`) is `failed` `job_not_run`; each such job stays failed until restart, with no probe, logged once at start with `purpose=config`. A module that cannot be loaded fails both jobs `model_config_unloadable` the same way. A query's hedge sends `request.provider` with `order` rotated by one when `order` has two or more entries. A cloud job calls `<base_url>/embeddings` or `/rerank` through the standard library, with no proxy, no redirect, a deadline for the whole call and, for a query, one hedge (embedding 5.0 s, rerank 5.0 s; deadlines 15.0 s and 10.0 s) |
| (the key) | none: the key comes from `resolve_key(answer, environment)` of the module at the start, before a call and before each probe of a `failed` job, from the file or Keychain item the provider's `key` names in `models.toml`. Any refusal (`key_missing`, `key_file_unsafe`, `key_not_referenced`, `model_not_configured` when the file no longer has the job, a validity reason, `config_unreadable`) fails the job with `purpose=key`; any other answer counts as `key_missing`. The key is never in an environment variable, a log, a status or the index; neither are the key file's path, its variable name, the Keychain item's names or the models file's path |
| `SEARCH_EMBEDDING_MODEL`, `SEARCH_RERANKER_MODEL` | absolute path of a local sentence-transformers folder, applied by the module as an override (SPEC-064): with no file or a file without the job it stands for the local `env_embed` job; beside a local file job it replaces `weights`; beside a cloud job both jobs are `failed` `override_provider_mismatch`. A local reranker is `failed` `job_not_run`. Never logged or stored |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` | bind the local provider's library only; the child sets any missing one and says so in `JOBS_CONFIGURED` (`offline_flags`) |
| `KOS_SEARCH_READERS_DIR` | another folder of the pipeline's offline readers (tests only) |
| `KOS_SEARCH_RECON_NOTES` | tests only: a folder of invented enriched notes outside the repository; the test is skipped when unset |

The three offline readers of `apps/mdfy-pipeline/scenarios/` are loaded by path (`readers.py`), and `model_config.py` the same way (`models.py`); nothing of them is copied. A change to `model_config.py`'s search functions or answer shapes is checked with `uv run --locked pytest` here: `tests/test_model_config_contract.py` loads the real module. A cloud job sends text to its provider: only invented data (DEC-065). The four variables `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` of the first wiring are retired (DEC-067): the child never reads them and the server never passes them; the server names each one still set in its own environment at each spawn (`SEARCH_VARIABLE_RETIRED`). A cloud job is never replaced by a local model.

Each cloud job has one state (`loading`, `ready`, `unavailable`, `failed`) shared by its probe, the filler and queries (`jobs.py`); a failed call starts a 30 s cool-down that keeps queries off the job; the supervisor probes again without a query (1, 2, 4 ... 60 s; every 60 s while `failed`). The embed job's vectors carry the instruction prefix on queries only (Qwen3 models), 16 documents a request, 4 in flight. `rank.py` fuses, builds the capped fused order, reranks its first 20 units whatever the `limit` (`relevance`, `engines.reranker`; `not_needed` when fewer than 2 candidates), then cuts the notes to `limit` and numbers `rank` (SPEC-068). `QUERY_ANSWERED` also says `rerank_documents`, `rerank_digest` and `rerank_score_digest`.

## Log

Stderr, one event per line: `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value`, every event with `operation_id`. Only the keys the server relays are used. No query, note text, key, key path or name, URL path or query, or error message is ever logged; failures carry `reason` and `error_class`. `JOBS_CONFIGURED` says `models_config` (`given` or `absent`), each job's word, `embed_origin` and `rerank_origin` (`file`, `env`, `none`, `-`), `embed_key` and `rerank_key` (`found`, a refusal's code or `-`) and never a path or a name. Events: `JOBS_CONFIGURED`, `INDEX_PREPARED`, `SERVICE_READY`, `MODEL_NOT_CONFIGURED`, `MODEL_LOADING`, `MODEL_READY`, `MODEL_UNAVAILABLE`, `MODEL_FAILED`, `RERANKER_NOT_CONFIGURED`, `RERANKER_LOADING`, `RERANKER_READY`, `RERANKER_UNAVAILABLE`, `RERANKER_FAILED`, `PROVIDER_CALL` (one per request sent), `VECTORS_FILLED`, `NOTE_INDEXED` (also `dropped_units` and `moved_cards`: fragments of a Harness note that yielded no unit, SPEC-097 S0-4, and the cards of those fragments), `NOTE_EPOCH_UPDATED`, `NOTE_READER_REFUSED`, `NOTE_REMOVED`, `QUERY_ANSWERED`, `QUERY_FAILED`, `REQUEST_FAILED`. Stdout carries the ready line and nothing else.

## Layout

`src/kos_search/`: `cut.py` (units and cards), `store.py` (the SQLite index), `rank.py` (engines and fusion), `jobs.py` (a job's answer, the HTTP calls, one state per cloud job), `models.py` (loads `model_config.py` and asks it for the jobs and the key), `embed.py` (local model, cloud and local vector filling), `rerank.py` (the rerank job), `server.py` (HTTP), `cli.py`. Tests in `tests/` use invented text and keys and, for the golden fixtures, read the pipeline's `tests/fixtures`; `tests/stub.py` is a stub provider on loopback (slow, 401/429/500/302, hanging); no test calls a real provider.

## Rules

Units are exact byte ranges of the note, at most 2,000 characters, without overlap; unit IDs are stable for the same note bytes. Fact and credit cards of at most 3 words are not indexed. Bump `CUT_VERSION` (`store.py`, 12) with any change to the cutting and `INDEX_VERSION` with any change to the tables. Fixtures and tests hold only invented text.
