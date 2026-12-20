# Reconcile an offline capture

From the repository root, with Python 3.10 or later, run

```sh
python3 -B apps/diagnostics/reconcile.py --workspace demo --capture rehearsal < capture.jsonl
python3 -B apps/diagnostics/reconcile.py --workspace demo --capture rehearsal --operation 11111111111111111111111111111111 < capture.jsonl
python3 -B -m unittest discover -s apps/diagnostics
```

Input is UTF-8 JSON Lines with a final newline. No product connection, history,
temporary files or model access. One outer scope per row. The workspace is a
server slug and the capture is an operator-assigned opaque label unique to
one build and run (1–96 ASCII letters, digits, dot, underscore or hyphen).
Use fresh, invented identities for rehearsals. For example, an HTTP caller
received a refusal before graph admission.

```jsonl
{"workspace":"demo","capture":"rehearsal","kind":"inventory","build":"abcdef0","operations":["11111111111111111111111111111111"],"empty":false}
{"workspace":"demo","capture":"rehearsal","kind":"expect","event":{"operation_id":"11111111111111111111111111111111","block":"GRAPH_RUN_REQUEST_REFUSED","trigger":"manual","status":415}}
{"workspace":"demo","capture":"rehearsal","kind":"expect","event":{"operation_id":"11111111111111111111111111111111","block":"CLIENT","outcome":"refused"}}
{"workspace":"demo","capture":"rehearsal","kind":"event","event":{"workspace":"demo","operation_id":"11111111111111111111111111111111","block":"GRAPH_RUN_REQUEST_REFUSED","trigger":"manual","status":415}}
{"workspace":"demo","capture":"rehearsal","kind":"client","operation_id":"11111111111111111111111111111111","outcome":"refused"}
```

## Constructing a capture

1. Record one independent `inventory` from the calls, ticks, children and
   stored state the operator observed. Give `build` as 7–64 lowercase hex
   digits. `operations` enumerates every ID, including all linked IDs.
   A lost action must still appear here. Set `empty` true only if a separate
   observer witnessed no activity. The optional `internal` array lists the
   subset without a client (e.g. a timer, fill batch or child original read).
   Optional `links` is an array of pairs of distinct inventoried operation IDs,
   e.g. a submission and a graph command. Never infer an occurrence or link
   from equal bytes, timing or ordering. A focused read traverses these pairs
   and search, answer, original and choice links in either direction.
2. Create an `expect` row for each required event boundary from that inventory.
   Use action IDs from independent caller or child instrumentation, note and
   assertion summaries from independent storage and run observations, writer
   round and original ordinals from the isolated observer, final statement
   and passage counts from the client. Include every repeat. Never create the
   expectations by copying the server event stream. For each operation include
   at least one server boundary and, except for internal work, a CLIENT
   expectation. A CLIENT expectation alone cannot certify a server operation.
3. Wrap each matching server JSON object unmodified as `event` on a row of
   kind `event`. Its workspace must agree with the outer scope. Project by
   **block type** using the supported blocks in [vocabulary.py](vocabulary.py),
   independent of which action IDs or outcomes were expected. Keep every
   instance of those blocks including unexpected operations. Always include
   RELAY_DROPPED, RELAY_LINE_TOO_LONG, GRAPH_PROVIDER_GAP, SEARCH_TRACE_GAP
   and CITATION_GAP. Loss can name a launcher alone and invalidates the
   selected workspace capture even with a focus. Do not feed unrelated
   service logs, tool transcripts, private inventories or original content.
4. Record one `transport` row for each actual local send, with top-level
   `attempt_id`, `outcome`, and optional `operation_id` and numeric
   `http_status`. The transport adapter witnesses entry and completion
   independently using the attempt UUID available at send. Use the physical
   result after stream checks, e.g. `cut` with 200. A status alone cannot
   prove a complete body. Local cancellation and a late finish are separate
   observations. No transport receipt for an unsent refusal.
   Every search PROVIDER_FINISHED includes `body_complete`. A physical
   success requires a complete body and a 2xx status.
   Search can accept valid JSON even with an explicit generation limit
   (`length`, complete body) or a short HTTP body (`incomplete`, incomplete
   body). In either case expect a physical `cut` and require a matching
   transport receipt. To establish caller acceptance supply the independently
   observed `provider_outcome: "ok"` and `winner_id` on PROVIDER_CLOSED.
   The writer also needs a parsed round and the checker needs a completed
   verdict linked to that attempt. The report preserves both outcomes and
   counts these cases under `accepted_cut`.
5. Record one `client` row per client action with top-level `operation_id`
   and `outcome`. Client and transport outcomes are `ok`, `failed`,
   `refused`, `cancelled`, `timeout`, `cut`, or `unknown` (incomplete).
   Use the caller's own ID, e.g. X-Request-Id for a busy graph start.
   For an actual fragment, include `target` in the CLIENT expectation and
   in the client row. Use lowercase SHA-256 of the same canonical destination
   tuple from the independent original and the actual delivered or rendered
   result, respectively. For example use UTF-8 compact JSON
   `[version_sha256,"page",page,left,top,right,bottom,fragment_sha256]`
   with original-space coordinates, or the track and observed playback
   milliseconds for speech. Fix the coordinate system and rounding in advance.
   Also compare the server's coordinates and fragment hash as fields of the
   CITATION_RETURNED expectation. Never substitute that event for client
   arrival. A passage fallback has no original arrival to certify.

## Event keys and comparison

Use native lowercase IDs, 32 hex or hyphenated UUID including UUIDv7 for
operations, units and runs. New provider IDs use UUIDv4. In an expectation,
`event` contains `operation_id` (alias `operation`), `block`, the producer
key below and any independently observed facts to compare. In an observed
event the producer's required fields must also be present. Host envelope
metadata is ignored in comparisons. The exact field lists are defined by
`add(blocks, key, required, optional)` and `schema` in vocabulary.py.
An empty key means one row per operation and block.

| Boundary | Additional key or comparison |
|---|---|
| PROVIDER_REQUESTED, CLOSED | request_id and required provider_stage, checked against caller fields |
| PROVIDER_DISPATCHED, FINISHED, CANCELLED | request_id and attempt_id, with provider_stage. Expect the parent_attempt_id on each retry and hedge. Supply winner_id and dispatch_count on the logical close when witnessed |
| Pipeline starts and results | item_id, sha256, epoch, unit and step. Compare each distinct event number separately. Receipt uses item_id, epoch and event |
| Harness | Pipeline unit plus harness_attempt, or run_id, run, stage and pass. Native reservations add request_id and request. Repeated MODEL_REFUSED uses request_id and reason with multiplicity and one consistent projection |
| Graph | run_id and run for note summaries. Decisions add original_claim, assertion outcomes add batch and claim. Include the full assertion_sha256 where available. CLAIM_WITHHELD uses reason plus claim or from and bytes. The product_not_named variant precedes claim construction and uses reason plus from, with exact multiplicity for repeated checks at one location |
| Index | digest, note_sha256, epoch and publication_seq on INDEX_RESULT and NOTE_PUBLICATION |
| Retrieval and selection | fused_rank for QUERY_RANKED, rank for ANSWER_SELECTION, graph_ordinal for graph selections. Passage, fact and holder ordinals identify prepared inputs |
| Writer | writer_round for ANSWER_ROUND. Add request_id, attempt_id and candidate on each candidate, decision or verdict. Add check_step, quote_ordinal or ref_kind and ref_ordinal for details. A not_needed verdict uses check_ordinal zero without checker fields. An ignored quote omits passage, a miss uses zero and a match uses a positive passage |
| Citation | citation_id on issue. Read operation on request, decode, validation and terminal. Add citation_id and choice_index on choices, context_id on context issue, quotation on quote checks. Original reads use their own operation and preview_operation_id. Each preview blob open adds open_ordinal |

### Reconciling an answer

Include both writer rounds when a repair was attempted, even if the retry
failed. Include the provider events, ANSWER_ROUND, original candidates,
their removals or retained IDs, verdicts and ANSWER_CHECKED when reached.
The reader compares ANSWER_WRITTEN.statements with the candidate count
of the **last parsed** round and `kept` with that round's retained IDs in
original order. A failed repair leaves the first judgment in effect.
A skipped repair has no second round.

A `done` verdict must carry both `check_request_id` and `check_attempt_id`
for that round's winning checker call. Checker ordinals count only
checkable candidates. A failed check yields `unchecked` and a meaning
removal. A gate or cap refusal has a separate unsent provider close.
`no_time` produces no call. A deadline across concurrent sends can lack
a unique failing attempt. A single physical send still needs its ID.
When projecting a transport-only capture, omit the answer blocks together.

## Results and limits

Exit 0 means complete evidence for the declared boundaries. A failed action
can reconcile. A demonstrably different destination reports `wrong` and
can reconcile too. Exit 1 means incomplete evidence, including unknown
outcomes, receipt disagreement, missing inventory, a missing final newline
or an exhausted limit. Exit 2 means invalid selectors, schema, duplicate
JSON fields or malformed JSON. Input defects with no known scope and
resource limits apply to the entire stream. Missing actions that **every**
independent source omitted cannot be detected. This command checks evidence
coverage. It cannot determine the usefulness of removed text, prove
provider billing or authenticate the capture's author.

Stdout is one JSON report, stderr two JSON lifecycle events under a fresh
operation ID. Scope labels and composite keys are SHA-256 of their compact
JSON representations. A key is `[operation_id,block,...producer_key]`.
Each block reports observed, expected and matching multiplicities and
known outcome counts. The report also groups physical and logical outcomes by
provider stage and includes per-operation results. Gaps name their operation, block, key digest and
reason where available. No prompts, returned text, references or raw rows
are printed.

Limits per invocation are 32 MiB, 50,000 lines, 16 KiB per line including
newline, 500,000 outer and event fields and 256 selected operations. The
reader retains bounded typed records in memory for order-independent
matching. It stops reading at the first input limit and reports a gap.
Only the first 512 issue details are printed, with the remaining count in
`omitted`. Split large captures at independent operation groups, retaining
their links and witnesses. Reconcile Enrich tool streams separately with
the pipeline's existing tool trace reader.
