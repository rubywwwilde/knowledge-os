---
id: T-085
title: Search takes its models from the models file
status: active
roadmap: R-07
spec: SPEC-067
created: 2026-12-01
updated: 2026-12-01
---

## Goal

The search module takes its embedding and rerank jobs, and the key for a cloud provider, from the instance's one `models.toml` through `model_config.py` (`embed_job`, `rerank_job`, `resolve_key`), the way SPEC-064 defined for search. Today it reads interim variables (`SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE`, `SEARCH_KEY_NAME`). One file then says which model does each job of the instance, search included, and what leaves the machine.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [ ] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9

## Evidence

## Work log

### 2026-12-01 · Orchestrator

Opened on the owner's decision of 2026-12-01 (structured question in the product session, translation): "Yes, right after the window", as its own slice after [T-084](../done/T-084-a-person-searches-the-notes-from-the-console-and-the-web-app.md). The live check runs on the cloud stand with invented data only. Commit only on the owner's word. Worktree `app/search-models` from `main` at `5b14a64`. T-084's "Published" line is prepared in this working copy, uncommitted; the product session asks the owner whether it goes alone or with this slice.

### 2026-12-01 · Verifier (independent)

Live acceptance of SPEC-067 on the uncommitted change over `4d33d9b`, cloud stand and base stand started from the launch configuration, invented data only; record in [the scenario](../../scenarios/T-085-search-takes-its-models-from-the-models-file.md), evidence outside the repository with the stands. Ticked AC-1 (the Orchestrator's count of the key's own value in the server log and the child's environment is still to run), AC-2, AC-4 to AC-9. AC-3 not ticked: recall and the latency percentiles are met, but "at most 3 answers lacking a job's part" was missed in two of three 50-query runs (30 and 6) through unanswered first embed requests of the provider, and met in the third (0); the owner's or Orchestrator's call whether provider variance counts. Departures: the index now holds 46 notes, not 43; the base stand's index was still filling at the first start of AC-4 (b). Nothing in the code, tests, specification or documents was changed.


### 2026-12-01 · Orchestrator, after the live check

- Built by one implementer (Sonnet). Two reviews: Opus and Sonnet. The first round found 1 blocking defect: the contract test with the real `model_config.py` checked only a job's state, not its provider, model, weights or routing. That and the non-blocking notes were fixed with tests, and both reviewers found nothing blocking on the next pass. The implementer's dated lines in SPEC-063 and SPEC-064 were removed (one writer per file); the Orchestrator wrote SPEC-063's line.
- The key-value check (AC-1): both keys were loaded only the sanctioned way and never printed. 0 files in the stands' logs, the evidence or the working copies hold either key.
- AC-3 is open. Recall holds within 0.05 of T-081 on all four sets. Latency met SPEC-063's targets on the third of three runs of 50. In the first run, 10 queries had both the first embedding request (to Nebius) and the hedge (to DeepInfra) time out. After 3 deadlines in a row, the designed cool-down made 20 more answers word-and-rerank only. This slice did not change the HTTP client, the hedge or the state machine. The decision to accept or hold is the owner's.
- The live check ran on a copy of the cloud stand's data, made by SQLite online backup, because the owner was using the original stand at the same time.

### 2026-12-01 · Orchestrator, the owner's decision on the commit

- To the structured question "Commit and push T-085 with AC-3's latency recorded as open?", the owner answered "Yes, commit and push" (2026-12-01). Scope: this slice's files and T-084's publication record, committed on `main` and pushed to `origin`. AC-3 stays unticked, and the task stays in `active/` until its latency part is accepted.
