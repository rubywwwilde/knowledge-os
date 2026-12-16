---
id: DEC-065
title: Search embeds and reranks through two configured jobs, Qwen3 on OpenRouter for invented data, reranks the first 20 passages of its answer, keeps the fused order and says so when it cannot, and no longer indexes bare-value cards
status: accepted
date: 2026-11-30
decided_by: architect
amended_by: DEC-068, DEC-094
---

## Context

The first live acceptance of [SPEC-063](../specs/SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md) (task [T-081](../../tasks/done/T-081-search-notes-by-words-and-meaning-over-mcp.md), [the recorded scenario](../../scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md)) passed 14 of 18 criteria. Of the four that did not, AC-16 (retrieval) is the one that needs a design choice: stand MRR 0.821 (needs 0.85), cross-language 0.474 (needs 0.70), chat 0.594, quoted 0.674. AC-7 (the order of tied scores after a rebuild) and AC-17 (query time while vectors fill) were repaired in the code; AC-18 needs a rerun of `pnpm test` on a quieter machine.

A lab ran AC-16's question sets on a copy of the model stand's index (39 notes, 306 units, 767 cards; 83 questions in four sets), through the module's own ranking, on 2026-11-30:

- **A defect in the cards.** 37 of the 767 cards (34 facts without a statement, 3 credits) hold only a name, a date or a quarter: at most 3 words and at most 21 characters. In all three engines they match every question that holds that name, and through the best-of rule each lifted the first unit of its note over the right one. Without them: cross 0.474 to 0.526, quoted 0.674 to 0.701, stand and chat unchanged.
- **Tuning the fusion did not close the gap.** Vector weights 2 to 3, card levels discounted by 0.5 to 0.9, fusing per document first, units only, units of 800, 1,200 and 2,000 characters, no context line: the stand stayed at about 0.82 to 0.85 and cross reached at most 0.69.
- **A local reranker closes it.** bge-m3 vectors with the cross-encoder bge-reranker-v2-m3 (about 2.3 GB) over the first 20 units after the per-note cap, with the card fix: stand 0.862 (@1 18, @8 23), cross 0.741, chat 0.714, quoted 0.889; 20 units in a median of about 0.8 s on a quiet machine, 1.9 to 2.9 s at load average 15 to 40.
- **Qwen3 through OpenRouter closes it with more margin.** `qwen/qwen3-embedding-8b` replacing bge-m3 (lab index of 1,036 documents, the fusion unchanged: min-max, weights words 1, exact 1, vectors 2) and `qwen/qwen3-reranker-8b` over the same 20 units, with the card fix. The 20 units are the first 20 of the answer's units, after the per-note cap, sorted by fused score across notes, ties in note order; the rest follow by fused score (SPEC-063, step 6). Queries carry the instruction `Instruct: Given a question, retrieve passages of personal notes that answer it` and `Query: ` on the next line; documents carry none.

| Variant | stand MRR (@1) | cross | chat | quoted |
|---|---|---|---|---|
| Qwen, 4,096 dims, instruction, rerank after the cap (chosen) | 0.874 (19) | 0.806 | 0.709 | 0.819 |
| Qwen, 1,024 dims (the 4,096-dim vectors cut to their first 1,024 and normalised again in the lab), instruction, rerank | 0.850 (18) | 0.861 | 0.750 | 0.819 |
| Qwen, 4,096 dims, no instruction, rerank | 0.831 (17) | 0.806 | 0.771 | 0.819 |
| Qwen, either size, with or without the instruction, no reranker | 0.78 to 0.81 | 0.51 to 0.56 | 0.62 to 0.65 | 0.65 to 0.70 |
| Local bge-m3 and bge-reranker-v2-m3, rerank after the cap | 0.862 (18) | 0.741 | 0.714 | 0.889 |
| Local, rerank before the cap | 0.848 (18) | 0.907 | 0.734 | 0.889 |

  Thresholds: stand at least 0.85, cross at least 0.70. Measured on the provider: one query embeds in 1.0 to 2.8 s (4 samples); 32 long documents in 6.15 s; the lab's 1,036 documents in 71.1 s at 16 a request and 4 requests in flight, an estimated $0.0003 in all (the estimate is not in the lab's saved output); 20 long passages rerank in a median of 1.4 s, p95 3.7 to 6.4 s over 83 queries in each of four runs, $0.0036 to $0.0057 a call. 4,096 dimensions is the model's default; `dimensions: 1024` answers vectors of 1,024, but the 1,024 row above was made by cutting the 4,096-dim vectors and normalising them again in the lab, not with `request.dimensions`, whose recall was not measured. The upstream that serves a call rotates (embeddings: DeepInfra, Nebius; rerank: Fireworks, PrimeIntellect). Both endpoints need a bearer key.

  Measured later the same day, end to end without caches over 60 of the stand's questions (embedding, engines and fusion, rerank of 20, one after the other): a median of 3.51 s, p90 8.05 s, p95 21.53 s; the tail is the embedding (median 1.45 s, p95 20.1 s), not the rerank (median 1.64 s, p95 3.38 s, max 10.6 s); the rerank cost $0.0016 a question. Both embedding upstreams spike to 12 to 20 s, pinned or not (DeepInfra pinned: max 20.6 s; Nebius pinned: max 12.8 s). A hedge, one identical request sent when the first has not answered within a delay, the first answer taken: the query's embedding hedged at 2.5 s, a median of 2.16 s, p95 5.95 s, max 6.17 s, 57 requests for 40 queries; the rerank hedged at 3.0 s, a median of 1.59 s, p95 4.67 s, max 5.30 s, 28 requests for 25 queries. The lab's evidence is kept outside the repository with the product records.

The owner decided twice on 2026-11-30 (product records, outside this repository; translated from Russian). First he allowed the local reranker bge-reranker-v2-m3 over the top 20, local only, with a latency target of about 3 s. Then, the same day, he replaced that choice: order "Straight to Qwen"; models "Both models, the reranker and the embedder, are on OpenRouter. Search and you will find them, and we will use them"; data "Invented only". The product record states: search embeds with `qwen/qwen3-embedding-8b` and reranks with `qwen/qwen3-reranker-8b` through OpenRouter; the index is rebuilt and acceptance rerun against the same recall thresholds; only synthetic-layer (invented) notes and queries go to OpenRouter, never the owner's own data or the customer's material; there is no fallback across locality: when OpenRouter cannot be reached, meaning search and reranking are off and logged, and word search keeps answering; the Hugging Face offline flags no longer apply to these jobs. The customer's machine will later need local models for both jobs; the Qwen3 weights are open, but that is a later choice.

A models configuration is being built in another change, agreed the same day: a per-instance `models.toml` gains jobs `embed` and `rerank`; `embed_job(environ)` and `rerank_job(environ)` in the pipeline's `model_config.py` return `{provider, protocol, base_url, model, request, locality, origin}` or a refusal and never raise; `request` carries `dimensions` and OpenRouter's `provider` routing, and `top_n` is left to search; only an instance whose layer is `synthetic` may get a cloud job, and the configuration enforces that; keys come only by a file or Keychain reference through `resolve_key(job, environ)`, which returns a value that never prints itself; the server passes the child no key variable; `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` override only a local provider's weights. That change is not in this tree and lands separately.

This decision changes in part [DEC-063](DEC-063-search-is-a-python-module-that-indexes-note-units-by-content.md). It replaces these statements of it:

- in its context, the owner's "everything runs locally, queries included", and its criterion "7. Nothing leaves the machine." — now: nothing leaves the machine but the two jobs' requests, and only invented data reaches a cloud job;
- in its fusion option A, "bge-m3 vectors" — now the vectors of the embed job;
- "**C. Add the reranker.** Measured as the largest gain, but a second model of 2.29 GB needs its own decision; left for a later slice.";
- "Guide rows as cards: Brief, Contents topics, facts, outcomes and credits of F1 and F3; section title, summary and keywords, facts and credits of F2." — now without the bare values below;
- in its decision, "the bge-m3 weights are a path given in `SEARCH_EMBEDDING_MODEL`" — now the embed job names the model; that path remains the local provider's weights;
- "The server starts the child with the offline flags of the model libraries in its start environment … the child checks them again before any model import" — the flags now bind the local provider only.

The rest of DEC-063 stands, the score fusion included: the reranker reorders its result and does not replace it.

Criteria, from the owner's words and the module's rules:
1. AC-16's thresholds are met as they stand.
2. Only invented data reaches a cloud provider; nothing else leaves the machine; no key, key path or text in the log or the environment.
3. No dependency is added to the module's lock.
4. Without a job, or when the provider cannot answer, words answer as before and the answer and the log say why; no fallback across locality.
5. When `models.toml` lands, nothing on the wire between server and child changes.
6. An agent can read the order and the scores without confusion.
7. The card rule is one a test can check, and it removes what was measured as harmful.
8. What is kept is worth its upkeep.

## Options

**Models.** The owner's word decides it: `qwen/qwen3-embedding-8b` and `qwen/qwen3-reranker-8b` through OpenRouter. The local bge pair, also measured, passes the thresholds with less margin (stand 0.862, cross 0.741) and is set aside by the owner.

**Dimensions.**

- **A. 4,096, the model's default (chosen).** Stand 0.874 with 0.024 to spare; cross 0.806. A vector is 16 KiB; the stand's 1,036 documents take about 17 MB.
- **B. 1,024.** Cross 0.861, but the stand at 0.850 sits exactly on its threshold; measured by cutting the 4,096-dim vectors in the lab, not with `request.dimensions`. A job can still ask for it through `request.dimensions`; the index empties its vectors when the dimension changes.

**The query instruction.** With it the stand gains 0.043 (0.831 to 0.874) and passes; without it the stand fails. The text is a constant of the child, applied to models of the Qwen3 embedding family; documents carry none. The models configuration has no field for it, and putting it there would let a configuration change silently move recall.

**Where the reranker cuts.** After the per-note cap, over the first 20 units of the answer by fused score across notes (chosen, as for the local reranker, and as the lab measured): the reranker only reorders, so a missing or failed reranker gives exactly the fused answer. Before the cap was measured only with the local reranker (stand 0.848, below the threshold by one question); it stays an open question for a larger question set.

Amended 2026-12-15 by [DEC-094](DEC-094-search-reranks-before-the-per-note-cap-and-an-answer-says-when-the-index-was-still-being-built.md): the 20 are the first of the fused order of every reached unit, before any per-note cap; the open question is answered.

**How the child gets its jobs before `models.toml` exists.**

- **A. The job descriptions as JSON in `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB`, and the key's file path in `SEARCH_KEY_FILE` with its variable's name in `SEARCH_KEY_NAME`, passed by the server; the child reads the key from that file by `resolve_key`'s rule (chosen).** The JSON is exactly what `embed_job` and `rerank_job` will return, refusal included, so the child is built and tested against the final shape now; the path and the name are what a `file` reference names. The rule is the models configuration's, as its owner restated it on 2026-11-30: only a regular, user-owned file with no group or other permission bit (opened with `O_NOFOLLOW`), its refusals `key_file_unsafe` and `key_missing`; only the named variable, in a line `NAME=value` or `NAME="value"`, the first such line counting; never the file's first line whatever its name. An earlier draft took the first non-empty line whatever its name; it could have sent another service's key to the provider, and its behaviour would have changed when `resolve_key` landed. When `models.toml` lands, only the source of the descriptions and of the key changes (the server fills the same variables from `embed_job` / `rerank_job`, or the child calls them and `resolve_key` behind the same function); the child's request handling, states and log do not. Cost: an operator writes JSON in a launch entry for a while.
- **B. Named variables (`SEARCH_EMBED_MODEL`, `SEARCH_PROVIDER_URL`, `SEARCH_EMBED_DIMENSIONS` …) assembled by the server.** Easier to type, but a second shape to retire, and the server would build what the configuration will build.
- **C. The key in an environment variable.** Rejected by the contract: the key would show in `ps eww` and in every child the process starts.

**The local embedding provider.**

- **A. Keep it as a second provider of the embed job, as built, and build no local reranker (chosen).** It is built, tested and was accepted live (bge-m3 through sentence-transformers, its identity, its load states, its device lock and its sized batches); its dependencies are already in the lock, and removing them would itself be a lock change; the agreed contract already names a local provider's weights (`SEARCH_EMBEDDING_MODEL`); the customer's machine needs local models later, and a Qwen3 or bge embedding model loads through the same path. Its upkeep is one code path that the module's tests already cover, and one local check in AC-13. A local reranker would be new code for a model the owner set aside; it waits for the choice of the customer's models.
- **B. Remove it.** Less code, but the dependencies stay until a lock change, the accepted path would have to be rebuilt for the customer's machine, and the contract's local override would point at nothing.
- **C. Keep it and use it when the cloud job is unavailable.** Forbidden by the owner: no fallback across locality. A query's vector from one model is meaningless against an index filled by another.

The device lock and the query's priority over the filler stay for the local provider only; reranking is no longer on the device, so the query's claim ends with its query vector. The Hugging Face offline flags stay in the child's environment, where they bind the local provider's library; the cloud jobs use the standard library's `urllib` and never import it.

**When a cloud job cannot answer.**

- **A. One state per job, a short cool-down, deadlines and one hedge at query time, no retry inside a query (chosen).** Each cloud job has one state, shared by its probe, the filler and queries, and moved by the result of every call: `ready` on a valid answer, `unavailable` for what may pass (429, 5xx, no connection, a probe's or a batch's deadline, three query deadlines in a row), `failed` for what needs a person (no readable or no safe key file, 401/403, another 4xx, a redirect, an answer of the wrong shape). Every failure starts a cool-down of 30 s (or the provider's `Retry-After`, at most 60 s) during which no query calls the job, so a dead provider costs a query nothing and words answer within 1 s; a valid answer of any call ends it. Recovery does not wait for a query: while `unavailable` the filler retries its batch, or the child its probe, with backoff up to 60 s; while `failed`, the probe every 60 s, reading the key again. A query's call has a deadline for the whole call (6.5 s for the embedding, 5.5 s for the rerank, above the hedged maxima of 6.17 s and 5.30 s) and one hedge (after 2.5 s and 3.0 s); a query whose call passes its deadline answers without that part, says `timed_out`, and leaves the job's state alone, since the measured tail is single spikes and a cool-down would cost the next 30 s of queries their meaning search. The filler and the probe neither hedge nor have a short deadline (30 s).
- **B. Retry inside the query.** Doubles the worst-case time of an answer for a provider that is usually slow, not flaky.
- **C. A single `failed` state.** An agent and an operator could not tell a passing outage from a broken configuration.
- **D. Pin one upstream instead of hedging.** Measured: both embedding upstreams spike to 12 to 20 s when pinned, so pinning does not shorten the tail.
- **E. No hedge, deadlines only.** Without a hedge the embedding's p90 was 5.68 s and its p95 20.1 s, so between one query in twenty and one in ten would lose its vectors at a 6.5 s deadline; the hedge brings its p95 to 5.95 s for about 0.4 extra embedding requests and 0.1 extra rerank requests a query.

**What `score` means, and what the agent reads.** As decided for the local reranker: `score` stays the fused score, `relevance` (0..1, the provider's `relevance_score`) is added on the units the reranker scored, and `rank` gives the order across notes. One number of two scales, or a combined number, was rejected for hiding which units were judged.

**Bare-value cards.**

- **A. A fact or credit card of at most 3 words is not a card (chosen).** A word is a whitespace-separated run with a letter or digit. On the measured index the 3-word line separates exactly the harmful cards. A unit test can check it, the Verifier can count it, and the cutting's version is raised so every index is rebuilt.
- **B. Every fact without a statement and every credit.** Drops titles and multi-value facts the measurement did not find harmful.
- **C. Discount card levels.** Measured at 0.5 to 0.9 without closing the gap.

**Who answers for the data rule.** Until `models.toml` exists the child cannot know an instance's layer. The rule rests on where a cloud job is set: the server passes a job only when the host's variables name it, nothing in the repository sets one, and the only entries that do are the model stand's, outside the repository, over the invented corpus; the deployment document says a cloud job is for an instance of invented data only. Once the configuration lands it answers for the rule by refusing a cloud job to any instance whose layer is not `synthetic`. Checking the layer in the child as well was rejected: the child has no layer to read, and two places deciding one rule drift apart.

## Decision

A in each choice. Search has two jobs, `embed` and `rerank`, each described by the shape the models configuration will return. On the stands they are `qwen/qwen3-embedding-8b` at 4,096 dimensions, with the fixed query instruction, and `qwen/qwen3-reranker-8b`, both through OpenRouter, given to the server as JSON in `SEARCH_EMBED_JOB` and `SEARCH_RERANK_JOB` with the key's file path in `SEARCH_KEY_FILE` and its variable's name in `SEARCH_KEY_NAME`; the child reads the key itself by `resolve_key`'s rule and never logs it, its path, its name or any text. Each cloud job has one state shared by its probe, the filler and queries; query-time calls have whole-call deadlines and one hedge. The reranker scores the first 20 units of the answer, after the per-note cap, in fused order across notes; `score`, `relevance` and `rank` are as above; a job that is absent, refused, unavailable or failed leaves words and the fused order answering and says so in `engines` and the log, with no fallback across locality. The local embedding provider stays as built; no local reranker is built. Bare-value cards are not indexed and the cutting's version is raised. The index is rebuilt and acceptance rerun against the same recall thresholds. When `models.toml` lands, only the source of the job descriptions and of the key changes.

## Consequences

- A query now costs one or two calls to OpenRouter, each with at most one hedge: a target of at most 4 s in the median and 10 s at the 95th percentile, and never more than about 13 s, against about 0.2 s with local words and vectors; with no job, or a provider in its cool-down, words answer within 1 s. A query whose call passes its deadline answers without that part and says so.
- Recall now depends on a provider and on the network; when it is down, search finds by words only and says so.
- About $0.0016 to $0.005 a reranked query, up to about 12% more with the hedges' requests, and a negligible cost for the vectors on the stand; both are logged per call (an abandoned hedge's cost is not known to the child).
- Only invented data may be indexed with a cloud job until the customer's local models are chosen; a real instance runs without jobs, or with the local embedding provider.
- The reranker's 2.3 GB weights are not needed; `SEARCH_RERANKER_MODEL` is not read by this slice.
- Every index is rebuilt once: the new cutting version, and the new embedding model and dimension.
- An agent or a driver that sorted by `score` reads `rank` instead.
- Search by a bare name or date goes through the units, which hold the same words.
- Reranking before the per-note cap stays open until a larger question set can decide it, and was not measured with Qwen.

## Amendment after the second live acceptance (2026-11-30, Architect)

### What the acceptance found

The second live acceptance ([the recorded scenario](../../scenarios/T-081-search-notes-by-words-and-meaning-over-mcp.md), rewritten) passed 16 of 19 criteria; three failed. The evidence of this amendment is kept outside the repository, with the product records, in the search evidence folder of 2026-11-30; each figure below names its file there.

- **AC-16:** stand MRR 0.826 (`acceptance2/ac16/recall.json`), against the threshold of 0.85 and the lab's 0.874 for this design on the same questions (`lab/places-g_c100_v20+qrr20.json`; the lab's index held 39 notes, the acceptance's 41, `pinned/*.out`). Question by question against the lab (the same two files): M5 and M18 one place lower (1 to 2), M7 (4 to 5), M19 (9 to 17; its rerank passed the deadline).
- **AC-17:** two runs of 50 queries with both jobs (`acceptance2/ac17-both.out`, `acceptance2/ac17-both2.out`):
  - run 1: median 5.17 s, p95 8.86 s, max 11.49 s, 11 answers `timed_out` (10 for vectors, 1 for the reranker);
  - run 2: median 4.10 s, p95 7.74 s, max 12.01 s, 10 answers `timed_out` (7 for vectors, 3 for the reranker).
  
  The medians missed 4.0 s and the `timed_out` answers missed at most 3; the p95 and the maximum passed. The embedding's `embed_ms` p95 was 6.5 s, its deadline, in both runs (6,504 ms in each file), so the embedding tail decided both.
- **AC-19:** failed on one trace event: `RERANKER_NOT_CONFIGURED` was never logged, while `MODEL_NOT_CONFIGURED` was (the recorded scenario).
- **Stand gaps:**
  - AC-13 (e) could not be run, because no entry set `SEARCH_EMBEDDING_MODEL`.
  - AC-16 had no run without the reranker. Its "without the reranker" figures are score-order proxies, the units of the same reranked answers sorted by `score`, because no entry ran the model stand without `SEARCH_RERANK_JOB`.

### What was measured afterwards

All runs went through OpenRouter on the acceptance's invented notes.

- **The rerank upstreams score differently.** OpenRouter sends `qwen/qwen3-reranker-8b` to different upstream providers (`openrouter/rrvar.out`, `openrouter/pin.out`).
  - Fireworks' scores are coarser and can saturate: for M5 its top two are `1, 1` where PrimeIntellect's are `0.9993, 0.9991` (`openrouter/rrvar.out`); the probe pinned to Fireworks scores `0.96875` against PrimeIntellect's `0.97143` (`openrouter/pin.out`). For M18 Fireworks' top two are `0.377, 0.3496`, not saturated, yet the rank still changes (`openrouter/rrvar.out`).
  - On the same 20 documents the right unit of M5 and of M18 is at place 1 with PrimeIntellect and 2 with Fireworks. The right unit of M7 is at 4 with Fireworks and 5 with PrimeIntellect (`openrouter/rrvar.out`).
  - So the routing alone moves three of the 23 stand questions by a place.
- **Pinning gives repeatable scores.** A request with `provider: {order: [X], allow_fallbacks: false}` got the same scores on every call, for either upstream (`openrouter/pin.out`).
- **The embedding upstreams agree.** Vectors of the same text from DeepInfra and from Nebius have a cosine of 0.9968 to 0.9981 (`openrouter/pin.out`).
- **Embedding latency changes by the hour.**
  - Earlier that day, routed by OpenRouter: DeepInfra a median of 0.94 s (n=8), Nebius 2.91 s (n=16) (`openrouter/embprov.out`).
  - In the evening, query-time calls of the real child: DeepInfra 2.56 s routed by OpenRouter (n=29) and 3.93 s pinned (n=57); Nebius 1.15 s (n=34) (`pinned/upstream-latency.txt`).
- **The real child on a copy of the acceptance's index (83 questions).**

  | Routing | stand | cross | chat | quoted | median | p95 | max | answers `timed_out` | vectors `unavailable` | file |
  |---|---|---|---|---|---|---|---|---|---|---|
  | Rerank to PrimeIntellect, embeddings to DeepInfra (fallbacks on error) | 0.853 | 0.389 | 0.667 | 0.819 | 6.15 s | 8.65 s | 11.73 s | 15 | 12 | `pinned/pinned-DeepInfra-PrimeIntellect.out`, `pinned/child-DeepInfra-PrimeIntellect.log` |
  | Rerank to PrimeIntellect, embeddings by OpenRouter's routing | 0.850 | 0.722 | 0.639 | 0.819 | 4.04 s | 8.55 s | 9.59 s | 12 | 9 | `pinned/pinned---PrimeIntellect.out`, `pinned/child---PrimeIntellect.log` |

  Cross-language recall depends on the query's vector. In the first row DeepInfra was slow (median 3.93 s, `pinned/upstream-latency.txt`), so many questions lost their vector, and cross fell to 0.389.
- **A hedge to another provider closes the embedding tail** (`openrouter/hedge2.out`). 40 query embeddings, run interleaved in one window, hedge after 2.5 s, deadline 6.5 s:
  - Both requests by OpenRouter's routing: 9 of 40 past the deadline, median 1.14 s, max 5.40 s.
  - First request ordered to Nebius, hedge ordered to DeepInfra (fallbacks on error): 0 of 40 past the deadline, median 1.06 s, max 5.19 s.
  - In this measurement each request named one provider. The order chosen below names two, so the second entry of the order is only the fallback on an error.

This refines option D of "When a cloud job cannot answer". Pinning one upstream alone still does not shorten the tail: both upstreams spike. What closes the tail is the hedge, sent to a different upstream than the first request.

### Decision

1. **A provider order, and a hedge to the next provider.**
   - A job's `request.provider` remains an object passed through to OpenRouter as given, as agreed with the models configuration. The probe, the filler and a query's first request send it unchanged.
   - When it has an `order` of two or more entries, a query's hedge sends a copy whose `order` is rotated by one: the second entry first, the first entry last, every other key (`allow_fallbacks` included) unchanged. So the hedge asks another upstream.
   - With one entry or no `order`, the hedge is the first request's body, as before.
   - Only the hedge derives this copy. The job's description, its shape and the wire between server and child do not change, so criterion 5 holds.
2. **The stands' jobs:**
   - embed: `{"order": ["Nebius", "DeepInfra"], "allow_fallbacks": true}`;
   - rerank: `{"order": ["PrimeIntellect", "Fireworks"], "allow_fallbacks": true}`.

   Why:
   - The reranker's scores depend on the upstream. A fixed first provider makes the same question give the same answer, and the acceptance's recall figures can be repeated. PrimeIntellect is chosen for its fine scores, not because it wins every question: M7 goes the other way.
   - The hedge to the second provider bounds the tail, because one upstream's slow hour is not the other's.
   - Nebius leads the embed order because it was the faster provider in the latest measurement (1.15 s against DeepInfra's 2.56 s routed, `pinned/upstream-latency.txt`). The order is a stand's setting and can change without code.
   - Fallbacks stay allowed, so a provider that errors is skipped rather than failing the call.

   What it costs: a query whose rerank hedge is answered by Fireworks may order its passages differently from PrimeIntellect. The call's `PROVIDER_CALL` events show this in `upstream`. With fallbacks allowed, OpenRouter may also serve a request from an upstream outside the order (the acceptance saw SiliconFlow for embeddings, `acceptance2/ac17-both.out`).
3. **The index keeps one model identity across upstreams.** Vectors of one model from different upstreams are interchangeable for ranking (cosine about 0.997, measured). `meta.model_id` therefore holds the provider, the host and the model, not the upstream or the routing. A change of order does not empty the vectors.
4. **`RERANKER_NOT_CONFIGURED` is kept.**
   - Each job that is `not_configured` at the child's start logs its own `*_NOT_CONFIGURED` exactly once then: with `reason=model_not_configured` for that refusal, or with no reason when no job was given. It is never logged per query. (As first written, this item said every refusal and a malformed description were `not_configured` with `job_refused` or `malformed_job`; the alignment with SPEC-064 below replaces that.)
   - Why keep it: the log alone should tell an operator why the reranker never ran, as it does for the embed job. `JOBS_CONFIGURED rerank=refused` says what was given, not what the job became.
   - The missing event is a build fix. AC-19 checks it in case (a) and in the run without the reranker.
5. **AC-17's targets are kept:** a median of at most 4.0 s, a p95 of at most 10.0 s, a maximum of at most 13.0 s, and at most 3 of 50 answers lacking a job's part.
   - The hedge-to-another-provider measurement supports at most 3 of 50: 0 of 40 embeddings were past the deadline (`openrouter/hedge2.out`).
   - The p95 and the maximum already passed with plain routing.
   - "Lacking a job's part" now counts `unavailable` as well as `timed_out`. Three deadlines in a row start a 30 s cool-down whose answers say `unavailable`; counting only `timed_out` would hide such a run (the two runs of the table above had 9 and 12 of them).
   - The machine's load average, the hour, and the upstreams of first requests and of hedges are reported with every timed run. They are context: the providers' latency changes by the hour, and the acceptance ran at load averages of 7 to 20 on 16 logical processors (the recorded scenario's AC-17 table).
   - The stand set's threshold of 0.85 is kept (the owner's word: "the same recall thresholds"). The measured margin is close to zero (0.850 to 0.853, the table above). A miss of one or two questions in 23 goes to the owner as a choice, not to tuning.
6. **Stands.**
   - A model stand without the reranker: the same entry without `SEARCH_RERANK_JOB`. AC-16 and AC-19 use it for their comparisons.
   - A base-stand entry that can set `SEARCH_EMBEDDING_MODEL`, for AC-13 (e) and AC-19's local embedder.
   - Both entries live outside the repository.

### Consequences

- A query's rerank comes from PrimeIntellect unless its first request passes the 3.0 s hedge delay, or PrimeIntellect errors. Then Fireworks, or another upstream that OpenRouter falls back to, may answer, and the passages' order may differ.
- The child derives a rotated `order` for the hedge, its only interpretation of the routing object. Everything else in that object stays OpenRouter's to judge.
- The ordered routing with its rotated hedge has not yet been measured end to end together with the rerank order. The next acceptance's AC-16 and AC-17 are that measurement.

### Aligning the job contract with SPEC-064 (2026-11-30, after the fourth reading)

**What the reading found.** SPEC-064, the models file, is now on `main`. Its `embed_job` and `rerank_job` do not return the shape this decision assumed, so this record's promise was false: "the JSON is exactly what `embed_job` and `rerank_job` will return" (option A of "How the child gets its jobs") and criterion 5's "nothing changes" when the configuration lands. It differs in three places:
- `request` may be `null`.
- Only `{"refused": "model_not_configured"}` means search's state `not_configured`. Any other refusal, the first reason of SPEC-064's validity table, means `failed` with that reason.
- A local job is `{"provider", "protocol": "sentence-transformers", "weights", "locality": "local", "origin"}`. Its weights are in the job, and `SEARCH_EMBEDDING_MODEL` is applied by `embed_job` as an override.

**Options.**
- **A. The child reads SPEC-064's forms now, from the interim variables (chosen).** When search is wired to the configuration, only the source changes: of the descriptions, of the key, and of the override.
- **B. Keep this slice's shape and translate when wiring.** The interim shape would then be a second contract to retire, and the states and reasons would change at the switch.
- **C. Change SPEC-064.** It is merged and accepted, and its owner's design is the one search must meet.

**Decision: A.**
- A `null` `request` is read as `{}`.
- `model_not_configured` makes the job `not_configured`. Any other refusal makes it `failed` with that code.
- A malformed description is `failed` with `malformed_job`, no longer `not_configured`. Like a refusal, it needs a person.
- The local embed job carries its `weights`.
- Two valid descriptions this slice does not run are `failed` with `job_not_run`: a local rerank job, and an HTTP job declared `locality: "local"`.
- `SEARCH_EMBEDDING_MODEL` is applied as `embed_job` applies it:
  - alone, it stands for the `env_embed` job;
  - beside a local job, it replaces `weights`;
  - beside an HTTP job, the job is `failed` with `override_provider_mismatch`.
- A job `failed` by its description stays so until the child restarts, with no probe. It is logged once at start with `purpose=config`.
- The reason `job_refused` is gone.

**Criterion 5, corrected.** As first written: "When `models.toml` lands, nothing on the wire between server and child changes." It now reads: when search is wired to `embed_job`, `rerank_job` and `resolve_key`, nothing on the wire between server and child changes, and in the child only the source of the descriptions, of the override and of the key changes. The forms, the mapping to states, the reasons and the log stay. A module test feeds the child the real module's answers for invented files, so that this is checked, not promised.

**Build changes.**
- In the child's job parser and states (`jobs.py`, `embed.py`, `rerank.py`): the three forms, the mapping, `job_not_run`, the override, `purpose=config`.
- The module tests named in SPEC-063's scope.
- Nothing changes in `apps/server`.

## Amended by DEC-068 (2026-12-01)

The Orchestrator's pointer: [DEC-068](DEC-068-search-reranks-a-pool-fixed-before-the-limit-and-cuts-the-notes-after.md) moves where the reranker cuts. The 20 candidates are taken from the capped fused order of every reached note before the notes are cut to `limit`, and the notes are chosen after reranking, so a smaller `limit` gives the first notes of a larger one ([SPEC-068](../specs/SPEC-068-a-smaller-limit-gives-the-top-of-the-larger-answer.md)).

## Refined by SPEC-120 (2026-12-16)

The Architect's pointer, task [T-157](../../tasks/done/T-157-the-same-query-gives-the-same-candidates.md): the embed job above stays `qwen/qwen3-embedding-8b` on OpenRouter, now held to one upstream, DeepInfra, in the shipped models files (`order` of one entry, `allow_fallbacks = false`), because OpenRouter's choice of upstream per call made the same query give different candidates. The index records the upstream of its vectors, the module says when the job is unpinned or the query's upstream is not the index's, and a reindex stays the operator's step ([SPEC-120](../specs/SPEC-120-the-embed-job-is-held-to-one-upstream-and-the-index-says-which.md)). This refines the choice of provider; a Verifier may ask for a decision of its own.
