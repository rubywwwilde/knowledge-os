---
id: T-104
title: Index verified Harness fragments with source metadata in Search
status: done
roadmap: R-07
spec: SPEC-082
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Search indexes final semantic anchors from an accepted versioned note and returns precise byte
ranges for that note and its canonical Markdown. The pipeline can publish source positions for
the same version. The host carries them through its ordered change feed and projects them through
MCP. The owner requested a replay of the existing synthetic stress PDF and saved HTML fixtures.

## Acceptance criteria

- [x] AC-1 · Semantic source ranges through public MCP
- [x] AC-2 · Verified metadata and filters through public MCP
- [x] AC-3 · Publication recovery, compatibility and ordering
- [x] AC-4 · Controlled paired Search evaluation

## Evidence

- The four accepted, versioned PDF and HTML fixture notes passed the publication hook and
  authenticated pipeline snapshot read, then real Search HTTP intake for both chains. The
  independently opened index contained 34 semantic units. Their byte slices equal the published
  and frozen source bytes. The PDF candidate query for `67249` returned its semantic anchor and
  verified page 2. The HTML candidate returned the west lane paragraph, the owning fragment and
  linked topic IDs. Stand scripts, receipts and note bytes stay outside this repository.
- Invalid metadata digests were refused alongside working semantic indexing. Same-version replay
  accepted valid metadata once and then returned `unchanged`. Unversioned CLI outputs retained
  the heading fallback. Regression tests exercise same-sequence conflicts, stale writes, index
  rebinding and vector jobs delayed past a text-changing fill.
- The host tests cover capability negotiation, oversized metadata, restart reconciliation and
  reading a semantic result's bytes through `read_note` at the returned `noteContentId`. The
  PDF and HTML replay used local publisher and Search HTTP services without model requests.
- The first paired persona reader replay failed the ranking gate. Stand MRR was 0.832 versus
  0.872 for the legacy reader. Cross-language MRR was 0.694 versus 0.806. Both readers used the
  frozen corpus. The new format was projected from the retained notes for this reader comparison.
  The topic-context change was checked again on the four PDF and HTML fixture notes.
- The repeated persona comparison on cutting version 6 improved stand MRR from 0.832 to
  0.851 and chat MRR from 0.494 to 0.688. Stand MRR remained below the paired legacy value of
  0.872. Cross-language MRR remained 0.694 versus 0.806, with 13 versus 15 hits in the first
  eight. One candidate query lost its embedding to a timeout. The ranking gate remains open.
- The stage trace for X2 and X4 found both correct Hermes fragments fourth within their note.
  They had appeared in all three retrieval engines, and the per-note cap discarded each before
  reranking. Duplicated linked entries gave the same vector score to several anchors. After
  limiting each such entry to one contribution per engine, both selected fragments reached
  reranking and returned first on the matched query replay, with exact source-backed citations.
- The complete matched replay answered 97 questions per reader and used both the embedding and
  reranking engines throughout. X2 and X4 returned their exact Hermes source passages first for
  both readers. Cross-language MRR tied at 0.806 with 15 of 18 hits in the first eight. Stand MRR
  was 0.853 for the candidate against 0.872 for the legacy reader, with 22 of 23 hits in the first
  eight for each. The candidate clears the absolute floor but misses the paired stand threshold
  in AC-4. M5 and M18 moved from rank one to rank two. Chat MRR was 0.688 against 0.730 and quoted
  MRR was 0.792 against 0.819. The paired replay projects the equivalent candidate envelopes
  from the frozen corpus and compares the readers against the same source bytes.
- The independent Verifier recomputed the paired metrics from the 194 raw answers and compared
  both Hermes citations with the frozen bytes. The paired calls and targeted rerun cost $0.347
  in total. A local replay of the PDF and HTML publication path on the final ranking code again
  verified all 34 indexed unit ranges, both optional metadata digests and zero provider calls.
- Cutting version 8 restored the first result for M18. The controlled replay retained exact
  embedding inputs and document vectors and used the same live query vector in both arms.
  The independent Verifier checked all 194 answers and 2,723 candidate citation ranges.
  Stand MRR was 0.856280 against 0.872222, with the same 22 hits in the first eight.
  Cross-language MRR was 0.805556 in both arms, and X2 and X4 returned first.
  A separate fresh vector build missed X2. The same input had a different vector in 823 of
  975 documents. Retained vectors controlled this effect for the comparison.
  The four local PDF and HTML queries again ranked their exact passage first. The Search
  regression suite passed 180 tests and skipped four.
- The final controlled pair answered all 97 frozen questions on each reader through both
  cloud ranking jobs. The candidate stand MRR was 0.878623 against 0.872222, and returned
  23 of 23 answers in the first eight against 22. Cross-language MRR was 0.805556 for both
  readers and both Hermes fragments ranked first. Chat MRR was 0.667 against 0.730. Quoted
  MRR was 0.792 against 0.819. The independent Verifier recomputed all score rows and matched
  all 2,722 candidate ranges to the published anchors and original bytes. The pair cost
  USD 0.33791668 on the provider receipts. It used the previously retained document
  vectors after matching the model, document identity and exact embedding input.
- The final PDF and HTML replay independently verified the same four first-ranked passages,
  34 indexed ranges and two metadata digests. A separate local run read genuine published
  results from copies of the Harness service stores via the current authenticated snapshot API
  and sent them through Search HTTP. Nine of 15 results read semantically with eleven indexed
  units. The other six kept the earlier readers. The service-to-host path in a single live
  run remains a later runtime integration check. The Search suite passed 183 and skipped four,
  and 42 host tests passed.
- An independent replay started the ordinary host and real pipeline and Search subprocesses.
  All 12 publications reached the index. Public MCP returned 24 real query results and ten
  exact versioned note reads. The long table split into three ranges and its second-page hit
  exposed only its own page. The parent fragment retained both pages. Typed people, tag filters,
  worksheet and playback addresses, same-version metadata fill and three malformed envelopes
  passed the public checks. The replay uses retained accepted Harness publications.
- A separately rebuilt candidate index answered six frozen control queries with both engines.
  The Verifier checked all 162 cited spans and both Hermes passages ranked first. This fresh
  check covered the six queries; the 97-question paired acceptance used fixed document vectors.
- Independently rebuilt Search from the same publisher using the ordinary host. All twelve
  versions, 49 units, accepted metadata digests and the prior long table citation were identical.
  A higher-sequence ordered write from an earlier publisher UUID returned HTTP 409
  `publisher_mismatch` and left the independent database snapshot unchanged. Regression
  checks also exercised older peers, cursor rollback, delayed vector completion and ordering,
  refusal persistence and ordinary feeds.

## Work log

- 2026-12-06 · Implementers. Reused the shared strict Harness reader. Added fragment cuts and JSON
  projections, metadata validation and storage, publication ordering and capability negotiation,
  atomic metadata publication and fills in the pipeline, and MCP result fields. Index and cutting
  versions were raised to 2 and 5 for the initial implementation. The Harness service will use the accepted publication hook when
  its runtime integration is available. The frozen replay uses accepted exports from its CLI.
  The paired persona ranking benchmark and publication through the live Harness service remain
  open. Nothing committed.
  Deviations: the owner requested the previously accepted PDF and HTML replay for this turn.
- 2026-12-06 · Independent Verifier. Reconciled the actual publisher events and both SQLite
  stores with all 34 semantic ranges. Both candidate envelopes match the publisher bytes.
  Three PDF values resolve to pages 1, 2 and 3. Verified rejection of a wrong publisher,
  content or note hash, invalid metadata and stale replacement. The publication hook consumed
  pre-accepted CLI results. Starting the Harness itself as part of service publication remains
  a separate runtime check.
- 2026-12-06 · Implementer. The paired persona run exposed missing topic title context in
  versioned units. Restored the previous reader's limit of three linked topic titles in note
  order, with duplicates removed. The titles contribute to indexed context for their own anchors.
  The optional semantic fragment title still comes from the publisher. Cutting version 6
  rebuilds the index from the corrected text. Regression checks cover linked and unrelated topics.
- 2026-12-06 · Implementer and Harness session. Compared the retained indexes and stage traces for
  both cross-language misses. Multiple copies of an identical semantic card now contribute
  once per engine, through the linked anchor whose own passage has the strongest match in that
  engine. Ties retain the engine's order. The cards remain linked to every valid anchor and
  fallback and legacy formats keep their ranking path. The caps for returned units and the rerank
  pool stay in force. A regression test shows that an answer ranked fourth among a note's units
  reaches the reranker despite repeated evidence. Both previously missing answers passed the real targeted replay.
  The full matched persona replay ran on the fixed code without rewriting the retained indexes.
- 2026-12-06 · Implementer and independent Verifier. Collapsed duplicate semantic-card aliases
  for the exact-term threshold when all literal terms would otherwise be suppressed. Narrowed
  the versioned reranker context to the title and first linked topic, with the authored source
  title as fallback. Kept the embedding inputs and ranking model unchanged. The only stand
  question below the reference rank in the controlled comparison is M5, which returned second.
- 2026-12-06 · Implementer and independent Verifier. Cutting version 9 adds a valid authored
  SOURCE date to private reranker context. Measured vector variation moved a supported passage
  across the per-note cap at nearly equal fused scores. With equal exact evidence and fused
  scores within 0.02 at the last slot, the fragment's own vector settles the selection.
  The cap, reranker pool, sort by reranker relevance, embedding inputs and legacy path are
  preserved. The independent final controlled comparison met AC-4. Earlier fresh indexing
  missed one Hermes passage.
- 2026-12-06 · Implementer and independent Verifier. The normal host exposed a missing
  `described` reason in the accepted-result publication hook. Added the standard reason and
  required a host-compatible model name. The revised hook passed through the ordinary loaded
  pipeline and Search supervisor to public MCP.
- 2026-12-06 · Independent Verifier. All four acceptance criteria pass on the retained synthetic
  publications and comparison. Verified public Search and Read Note, the older-peer and
  ordering regressions, host rebuild, earlier-publisher rejection and the paired quality gate.
  Deviations: the complete ranking comparison pins the previous exact document vectors.
  A separate freshly embedded candidate passed six control queries. Harness generation in the
  same live process as the host is a separate integration check. No commit or rollout.
