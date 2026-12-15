---
id: T-121
title: A child's log line too long to relay is reported, not lost
status: done
roadmap: R-02
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A line of a child's stderr longer than 4,096 characters vanished whole: the server emptied its buffer and ignored the rest
of the line, with no event name, no operation and no count. It hit every child relayed through `pipelineStderr` (the
pipeline, search, the graph's run and inbox), and search's `QUERY_ANSWERED` reaches it when an answer lists a few hundred
`semantic_units`. Now such a line is reported as `RELAY_LINE_TOO_LONG`, with its length, function, block and operation,
counted and held like `RELAY_DROPPED`, and never with a field's text.

## Acceptance criteria

- [x] A trace line longer than 4,096 characters gives `RELAY_LINE_TOO_LONG` with `length`, `limit`, `long_function`,
  `long_block` and, when a whole `operation=` or `operation_id=` of the right form stands before the cut, `long_operation`;
  later ones within a minute are held and counted (`long_lines`), as `RELAY_DROPPED` is
- [x] No field text reaches the record: a value cut by the limit is not read, a line that holds the relay's token
  gives no operation, a line not in the trace format is ignored at any length; a line of exactly 4,096 is decoded as before
- [x] Live: a search on an invented stand whose `QUERY_ANSWERED` passes 4,096 characters is reported with its block
  and operation, and the relay goes on

## Evidence

All on invented data; no model was paid.

- The first two criteria: `apps/server/src/PipelineProcess.test.ts`, "relayed lines that are too long" (6 tests); four of them failed
  on the code before the fix. The case where the limit leaves exactly 32 hex characters of a longer value fails without the
  last-field exclusion; the 4,096 and 4,097 boundary fails with `>=`. The affected suites (PipelineProcess, Pipeline,
  PipelineVocabulary, Search, GraphRun, GraphInbox): 256 tests pass; `pnpm check` clean. Review (Sonnet): pass, two test
  cases asked for and added; the additions reviewed again (Sonnet): pass.
- A real child on a real pipe, Verifier (Sonnet): a node child behind `startPipelineProcess` wrote a 20,102-character and a
  70,108-character trace line in pieces; each gave `RELAY_LINE_TOO_LONG` with its length, function, block and operation (the
  second held by the one-minute throttle and written when it ended); the invented words of the long fields appear nowhere in
  the log; a 6,000-character `warning:` line gave nothing; the short lines before and after were relayed. The same driver on
  the code before the fix lost both long lines with no record.
- The live criterion: Verifier (Opus) on the workspaces stand (the server and the free stub model): 50 invented enriched journals in a
  workspace, one search through `POST /notes/search`. The search's `QUERY_ANSWERED` of 5,584 characters gave one
  `RELAY_LINE_TOO_LONG` with `long_function: search`, `long_block: QUERY_ANSWERED` and `long_operation` equal to the route's
  `operationId`; a second in workspace `a` gave 4,347. A short search after it was relayed whole. The old server lost the same
  line with no record. The orchestrator read both records and the matching `operationId` in the stand's log.
- Found by the live check: with real unit ids a `QUERY_ANSWERED` line stays under the limit. The three engines return at most
  50 documents each, so an answer holds about 150 units at most; real ids of about 13 characters gave a line of about 1,900,
  and the longest ids the server's form admits about 3,700. The live check lengthened the ids' number by hand to pass the
  limit. Meanwhile the server admits a `semantic_units` value up to 16,384 characters (`searchFields` in `Search.ts`), which
  no relayed line can carry.

## Work log

- 2026-12-15: Built in `apps/server/src/PipelineProcess.ts` (`pipelineStderr`, `readOverlong`, `maxRelayedLine`); tests in
  `PipelineProcess.test.ts`, "relayed lines that are too long". The stdout ready-line limit is unchanged.
- 2026-12-15 (Orchestrator): reviewed, checked live twice, records written; the open point on `semantic_units` is passed to
  the product session. During the reviews the orchestrator swapped `PipelineProcess.ts` for a few seconds to prove a test
  fails without the last-field exclusion, then restored it byte for byte; the search live check may have started its server
  in that window, which changes nothing it showed (the operation is the line's first field).
