---
id: T-081
title: Search notes by words and meaning over the app's MCP
status: done
roadmap: R-07
spec: SPEC-063
created: 2026-11-30
updated: 2026-12-01
---

## Goal

An agent asks the app's `/mcp` a question in words and gets the passages of the pipeline's notes that answer it, by words and by meaning, grouped by note, each with its place in the note so it can be read with `read_note` and cited. A separate Python module that the server starts and feeds keeps one derived index. Meaning search and reranking call the embedding and rerank jobs the server configures (on invented data, a cloud provider); nothing else leaves the machine, and without the jobs word search keeps answering. Design: [DEC-063](../../docs/decisions/DEC-063-search-is-a-python-module-that-indexes-note-units-by-content.md), amended by [DEC-065](../../docs/decisions/DEC-065-search-reranks-the-first-twenty-passages-and-drops-bare-value-cards.md).

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14
- [x] AC-15
- [x] AC-16
- [x] AC-17
- [x] AC-18
- [x] AC-19

## Evidence

- Published: `59b5649` on `main`, on top of `5ec7605`; CI passed ([run 46630089121](https://github.com/rubywwwilde/knowledge-os/actions/runs/46630089121), 2026-12-01).

Verifier (Sonnet), third live acceptance, 2026-11-30, an independent pass on the running app over MCP with correlated logs. Code state: the uncommitted working copy of `app/search` on base `f3f57b6`. Recorded scenario with expected and observed per criterion: [T-081-search-notes-by-words-and-meaning-over-mcp.md](../../scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md). Raw evidence (logs per run, stub records, tables) was kept outside the repository with the stand. A separate read-only checker (Sonnet) matched every figure of the report with its file.

Verdict: **accepted**; all 19 criteria passed. Recall on the invented stand, MRR with the reranker against without it: stand 0.872 / 0.786, cross-language 0.806 / 0.567, chat 0.751 / 0.647, quoted 0.819 / 0.674. Latency with both cloud jobs ready, 50 queries: median 3.3 s, p95 7.7 s, max 10.1 s, 2 answers lacking a part. Tests (auxiliary): search module 195 passed, pipeline 3008 passed, `pnpm check` and `pnpm test` exit 0.

## Work log

### 2026-11-30 · Architect

Wrote the draft specification and the decision record. The specification waits for its one reading by a Verifier; nothing is built from it before `status: ready`. The MCP tools `processing` and `read_note` it builds beside are in `main` since `06517fd` (T-079).

### 2026-11-30 · Architect, after the reading

The one reading found 6 blocking and 17 non-blocking findings. The specification was corrected for all 6 blocking ones (stands, offline flags in the child's start environment, the spreadsheet layout and unique unit IDs, best-of fusion within an engine, filters applied before the engines rank, a reprocess trigger on the stand and the same note in a new epoch) and for 15 non-blocking ones; the decision record follows. Status stays `draft` until the second reading.

### 2026-11-30 · Verifier (live, Opus-class)

Accepted live against SPEC-063 on the two stands (model: cloud roles and local bge-m3; base: no model); recorded scenario `scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md`. Accepted and ticked: AC-1 to AC-6 and AC-8 to AC-15 (AC-5's model-stand run used `step: full`, because the pipeline refused `describe` with a reason the stand preload does not show; AC-6 ran on the base stand; AC-11 holds for specific tags only). Not ticked: AC-7 (rows and rebuild equal; 1 of 10 answers differs in the order of tied zero-score notes), AC-16 (stand MRR 0.821 against 0.85, cross MRR 0.474 against 0.70, chat 0.594, quoted 0.674), AC-17 (idle p95 361 ms and indexing at most 901 ms pass; queries while vectors fill p95 3,149 ms against 2,000; fill rate 5.7 to 10 per second on a machine at load average up to 195), AC-18 (pipeline pytest 2,864 passed, search tests 52 passed, `pnpm check` green, torch absent from the pipeline environment, but `pnpm test` red once under load: 1 server test and 24 end-to-end tests timed out; they pass alone). Also found: the working copy changes `apps/web/e2e/childEnv.*`, outside the specification's list. Evidence outside git, kept on the development machine in its folder `acceptance/`. Remaining: fix the tie order, look at cross and stand retrieval, repeat AC-17 and `pnpm test` on a quiet machine.

### 2026-11-30 · Architect, after the first live acceptance

Amended SPEC-063 and set it back to `draft` until a Verifier reads what changed; recorded the choices in DEC-065 (DEC-063 marked `amended_by`). The owner's decision of 2026-11-30 (product records) adds the local reranker bge-reranker-v2-m3 over the answer's first 20 units after the per-note cap (`SEARCH_RERANKER_MODEL`, path never logged), with the fused order kept and stated (`engines.reranker`) when it cannot run; the answer keeps `score` as the fused score and adds `rank` and `relevance`. The lab's card defect becomes a rule: a fact or credit card of at most 3 words is not indexed, and the cutting's version is raised. The tie order (AC-7) and the filling's batches and query priority (AC-17) are written in as built; AC-17's targets become 3.0 s idle and 3.5 s while filling with the reranker (1.0 s and 2.0 s without), each judged only at load average at or below the machine's logical processors; AC-1, AC-2, AC-10, AC-16 and AC-18 adjusted, AC-19 added for the reranker's states. Scope now names `apps/web/e2e/childEnv.*`; the search module's lock does not change. Reranking before the cap (cross 0.907, stand 0.848) stays an open question for a larger question set. Nothing is built from the amendment before the reading.

### 2026-11-30 · Architect, after the owner's second decision

The owner replaced the local reranker the same day (product records, translated): both models on OpenRouter, "Straight to Qwen", invented data only. Amended SPEC-063 again (still `draft`) and rewrote DEC-065, which was neither committed nor built. Search now has two jobs, `embed` and `rerank`, each a description in the shape the models configuration will return (another change, not in this tree); until it lands the server passes them verbatim from `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB` (JSON) and the key's file path from `SEARCH_KEY_FILE`, and the child reads the key itself, so only their source changes later. The stands use `qwen/qwen3-embedding-8b` at 4,096 dimensions with a fixed query instruction (documents without) and `qwen/qwen3-reranker-8b` over the first 20 units after the per-note cap; lab figures stand 0.874, cross 0.806 (1,024 dims, no instruction, no reranker and the local bge pair are recorded in DEC-065). Added: the calls over `urllib` (no new dependency), timeouts (6 s query embedding, 8 s rerank, 30 s filling or probe), filler batches of 16 with 4 in flight and backoff, a 30 s cool-down with states `unavailable` and `failed` in `engines` and the log, no fallback across locality, `SEARCH_JOBS`, `JOBS_CONFIGURED`, `PROVIDER_CALL` and `*_UNAVAILABLE` events, a stub provider on loopback for the failure cases, and the data rule (only invented data reaches a cloud job; the stand entries now, the models configuration later). The local embedding provider stays as built (its lock and sized batches with it); no local reranker is built; `SEARCH_RERANKER_MODEL`, `NETWORK_GUARD` and the shared device across both models are removed. AC-17's targets become median 3.5 s and p95 7.0 s with both jobs, 8.0 s while filling, 1.0 s with no job or in the cool-down. Changed: AC-1, AC-2, AC-13, AC-15, AC-16, AC-17, AC-18, AC-19; AC-1, AC-2, AC-13 and AC-15 were ticked against the earlier text and have to be accepted again, with AC-7, AC-10 and AC-16 to AC-19, on a rebuilt index. Nothing is built from the amendment before the reading.

### 2026-11-30 · Architect, after the third reading

A Verifier (Opus) read the OpenRouter amendment of SPEC-063 and found 3 blocking and 17 non-blocking findings (the reading is kept outside git with the product records). Corrected SPEC-063, DEC-065 and `apps/search/docs/child-interface.md`; the specification stays `draft` until a Verifier reads it again. Blocking: the fused order is now step 6 of "Ranking", every unit of the answer across notes by fused score, ties in the order of step 5, which is what the lab measured; `rank` follows it, or with the reranker the first 20 of it reranked and the rest after; `notes` come by their smallest `rank`. The key is read by the models configuration's `resolve_key` rule only (a regular, user-owned file of mode `0600`; the named variable's first line, `NAME=value` or `NAME="value"`; never the file's first line whatever its name), with `SEARCH_KEY_NAME` and the reasons `key_file_insecure` and `key_name_missing`. Each cloud job has one state shared by its probe, the filler and queries, with a table of the events that move it, a cool-down that gates queries only and that any valid answer ends, recovery by the filler or the probe without a query, and a rerank probe of the constant word. Non-blocking: all taken except the stale Goal of this task (the Architect writes only the ticks and this log here; the Goal is the Orchestrator's), and the refusal shape, left as an open question to confirm with the models-config session; `cost` is logged as given (for example `4.8e-07`), not with fixed decimals. New measurements (end to end, upstreams, hedging) set query-time hedges (embedding after 2.5 s, rerank after 3.0 s), whole-call deadlines (6.5 s and 5.5 s), `timed_out` in `engines`, and AC-17's targets with both jobs: median at most 4.0 s, p95 at most 10.0 s, max 13.0 s, at most 3 of 50 answers `timed_out`; p95 at most 11.0 s while filling; 1.0 s with no job or in the cool-down. Unticked by the Architect, because their text changed after they were accepted: AC-1, AC-2, AC-10, AC-11, AC-13, AC-14 and AC-15 (the Verifier's table in the reading names why for each); added AC-19, unticked. AC-3 to AC-6, AC-8, AC-9 and AC-12 stay ticked and should be glanced at again on the rebuilt index. Nothing is built from the correction before the next reading.

### 2026-11-30 · Verifier (live, Sonnet-class), second acceptance

Re-accepted live against SPEC-063 after the OpenRouter amendment (working copy on base `06517fd`, uncommitted); recorded scenario `scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md` (rewritten; the first run is named there as "Earlier run"). Stands: model stand with `qwen/qwen3-embedding-8b` and `qwen/qwen3-reranker-8b` through OpenRouter (the pipeline's 39 notes reused, search index new: a departure from a new empty `DATA_DIR`), base stand (38 pipeline notes reused from the first acceptance), a Verifier's stub provider with invented key files for the failure cases. Ticked: AC-1, AC-2, AC-7, AC-10, AC-11, AC-13, AC-14, AC-15 and AC-18 (with AC-3 to AC-6, AC-8, AC-9 and AC-12 re-run and confirmed). Caveats: AC-2's key string was not searched (the Verifier may not open the key file); AC-5 ran with `step: full` because `describe` is refused `step_not_supported`; AC-11 holds for specific tags, generic ones rank behind other notes; AC-13 (e) sub-cases 1 and 2 need `SEARCH_EMBEDDING_MODEL` and were not run; AC-18's `pnpm` run overlapped the pipeline's pytest at its end. Not ticked: AC-16 (stand MRR 0.826, 0.829 with the re-asked M19, against 0.85; cross 0.833, chat 0.750, quoted 0.819 pass or are reported; X7, X8, X9, C-P1, C-P6, C-P8, Q13, Q15 not found in 50 units), AC-17 (idle indexing at most 67 ms, no-job and cool-down p95 3 ms, p95 7.7 to 8.9 s and maximum 11.5 to 12.0 s pass; medians 4.1 and 5.2 s against 4.0 s; 10 and 11 of 50 answers `timed_out` against 3; filling run p95 7.2 s), AC-19 (every answer and state passes; the event `RERANKER_NOT_CONFIGURED` is never logged). Evidence outside git, kept on the development machine in its folder `acceptance2/`. Remaining: the missing event, the stand-set recall, the `timed_out` rate or the targets, a rerun of AC-13 (e) with the local weights on a stand whose entry can set them.


### 2026-11-30 · Architect, after the second live acceptance

Amended SPEC-063 (set back to `draft` until a Verifier reads what changed), added "Amendment after the second live acceptance" to DEC-065, and updated `apps/search/docs/child-interface.md`. No code was touched. Cause of the AC-16 miss, measured after the acceptance: OpenRouter sends the reranker to upstreams that score differently, which moves 3 stand questions by a place. A request whose `provider` names one upstream with fallbacks off gets the same scores every time. Embedding vectors from the two upstreams agree (cosine 0.9968 to 0.9981). A hedge sent to a different provider than its first request cut query embeddings past the deadline from 9 of 40 to 0 of 40. Evidence: the search evidence folder of 2026-11-30, outside git; DEC-065 names the file beside each figure.

What changed:
- **The hedge.** It now sends the job's `request.provider` with `order` rotated by one, so it goes to the next provider. The first request, the probe and the filler send the routing as given; with one entry or no `order` the hedge is unchanged.
- **The stand's jobs** order their providers: embed Nebius then DeepInfra, rerank PrimeIntellect then Fireworks, fallbacks allowed. The sentence that the stands send no routing is gone.
- **The model identity** holds no upstream.
- **`RERANKER_NOT_CONFIGURED` is kept.** It is logged once at start, like `MODEL_NOT_CONFIGURED`, with `reason`. This is a build fix in `rerank.py`.
- **AC-17's targets are kept.** Its count of answers past the target now covers every answer lacking a job's part: `unavailable` after three deadlines in a row, as well as `timed_out`. Each run reports its hour and its upstreams.
- **AC-16 and AC-19** use a model-stand entry without `SEARCH_RERANK_JOB` for their comparisons; the second acceptance's "without the reranker" figures were score-order proxies.
- **AC-13 (e)** uses a base-stand entry that sets `SEARCH_EMBEDDING_MODEL`.
- **AC-13 (d) and AC-19 (d)** check the hedge's body on the stub.

AC-13, AC-16, AC-17 and AC-19 changed. AC-13 stays ticked for its accepted cases; its new hedge-body check and its (e) cases still need a run. Not yet measured: the combined routing end to end. The stand set's margin is about zero: 0.850 to 0.853 in the two runs of the real child.

Remaining:
- build the hedge's rotated order and `RERANKER_NOT_CONFIGURED`;
- a reading of the amendment;
- rerun AC-13 (d) and (e), AC-16, AC-17 and AC-19.

### 2026-11-30 · Architect, after the fourth reading

The fourth reading of SPEC-063 (Verifier, Opus; kept outside git with the product records) found one blocking point and seven non-blocking ones.

**The blocking point: the job contract had drifted from SPEC-064, the models file, now on `main`.** Three differences: a `request` may be `null`; only `model_not_configured` means `not_configured`; a local job is `protocol: "sentence-transformers"` with its `weights` in the job.
- Corrected "Jobs" to read SPEC-064's three forms from the interim variables. Every other refusal, a malformed description, a job not built (a local reranker, an HTTP job declared `locality: "local"`) and `override_provider_mismatch` now make the job `failed` at start, with `purpose=config` and no probe.
- `SEARCH_EMBEDDING_MODEL` is applied as `embed_job`'s override. The reason `job_refused` is gone.
- So wiring search to `embed_job`, `rerank_job` and `resolve_key` will change only where the descriptions, the override and the key come from.
- DEC-065 has a dated section "Aligning the job contract with SPEC-064", and criterion 5 is corrected there. AC-13 (a) and (e) and AC-19 (a) are rewritten. `apps/search/docs/child-interface.md` follows.
- The build must change: the child's parser and states in `jobs.py`, `embed.py` and `rerank.py`, and the module tests. Nothing changes in `apps/server`: it passes the JSON verbatim and reads `reason` as a string.

**The non-blocking notes, all taken:**
- AC-17's 50 queries are paced one at a time, back to back.
- The module tests for the other rotation cases are named in the scope and AC-18: three entries, one entry, a non-list `order`, no routing, the rerank hedge, the probe and the filler unchanged.
- So is a test of the parser against the real `model_config.py` on invented files.
- `FILL_STOPPED` is now in "Recovery without a query".
- "The same notes" became "the same questions": the lab's index had 39 notes, the acceptance's 41.

**AC-13 is unticked.** Its text has changed since it was accepted: the reason codes of the key-file alignment, the new hedge-body check in (d), cases (a) and (e) rewritten to SPEC-064's forms, and (e)'s first cases never run. It is accepted again as a whole after the build. AC-2's tick, which the reading questioned because the key string was not searched for, is left to the Orchestrator.

SPEC-063 stays `draft` until a Verifier reads these corrections.

Remaining:
- the reading;
- build the descriptions' forms, the hedge's rotation and `RERANKER_NOT_CONFIGURED`;
- rerun AC-13, AC-16, AC-17 and AC-19.

### 2026-11-30, Orchestrator

Unticked AC-18: after the fifth reading its text requires the new module tests (rotation cases, the parser fed real `model_config.py` answers), not yet built. Applied the fifth reading's small notes to SPEC-063 (key-line rule as `resolve_key`, `job_not_run`, the override beside an HTTP job and beside `model_not_configured`, the start log). Next: the build of the amendment, both reviews of it and of the rebase onto main f3f57b6, then a live re-check of AC-1, 2, 13, 16, 17, 18, 19.
Also unticked AC-1 (the rebase onto f3f57b6 changed how the supervisor starts the child) and AC-2 (its search of the logs for the key's own value was not done; the Orchestrator runs it with the key loaded only the sanctioned way, counting, never printing). Both are re-checked live.

### 2026-11-30 · Verifier (live, Sonnet-class), third acceptance

Re-checked live after the rebase onto `knowledge-os` main `f3f57b6` (T-082) and the amended SPEC-063 (routing orders, SPEC-064 job forms, `RERANKER_NOT_CONFIGURED`); recorded scenario rewritten (`scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md`, with "Earlier runs"). Re-run: AC-1, AC-2 (not the key's own value), AC-13 (a) to (e), AC-16, AC-17, AC-18, AC-19; sanity: AC-4, AC-6, AC-10, AC-14. Ticked now: AC-16 (stand MRR 0.872, @8 22; cross 0.806; without the reranker 0.786 and 0.567), AC-17 (both jobs: median 3.3 s, p95 7.7 s, max 10.1 s, 2 of 50 answers lacking a part, load 5.8 / 5.4; filling p95 8.5 s; no job and cool-down p95 3 ms), AC-19 (`RERANKER_NOT_CONFIGURED` now logged once). All 19 criteria are ticked. Caveats: AC-13 (a), `{"refused":"model_not_configured"}` beside `SEARCH_EMBEDDING_MODEL` gives `used` (local) as "Jobs" says, while AC-13's text says `not_configured` without a load: the specification contradicts itself; AC-17 had one run of 50 with a thin margin (2 of 3); the model stand and base stand reuse earlier pipeline data. Evidence outside git, kept on the development machine in its folder `acceptance3/`.


### 2026-11-30 · Orchestrator, after the third acceptance

- AC-2's remaining check: the key's own value, loaded only the sanctioned way into a shell variable and never printed, is in 0 files of the evidence folder (383 log-like files, both stands' `server.log` included), 0 files of the worktree outside `node_modules`, `.venv` and `.git`, and not in the launch configuration (`acceptance3/ac2-key-value-check.txt`).
- The Verifier's finding on AC-13 (a) is a stale sentence in the specification, not a defect of the build: "Jobs" makes `SEARCH_EMBEDDING_MODEL` beside `{"refused":"model_not_configured"}` stand for `env_embed`, as SPEC-064's `embed_job` does. AC-13 (a)'s first case now expects `used` with the local model loaded; dated line at the end of SPEC-063. Documentation only; nothing that runs changed.
- A separate read-only checker (Sonnet) matched every figure of the third acceptance with its file: 19 of 19, no mismatch. Two nuances: the rerank figure is 97 answered first requests, beside 2 abandoned hedges (99 requests); AC-17's median is 3305 ms in the server's log and 3.313 s on the client.
- Workspace writes during the acceptance: `git status` equals the record made before it (`git-status-before-acceptance3.txt`).
- Remains: the owner's word on a commit, the module's `docs/STATE.md` (its writer's file), wiring the jobs to `models.toml`. The task stays in `active/` until the commit.

### 2026-12-01 · Orchestrator, the owner's decision on the commit

- Asked as a structured question in the search session, "Commit the search module now?"; the owner answered "Yes, commit" (2026-12-01). Scope: this slice's changed and new files in this working copy, one commit on its branch. Not covered: a push, a merge into `main`, a release; each needs its own word.
- Before the commit: the changed files were scanned for names of people, the persona, user names and machine-only paths. Three evidence paths and one name in this log were replaced by neutral words.
- Criteria are all accepted with evidence, so the task moves to `tasks/done/`.
- Deviations: none from SPEC-063's behaviour as amended. The specification was corrected in place several times during the work, each correction recorded by a dated line at its end. AC-17 rests on one run of 50 queries with 2 answers lacking a part against the allowed 3. The cloud jobs are read from interim environment variables until they are wired to `models.toml`.

### 2026-12-01 · Orchestrator, publication

- On the owner's words "Yes, merge and push", `main` took the commit. `origin` had gained `5ec7605` meanwhile (`docs/ontology.md` only), so the commit was put on top of it as `59b5649` and pushed; CI passed on it. On the owner's words "Yes, add and push", this record went in a docs commit of its own.
