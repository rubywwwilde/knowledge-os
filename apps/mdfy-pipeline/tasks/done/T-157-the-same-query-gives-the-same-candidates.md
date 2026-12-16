---
id: T-157
title: The embed job is held to one upstream, so a query's candidates vary only within that upstream, and the query and the index never silently come from different upstreams
status: done
roadmap: R-07
spec: SPEC-120
created: 2026-12-16
updated: 2026-12-16
---

## Goal

On T-143's months stand the same question gave different reranker candidates from run to run, because OpenRouter chose
the embedding upstream per call and the upstreams' vectors differ. After this task the shipped models files hold the
embed job to DeepInfra, so the same query gives the same candidates within that one upstream's own variance (it can
still give two vectors; M20's table stayed a candidate under both), the index records which upstream made its vectors, and the search module says plainly, in its
log, its status and every search answer, when the job is unpinned or the query's upstream is not the index's; a reindex
stays the operator's step ([SPEC-120](../../docs/specs/SPEC-120-the-embed-job-is-held-to-one-upstream-and-the-index-says-which.md)).
A fix under the owner's freeze of new functions of 2026-12-15. Spend cap: USD 0.30, real charges.

## Acceptance criteria

- [x] AC-1 · passed: `test_embed_upstream.py`, the four unpinned forms (`none`, `several_upstreams`, `fallbacks_allowed`
  twice), each one `EMBED_UNPINNED`, `unpinned` in `meta`, the status and `engines`, vectors used; live, step 1 of AC-7
  logged `EMBED_UNPINNED routing=none` and searched with `vectorsUpstream` `unpinned`
- [x] AC-2 · passed: the pinned start over an empty index is silent and `meta.embed_upstream` is `deepinfra` (and
  `deepinfra_us`) while the probe's reply is held; the hedge sends the first body; live, step 3 recorded `deepinfra` with
  no `EMBED_*` line
- [x] AC-3 · passed: cases (a) to (d), the key and the vectors unchanged, the search answering; live, step 2 logged
  `EMBED_UPSTREAM_MISMATCH configured_upstream=deepinfra index_upstream=unknown index_vectors=1193` and kept serving
- [x] AC-4 · passed: the adoption of a new width empties the vectors and records `deepinfra` in one transaction, the
  check then `pinned`
- [x] AC-5 · passed: the local job with fake `sentence_transformers` and `torch` logs no `EMBED_*` line, shows no field
  and leaves no key; the local HTTP embed job is still `job_not_run` in `test_jobs.py`, `test_child_jobs.py` and
  `test_providers.py`
- [x] AC-6 · passed on the rebased tree (`fb85643` and the closing records, which change no code): `pnpm test` exit 0
  (lake 153, server 1,137, web vitest 381, web end-to-end 94); `pnpm check` 0; `apps/search` 897 passed, 5 skipped;
  `apps/mdfy-pipeline` 3,980 passed, 86 skipped, its example-models-file tests 118 passed; `Search`, `McpSearch` and
  `McpAnswer` include a child answer without `vectorsUpstream`, which decodes
- [x] AC-7 · passed on the months stand, steps 1 to 5 (see Evidence): M20's table a candidate in 10 of 10, every
  answered embed call `upstream=DeepInfra`, the fill USD 0.0051 per 1,000 units, the page showing the table 4th
- [x] AC-8 · passed: 5 of 5 answers from `DeepInfra`, 1,024 values each, `usage.cost` exactly 32 tokens × USD 0.01 per
  million; 2 distinct vectors reported (cosine 0.9985)
- [x] AC-9 (Amendment 1) · passed: the status's `index_upstream` is `unknown` in AC-3 (b), `nebius` before the probe's
  adoption and `deepinfra` after it in AC-4; the mutant that hid `unknown` is killed
- [x] AC-10 (Amendment 1) · passed: an unpinned or a Nebius fill writes `unpinned` while the first batch is in flight, and a
  later DeepInfra pin logs the mismatch with `index_upstream=unpinned`; the control stays `deepinfra` and silent
- [x] AC-11 (Amendment 1) · passed: a direct provider on an invented `.invalid` host is silent, records `direct_embed` and
  shows it as the status's `upstream`; with `nebius` recorded it logs the mismatch alone; `unknown`, `unpinned` and
  `order = ["Unpinned"]` log `routing=reserved_name`; the loopback job without a table still logs `routing=none`

## Evidence

Code: the WIP commit `fb85643` on `search-graph`, rebased onto `main` at `53f4bfa`. Specification: SPEC-120 and its
Amendment 1, each `ready` after Opus Verifier readings (reading 1 with its latency and offline M20 measurements, read 2,
the reading of Amendment 1 and its recheck). Reviews: Opus and Sonnet, three rounds each, all pass; the Opus reviewer's
mutation runs kill every mutant whose effect a criterion observes (round 3: the router hosts and the absent-key mark too);
M4, a mutant that drops `_adopt`'s recheck, survives, because the mixed mark reaches the same end state AC-4 observes. The
measurement records are the Verifiers' and the reviewers', outside the repository. All data invented.

- Tests on the rebased tree, HEAD `fb85643` plus the closing records, which change no code: `pnpm test` from 11:37Z to
  11:42Z, exit 0 (lake 153, server 1,137, of which `Search`, `McpSearch` and `McpAnswer` 83, web vitest 369 + 12 = 381,
  web end-to-end 94); `pnpm check` exit 0; `apps/search` `uv run --locked pytest` 897 passed, 5 skipped; `apps/mdfy-pipeline` `uv run --locked pytest` 3,980 passed, 86 skipped (the Opus close reviewer's run on this
  tree), of which the tests that read `docs/models.example.toml` 118 passed; `gm.py check` 0 errors.
  `test_embed_upstream.py` passed 8 runs of 8 with no other agent in the tree. The Implementer's earlier figure of 104
  for the pipeline's model-config tests came from before Amendment 1.
- AC-7 on the months stand, the built change, four starts:
  1. Unpinned, the existing index (1,193 vectors, 219 units): `EMBED_UNPINNED routing=none` before `SERVICE_READY`;
     `vectorsUpstream` `unpinned`; no `embed_upstream` in `meta`.
  2. Pinned to DeepInfra (one line of the stand's `models.toml`): `EMBED_UPSTREAM_MISMATCH configured_upstream=deepinfra
     index_upstream=unknown index_vectors=1193`; no adoption, the vectors kept; `vectorsUpstream` `mismatch`, vectors
     used.
  3. The reindex exactly as `docs/deployment.md` writes it: no `EMBED_*` line; `meta.embed_upstream` `deepinfra`;
     `index.complete` with the same 219 units and 1,193 vectors; 75 fill calls and the probe, all `status=200
     upstream=DeepInfra`; USD 0.00112 (112,351 tokens), so USD 0.0051 per 1,000 units, inside 0.0032 to 0.0128.
  4. M20 asked 10 times by MCP `search`: the table (`mdfy-v3-0-f1`) a rerank candidate in 10 of 10, rank 4 each time;
     every search `vectors` `used`, `vectorsUpstream` `pinned`; every query embed call `status=200 upstream=DeepInfra`.
     Reported: 2 distinct `rerank_digest` values (7 and 3 searches); `embed_ms` median 815 ms, 511 to 1,278 ms; no
     hedge.
  5. A real browser, `/search`, M20 once: the table shown 4th (relevance 0.65), the answer written and checked, the
     console clean.
- AC-8: 5 direct calls through OpenRouter pinned to DeepInfra at 1,024: every `provider` `DeepInfra`, 1,024 values, 32
  prompt tokens at `usage.cost` 3.2e-07; 2 distinct vectors (3 and 2 calls), cosine 0.998512.
- Spend: real charges about USD 0.020 of the USD 0.30 cap: the live check USD 0.0196 (steps 1 and 2 0.0027, the fill
  0.0011, the 10 searches 0.0134, the page 0.0023, AC-8 0.0000016) and the latency measurement USD 0.0000235. No judge
  ran.

### Findings

1. **The pin works on the stand.** M20's table was a candidate in 10 of 10 pinned searches and shown 4th on the page.
   In T-143 it was a candidate in 7 of 12 searches in one run. Under T-143's final rule one page ask missed it (another
   missed under the replaced option R), and in a later run the page missed it in 3 of 6 asks.
2. **One upstream still gives two vectors for one query.** DeepInfra gave 2 distinct `rerank_digest` values in 10
   searches (7 and 3) and 2 vectors in 5 direct calls (cosine 0.9985), as SPEC-120's reading 1 measured (2 in 16). Both
   keep the table a candidate. This is the known limit the specification states: the same candidates within the pinned
   upstream's own variance, not always one set.
3. **Latency varies by day.** DeepInfra's query embedding took a median 5.9 s through the child on 2026-12-15 in the
   evening (10 of 13 past the 5.0 s hedge), 1.1 s in direct calls on 2026-12-16 in the morning, and 0.8 s through the
   child in this check. Pinning gives up DEC-065's hedge to another upstream; no pass line holds it.
4. **What a reindex costs.** USD 0.0051 per 1,000 units measured on the months stand (219 units), USD 0.0064 on T-143's
   model stand copy (336 units); a workspace's own figure depends on the length of its passages and cards. The step is in
   `docs/deployment.md` ("The search module"): with the server stopped, delete `index.sqlite3` and its `-wal` and `-shm`
   files in the search data folder, keep `answer_spend.sqlite3`, and start the server.
5. **The reranker is not held to one upstream.** The page's rerank went to Fireworks; the install file's rerank order
   names two upstreams and its hedge rotates. It is outside SPEC-120, and is now
   [T-166](../backlog/T-166-the-rerank-job-is-held-to-one-upstream.md).

## Work log

### 2026-12-16 · Architect

Drafted SPEC-120 (`draft`) from T-143's Findings 2 and the product session's request. Read the embed path (`jobs.py`
`parse_job`, `rotated_routing`, `embed.py` `_adopt`, `cloud_model_id`), the index's `meta` (`model_id`, `dims`,
`adopt_model`, `_empty`), the status, `rank.py`'s `engines`, the server's `Engines`, `statusBody` and `searchFields`, the
MCP `search` schema, `model_config.py`'s request validation and the shipped files. Choices: the pin is the request table
the loader already accepts (`order` of one, `allow_fallbacks = false`), so `model_config.py` does not change; the upstream
goes in a new `meta.embed_upstream` key, not in `model_id`, so a change of upstream never empties the vectors by itself;
the signals are `EMBED_UNPINNED` and `EMBED_UPSTREAM_MISMATCH` at start, `vectors.upstream_check` in the status and
`engines.vectorsUpstream` for agents; the reindex is the existing delete-and-restart of the index database, no new
command. Found: the install guide's models file allows two embed upstreams, Nebius first, and a query's hedge rotates to
the other, so it is unpinned too; it moves to DeepInfra without `dimensions` (adding it would empty an install's vectors).
Price read from OpenRouter's public endpoints list on 2026-12-16: DeepInfra USD 0.01 per million input tokens;
USD 0.011 per 1,000 passages measured from T-143's fill. No code changed, no model called. Stopping point: the draft waits
for a Verifier's reading; `gm.py check` errors on this active task naming a draft specification until it is `ready`.

### 2026-12-16 · Architect

Applied reading 1 of SPEC-120, except blocking 2, which is held. Blocking 1: the measured cost is the fill's own,
USD 0.00216 for 336 units, which is USD 0.0064 per 1,000 passages (the figure of USD 0.011 in the entry above was wrong).
The bound is dropped and replaced by what the figure counts. AC-7 (3)'s band and the Spend follow. Blocking 3: AC-7 counts only
`PROVIDER_CALL` lines with `status=200`. Applied every non-blocking note: `index.units` from the MCP answer, AC-5's fake
modules, the mismatch the probe clears, and the wording. The "at most 2 distinct `rerank_digest`" line is removed and the count is
reported as a figure. Held: blocking 2, the latency of a DeepInfra pin. The Verifier is measuring each upstream, and
the product session decides which upstream to pin and whether the slower search is accepted. "Why" and "Known limits" carry
the marked placeholder, and AC-7 (4) now requires `vectors` `used` in every search and reports `embed_ms`. The AC list
is unchanged. Stopping point: the specification stays `draft`, waiting for that decision and a second reading.

### 2026-12-16 · Architect

Blocking 2 of reading 1 is resolved by the Verifier's measurement, so it needs no decision. Both latency placeholders are gone. "Why"
notes that latency varies by day (2026-12-16 medians: DeepInfra 1,081 ms, PrimeIntellect 2,167, Nebius 2,741; 5.9 s through
the child the evening before). "Known limits" records that pinning gives up DEC-065's hedge to another upstream, with no pass line. Part 1
now says DeepInfra gave 2 vectors in 16 calls on 2026-12-16 (cosine 0.998) and stays the pick: offline, M20's table stays a
candidate under both vectors (place 18, margins +0.022 and +0.086), against +0.0045 for PrimeIntellect and 4 misses in 6
for Nebius, all at the same price. New known limit: pinning narrows the variance but does not remove it. The spec's and
this task's promise now reads "within the pinned upstream's own variance". AC-7's pass line stays at 9 of 10, with the
digest count reported only, and its heading now says that. AC list unchanged. Stopping point: `draft`, waiting for a
second reading.

### 2026-12-16 · Implementer

Built SPEC-120's "Scope of change", failing-first. Tests first: `apps/search/tests/test_embed_upstream.py` (AC-1 to AC-5 and the
pin rule, 14 cases through the running child on the stub, the fake `sentence_transformers` and `torch` for the local embedder),
one case in `test_model_config_contract.py` (the example file's `[jobs.embed]` resolves to `{order: ["DeepInfra"],
allow_fallbacks: false}`), and server cases in `Search.test.ts`, `McpSearch.test.ts` and `McpAnswer.test.ts` (AC-6). On the
unchanged code 14 of the 32 search cases of those two files failed (the others, among them the pinned hedge's same-body case,
already held); then the code: `jobs.py` (`unpinned_routing`, `upstream_word`), `embed.py` (`check_upstream`, `_set_check`,
status fields, the adoption's recheck), `store.py` (`adopt_model(..., upstream=None)`), `cli.py` (the check before the
filler), `rank.py` (`engines.vectorsUpstream`, `vectors_upstream`), `Search.ts` and `McpSearch.ts`, and the docs of the scope.
Results: `uv run --locked pytest` in `apps/search` 881 passed, 5 skipped; the pipeline's three model-config test files 104
passed; `pnpm check` exit 0; the three server suites passed (Search, McpSearch, McpAnswer); `gm.py check .` 0 errors. No model
call was made. AC-7 and AC-8 are the Verifier's.

Deviations: none from the Scope. Choices the spec left open: `check_upstream` runs in `serve` (not in `configure_jobs`), so a
caller that builds the engine itself (the in-process rig) has no `upstream_check` and shows none; a pinned `order` name that
is not a string reads as unpinned `none`; the check's counting of held vectors reads `vectors` on a reader connection.

### 2026-12-16 · Architect

Wrote SPEC-120 Amendment 1 (draft) from the two code reviews of the build; both passed, and the Opus review's should-fix 1 to 3 are
gaps the specification allowed. (1) A mixed index never reads as pinned: before the cloud filler stores a vector while
the configured upstream word differs from `meta.embed_upstream`, the child sets the key to `unpinned`, which in the index
now means "not one upstream". The write is a plain `set_meta` in `embed.py`, made before the store, so `store.py` gains nothing. (2) The pin
rule applies only to a router: `base_url` host `openrouter.ai` or loopback (a forwarding proxy, whose target the child
cannot see). A direct cloud provider is held to its provider's name; it logs no `EMBED_UNPINNED`, and a mismatch is checked as usual.
(3) `unpinned` and `unknown` are reserved, and a name that would give either logs `routing=reserved_name`. New AC-9 (the status's
`index_upstream` in AC-3 b and AC-4), AC-10 (a mixed fill, then a pin) and AC-11 (a direct provider, reserved names). The
cleanups are Implementer notes. New known limits: a forwarding proxy is read as a router, and a local index can keep a stale key.
Parts 2 and 3, Terms, Known limits and Scope carry the changed lines. The specification's header still says `ready`;
restoring `draft` is the Orchestrator's act. Stopping point: the amendment waits for a Verifier's reading.

### 2026-12-16 · Implementer (Amendment 1)

Built SPEC-120's Amendment 1, failing-first. Tests first in `apps/search/tests/test_embed_upstream.py`: AC-9 (status
`index_upstream` in AC-3 (b) and AC-4, before and after the adoption), AC-10 (three cases: unpinned, Nebius, control; the
filler's first batch held, `meta` read meanwhile) and AC-11 (a direct provider on an invented `.invalid` host: silent, mismatch
alone, reserved names `unknown` and `unpinned`; a router pinned to `Unpinned`; the loopback job without a table unchanged). On
the build before the amendment 7 of the 23 cases failed (the AC-9 assertions already held). Then: `jobs.py` (`ROUTER_HOSTS`,
`RESERVED_WORDS`, `job_upstream`, `reserved_name`), `embed.py` (the word and the reason computed once per engine, the status's
`upstream` from them, `_mark_mixed` before each batch submission, one mismatch rule in `_set_check` with the log derived from
the computed check and `held >= 1` dropped, `adopt_lock` removed from `check_upstream` with a comment that `serve` runs it
before `start()`), and the docs the Scope names (`deployment.md`, `child-interface.md` with the bullet moved out of the
"one of two events" list, `apps/search/AGENTS.md`). Results: `apps/search` 890 passed, 5 skipped; `pnpm check` exit 0; `gm.py
check` 0 errors; the server was not touched, so its suites were not rerun. The Sonnet reviewer's nit about STATE.md's wording
was already corrected by the coordinator.

Round 2 (reviewers' notes): added a unit test of `job_upstream` over the hosts (router rule, exact host) and a test of `_mark_mixed` over an index with no recorded upstream (30 cases in the file); dropping `openrouter.ai` or `::1` from `ROUTER_HOSTS` each fails it; `child-interface.md` now says a direct provider logs `EMBED_UNPINNED` only with a reserved name.

Deviations: none. Choices: `_mark_mixed` runs before every batch submission (one meta read a round), not only the first, so
it also holds after an adoption; the AC-11 direct-provider tests run in-process (`configure_jobs` plus `check_upstream`, no
call made) because the host is never reached.

### 2026-12-16 · Orchestrator · checked; closed

- The product session accepted T-157 on its live check: M20's table a candidate in 10 of 10, a reindex at USD 0.0051 per
  1,000 passages, about USD 0.02 spent. The criteria are ticked on the independent Verifier's live check, the reviewers'
  three rounds with their mutation runs, and the full run on the rebased tree.
- Handed on: the rerank job's upstream, [T-166](../backlog/T-166-the-rerank-job-is-held-to-one-upstream.md) (backlog,
  held by the freeze).
- Deviations:
  - Amendment 1 came out of the code review of the first build. The reviewers found that an index filled under two
    upstreams could read as pinned, and that a direct provider was reported unpinned. Both were gaps the specification
    allowed. They were specified, read by a Verifier, built and reviewed again before the live check.
  - Review round 3 added tests only: the router rule over six hosts and the mixed mark over an index with no key. The code
    was byte-identical to round 2.
  - Two runs of `test_embed_upstream.py` failed during review round 3, each in a different test, while the other
    reviewer was mutating the same working tree. With no one else in the tree the file passed 8 runs of 8. The lesson is
    in `docs/LESSONS.md` (2026-12-16, a reviewer that mutates code does it in its own copy).
  - The months stand's `models.toml` is now pinned to DeepInfra, and its index was rebuilt under that pin. That is the
    stand's new state; the earlier file is kept with the check's records, outside the repository.
  - The first measured cost in the specification (USD 0.011 per 1,000, from T-143's Evidence) was wrong: that figure
    held a search. Reading 1 corrected it to USD 0.0064 before any code.
  - Latency was first raised as blocking, then settled by the Verifier's measurement without a product decision: it
    varies by day.
  - The Orchestrator ticked the criteria on the Verifiers' records: the live-check Verifier's report and the reviewers'
    runs. The Verifier's own dated entry was written after this closing entry and stands below it.
  - Open nits, none required: `_adopt`'s recheck is masked by the mixed mark; the lock in the mixed mark is not
    exercised; an index built through a direct provider before this change reads as a mismatch until a reindex; a local
    index can keep a stale key (a known limit).

### 2026-12-16 · Verifier (live check, AC-7 and AC-8)

Checked AC-7 steps 1 to 5 and AC-8 on the months stand with the built change at `fb85643`, not having written it. Invented data only; nothing written in the repository. Evidence is outside the repository, in the months stand's `checks/t157/live/`.

- **AC-7 pass.**
  1. Unpinned, existing index (1,193 vectors, 219 units): `EMBED_UNPINNED routing=none`, search `vectorsUpstream` `unpinned`, no `embed_upstream` in `meta`.
  2. Pinned to DeepInfra, same index: `EMBED_UPSTREAM_MISMATCH configured_upstream=deepinfra index_upstream=unknown index_vectors=1193`, search `mismatch` and `vectors` still `used`.
  3. Reindex as `docs/deployment.md` writes it: no `EMBED_*` line, `meta.embed_upstream` `deepinfra`; 75 fill calls, all `status=200 upstream=DeepInfra`; fill USD 0.00112 for 219 units, USD 0.0051 per 1,000 (band 0.0032 to 0.0128).
  4. M20 asked 10 times through the MCP `search` tool: the data-room table is a rerank candidate in 10 of 10 (limit 9 of 10); every search `vectors` `used`, `vectorsUpstream` `pinned`; all 10 query embed calls `200` from DeepInfra.
  5. Real browser on the search page: 25 passages, the table shown with a relevance, no console error.
- **Reported only:** 2 distinct `rerank_digest` values among the 10 searches; `embed_ms` median 814.5 ms, range 511 to 1,278 ms.
- **AC-8 pass.** Five direct calls pinned to DeepInfra at 1,024 dimensions: every `provider` `DeepInfra`, every vector 1,024 values, `usage.cost` equal to 32 tokens times USD 0.01 per million in each call. Reported: 2 distinct vectors among the five, cosine 0.9985.
- **Spend:** about USD 0.0196 real charges (server log's `PROVIDER_CALL` costs, of which the 10 searches 0.0134 and the fill 0.0011) plus USD 0.0000016 for AC-8, against the cap of USD 0.30.
- **To rerun** (outside the repository, the months stand): start the launch entry `kos-r64-months` from `.claude/launch.json`; read `meta` with `sqlite3` read-only; ask M20 (limit 20, `unitsPerNote` 3) through the MCP `search` tool with `mcpsearch.py`; read the log's blocks with `trace.py`; for the pin, add `provider = { order = ["DeepInfra"], allow_fallbacks = false }` to the stand's `[jobs.embed.request]` (the original is kept as `models-before.toml`); reindex by the steps of `docs/deployment.md` ("Reindexing under one upstream": stop the server, delete the index database with its `-wal` and `-shm`, keep `answer_spend.sqlite3`, start, wait for `index.complete`); `ac8.py` makes AC-8's five calls with the key loaded by the repository's `AGENTS.md` line, never printed.
- The stand's `models.toml` is left pinned, with its index rebuilt under the pin.

### 2026-12-16 · Orchestrator · correction

Finding 1 first said that both of T-143's page asks missed M20's table. T-143's own record (its Deviations) gives the
right figure: the page missed the table on its first two asks, one per amendment, so under T-143's final rule one page
ask missed (another missed under the replaced option R), and in a later run the page missed it in 3 of 6 asks. Finding 1
now says so.
