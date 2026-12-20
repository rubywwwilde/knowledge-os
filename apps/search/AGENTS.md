# kos-search

The search module of Knowledge OS: the child process the server starts and feeds. It cuts each note into units, indexes them by words, literal terms and meaning (an embed job), reranks up to 30 passages of the whole ranking, chosen before each note is cut to `units_per_note` and before the notes are cut to `limit`: the first 20 passages by score, whatever their place in their note, and the best passage of each other note among the first 20 passages once each note is cut to `units_per_note`, at most 10 more (a rerank job), and answers `POST /v1/search` on loopback; `POST /v1/answer` writes a short answer from the found passages with one call of the answer job, within that job's spend caps (SPEC-091 in the same folder). Contract: [docs/child-interface.md](docs/child-interface.md); behaviour, ranking and logs: SPEC-063 in `../mdfy-pipeline/docs/specs/`.

## Commands

Run from `apps/search` with Python 3.14 and uv.

- `uv sync --locked` installs the environment (torch is large: the first sync downloads it once). Never run `uv lock` or an unlocked sync without the owner's word.
- `uv run --locked --no-sync kos-search prepare --index DIR` creates or opens the index; empties it when its index or cutting version differs. Exit 0, 3 index in use, 5 failed.
- `KOS_SEARCH_TOKEN=<32-256 printable characters> uv run --locked --no-sync kos-search serve --index DIR --port 0` listens on 127.0.0.1 and writes one JSON ready line to stdout. Exit 2 without a token, 3 index in use. SIGTERM ends it after the request in hand.
- `uv run --locked python -B scenarios/answer_stub.py --port PORT --script SCRIPT.json [--record REQUESTS.jsonl]` starts the test stand's stub provider on `127.0.0.1:PORT` (1024-65535): one JSON ready line on stdout, a script of steps per kind of call (`answer`, `check`, `embed`, `rerank`), `POST /__stub/script` and `GET /__stub/requests` for the stand, SIGTERM or SIGINT to end it (exit 0; exit 2 with `STUB_REFUSED reason=...`: `port_invalid`, `port_in_use`, `script_unreadable`, `script_malformed`, `record_unwritable`). Invented data only; it loads `tests/stub.py` by its path (SPEC-105).
- Tests: `uv run --locked pytest`. `tests/graph_fixture.py` builds an invented graph store with the graph's own migrations (`apps/graph/src` on `sys.path` in the builder only) and invented notes; `tests/graph_world.py` is the persona's world.

## The test stand's models file

The stand that runs the stub (SPEC-105, "The test stand's stub") uses this `<DATA_DIR>/models.toml` (mode 600, owned by the user running the server) and a key file `<STAND>/stub.env` (mode 600) with one line `STUB_KEY=sk-invented-key-0001`. Replace `PORT` with the stub's port and `/ABSOLUTE/STAND` with the stand's folder. `embed` and `rerank` are declared on a cloud forwarding proxy on loopback because the child does not run an HTTP `embed` job of a `local` provider, and runs an HTTP `rerank` job of one only when a rule of the models file names `transcripts` to it (SPEC-106; otherwise the job is `not_configured` with `transcripts_not_allowed`); only `answer` is `local`, so no transcript may go to it. For AC-9's stand without an answer job, leave out `[providers.stand_answer]` and `[jobs.answer]`; for AC-11 set `spend_cap_per_answer = 0.001` and `spend_cap_per_day = 0.003`; for AC-7's session header add `session_header = "x-session-id"` to `stand_answer`. Before the server starts, `uv run --locked memory-os config check --config <DATA_DIR>/models.toml` in `apps/mdfy-pipeline` exits 0.

```toml
version = 1
[instance]
layer = "synthetic"

# Invented; nothing is ever sent to it: the forwarding proxy below names it.
[providers.stand_upstream]
protocol = ["embeddings", "rerank"]
locality = "cloud"
base_url = "https://upstream.invalid/api/v1"

# The stub, for search's two jobs: a forwarding proxy on loopback, as the child's own tests declare it.
[providers.stand_search]
protocol = ["embeddings", "rerank"]
locality = "cloud"
base_url = "http://127.0.0.1:PORT"
forwards_to = "stand_upstream"
key = { file = "/ABSOLUTE/STAND/stub.env", var = "STUB_KEY" }

# The same stub, for the answer: a model on this Mac, with no transcripts rule.
[providers.stand_answer]
protocol = "chat-completions"
locality = "local"
base_url = "http://127.0.0.1:PORT"

[jobs.embed]
use = ["stand_search:qwen/qwen3-embedding-8b"]

[jobs.rerank]
use = ["stand_search:qwen/qwen3-reranker-8b"]

[jobs.answer]
use = ["stand_answer:invented-answer-model"]
spend_cap_per_answer = 0.02
spend_cap_per_day = 1.00

[[egress]]
to = "stand_upstream"
layers = ["synthetic"]
material = ["text", "transcripts", "queries"]
sources = "all"
```

## Environment

| Variable | Meaning |
|---|---|
| `KOS_SEARCH_TOKEN` | the bearer token (required by `serve`) |
| `KOS_SEARCH_EXIT_WITH_HOST` | `1`: `serve` ends (logs `HOST_GONE`, then stops like SIGTERM) when its stdin closes; the server sets it and keeps a pipe on that stdin |
| `KOS_MODELS_CONFIG` | the absolute path of the instance's `models.toml` (the server passes `<DATA_DIR>/models.toml` to `serve`, as to the pipeline); unset or naming nothing is the no-file mode. The child loads `../mdfy-pipeline/src/memory_os/model_config.py` by its path beside this package (as the readers are loaded; `models.py`) and calls `embed_job`, `rerank_job`, `answer_job` (when the module has it) and `resolve_key` only, with one dictionary of this variable, `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` (each when set and not empty, nothing else: a `MEMORY_OS_*` variable never reaches the module). A job's answer has SPEC-064's three forms: an HTTP job, a local `sentence-transformers` job with `weights`, or `{"refused": code}`. Only `model_not_configured` is `not_configured` (always with that reason); every other refusal is `failed` with its code, a malformed answer is `failed` `malformed_job`, a valid one not run here (a local reranker, an HTTP job with `locality: local`) is `failed` `job_not_run`; each such job stays failed until restart, with no probe, logged once at start with `purpose=config`. A module that cannot be loaded fails both jobs `model_config_unloadable` the same way. A query's hedge sends `request.provider` with `order` rotated by one when `order` has two or more entries. A cloud job calls `<base_url>/embeddings` or `/rerank` through the standard library, with no proxy, no redirect, a deadline for the whole call and, for a query, one hedge (embedding 5.0 s, rerank 5.0 s; deadlines 15.0 s and 10.0 s) |
| (the key) | none: the key comes from `resolve_key(answer, environment)` of the module at the start, before a call and before each probe of a `failed` job, from the file or Keychain item the provider's `key` names in `models.toml`. Any refusal (`key_missing`, `key_file_unsafe`, `key_not_referenced`, `model_not_configured` when the file no longer has the job, a validity reason, `config_unreadable`) fails the job with `purpose=key`; any other answer counts as `key_missing`. The key is never in an environment variable, a log, a status or the index; neither are the key file's path, its variable name, the Keychain item's names or the models file's path |
| `SEARCH_EMBEDDING_MODEL`, `SEARCH_RERANKER_MODEL` | absolute path of a local sentence-transformers folder, applied by the module as an override (SPEC-064): with no file or a file without the job it stands for the local `env_embed` job; beside a local file job it replaces `weights`; beside a cloud job both jobs are `failed` `override_provider_mismatch`. A local reranker is `failed` `job_not_run`. Never logged or stored |
| `HF_HUB_OFFLINE`, `TRANSFORMERS_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` | bind the local provider's library only; the child sets any missing one and says so in `JOBS_CONFIGURED` (`offline_flags`) |
| `KOS_GRAPH_DATA_DIR` | the absolute folder of the graph module's store (`graph.sqlite`), which the server passes to `serve` (SPEC-105): the folder `GRAPH_DATA_DIR` names, else `<DATA_DIR>/graph`. Unset, empty or relative, the graph is `not_configured`; set with no file there, `absent`. The child only reads it, per answer, in one read-only transaction (`graph.py`); it never writes it, takes `graph.lock` or migrates it, and never logs the path |
| `KOS_SEARCH_READERS_DIR` | another folder of the pipeline's offline readers (tests only) |
| `KOS_SEARCH_RECON_NOTES` | tests only: a folder of invented enriched notes outside the repository; the test is skipped when unset |

The four offline readers of `apps/mdfy-pipeline/scenarios/` (compact, PDF, speech and Harness notes) are loaded by path (`readers.py`), and `model_config.py` the same way (`models.py`); nothing of them is copied. A change to `model_config.py`'s search functions or answer shapes is checked with `uv run --locked pytest` here: `tests/test_model_config_contract.py` loads the real module. A cloud job sends text to its provider: only invented data (DEC-065). The four variables `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` of the first wiring are retired (DEC-067): the child never reads them and the server never passes them; the server names each one still set in its own environment at each spawn (`SEARCH_VARIABLE_RETIRED`). A cloud job is never replaced by a local model.

Each cloud job has one state (`loading`, `ready`, `unavailable`, `failed`) shared by its probe, the filler and queries (`jobs.py`); a failed call starts a 30 s cool-down that keeps queries off the job; the supervisor probes again without a query (1, 2, 4 ... 60 s; every 60 s while `failed`). The embed job's vectors carry the instruction prefix on queries only (Qwen3 models), 16 documents a request, 4 in flight. `rank.py` fuses, reranks the first 20 units of the fused order of every reached unit, whatever the `limit`, and on top the best unit of each other note among the first 20 units of the capped fused order, at most 10 more, 30 documents at most (`RERANK_MAX_DOCUMENTS`; `relevance`, `engines.reranker`; `not_needed` when fewer than 2 candidates), then cuts each note to `units_per_note` (its candidates by `relevance` first), cuts the notes to `limit` and numbers `rank` (SPEC-068, Amendments 1, 3 and 4). `QUERY_ANSWERED` also says `rerank_documents`, `rerank_digest`, `rerank_score_digest`, `rerank_notes`, `rerank_reserved` and `beyond_cap`.

## Log

Stderr, one event per line: `YYYY-MM-DD HH:MM:SS,mmm [IMP:n][function][BLOCK] key=value`, every event with `operation_id`. Only the keys the server relays are used. No query, note text, key, key path or name, URL path or query, or error message is ever logged; failures carry `reason` and `error_class`. `JOBS_CONFIGURED` says `models_config` (`given` or `absent`), each job's word, `embed_origin` and `rerank_origin` (`file`, `env`, `none`, `-`), `embed_key` and `rerank_key` (`found`, a refusal's code or `-`) and never a path or a name. Events: `JOBS_CONFIGURED`, `EMBED_UNPINNED` and `EMBED_UPSTREAM_MISMATCH` (SPEC-120: a cloud embed job's pin and the index's recorded upstream, `meta.embed_upstream`; the index says which upstream made its vectors, never part of `model_id`; `engines.vectorsUpstream`; the pin rule is for a router (`openrouter.ai`, loopback), any other cloud job is held to its provider's name; `unpinned` and `unknown` are never a word, and `unpinned` in the index means mixed: the filler writes it before a batch under another upstream), `INDEX_PREPARED`, `SERVICE_READY`, `MODEL_NOT_CONFIGURED`, `MODEL_LOADING`, `MODEL_READY`, `MODEL_UNAVAILABLE`, `MODEL_FAILED`, `RERANKER_NOT_CONFIGURED`, `RERANKER_LOADING`, `RERANKER_READY`, `RERANKER_UNAVAILABLE`, `RERANKER_FAILED`, `PROVIDER_CALL` (one per request sent), `VECTORS_FILLED`, `NOTE_INDEXED` (also `dropped_units` and `moved_cards`: fragments of a Harness note that yielded no unit, SPEC-097 S0-4, and the cards of those fragments), `NOTE_EPOCH_UPDATED`, `NOTE_READER_REFUSED`, `NOTE_REMOVED`, `QUERY_ANSWERED`, `QUERY_FAILED`, `REQUEST_FAILED`; for the answer (SPEC-105) `GRAPH_CONFIGURED` and `GRAPH_READ` (counts and codes only: no name, quote, value or path of the graph; `facts_name_withheld`, `facts_value_withheld` and `objects_name_withheld` count what the rule of "Names read from a recording" left out), `ANSWER_CHECKED` and a `PROVIDER_CALL` with `purpose=check`, and `ANSWER_WRITTEN` with the graph and meaning-check counts and the shape of the reply the state was judged from: `reply_answerable` (a flag), `reply_facts_listed`, `reply_cites`, `reply_statement_chars` and `reply_missing_chars` (counts; absent when no call returned a valid reply) and `reply_error` (the code of the validator's last refusal, `-` for none), never any text of the reply (SPEC-106 Amendment 7). Stdout carries the ready line and nothing else.

## Layout

`src/kos_search/`: `cut.py` (units and cards), `store.py` (the SQLite index), `rank.py` (engines and fusion), `jobs.py` (a job's answer, the HTTP calls, one state per cloud job), `models.py` (loads `model_config.py` and asks it for the jobs and the key), `embed.py` (local model, cloud and local vector filling), `rerank.py` (the rerank job), `answer.py` (the answer: its prompt `a9` (2 to 5 statements; every quotation must copy a continuous cited span and independent facts have separate statements. It keeps the details of the cited passages, states only what answers the question asked, gives the later of a corrected value and says who spoke, and its reminder line follows the passages; SPEC-106 Amendments 6 and 7), which says the question's script as one instruction, the last line of the system message and again the last line of the user message, in a short shape or, when `other_script` (the passages' topic, context and text, joined, are in another script than the question's), a long one with the quoting rule; a half-answer is answered (the prompt asks for `answerable: true` with the part found, and `check` overrules `answerable: false` with surviving statements when the meaning check is available, sending every statement to it, `answerable_overruled`); with no link sent a statement's `facts` is ignored and the statement kept, its `facts` empty (SPEC-106 Amendment 8); the meaning check is `c2`, a reply that fails validation keeps its usage, `finish_reason` and size in the log (`answer_cut` when cut at `max_tokens`) and fails its own answer only (three faults in a row hold the job; a held answer is `job_held` with `held_by`), the route call has its own provider session, and answers in the question's language (`script_of`: the question keeps three fallback sets and counts in the first a capitalised word that opens a sentence (a capital there is grammar, not a name; the passages joined for `other_script` count it too, without the question's last-opener step), the answer's side counts only lower-case words outside quotes and fewer than 3 letters is no script; two different scripts are `wrong_language`), then at most one retry of a wrong-script answer (the first call's messages, its reply as an assistant turn and one correction; inside the answer's time with at least 5 s for it, the per-answer and day caps and its own ledger row; logged `retried`, `retry_skipped` (`no_time`, `cap`, `daily_cap`, `unavailable`) and `retry_result`; the script rule runs before the meaning check so a wrong-script reply costs no check call), call, check against the passages, the meaning check `c2`, cache, and SPEC-106's question router: job `route_question`, prompt `r1`, the word `graph` or `search`, booked under the answer's caps, with a fallback to the notes on every fault recorded as `graph_decided_by`), `graph.py` (SPEC-105 and SPEC-106: the read-only reader of the graph store by a declared column contract, the join of a graph fact to the passage that holds its quote, the named seeds and the owner only for the relations the question's words cue, at most 24 candidates a seed one step out, current and superseded, the selection of at most 12 by the rerank job (`purpose=select`, score 0.5) or by code, and the block of links with their dates and whether each is current). A local reranker that returns raw scores is clamped to 0..1 by the validator, so `FACT_SCORE_MIN` 0.5 may not carry over to such a model; a recording's fact is sent to the rerank job only when that job may receive transcripts, else the code alone may choose it (`facts_selected_by=code_transcripts_held` when nothing else is left to score), `spend.py` (the answer's spend ledger of the day, `answer_spend.sqlite3` beside the index), `semantic.py` (the fragment metadata of Harness notes), `textproc.py` (words, stems and literal terms), `normal.py` (the normalisation of quoted text for the answer's check), `log.py`, `server.py` (HTTP), `cli.py`. `scenarios/meaning_check_probe.py` sends the meaning check on invented pairs (AC-6 of SPEC-105; `uv run --locked python -B scenarios/meaning_check_probe.py --pairs FILE --models FILE`); `scenarios/graph_compare.py` measures search alone against search with the graph (it reads the server log's JSON lines from each line's first `{`); `scenarios/answer_stub.py` is the stub provider a test stand starts from a shell (`test_answer_stub.py` tests it). Tests in `tests/` use invented text and keys and, for the golden fixtures, read the pipeline's `tests/fixtures`; `tests/stub.py` is a stub provider on loopback (slow, 401/429/500/302, hanging); no test calls a real provider.

## Rules

Units are exact byte ranges of the note, at most 2,000 characters, without overlap; unit IDs are stable for the same note bytes. Fact and credit cards of at most 3 words are not indexed. Bump `CUT_VERSION` (`store.py`, 14: the unit text of a recording the Harness described is cleaned of the speech note's markup, a table is cut as rows of plain cells and the backslash decoding of described units (SPEC-106)) with any change to the cutting and `INDEX_VERSION` with any change to the tables. Fixtures and tests hold only invented text.
