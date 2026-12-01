# Agents search notes by words and by meaning over the app's MCP

Third live acceptance, 2026-11-30, by an independent Verifier (Sonnet-class agent acting as a user), against SPEC-063 (`status: ready` after its fourth to sixth readings), on the uncommitted working copy of the search branch rebased onto `knowledge-os` main `f3f57b6` (T-082: the models file and the step-based start of the pipeline child). The Verifier called the server's own `/mcp` (`initialize`, `notifications/initialized`, `tools/call` with the session header) and judged by the answers, the server's stderr log (JSON lines, the child's events relayed) and state read independently and read-only with SQLite (`door.sqlite3` of the pipeline, `index.sqlite3` of search). All data is invented; no text of the stands is written here (counts, IDs and reason codes only). Evidence outside git: `$EVIDENCE` (the folder `acceptance3` of the search recon directory): scripts, logs cut by run, answers, tables.

**Earlier runs.** The first acceptance (local bge-m3, no reranker) is in `acceptance/`, the second (OpenRouter without routing; AC-16, AC-17 and AC-19 failed) in `acceptance2/`, both beside `$EVIDENCE`. Their methods and scripts were reused; none of their verdicts.

## The stands

- Model stand (port 8760): entries `kos-search-model` (both jobs, with `request.provider` orders embed `Nebius`, `DeepInfra` and rerank `PrimeIntellect`, `Fireworks`, fallbacks allowed) and `kos-search-model-norerank` (the same without the rerank job, over the same index). The owner's key file is read by the child; the Verifier never opened it. **Departure:** the pipeline's notes (43 at the end) were reused from the earlier runs; its search index was kept from the second run (cut version 4, same model identity), and emptied only for the filling run of AC-17.
- Base stand (port 8761): entries `kos-search-base`, `kos-search-base-jobs` (reads `jobs/embed`, `rerank`, `keyfile`, `keyname`, `model`). **Departure:** its pipeline data (38 notes) is the first acceptance's, not new.
- Stub provider (the Verifier's own, loopback port 18799, started from the shell because it cannot be a launch entry): `/embeddings` (hashed 64-dimension vectors) and `/rerank` (word-overlap scores); modes 429 with `Retry-After: 5`, 500, 401, 302, wrong length, a missing index, a body trickled over 35 s, a first answer delayed 20 s, switched per path; it records header names, bodies and whether `Authorization` equals the invented key. Invented key files (mode 0600 and 0644, a symbolic link, only another variable) are in `$EVIDENCE`; the owner's key file never went to the stub.
- Local weights for AC-13 (e) and AC-19: the bge-m3 folder named by the Orchestrator, passed through `jobs/model`.
- Question sets: the earlier measurement's `stand`, `cross`, `chat`, `quoted`, `unknown` and its world file, outside git.

## Results at a glance

| AC | Verdict |
|---|---|
| 1 | PASS |
| 2 | PASS (the key's own value was not searched; the Orchestrator runs that) |
| 3 | PASS (second run, not repeated here) |
| 4 | PASS (sanity after the rebase) |
| 5 | PASS (second run, not repeated here) |
| 6 | PASS (sanity, model stand) |
| 7, 8, 9 | PASS (second run, not repeated here) |
| 10 | PASS (sanity) |
| 11, 12 | PASS (second run, not repeated here) |
| 13 | PASS (with one inconsistency of the specification, below) |
| 14 | PASS (sanity) |
| 15 | PASS (second run, not repeated here) |
| 16 | PASS |
| 17 | PASS |
| 18 | PASS |
| 19 | PASS |

## AC-1 · Start, supervise, restart

Model stand: `SPAWN` of the search child 22:42:50.330Z, `READY_VALIDATED` 103 ms later (limit 30 s), `JOBS_CONFIGURED` (both `configured`, `key_readable=true`), `SERVICE_READY` (`cut_version` 4, 41 notes), `RERANKER_READY` (`load_ms` 1,084, `openrouter`, `qwen/qwen3-reranker-8b`, `cloud`), `MODEL_READY` (`load_ms` 3,942, `dims` 4096); `RECONCILE_FINISHED` `pipeline_notes` 41, `indexed_before` 41, `sent` 0. Kill test: a new invented Markdown file placed, the child killed with `kill -9` at once: `CHILD_EXIT` 137, `SPAWN` 1.47 s later, `READY_VALIDATED` 109 ms after it, reconciliation `sent` 0 (the pipeline had not written the note yet); the 41 rows survived; the follower sent the new content as its base note, and again as the enriched one when the pipeline replaced it (two `NOTE_SENT`, one content, no other); the marker word found with `words`, `exact`, `vector`; 42 notes, `complete` true. Evidence: `run-model1.log`, `ac1-after-kill.log`, `ac1-search-after.txt`. **PASS.**

## AC-2 · Nothing leaves the machine but the two jobs' calls

`lsof -nP -i -a -p <child>` once a second for 70 s while 20 queries ran: the listener on loopback, loopback connections from the server, and TCP connections to port 443 of `104.18.3.115` and `2606:4700::6812:273` / `:373` (the addresses `openrouter.ai` resolves to); 43 `PROVIDER_CALL` events in the window, all `host=openrouter.ai`. The child's environment names: `HF_HUB_DISABLE_TELEMETRY`, `HF_HUB_OFFLINE`, `HOME`, the token, `PATH`, `PYTHONDONTWRITEBYTECODE`, `SEARCH_EMBED_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME`, `SEARCH_RERANK_JOB`, `TRANSFORMERS_OFFLINE`, and `UV`, `UV_RUN_RECURSION_DEPTH`, `VIRTUAL_ENV`, `__CF_USER_TEXT_ENCODING` (set by `uv` and macOS); none matches `OPENAI`, `MEMORY_OS`, a proxy or `sk-or`. The 20 query texts, `sk-or`, `openrouter.ai/api`, a `.env` name and the config path occur 0 times in the log segment. The search for the key's own value was not run (the Verifier may not open the key file; the Orchestrator runs it). Base stand: shown in the second run. Evidence: `ac2-*`. **PASS.**

## AC-4, AC-6, AC-10, AC-14 · sanity after the rebase

AC-4: a new invented file was in the index 4 s after placement (`words`, `exact`, `vector`). AC-6: model stand, a file copied, overwritten and trashed: both file IDs on the shared content, the old content kept through the copy and then `current: false`, `fileIds: []` with `"all"`, the new text found by the first file's ID (`ac6-model.out`). AC-10: 7 of 7 guide rows return their unit with the row's type in `via`, ranges equal; 224 fact and credit cards, none of at most 3 words; readers give 247 fact rows, 40 of at most 3 words; `cut_version` 4. AC-14: 13 malformed calls each `-32602` and no `MCP_SEARCH_*` event for them (one event, for the valid 1,000-character query); `instructions` name `rank` and `engines.reranker` and no reason code; the server's tests pass (601, including the doc-type equality and the module that throws). **PASS.**

## AC-13 · Meaning with words; each state of the embed job

- Model stand: the cross-language README questions (X1 to X3 of the set) are at place 1 in the recall run below with `vector` in `matched` (second run's check, same code path; in this run X1 to X3 are among the 14 at rank 1). While vectors filled (empty index), `engines.vectors` was `pending` for all 20 queries and `complete` false.
- (a) With the bge-m3 folder in `SEARCH_EMBEDDING_MODEL`, beside: `{"refused":"job_layer_not_allowed"}`: `failed`, `MODEL_FAILED reason=job_layer_not_allowed purpose=config` once, `JOBS_CONFIGURED embed=refused`; `{"provider":"openrouter"}`: `failed`, `malformed_job`, `purpose=config`; the stub's HTTP embed job: `failed`, `override_provider_mismatch` for the embed job and the rerank job (`RERANKER_FAILED`) both; no `PROVIDER_CALL`, no model load in these. Beside `{"refused":"model_not_configured"}` the answer is **`used`** with `embed_locality=local`, the model loaded (`MODEL_READY`, `dims` 1024): the build follows "Jobs" ("beside `model_not_configured` it stands for `env_embed`"), while AC-13 (a)'s first bullet says `not_configured` with `MODEL_NOT_CONFIGURED` and no load. The two texts disagree; see Findings. The stub's embed job with `"request": null` and no model: `used`; the stub saw 27 requests, none with a `provider` or `dimensions` field.
- (b) The owner's embed description with invented key files: missing file `key_missing`; mode 0644 `key_file_unsafe`; a symbolic link `key_file_unsafe`; only another variable `key_missing`; the key name unset `key_missing`; `failed` each time, `purpose=key`, no `PROVIDER_CALL`, no key, name or path in the log.
- (c) A closed port: `unavailable` `unreachable`; probes at 1, 2, 4, 8, 16 s; the next query call 30 s after the last failure; answers in the meantime within 0.1 s.
- (d) The stub with `request.provider.order` `["StubA","StubB"]`: 429 with `Retry-After: 5` gave `unavailable rate_limited`, probes every 5 s; 500 `server_error`, probes 1, 2, 4, 8, 16 s, no query call within 30 s; trickled bodies: each query answered in 6.51 s with `timed_out`, its hedge (`attempt 2`) 2.51 s after the first request, the third in a row made the job `unavailable timeout`; 302 `failed bad_answer` (no request to the redirect path); 401 `failed unauthorized`; a wrong length `failed bad_answer`; each recovered with `MODEL_READY` and `used`. While `failed`, probes every 60 s (checked apart). The stub recorded: probes (14) and every first query request with the job's routing; the 4 hedges with `{"order":["StubB","StubA"],"allow_fallbacks":true}`; no `dimensions`; every query beginning with the instruction, probes and documents without it; `Authorization` equal to the invented key in all 40 requests; only the headers `Accept-Encoding`, `Authorization`, `Connection`, `Content-Length`, `Content-Type`, `Host`, `User-Agent`.
- (e) With the local folder: no job and `SEARCH_EMBEDDING_MODEL`: `used`, `embed_provider=env_embed`, no `PROVIDER_CALL`; the same with an empty directory: `failed model_unreadable` once; a local job in `SEARCH_EMBED_JOB` (`weights` the folder): `used`, `embed_provider` the description's name, the same `meta.model_id` (`0d32575dcf4ab15e`) as the first; `weights` an empty directory, and a relative `weights`: `failed model_unreadable`; that job beside `SEARCH_EMBEDDING_MODEL` naming an empty directory: `failed model_unreadable`.
- Evidence: `ac13*.out`, `ac13d-analysis.txt`, `ac13d-stublog.json`, `ac13-failed-probe60.out`. **PASS** (the one inconsistency above).

## AC-16 · Retrieval on the question sets

Model stand, 43 notes, both jobs ready and nothing pending, `limit` 50, `unitsPerNote` 3, each question once. The "without" columns are the same sets on the model stand's second entry (no rerank job, same index, embed job ready), the true no-reranker figures; load average 5.1 / 5.2 (with) and 4.5 / 4.9 (without) at start / end.

| set (answerable) | with reranker: MRR / @1 / @8 / @50 | without reranker: MRR / @1 / @8 / @50 | earlier engine | lab (reranked) |
|---|---|---|---|---|
| stand (23, all indexable) | 0.872 / 19 / 22 / 23 | 0.786 / 16 / 22 / 23 | V0 and V14 0.895 / 19 / 22 | 0.874 |
| cross (18) | 0.806 / 14 / 15 / 15 | 0.567 / 7 / 15 / 15 | V0 0.261, V14 0.750 | 0.806 |
| chat (24) | 0.751 / 17 / 19 / 20 | 0.647 / 13 / 19 / 20 | 0.562 and 0.747 | 0.709 |
| quoted (18) | 0.819 / 14 / 16 / 16 | 0.674 / 10 / 15 / 16 | (not recorded) | 0.819 |

Thresholds: stand MRR 0.872 at least 0.85, @8 22 equal to V14's; cross 0.806 at least 0.70. Not found in 50 units with the reranker: X7, X8, X9; C-R11, C-P1, C-P6, C-P8; Q13, Q15. `unknown`: 12 of 12 questions return a note (no threshold). One answer said `timed_out` for its vectors (M13); asked again, both jobs `used`, place 1 both times. Rerank answers (first requests of the run's 97 rerank query calls): all 97 by `PrimeIntellect`, 0 by another upstream; 2 hedges, both abandoned. Query embeddings: 89 by `Nebius`, 7 hedges answered by `DeepInfra`. Evidence: `ac16/`, `ac16n/`, `ac16-analysis.txt`, `ac16n-analysis.txt`. **PASS.**

## AC-17 · Performance

Queries one at a time, back to back, from a fixed list, load average at the start and end of each run.

| run | answers | median | p95 | max | answers lacking a job's part | load average start / end | local hour |
|---|---|---|---|---|---|---|---|
| both jobs ready | 50 | 3,305 ms | 7,721 | 10,075 | 2 (reranker `timed_out`) | 5.8 / 5.4 | 19:54 |
| while vectors fill | 20 | 4,890 ms | 8,514 | 9,106 | (`pending` by design) | 4.9 / 4.5 | 19:58 |
| no job, after a restart | 50 | 1 ms | 3 | 3 | (no job) | 4.2 / 4.2 | 20:30 |
| both jobs in the cool-down | 20 | 1 ms | 3 | 3 | (cool-down) | 4.5 / 4.4 | 20:32 |

All against 16 logical processors. Targets: median at most 4.0 s, p95 10.0 s, maximum 13.0 s, at most 3 of 50 lacking a part (here 2); while filling p95 11.0 s; no job and cool-down p95 1.0 s: all met. Reported for the run with both jobs: `embed_ms` median 1,947, p95 5,188, max 5,481; `rerank_ms` median 1,221, p95 4,474, max 5,501; embedding requests per query 1.38 (31 with 1, 19 with 2), rerank 1.06; abandoned requests 19 (embedding) and 1 (rerank); requests ending at the deadline 2 first and 2 hedges (rerank only); upstreams: first embeddings `Nebius` 48, hedges `DeepInfra` 2, first rerank `PrimeIntellect` 47, hedge `Fireworks` 1 (a hedge's upstream differed from its first request's in no pair where both were known: each first request of a hedged pair ended unanswered); cost per query $0.0013 (answers taken). Indexing: `NOTE_INDEXED.elapsed_ms` of 43 notes, median 16, maximum 67 (limit 2,000). The first filling (1,056 documents, 314 units and 742 cards): 66 requests, 0 retries, 10.1 a second, 104 s, $0.0020. `load_ms`: embeddings 1,540 and 3,942, rerank 733 and 1,084. Index after `VACUUM`: 21,217,280 bytes, about 20.1 kB a document (a 4,096-dimension vector is 16 KiB). Evidence: `ac17-*`. **PASS.** Routing against the second run: the same questions had 10 to 11 of 50 answers without a part and a median of 4.1 to 5.2 s without it.

## AC-18 · The pipeline's environment, lock and behaviour do not change

`git status` shows no change under `apps/mdfy-pipeline/src`, its `pyproject.toml` or `uv.lock`; under `scenarios` only this file, `check_search_recall.py` and `search_stand_preload.mjs` are new. `import torch` fails in the pipeline's environment. `uv run --locked pytest` in the pipeline: 3,008 passed, 2 skipped, 1 deselected. The search module: 195 passed, 4 skipped, including the child with only cloud jobs never importing torch, the hedge's rotation tests and `test_model_config_contract.py` (the parser against the real `model_config.py`). `pnpm check` exit 0; `pnpm test` exit 0 (lake 131, web 125 and its end-to-end tests, server 601). `apps/search/pyproject.toml` and `uv.lock` are untracked; their modification times (12:00 and 11:48) precede the amendments' code. Load average 4.7 at the start and 18.1 at the end of the sequence (the end-to-end tests). Evidence: `ac18-*`. **PASS.**

## AC-19 · The reranker orders the first 20 units

Model stand, both jobs ready, 10 questions at `limit` 8, `unitsPerNote` 3 (16 to 21 units): `engines.reranker` `used` each time; exactly min(20, N) units carry `relevance`; `rank` 1..N without a gap; the units with `relevance` hold ranks 1..k, non-increasing; `notes` ordered by smallest `rank`; the 3 one-unit answers `not_needed`, no `relevance`; all 10 rerank calls answered by `PrimeIntellect`. After the restart through the norerank entry: `not_configured`, no `relevance`, `rank` by non-increasing `score`, and `RERANKER_NOT_CONFIGURED` logged once at the child's start with no `reason`. (On this stand the query vectors vary between calls, so 2 of 10 answers hold another set of units than the no-reranker run; the criterion is checked inside each answer.) Base stand with the local bge-m3 embedding (repeatable) and the stub's scores: same (content, unit) pairs as with the rerank job unset, the units with `relevance` exactly the first min(20, N) by `rank` of the unreranked answer, the rest in that order; the stub saw `top_n` equal to the documents sent, `return_documents: false`, the query without the instruction, no `provider` field, a probe `query "probe"`, `["probe"]`, `top_n` 1. Cases: (a) `{"refused":"model_not_configured"}` `not_configured`, `RERANKER_NOT_CONFIGURED reason=model_not_configured` once; `job_layer_not_allowed` `failed purpose=config`; a local rerank job `failed job_not_run purpose=config`; each once at start, none with the queries; (b) key file missing `failed key_missing`; (c) closed port `unavailable unreachable`, probes 1, 2, 4, 8 s; (d) 429 `rate_limited` (probes every 5 s), 500 `server_error`, trickled bodies `timed_out` at 5.5 s with the hedge 2.5 to 3.0 s after the first request (identical bodies, no routing) and the third in a row `unavailable timeout`, 401 `failed unauthorized`, a missing index `failed bad_answer`, each followed by `used` after the first valid answer; (e) the first answer delayed 20 s: `loading`, no rerank call for the queries, `RERANKER_READY` after 20 s. In every case but `used` the answers equal those with the rerank job unset, `isError` false. The module's test of a rerank step that raises passes. Evidence: `ac19*.out`, `ac19*-analysis.txt`, `ac19d.jsonl`. **PASS.**

## Findings

1. SPEC-063 contradicts itself on `{"refused":"model_not_configured"}` beside `SEARCH_EMBEDDING_MODEL`: "Jobs" says it stands for `env_embed` (the build does that and loads the local model); AC-13 (a) says `not_configured` with no model load.
2. The first request of a hedged pair always ended unanswered in the run of AC-17, so "a hedge's upstream differed from the first's" cannot be counted from the log; the rotation is shown by the stub's recorded bodies (AC-13 (d)).
3. Two answers of the AC-19 model-stand comparison differ in their set of units from the no-reranker run because cloud query vectors vary between calls; the base-stand comparison is exact.
4. AC-17 holds for this hour and load only: 2 of 50 answers lacked a part against at most 3, a thin margin; one run of 50 was made.
