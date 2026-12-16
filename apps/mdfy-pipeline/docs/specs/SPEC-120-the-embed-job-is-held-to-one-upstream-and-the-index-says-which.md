---
id: SPEC-120
title: The embed job is held to one upstream, and the index says which upstream made its vectors
roadmap: R-07
status: ready
created: 2026-12-16
updated: 2026-12-16
---

Task [T-157](../../tasks/done/T-157-the-same-query-gives-the-same-candidates.md). A fix under the owner's freeze of new
functions of 2026-12-15 (fixes are allowed): it adds no function a person uses, only says plainly what search was already
doing.

## What we build

**Why.** An agent asks the months stand the same question twice and gets different reranker candidates. On T-143's
stand, M20's data-room table was a candidate in 10 of 10 searches in one run and in 7 of 12 in the next, with the same
code, the same index and the same text. The cause is the query vector, not the ranking
([T-143](../../tasks/done/T-143-the-reranker-still-sees-every-note-the-capped-ranking-reached.md), Findings 2):

- The stand's models file had `[jobs.embed] use = ["openrouter:qwen/qwen3-embedding-8b"]` and
  `[jobs.embed.request] dimensions = 1024`, and no `provider` table. OpenRouter chose the upstream for every call.
- Measured outside the repository (T-143's Verifier): five unpinned calls of one text went to PrimeIntellect three times,
  DeepInfra once and Nebius once; no two vectors were byte-identical; the cosine between upstreams went down to 0.9976.
  Pinned, in the saved runs of six searches per upstream on 2026-12-15: DeepInfra gave 1 distinct query vector
  (1 in 7 calls over two runs), PrimeIntellect 3, Nebius 6, and M20's table was a candidate in 6 of 6 searches on
  DeepInfra, 6 of 6 on PrimeIntellect and 1 of 6 on Nebius. Pinned again on 2026-12-16 (SPEC-120's reading 1, direct
  calls, outside the repository): DeepInfra gave 2 distinct vectors in 16 calls (cosine 0.998 between them),
  PrimeIntellect 3 (cosine at least 0.99996), Nebius 4 to 8 per run.
- The child sends one text with one fixed prefix, normalises each vector to length 1 (`embeddings_validator`, the same
  arithmetic every time) and stores it as float32. So identical answers give identical stored vectors, and the
  differences come from the upstream. The index's vectors were made by whichever upstream answered each batch at build
  time, and nothing records which.
- The install guide's complete models file pins neither: `provider = { order = ["Nebius", "DeepInfra"],
  allow_fallbacks = false }` allows two upstreams, puts the least stable first, and a query's hedge sends its second
  request to the other one (`rotated_routing`, SPEC-063, "The hedge goes to the next provider").
- Latency varies by day and does not decide between the upstreams. On 2026-12-16 in the morning, 10 interleaved
  direct calls per upstream at 1,024 dimensions gave medians of 1,081 ms for DeepInfra (p90 1,332 ms, none over 5 s),
  2,167 ms for PrimeIntellect and 2,741 ms for Nebius. On 2026-12-15 in the evening, through the child at 4,096
  dimensions on the T-143 model stand copy, DeepInfra's median was 5.9 s, with 10 of 13 query embeddings past the 5.0 s
  hedge. (Measured outside the repository, SPEC-120's reading 1.)

So two things are wrong, and neither is visible: the query vector varies from call to call, and the query and the index
can come from different upstreams. This specification narrows the first to one upstream's own variance in the shipped
models files, and makes the second visible. It never refuses to serve. "The same query gives the same candidates" holds
here as: the same candidates within the pinned upstream's own variance ("Known limits").

### Terms

- **Upstream**: the company that actually computes the embedding behind a routing provider such as OpenRouter
  (DeepInfra, Nebius, PrimeIntellect). The child already logs it per call as `PROVIDER_CALL`'s `upstream`, from the
  answer's `provider` field. It is not the models file's provider (`openrouter`).
- **Pinned**: the embed job's `request.provider` table has an `order` of exactly one entry and `allow_fallbacks = false`.
  OpenRouter then sends every request of the job, the hedge included, to that one upstream, or fails it. Every other
  form is **unpinned**: no `request`, no `provider` table, no `order`, an `order` of two or more entries, or
  `allow_fallbacks` absent or `true`. (The loader's closed set of `provider` keys has no `only`, so `order` with
  `allow_fallbacks = false` is the one way to pin; `model_config.py` accepts it for the embed job today and does not
  change.) The rule applies to a job through a router only; a cloud job on a provider that serves the
  model itself is held to that provider (Amendment 1).
- **Upstream word**: how an upstream is written in the index, the log and the status. The pinned `order` entry,
  lower-cased, each character outside `a-z`, `0-9` and `_` replaced by `_`, cut to 32 characters (`DeepInfra` and
  `deepinfra` are both `deepinfra`; `deepinfra/us` is `deepinfra_us`). An unpinned job's word is `unpinned`. The
  replacement makes every word fit the server relay's form for upstreams (`[A-Za-z0-9_]{1,32}`); the loader's form for
  `order` names never gives an empty word. This is not the form of `PROVIDER_CALL`'s `upstream`, which keeps the case
  and removes such characters (`deepinfraus`); nothing compares the two.

### Part 1 · The shipped models files pin the embed job to DeepInfra

DeepInfra is chosen by measurement. It is not free of variance: it gave 1 distinct vector in 7 calls on 2026-12-15
and 2 in 16 calls on 2026-12-16 (cosine 0.998). But offline, over a read-only copy of the months stand's index (SPEC-120's
reading 1, no model call), M20's table stays a candidate for both its vectors, at place 18 with margins of +0.022 and
+0.086 above the first unit outside the window, the widest of any upstream. PrimeIntellect's most frequent vector puts the
table 20th, +0.0045 above the edge, and Nebius's vectors miss it in 4 of 6. Its price is the same as PrimeIntellect's
and Nebius's. Price and availability, read on 2026-12-16 from OpenRouter's public endpoints list for
`qwen/qwen3-embedding-8b` (`https://openrouter.ai/api/v1/models/qwen/qwen3-embedding-8b/endpoints`): four endpoints,
PrimeIntellect (bf16), Nebius (bf16) and DeepInfra (tag `deepinfra/us`, quantization not stated) at USD 0.01 per million
input tokens, SiliconFlow (fp8) at USD 0.04. DeepInfra's context is 32,768 tokens. The list names no supported
parameter for any endpoint, so it does not say whether `dimensions` is honoured. The saved runs settle it (SPEC-120's
reading 1, outside the repository): under the stand's `dimensions = 1024` the call DeepInfra answered returned 1,024
values, byte-identical to the vector of all six DeepInfra-pinned searches, and the child refuses a vector of another
width as `bad_answer` (`embeddings_validator`). Without `dimensions` DeepInfra answers at the model's native 4,096 (the
T-143 model stand copy: `MODEL_READY dims=4096`, every call DeepInfra). AC-8 confirms the 1,024 width and the price
with real calls.
Pinning costs nothing more: DeepInfra's price is the lowest listed, and an unpinned job could also land on SiliconFlow at
four times it.

1. `docs/models.example.toml`, `[jobs.embed.request]`: `provider = { order = ["DeepInfra"], allow_fallbacks = false }`
   beside `dimensions = 1024`, with a comment of two or three lines: one upstream makes the query and the index come
   from the same upstream; with fallbacks off, an outage of that upstream turns meaning search `unavailable` and words
   still answer; changing the upstream later needs the reindex of Part 5.
2. `docs/install.md`, the complete models file: `[jobs.embed.request]` becomes `provider = { order = ["DeepInfra"],
   allow_fallbacks = false }`. Its `dimensions` stays absent: adding it would empty an existing install's vectors at the
   next start (Part 3, `adopt_model`), which is the automatic reindex this specification rules out. Its vectors stay
   4,096 wide, which DeepInfra serves (above). One sentence after the file points to Part 5's steps in
   `docs/deployment.md`.
3. Nothing else in the loader, the egress rules or the consent changes: the egress rule names the provider `openrouter`,
   whatever the upstream.

### Part 2 · The index records the upstream of its vectors

The index already records the embed provider and model: `meta.model_id` is `cloud:<provider>:<host>:<model>` for a cloud
job (`cloud_model_id`) or the weights' digest for a local one, with `meta.dims`. A change of either empties the vectors
(`Index.adopt_model`). The upstream is recorded beside them, in the same `meta` table, under a new key:

- **`meta.embed_upstream`**: the upstream word the stored vectors were made under: an upstream word, or `unpinned`.
  Absent in an index made before this change. In the index, `unpinned` means "its vectors do not all come from one
  upstream" (Amendment 1): made unpinned, or filled under two upstreams.
- It is **not** part of `model_id`. Putting it there would make a change of upstream empty the vectors at the next start,
  an automatic reindex; Part 5 keeps reindexing the operator's step.
- No table, column or `INDEX_VERSION` change: `meta` is a key-value table read by `Index.meta` and written by
  `Index.set_meta`. `Index._empty` (a version change) keeps only `model_id` and `dims`, so it drops this key: the index
  then holds no vector, and step 1 below writes the key again at the same start.

When it is written, by a cloud embed job only:

1. **At start, on an index with no vector.** After the index is opened and the embed job is read, and before the filler
   or any probe can store a vector, when the `vectors` table holds no row, the child sets `embed_upstream` to the
   configured upstream word.
2. **When the vectors are emptied for a new model or width** (`adopt_model`): the same transaction sets `embed_upstream`
   to the configured upstream word.
3. **Before the filler sends a batch under another upstream** (Amendment 1): when the configured upstream word differs
   from `embed_upstream` (absent included) and the key is not already `unpinned`, the child sets it to `unpinned` before
   the cloud filler sends its first batch, and computes the upstream check again. A batch that then fails leaves the
   index marked mixed with no new vector, the safe direction. An index filled under two upstreams
   then reads as a mismatch under any pin until Part 5's reindex, even after the models file names the first upstream
   again.
4. Never otherwise: no other write of `embed_upstream` than steps 1 to 3 and the local job's removal below.

A local `sentence-transformers` job (Part 6) writes nothing, and `adopt_model` for it removes the key: its vectors have
no upstream.

### Part 3 · What the child logs at start

Once per start, for a cloud embed job that is `configured` (whatever its state after the probe), after Part 2's step 1
and before `SERVICE_READY`, the child compares the configuration with the index. Let **configured** be the job's upstream
word and **recorded** be `meta.embed_upstream`, read as `unknown` when the key is absent; let **held** be the number of
rows in `vectors`.

- **`EMBED_UNPINNED`** when the job is unpinned. Level 9, function `embed_upstream`. Fields: `operation_id`, `provider`
  (the job's provider, as in `JOBS_CONFIGURED`), `model`, `routing`: `none` (no `provider` table or no `order`),
  `several_upstreams` (an `order` of two or more entries; checked first), `fallbacks_allowed` (one entry, with
  `allow_fallbacks` absent or `true`), or `reserved_name` (Amendment 1: the upstream word would be `unpinned` or
  `unknown`). The pin rule applies to a job through a router only; a job on any other cloud provider is held to that
  provider (Amendment 1).
- **`EMBED_UPSTREAM_MISMATCH`** when held is at least 1 and configured differs from recorded, reading `unknown` as
  `unpinned` for the comparison only. Level 9, function `embed_upstream`. Fields: `operation_id`, `provider`, `model`,
  `configured_upstream` (configured), `index_upstream` (recorded as stored, so `unknown` stays `unknown`),
  `index_vectors` (held).
- Both lines may appear at one start (an unpinned job over an index pinned to one upstream). An unpinned job over an
  unpinned or unknown index logs `EMBED_UNPINNED` alone: comparing two mixed sources says nothing more.
- A pinned job whose upstream word equals the index's, or a pinned job over an index with no vector, logs neither line.
- No line carries a key, a path, a URL, a query or a note's text. The child keeps serving: words, exact terms, vectors
  and the reranker answer as they do today, whatever the lines say.

**The upstream check** is the word the status and the search answer carry: `mismatch` when `EMBED_UPSTREAM_MISMATCH`
would be logged, else `unpinned` when `EMBED_UNPINNED` would be, else `pinned`. It is computed at start and again after
`adopt_model` (which sets recorded to configured and so clears a mismatch). It is not computed for a local job or when
the embed job is not configured.

**A mismatch the probe clears.** When the index holds vectors of another model or width (the models file changed the
model or `dimensions`, or a switch from the local embedder to a cloud job), the start logs `EMBED_UPSTREAM_MISMATCH`,
and seconds later the probe's first answer adopts the new model: `adopt_model` empties the vectors and records the
configured upstream, and the check reads `pinned` (or `unpinned`) from then on. That line needs no reindex; the filler
embeds everything again on its own, as it does today on such a change. `docs/deployment.md` says so beside Part 5's step.

The server relays both lines in its own log: `routing` joins `searchCodes`; `configured_upstream` and `index_upstream`
take the form `upstream` has today (`[A-Za-z0-9_]{1,32}` or `-`); `index_vectors` joins `searchCounters`. A line with an
unknown key is dropped whole by `searchFields`, so the relay changes in the same build.

### Part 4 · What the status and the agents see

1. **The child's status.** `GET /v1/status`'s `vectors`, for a cloud embed job only, gains `upstream` (configured),
   `index_upstream` (recorded, `unknown` when absent) and `upstream_check` (`pinned`, `unpinned` or `mismatch`). The
   server's `statusBody` decoder ignores them, as it ignores keys it does not read.
2. **The search answer.** The child's `engines` (`rank.py`) gains `vectorsUpstream`: the upstream check, present only
   for a cloud embed job; absent for a local job or no embed job. The server's `Engines` schema (`Search.ts`) gains it
   as an optional literal of the three words, so the MCP tools `search` and `answer` (which share `Engines`) and
   `POST /notes/search` carry it in `engines`. The `engines` description of the `search` tool (`McpSearch.ts`) says, in
   one sentence: `vectorsUpstream` says whether meaning search uses one fixed upstream (`pinned`), lets the provider
   choose one per call so the same query can rank differently (`unpinned`), or uses another upstream than the one that
   built the index (`mismatch`), which the operator fixes by reindexing; the results answer either way.
3. **The query's log line.** `QUERY_ANSWERED` gains `vectors_upstream` (the same word, or `-` for a local or absent
   job); the server relays it as a code.
4. The web page shows nothing new (the freeze; the page's `engines` decoder ignores the key).

### Part 5 · Reindexing is the operator's step

Nothing in the child or the server reindexes because of the upstream. To rebuild the vectors under the pinned upstream
the operator, with the server stopped, deletes the index's database and starts the server again:

```sh
# the server stopped
rm -f "<DATA_DIR>/search/index.sqlite3" "<DATA_DIR>/search/index.sqlite3-wal" "<DATA_DIR>/search/index.sqlite3-shm"
# start the server; the module rebuilds the index from the pipeline's notes and the Lake
```

This is the step `docs/development.md` already describes for the whole folder (the index is derived; deleting it while
the server is stopped rebuilds it). Deleting only the database keeps `answer_spend.sqlite3`, the answer's spend ledger of
the day, beside it. The new index has no vector at start, so Part 2's step 1 records the pinned upstream, and the filler
embeds every unit and card again. Until `index.complete` is true, results may miss notes, as after any rebuild.
No new command is added (the freeze). `docs/deployment.md`, "The search module", gains a short paragraph: what the two
lines and `vectorsUpstream` mean, this step, and its cost.

**What it costs.** Only the embedding is paid; cutting and the word index are local. Per 1,000 passages on DeepInfra at
USD 0.01 per million input tokens:

- **Measured: USD 0.0064.** The fill of T-143's model stand copy, pinned to DeepInfra (its server log, outside the
  repository, read in SPEC-120's reading 1): 69 embed calls, all answered by DeepInfra, 216,024 tokens, 1,104 documents
  for 336 units, USD 0.00216 at exactly USD 0.01 per million tokens. 0.00216 / 336 × 1,000 = USD 0.0064. (T-143's
  Evidence line "fill 0.0038" was a remainder of the copy's total, not the fill, and holds a search.)
- **What the figure counts.** Each unit is embedded as its context, its lead-in and its text (`store.pending_batch`),
  and each of its cards is a document of its own: on that stand, 3.3 documents and about 640 tokens a unit. The figure
  therefore scales with the length of the passages and the number of cards, and with the tokenizer, which counts
  Cyrillic and other scripts in more tokens a character than English. A workspace of longer passages costs more in
  proportion. No ceiling is claimed. The operator's own figure is the sum of `cost` on the fill's `PROVIDER_CALL
  job=embed purpose=fill` lines.

The operator counts the passages with `index.units` of the MCP `search` answer or of `POST /notes/search` (the child's
`GET /v1/status` is the server's, behind its token); AC-7 checks the charge of one real reindex against this figure.

### Part 6 · The local embedder

The customer's machine embeds with a local `sentence-transformers` model (BGE-M3 by `SEARCH_EMBEDDING_MODEL`, or a local
provider with `weights` in the models file). It is deterministic by nature and has no upstream. Nothing of Parts 2 to 4
applies to it: no line, no status field, no `vectorsUpstream`, no `embed_upstream` key (removed by `adopt_model`), and
its `model_id` and loading are unchanged. A local HTTP embed job (`locality = "local"`, an `embeddings` URL on loopback)
is `failed` `job_not_run` today and stays so; this change neither runs it nor changes its refusal. A cloud job whose
`base_url` is a forwarding proxy on loopback (the test stand's form) is a cloud job and is checked like any other.

### Example

The months stand before the fix: unpinned job, index made before this change. Start: `EMBED_UNPINNED routing=none`;
status `upstream_check: "unpinned"`, `index_upstream: "unknown"`. The stand's models file is pinned to DeepInfra and the
server restarted: `EMBED_UPSTREAM_MISMATCH configured_upstream=deepinfra index_upstream=unknown index_vectors=<held>`;
search answers with `engines.vectorsUpstream: "mismatch"`. The operator runs Part 5's step: no `EMBED_*` line,
`meta.embed_upstream` is `deepinfra`, and every search says `vectorsUpstream: "pinned"`.

## Acceptance criteria

The tests use invented text and keys, the stub provider on loopback (`tests/stub.py`) and invented indexes; none calls a
real provider. AC-7 and AC-8 spend real money within the cap of Part "Spend".

### AC-1 · An unpinned embed job logs it and keeps serving

**Verified by:** a test in `apps/search` per form: no `request`; `order` of two entries with `allow_fallbacks = false`;
`order` of one entry with `allow_fallbacks = true`; and with it absent. Each starts the service over an empty invented
index with a cloud embed job on the stub, indexes two invented notes and runs one search.
**Passes when:** exactly one `EMBED_UNPINNED` line per start with `routing` `none`, `several_upstreams`,
`fallbacks_allowed`, `fallbacks_allowed`; no `EMBED_UPSTREAM_MISMATCH`; the status's `vectors.upstream_check` is
`unpinned` and `vectors.upstream` is `unpinned`; `meta.embed_upstream` is `unpinned`; the search answers with
`engines.vectors` `used` and `engines.vectorsUpstream` `unpinned`.
**Trace:** `EMBED_UNPINNED`, `SERVICE_READY`, `QUERY_ANSWERED vectors_upstream=unpinned`.

### AC-2 · A pinned job over an empty index is silent and records its upstream before any vector

**Verified by:** a test starting the service over an empty invented index with `provider = { order = ["DeepInfra"],
allow_fallbacks = false }`, indexing two notes, searching once; the index read back with `sqlite3` read-only. A second
test pins `deepinfra/us`.
**Passes when:** no `EMBED_*` line; `meta.embed_upstream` is `deepinfra` (`deepinfra_us` in the second test) and was
set before the first row of `vectors` (the test holds the stub's first embed reply and reads `meta` meanwhile); status
`upstream_check` `pinned`; `engines.vectorsUpstream` `pinned`; the stub received `provider` exactly as configured on the
probe, every batch and the query; a query's hedge (stub delays the first reply past the hedge time) sends the same body
as its first request.
**Trace:** `SERVICE_READY`, `PROVIDER_CALL job=embed`, `QUERY_ANSWERED vectors_upstream=pinned`.

### AC-3 · A pinned job over an index from another upstream, or of unknown upstream, logs the mismatch and keeps serving

**Verified by:** tests over invented indexes that hold vectors of the job's `model_id` and width: (a) `embed_upstream`
`nebius`, job pinned to DeepInfra; (b) no `embed_upstream` key, job pinned to DeepInfra; (c) `embed_upstream`
`deepinfra`, job unpinned; (d) no key, job unpinned. Each starts, searches once, and the index is read back.
**Passes when:** (a) one `EMBED_UPSTREAM_MISMATCH` with `configured_upstream=deepinfra`, `index_upstream=nebius`,
`index_vectors` equal to the rows of `vectors`; (b) the same with `index_upstream=unknown`; (c) both lines, the mismatch
with `configured_upstream=unpinned`, `index_upstream=deepinfra`; (d) `EMBED_UNPINNED` alone. In every case no new note is
indexed, so the filler sends nothing and the stored `embed_upstream` is unchanged (absent stays absent; with a fill,
Amendment 1's step 3 applies, AC-10), no vector is deleted, the search answers with `engines.vectors`
`used`, and `vectorsUpstream` and `upstream_check` are `mismatch` in (a) to (c), `unpinned` in (d).
**Trace:** `EMBED_UPSTREAM_MISMATCH`, `EMBED_UNPINNED`, `QUERY_ANSWERED vectors_upstream=mismatch`.

### AC-4 · Emptying the vectors for a new model or width records the configured upstream

**Verified by:** a test over an invented index with `embed_upstream` `nebius` and vectors of another width; the job is
pinned to DeepInfra, so its first answer adopts the new width.
**Passes when:** at start `EMBED_UPSTREAM_MISMATCH` is logged; after the adoption the `vectors` table was emptied and
`embed_upstream` is `deepinfra` in the same transaction; the status's `upstream_check` and the next search's
`vectorsUpstream` are `pinned`.
**Trace:** `EMBED_UPSTREAM_MISMATCH`, `MODEL_READY`, `QUERY_ANSWERED vectors_upstream=pinned`.

### AC-5 · The local embedder is untouched

**Verified by:** the existing tests of the local `sentence-transformers` job and of a local HTTP embed job, unchanged,
and one new test: a local job over an index whose `embed_upstream` is `deepinfra` and whose `model_id` is another. The
new test runs in every run of the suite, with no weights: it puts fake `sentence_transformers` and `torch` modules in
`sys.modules` (`VectorEngine._run` imports both inside the function), whose model encodes invented text to fixed
vectors, and a weights folder of invented `config.json`, `modules.json` and one small weight file for `model_identity`.
**Passes when:** the existing tests pass unchanged; the new test logs no `EMBED_*` line; the status's `vectors` has none
of `upstream`, `index_upstream`, `upstream_check`; the search's `engines` has no `vectorsUpstream`; after adoption the
`embed_upstream` key is absent; a local HTTP embed job is still `failed` `job_not_run`.
**Trace:** `MODEL_READY` (local), `QUERY_ANSWERED vectors_upstream=-`.

### AC-6 · The server relays the lines and agents see the field

**Verified by:** `Search.test.ts`: the two lines and `QUERY_ANSWERED` with the new keys, through `searchFields`;
`McpSearch.test.ts` and `McpAnswer.test.ts`: a child answer with `engines.vectorsUpstream` decoded strictly
(`onExcessProperty: "error"`) and returned in `structuredContent`; `tools/list`'s output schema of `search` names
`vectorsUpstream` with its three values and the description of Part 4. `docs/models.example.toml` passes the pipeline's
example test and its `[jobs.embed]` resolves through `embed_job` to `request.provider` `{order: ["DeepInfra"],
allow_fallbacks: false}` (a case in `test_model_config_contract.py`). `pnpm check`, `pnpm test`, and
`uv run --locked pytest` in `apps/search` and `apps/mdfy-pipeline`.
**Passes when:** no relayed line is dropped and each field keeps its value; a child answer without `vectorsUpstream`
still decodes; all four suites exit 0.
**Trace:** the server's relayed `EMBED_UNPINNED` and `EMBED_UPSTREAM_MISMATCH` lines, function `Search`.

### AC-7 · On the months stand, pinned and reindexed, M20's table is a candidate in at least 9 of 10 searches of one query

**Verified by:** the Verifier on the months stand (outside the repository) with the built change:
1. Start with the stand's unpinned models file and its existing index; read the log, one MCP `search`, and the index's
   `meta` with `sqlite3` read-only.
2. Pin the stand's embed job to DeepInfra as `docs/models.example.toml` now does; restart; read the log; one MCP
   `search`.
3. Reindex by Part 5's step exactly as `docs/deployment.md` writes it; wait for `index.complete`; read `meta` and the
   charge of the fill.
4. Ask M20's question 10 times through the MCP `search` tool, as T-143's Verifier asked it, and read each search's
   rerank candidates as T-143's Verifier read them.
5. In a real browser, ask M20's question once on the search page.
**Passes when:** (1) `EMBED_UNPINNED routing=none`, the search's `vectorsUpstream` `unpinned`, no `embed_upstream` key
in `meta`; (2) `EMBED_UPSTREAM_MISMATCH configured_upstream=deepinfra index_upstream=unknown`, the search answers with
`vectorsUpstream` `mismatch`; (3) after the restart no `EMBED_*` line, `meta.embed_upstream` is `deepinfra`, every
`PROVIDER_CALL job=embed` of the fill with `status=200` has `upstream=DeepInfra` (an abandoned hedge or a failed call
logs `upstream=-` and is not counted), and the fill's charge per 1,000 units is within a factor of 2 of Part 5's
measured USD 0.0064 (USD 0.0032 to 0.0128); (4) M20's table is a rerank candidate in at least 9 of the 10 searches;
every search says `engines.vectors` `used` and `vectorsUpstream` `pinned`; every `PROVIDER_CALL job=embed
purpose=query` with `status=200` has `upstream=DeepInfra`; (5) the page shows passages and its console has no error.
**Reported, with no pass line:** the number of distinct `rerank_digest` values among the 10 searches, and each search's
`embed_ms` (from `QUERY_ANSWERED`) with their median and range.
**Trace:** `EMBED_UNPINNED`, `EMBED_UPSTREAM_MISMATCH`, `VECTORS_FILLED`, `PROVIDER_CALL ... upstream=DeepInfra`,
`QUERY_ANSWERED vectors_upstream=pinned rerank_digest=...`.

### AC-8 · DeepInfra serves the model at 1,024 dimensions at the listed price

**Verified by:** five `POST /embeddings` calls of one invented text through OpenRouter with
`provider = { order = ["DeepInfra"], allow_fallbacks = false }` and `dimensions = 1024` (the Verifier's own script, the
stand's key; or the child's probe and log).
**Passes when:** each answer's `provider` is `DeepInfra`; each vector has 1,024 values; each call's `usage.cost`
equals its `usage.prompt_tokens` times USD 0.01 per million, within rounding.
**Reported, with no pass line:** the number of distinct vectors among the five (by byte hash) and, when there are two or
more, their cosine, as AC-7 reports its digests.
**Trace:** the script's own record, outside the repository.

### Spend

Real charges only, read from each answer's `usage.cost` and the provider's activity: at most **USD 0.30** for AC-7 and
AC-8 together. Expected: the months stand's reindex at T-128's 216 units is about USD 0.0014 (Part 5's USD 0.0064 per
1,000); T-143's searches cost about
USD 0.0018 each, so AC-7's 12 searches about USD 0.02; AC-8 under USD 0.0001. The Verifier stops between steps if the
total nears USD 0.30.

## Scope of change

- **Changes:**
  - `apps/search/src/kos_search/`: `jobs.py` (the pin rule and the upstream word, beside `rotated_routing`),
    `embed.py` (Part 2's writes, the check, `status`, and Amendment 1's write before the filler's store), `store.py` (`adopt_model` takes the upstream word; no table,
    column or version change), `cli.py` (the start check before the filler and `SERVICE_READY`), `rank.py`
    (`engines.vectorsUpstream`, `vectors_upstream` in `QUERY_ANSWERED`).
  - `apps/server/src/Search.ts` (`Engines`, `searchFields`' sets), `McpSearch.ts` (the `engines` description).
  - Tests in `apps/search/tests`, `apps/server/src` (`Search.test.ts`, `McpSearch.test.ts`, `McpAnswer.test.ts`) and one
    case in `apps/search/tests/test_model_config_contract.py`.
  - Amendment 1: `jobs.py` (the router rule, the reserved words), `embed.py` (above, and the status's `upstream`), tests
    in `apps/search/tests/test_embed_upstream.py`. Docs: `docs/deployment.md` ("One upstream for meaning": a direct
    provider needs no pin; an index filled under two upstreams reads as a mismatch under any pin until the reindex),
    `apps/search/docs/child-interface.md` (the router rule, the index's `unpinned`, the mixed-index write,
    `reserved_name`, a direct provider's `upstream`) and `apps/search/AGENTS.md` (the same, in brief). `store.py` gains nothing more: the write is a plain `Index.set_meta`.
  - Docs: `docs/models.example.toml`, `docs/install.md`, `docs/deployment.md` ("The search module"), `docs/mcp-schema.md`
    (`engines`), `apps/search/docs/child-interface.md` (status, `engines`, the two lines), `apps/search/AGENTS.md`
    (events list, `meta.embed_upstream`).
- **Untouched:** `model_config.py` and its validation (the pin is a request table it accepts today); the egress rules and
  consent; the rerank and answer jobs; the graph; the index's tables, `INDEX_VERSION` and `CUT_VERSION`; `model_id`'s
  form; the hedge rule (`rotated_routing`); the web app's code; lock files.
- **Keeps working:** an unpinned job embeds and answers exactly as today; an index made before this change is served
  without any rebuild; `adopt_model` still empties the vectors on a new model or width; the local embedder and its
  offline flags; a forwarding proxy on loopback; T-143's ranking tests.

## Known limits

- **A pinned upstream's outage turns meaning search off.** With `allow_fallbacks = false`, OpenRouter fails the calls;
  the embed job goes `unavailable`, words and exact terms answer, and the filler waits. This is the trade the product
  session chose: one upstream's vectors over an answer from another upstream.
- **Pinning gives up DEC-065's hedge to another upstream.** DEC-065 hedged a slow query embedding to another upstream;
  pinned, the hedge goes to the same one, so a slow spell of that upstream is not escaped. Its latency varies by day (a
  1.1 s median on one morning, 5.9 s on the evening before; "Why"). No pass line holds it; AC-7 reports `embed_ms`.
- **Pinning narrows the variance, but does not remove it.** One upstream can still give two vectors for one text, and so
  two candidate sets for the same query (DeepInfra on 2026-12-16: two vectors, two `rerank_digest` values, M20's table a
  candidate under both). "The same query gives the same candidates" holds as "the same candidates within the pinned
  upstream's own variance". AC-7 keeps the request's line, M20's table a candidate in at least 9 of 10 searches, and
  reports the number of distinct `rerank_digest` values as a figure only.
- **The index records the configured upstream, not the one that answered.** With `allow_fallbacks = false` OpenRouter
  answers only from the pinned upstream or fails; each call's real upstream stays in `PROVIDER_CALL`'s `upstream`.
- **An index of unknown upstream reads as a mismatch once pinned.** Every index built before this change holds vectors
  of mixed upstreams, so pinning it logs the mismatch until the operator reindexes. That is intended: it is the case
  this specification exists for.
- **A forwarding proxy is read as a router** (Amendment 1). The child sees only the proxy's loopback address, not the
  provider it forwards to, so a proxy to a provider that serves the model itself logs `EMBED_UNPINNED routing=none`
  unless its job is pinned. A direct cloud provider is not affected. No shipped file has such a proxy.
- **A local index can keep a stale `embed_upstream` key** (Amendment 1). After an index rebuild, one start of a cloud
  job whose probe never answered, and a return to the same local model, the key stays: no adoption ran to remove it.
  The local job never reads it, so nothing is shown wrong; only AC-5's "a local job's index has no key" does not hold.
- **Two spellings of one upstream are two words.** `deepinfra` and `deepinfra/us` differ, so switching between them
  reads as a mismatch.
- **The web page does not show the check.** Only agents, the status and the log do.
- **The reranker is not pinned here.** The install's rerank job also allows two upstreams and rotates its hedge; this
  specification does not measure or change it.

## Amendment 1 · A mixed index never reads as pinned, and a direct provider is not unpinned (2026-12-16, ready)

Status: ready, after a Verifier's reading and its recheck on 2026-12-16. Asked by the coordinator after the two code reviews of T-157's build (the Opus
review's should-fix 1 to 3 and its nits). A fix within the freeze: no new function, two gaps the specification allowed,
each of which breaks the request.

**1. A mixed index never reads as pinned.** Today an index built pinned to DeepInfra (`embed_upstream=deepinfra`) can be
filled for a while unpinned, or pinned to Nebius: each start warns, but the key stays `deepinfra`, so pinning DeepInfra
again makes every start silent and every search `pinned` over vectors from two upstreams. Rule (Part 2, step 3): before
the cloud filler sends its first batch while the configured upstream word differs from `embed_upstream` (absent
included), the child sets `embed_upstream` to `unpinned` ("not one upstream") unless it already is, and computes the
upstream check again. The write is a plain `Index.set_meta` in `embed.py`, so a batch that fails, or a child that dies
before storing, leaves the index marked mixed, never falsely pinned. No new event: the next start's
`EMBED_UPSTREAM_MISMATCH` (`index_upstream=unpinned`) and the status say it. Probes and queries store nothing and write
nothing.

**2. A cloud embed job that does not go through a router is held to its provider.** The pin rule (Terms, Part 3) applies
only to a **router**: a cloud embed job whose `base_url` host is `openrouter.ai`, `127.0.0.1` or `::1` (the loader's
`LOOPBACK`; `localhost` is not in it and is an ordinary cloud host). The loader makes a cloud provider on those two
addresses a forwarding proxy (it must name `forwards_to`), and the child cannot see where it forwards, so it is read as a
router ("Known limits"). Every other cloud embed job (an
`https` provider that serves the model itself) is held to one upstream: its upstream word is the models file's provider
name under the same rule as an `order` entry (lower-cased, other characters `_`, at most 32), it never logs
`EMBED_UNPINNED`, its check is `pinned` unless a mismatch, and the mismatch is checked as for any job. Its `request.provider`, if
any, is still sent as given and is not read. A change between a router and a direct provider changes `model_id`
(`cloud:<provider>:<host>:<model>`), so the first answer empties the vectors and records the new word (`adopt_model`);
the one start before it logs a mismatch that Part 3's "A mismatch the probe clears" describes, which needs no reindex.

**3. Reserved words.** `unpinned` and `unknown` are never an upstream word. A pinned `order` entry, or a direct
provider's name, that would give either word makes the job unpinned, with `EMBED_UNPINNED routing=reserved_name` and the
word `unpinned`.

**Implementer notes** (not criteria): a direct provider's status `upstream` comes from the job's upstream word (its
provider's name), not from `upstream_word(routing)` as `VectorEngine.status` computes it today (AC-11 (a) asserts it);
derive the mismatch line from the computed check, so the rule is written once
(`embed.py`, the two copies in `check_upstream` and `_set_check`), and drop the redundant `held >= 1` there (with no
vector the key was just set to the configured word); either make `adopt_lock` in `check_upstream` a real guard or replace
it by a comment that the check is safe because `serve` runs it before `VectorEngine.start()`; in
`apps/search/docs/child-interface.md` move the SPEC-120 bullet out of the list introduced as "one of two events".

### AC-9 · The status names the index's upstream as read

**Verified by:** the tests of AC-3 (b) and AC-4, each asserting the status's `vectors.index_upstream` as well.
**Passes when:** in AC-3 (b) it is `unknown`; in AC-4 it is `nebius` before the probe's adoption and `deepinfra` after
it, with `upstream_check` `pinned` after it. The mutant that reports `index_upstream` as absent for `unknown` fails.
**Trace:** `EMBED_UPSTREAM_MISMATCH index_upstream=unknown` (AC-3 b), `EMBED_UPSTREAM_MISMATCH index_upstream=nebius` then
`MODEL_READY` (AC-4).

### AC-10 · A fill under another upstream marks the index mixed, and a later pin logs the mismatch

**Verified by:** tests in `apps/search` over an invented index with vectors of the job's `model_id` and width and
`embed_upstream` `deepinfra`, on the stub: (a) start unpinned, index one new invented note so the filler stores its
vectors, stop; start again pinned to DeepInfra and search once. (b) The same with the first start pinned to Nebius.
(c) Control: both starts pinned to DeepInfra. The index is read back read-only after each start.
**Passes when:** (a) and (b): after the fill `embed_upstream` is `unpinned`, and it was already `unpinned` while the filler's
first batch was in flight, before any new row of `vectors` (the test holds the stub's fill reply and reads `meta`
meanwhile); the status's
`index_upstream` reads `unpinned` within that first start; the second start logs `EMBED_UPSTREAM_MISMATCH
configured_upstream=deepinfra index_upstream=unpinned` and the search says `vectorsUpstream` `mismatch`. (c): the key
stays `deepinfra`, no `EMBED_*` line at either start, the search says `pinned`. No vector is deleted in any case.
**Trace:** `EMBED_UNPINNED` or `EMBED_UPSTREAM_MISMATCH` at the first start, `VECTORS_FILLED`, then
`EMBED_UPSTREAM_MISMATCH ... index_upstream=unpinned`.

### AC-11 · A direct cloud provider is silent and records its name; reserved names read as unpinned

**Verified by:** tests in `apps/search` with a cloud embed job on an `https` host that is not a router and is never
reached (an invented `.invalid` host; the start check needs no answer), provider named `direct_embed`: (a) over an empty
index; (b) over an index with vectors of that job's `model_id` and `embed_upstream` `nebius`; (c) a direct provider named
`unknown`, one named `unpinned`, and a router job pinned to `order = ["Unpinned"]`; (d) the AC-1 test of a loopback cloud job without a
`provider` table, unchanged.
**Passes when:** (a) no `EMBED_*` line, `embed_upstream` is `direct_embed`, the status's `upstream` is `direct_embed` and
`upstream_check` `pinned`, a search says `vectorsUpstream` `pinned`; (b) one `EMBED_UPSTREAM_MISMATCH
configured_upstream=direct_embed index_upstream=nebius`, no `EMBED_UNPINNED`; (c) each logs `EMBED_UNPINNED
routing=reserved_name`, its word is `unpinned`, and an index with no vector records `unpinned`; (d) still logs
`EMBED_UNPINNED routing=none`.
**Trace:** `EMBED_UPSTREAM_MISMATCH` (b), `EMBED_UNPINNED routing=reserved_name` (c), `EMBED_UNPINNED routing=none` (d).

## Open questions

- [non-blocking] Whether DeepInfra honours `dimensions = 1024` is settled by reading 1 from the saved runs (Part 1);
  AC-8 stays as the live confirmation.
- [non-blocking] AC-7 (4) reads the candidates as T-143's Verifier did, outside the repository; the Verifier states the
  method in the task's Evidence.

## Verifier readings

- Read 2026-12-16 by a Verifier (Opus), reading 1, before any code: 3 blocking findings, 8 non-blocking. Not ready.
  The claims about the code hold: the loader accepts `provider = { order, allow_fallbacks }` for `embed` unchanged
  (`_request_param_ok`; order names never empty, so the upstream word is never empty and fits the relay's `upstream`
  form); `PROVIDER_CALL` carries `upstream`; `meta` holds `model_id` and `dims`; `adopt_model` empties the vectors only
  on a new `model_id` or width; `_empty` keeps only those two keys; `statusBody` and the web decoder ignore new keys; a
  line with an unknown key is dropped whole (`decodePipelineTrace`); a local HTTP embed job is `failed` `job_not_run`
  (`parse_job`); an `order` of one makes the hedge send the same body (`rotated_routing`). No shipped-file change
  empties an install's vectors. Edge cases (no vectors, `unknown`, a config change between starts, the hedge) read one
  way. Evidence outside the repository: the T-143 model copy's server log and `checks/t143/embed/`.
  1. [blocking] The measured cost is not the fill's. The copy's log sums the embed fill at USD 0.00216 (69 calls, all
     DeepInfra, 216,024 tokens, 1,104 documents for 336 units, USD 0.01 per million exactly); T-143's "fill 0.0038" is
     the copy's 0.0314 less "12 searches 0.0276", but the log has 13 searches costing 0.0292. Measured: USD 0.0064 per
     1,000 passages, about 640 tokens a unit with its cards. The bound is not a bound: the embedded text is a unit's
     context, lead-in and text (`pending_batch`), each unit's cards are more documents, and a byte-level tokenizer can
     exceed one token a character. Correct Part 5, AC-7 (3)'s band and the Spend's reindex figure.
  2. [blocking] Pinning DeepInfra reverses DEC-065's reason for two embed upstreams (the hedge to another upstream
     closes the tail; DeepInfra was the slow one), and the spec never says what it costs in time. Pinned on 2026-12-15
     (the copy's log): 13 query embeddings, median 5.9 s (4.4 to 8.3 s), 10 of 13 past the 5.0 s hedge, each hedge a
     second request to the same upstream; the probe 9.3 s. State it in "Why" and "Known limits" with DEC-065's reason,
     have AC-7 (4) require `vectors` `used` in each search and report `embed_ms`, and get the product session's word that
     the slower search is the accepted price (recommended: keep DeepInfra, the only upstream with one vector).
  3. [blocking] AC-7 (3) and (4) fail by construction: an abandoned hedge and a failed call log `upstream=-` (10 of the
     copy's 23 query lines). Read "every `PROVIDER_CALL job=embed` with `status=200` has `upstream=DeepInfra`".
  4. [non-blocking] Part 5: the operator cannot call the child's `GET /v1/status` (its token is the server's); name
     `index.units` of the MCP `search` answer or `POST /notes/search`.
  5. [non-blocking] AC-5's new test needs a loaded local model, and the suite only has `test_model.py`, skipped
     without weights. Say it fakes `sentence_transformers` and `torch` in `sys.modules` (`VectorEngine._run` imports
     both inside), or it proves nothing.
  6. [non-blocking] A start over vectors of another model or width (AC-4's case, a switch from local to cloud) logs a
     mismatch the probe clears seconds later. Say so in Part 3, so an operator does not reindex for it.
  7. [non-blocking] AC-7 (4)'s "at most 2 distinct `rerank_digest`" is beyond the request's line (9 of 10); report it,
     or say it is an added condition.
  8. [non-blocking] Wording: the validator normalises each vector before it is stored (not "unchanged"); the saved
     pinned runs (`rk-*.out`) are 6 searches each with 1, 3 and 6 distinct vectors, not 5 with 1, 2 and 4 (cite the run
     meant); `_empty` drops `embed_upstream` (not "may"); the install's file has no `dimensions`, so its vectors are
     4,096 wide, which DeepInfra serves (the copy's `MODEL_READY dims=4096`); the log's `upstream` removes characters
     the upstream word replaces with `_` (`deepinfraus`, `deepinfra_us`), and nothing compares them.
  - The Architect's two open questions, settled without a call: DeepInfra honours `dimensions = 1024` (the unpinned
    call it answered in `out1.txt` has shape 1,024 and the same bytes, `562512e7`, as all six pinned DeepInfra searches;
    the child refuses any other width there). OpenRouter names it `DeepInfra`: every answered embed call of the pinned
    copy (83) logs `upstream=DeepInfra`, and the public endpoints list names the provider `DeepInfra` (four endpoints,
    prices as Part 1 says). AC-8 stays as the live confirmation. Spend: none. `gm.py check`: 1 error, T-157 naming this
    draft.
- Read 2 on 2026-12-16 by the same Verifier (Opus), only the changed text: 1 blocking finding, 3 non-blocking. Not
  ready.
  - Reading 1 is resolved as meant:
    - 1: Part 5's measured USD 0.0064 (0.00216 / 336 × 1,000), 3.3 documents and about 640 tokens a unit, no ceiling
      claimed; AC-7 (3) reads 0.0032 to 0.0128; the Spend says 0.0014;
    - 2: replaced, as the coordinator decided, by the two measurements: the latency is a known limit with DEC-065's
      reason, and AC-7 requires `vectors` `used` and reports `embed_ms`;
    - 3: both upstream conditions count only `status=200`;
    - 4 to 8: applied.
  - The new figures match the reading's notes: the latencies (1,081, 2,167, 2,741 ms; 5.9 s and 10 of 13); the vector
    counts (2 in 16 at cosine 0.998, 3 at 0.99996 or closer, Nebius 4 to 8); and the margins (+0.022 and +0.086 at
    place 18, PrimeIntellect's 20th at +0.0045, Nebius missing 4 of 6).
  - AC-1 to AC-7 are still testable.
  1. [blocking] AC-8 promises more than the qualifier and fails by construction. Its title says "deterministically",
     and it passes only when five calls are byte-identical. On 2026-12-16 DeepInfra split 16 calls between two vectors,
     7 and 9, so five identical calls come out about once in 14 tries. Keep the width, the provider name and the price
     as the pass line. Report the number of distinct vectors, and their cosine when there are two or more, as a figure,
     as AC-7 does for its digests. Drop "deterministically" from the title.
  2. [non-blocking] Part 1 item 1: the example's comment "one upstream makes the query and the index the same" can read
     as the same vectors. Write "come from the same upstream".
  3. [non-blocking] T-157's file name can stay. It is an identifier that this spec, STATE and DEC-065 link to, and the
     title and Goal carry the qualifier. Renaming it would break those links and buy nothing.
  4. [non-blocking] AC-7's "Passes when" breaks its line inside item (2); join it.
  - Checked again on 2026-12-16 by the same Verifier, only the corrected lines: the blocking point is resolved. AC-8's
    title drops "deterministically", and it passes on the provider, the 1,024 width and the price, with distinct vectors and
    their cosine reported only. Notes 2 and 4 are applied; note 3 needs no change. 1 blocking and 2 non-blocking findings
    corrected. Status set to `ready`.
- Read Amendment 1 on 2026-12-16 by a Verifier (Opus), against the uncommitted build in `apps/search/src/kos_search/`
  (`jobs.py`, `embed.py`, `store.py`, `cli.py`, `rank.py`), the loader and the Opus review of T-157: 2 blocking findings,
  5 non-blocking. The amendment is not ready.
  - What holds:
    - The router rule can be decided from the child's own `Job` (`base_url`, `Job.host`).
    - The mixed-index write has one place to go. The only writers of `vectors` are the cloud filler (`embed.py`
      `_fill_cloud_batches`) and the local filler; probes and queries store nothing.
    - A change between a router and a direct provider always changes `model_id`. It is `cloud:<provider>:<host>:<model>`,
      a router's host is `openrouter.ai` or loopback, and a direct provider's is neither, so `adopt_model` empties the
      vectors at the first answer.
    - AC-9 kills the surviving mutant (AC-3 (b) asserts `index_upstream` `unknown`). The Implementer notes make the other
      two surviving mutants moot: the lock that does no work and the redundant `held >= 1` guard.
    - Nothing is added beyond the fix: one more `routing` code, a code the relay already accepts.
  1. [blocking] The router's loopback hosts include `localhost`, but the loader's loopback is only `127.0.0.1` and
     `::1` (`model_config.py` `LOOPBACK`). A cloud provider at `https://localhost:…` is not forced to name `forwards_to`,
     and the child accepts it (`parse_job`: `https` on any host). So the amendment's own reason for reading loopback as
     a router does not hold for `localhost`. Read a router as `openrouter.ai`, `127.0.0.1` or `::1`, the loader's set.
  2. [blocking] AC-11 (c) cannot be built as written. The loader refuses the provider name `Unknown`
     (`provider_name_invalid`, form `[a-z][a-z0-9_]{0,29}`). Use `unknown` (and `unpinned`); `order = ["Unpinned"]` is
     valid as it is.
  3. [non-blocking] AC-10 holds the stub's fill reply and reads `meta` meanwhile. That needs the write before the
     filler sends its first batch, not only before `store_vectors`. Say "before the filler sends the first batch while
     the configured word differs". A batch that then fails leaves the index marked mixed with no new vector, which is
     the safe direction.
  4. [non-blocking] "the two words are never compared over the same vectors": they are compared once, at the start
     before the probe adopts. That is Part 3's "A mismatch the probe clears". Name that paragraph instead.
  5. [non-blocking] Amend the text that says otherwise:
     - Part 2 step 3's "Never otherwise";
     - Part 3's list of `routing` codes (add `reserved_name`);
     - AC-3's "the stored `embed_upstream` is unchanged", which holds only when no new vector is stored.
     Also list the documents to update: `child-interface.md` and `deployment.md` (the mixed index, a direct provider).
  6. [non-blocking] The review's stale-key nit is left open. A local index can keep `embed_upstream` after an
     `INDEX_VERSION` bump followed by one start of a cloud job. Either clear the key at a local job's start (one
     `set_meta`) or add it to the known limits, since AC-5 says a local job has no key.
  7. [non-blocking] The pinned direct provider's status `upstream` must come from the job, not from
     `upstream_word(routing)` as `VectorEngine.status` computes it today. One line in the Implementer notes.
  - Checked again on 2026-12-16 by the same Verifier, only the corrected lines. Both blocking points are resolved:
    - routers are `openrouter.ai`, `127.0.0.1` and `::1`;
    - AC-11 (c) uses `unknown` and `unpinned`.
    The 5 notes are applied:
    - the write comes before the first batch is sent, and AC-10 reads `meta` while that batch is in flight;
    - the pointer to "A mismatch the probe clears" is in;
    - Part 2 step 4, Part 3's `reserved_name` and AC-3 are amended, and Scope names the documents;
    - the stale local key is a known limit;
    - the Implementer note on a direct provider's `upstream` is in, and AC-11 (a) asserts it.
    2 blocking and 5 non-blocking findings corrected. The amendment is `ready`.
