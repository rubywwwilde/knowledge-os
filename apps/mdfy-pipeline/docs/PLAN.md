# Open pipeline work

Start with the assigned change and the current implementation. These are
unresolved items in the [earlier records](archive/README.md). A listed item
does not authorize implementation, a paid run or a release. Some checks refer
to older versions. Confirm the relevant version before resuming any of them.

## Decisions and consent

- [Reusing a private recording](archive/OWNER.md#q-010--access--open--describe-a-private-multi-speaker-recording-again-from-its-recognized-text) remains open in the module record.
  Keep the comparison synthetic unless the owner explicitly permits this recording
  and the intended recipient. Earlier recognition is a separate permission.
- [The long-recording decision](archive/OWNER.md#q-016--decision--open--decide-what-a-recording-near-the-two-hour-maximum-needs-to-convert) concerns the CPU-only duration
  limit. Check the current runtime before relying on earlier timings.

## Remaining criteria

| Area | What to verify | Work logs |
|---|---|---|
| Recordings | Transcript evidence, scripted intake, seam context and the long guide | [T-009](../tasks/active/T-009-fragments-topics-and-synthesis.md), [T-011](../tasks/active/T-011-watched-speech-to-timed-markdown.md), [T-012](../tasks/active/T-012-improve-timed-note-reading.md) |
| Converters | Common registration, images, Word, slides and tables | [T-015](../tasks/active/T-015-one-contract-for-format-converters.md), [T-017](../tasks/active/T-017-convert-standalone-images-and-scans.md), [T-018](../tasks/active/T-018-convert-docx.md), [T-019](../tasks/active/T-019-convert-pptx.md), [T-025](../tasks/active/T-025-convert-spreadsheets.md) |
| Enrichment | Choice of adaptation rules and acceptance of the measurement | [T-016](../tasks/active/T-016-decide-how-enrichment-adapts-to-content.md), [T-020](../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md) |
| Intake | Watched formats, encodings, uploads and app handling | [T-033](../tasks/active/T-033-connect-the-new-formats-to-the-watched-folder.md), [T-034](../tasks/active/T-034-read-text-in-an-older-encoding.md), [T-047](../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md), [T-061](../tasks/active/T-061-process-a-file-uploaded-in-the-web-app.md) |
| Search | Latency under the model configuration criterion | [T-085](../tasks/active/T-085-search-takes-its-models-from-the-models-file.md) |

## Earlier proposals

- Scope MCP parity and review shared host rules, the adapter and repeat handoff
  ([T-006](../tasks/backlog/T-006-scope-mcp-parity.md), [T-043](../tasks/backlog/T-043-write-the-host-pipeline-adapter-in-effects-style.md), [T-044](../tasks/backlog/T-044-keep-one-copy-of-each-shared-rule.md), [T-045](../tasks/backlog/T-045-a-candidate-the-host-drops-is-handed-off-again.md)).
- Check accelerator reporting, allowed retries, retained notes on failure and
  provider errors ([T-028](../tasks/backlog/T-028-say-in-the-trace-whether-recognition-uses-the-accelerator.md), [T-029](../tasks/backlog/T-029-let-the-watched-text-scenario-accept-allowed-retries.md), [T-030](../tasks/backlog/T-030-log-the-kept-note-when-a-describe-only-run-fails.md), [T-031](../tasks/backlog/T-031-tell-a-refusal-from-a-server-error-and-retry-the-error.md)).
- Revisit decisive rules in summaries and long Markdown and PDF evidence only
  for a relevant description route ([T-064](../tasks/backlog/T-064-preserve-decisive-rules-in-note-summaries.md), [T-066](../tasks/backlog/T-066-verify-enrich-on-long-markdown-and-pdf.md)).

## Work on hold or awaiting evidence

- The earlier description route has been removed. Keep [T-102](../tasks/active/T-102-enrich-on-flash-the-next-round.md) frozen.
  Reconcile the prior proposals for queueing, guide size, coverage and long texts
  ([T-090](../tasks/backlog/T-090-a-long-description-does-not-hold-short-files-in-the-queue.md), [T-094](../tasks/backlog/T-094-a-long-texts-guide-grows-with-the-text.md), [T-095](../tasks/backlog/T-095-a-description-with-implausibly-low-coverage-does-not-pass.md), [T-096](../tasks/backlog/T-096-a-long-text-is-described-by-the-owners-scheme.md)) with the current implementation before deciding
  whether any still apply.
- [T-116](../tasks/active/T-116-graph-objects-and-the-inbox-made-trustworthy.md) records remaining model judgments and live graph checks.
- The last module record placed [T-130](../tasks/active/T-130-forget-a-file.md) on hold pending an owner decision.
  File erasure spans the operation, pipeline, search, graph, verification, web
  interface and Lake ([T-133](../tasks/backlog/T-133-a-forget-runs-its-steps-erases-the-blob-and-finishes-after-a-stop.md), [T-134](../tasks/backlog/T-134-the-pipeline-erases-a-forgotten-item-and-cleans-its-store.md), [T-135](../tasks/backlog/T-135-search-erases-a-forgotten-content-and-cleans-its-index.md), [T-136](../tasks/backlog/T-136-the-graph-erases-what-only-a-forgotten-content-gave-it.md), [T-137](../tasks/backlog/T-137-a-sweep-of-every-store-finds-no-marker-after-a-forget.md), [T-138](../tasks/backlog/T-138-a-person-forgets-a-file-in-the-web-app-and-answers-an-agents-request.md), [T-139](../tasks/backlog/T-139-the-graphs-lake-objects-of-a-forgotten-content-go-to-the-trash.md)).
  The corresponding file-name checks in [T-144](../tasks/active/T-144-the-describing-model-reads-the-files-names.md) depend on erasure.
- Recheck page-reading quality and cost reporting ([T-091](../tasks/backlog/T-091-a-page-reading-that-loses-lines-or-inserts-junk-is-caught.md), [T-092](../tasks/backlog/T-092-each-model-call-logs-its-tokens-and-cost.md)),
  language, configuration errors and worker cleanup ([T-103](../tasks/backlog/T-103-a-description-is-written-in-the-documents-language.md), [T-101](../tasks/backlog/T-101-tell-uvs-own-failure-from-the-models-files-refusal-at-the-check-step.md), [T-111](../tasks/backlog/T-111-remove-the-dead-checked-route-branches-of-the-harness-worker.md)).
- Other recorded findings cover timeless links, deferred integration work, output
  limits, rerank providers, the broker input descriptor and interrupted type changes
  ([T-132](../tasks/backlog/T-132-a-link-class-can-be-timeless.md), [T-161](../tasks/backlog/T-161-deferred-findings-of-r-05.md), [T-163](../tasks/backlog/T-163-the-graphs-output-cap-and-enrichs-cut-replies-wait-for-the-volume-run.md), [T-166](../tasks/backlog/T-166-the-rerank-job-is-held-to-one-upstream.md), [T-168](../tasks/backlog/T-168-the-pipeline-broker-does-not-read-a-missing-descriptor-as-a-gone-host.md), [T-169](../tasks/backlog/T-169-a-stop-between-a-lake-retype-and-its-ledger-row-is-not-read-as-the-owners.md)).
