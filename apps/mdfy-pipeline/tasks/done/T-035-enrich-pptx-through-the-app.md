---
id: T-035
title: Enrich PPTX through the app
status: done
roadmap: R-06
spec: SPEC-024
created: 2026-11-26
updated: 2026-11-26
---

## Goal

A watched presentation gives a source-linked guide in Knowledge OS. Its full base Markdown,
including native tables and speaker notes, remains readable when description fails. This is one
PPTX description slice of [T-019](../active/T-019-convert-pptx.md).

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4

## Evidence

Independent acceptance passed on 2026-11-26. See the
[recorded scenario](../../scenarios/T-035-enrich-pptx-through-the-app.md) for the actual
application steps, correlated identifiers, evidence bytes and checked runtime fingerprint.

- AC-1 · The watched deck reached Ready in Chrome with four real `gpt-6.1-terra` requests.
  The guide grounded the 42 and 50 L/min values, hold decision, clogged strainer and
  clean-and-repeat instruction in the source. The existing decoder recovered the full 492-byte
  body. The host and read-only SQLite agreed on digest `bf34980dc907b1a751903cee523f173375d05fe50115a323a3815c647b893431`
  and both stages were done in epoch 0.
- AC-2 · Pointer activation focused the measured-flow table row. Enter on the full instruction's
  citation focused its speaker-notes line. Both targets moved from entirely offscreen into view
  and the file route stayed fixed. Seven additional Chrome fixtures covered shared fragments,
  UTF-8 offsets, long wrapped lines, literal markup, invalid or missing bindings and the display cap.
- AC-3 · The 22 controlled Door cases checked native evidence scope, restricted slides,
  invalid and historical provenance, explicit reprocessing and source swaps. A change just
  before durable publication failed with `source_changed` and preserved the base. The
  earlier standalone saved result reverified unchanged.
- AC-4 · The unreachable model left all 713 base bytes readable with a human-facing reason.
  The text-role-disabled and picture-only service cases made zero text requests. The upgraded
  host read the original `description_not_built` note at its original digest and retained
  its eight durable events without scheduling new work.

## Work log

- 2026-11-26 · Orchestrator. Started from published main
  `1659baf4694924ff320dfdf3001c8eba03508bbd`. On an isolated stand, added an invented
  pump trial deck through the app's watched-folder interface. Chrome showed Not enriched. The
  Note panel showed the original flow table and speaker notes, exactly matching the direct
  reader and the host note response. The service log and SQLite showed conversion done,
  description skipped with `description_not_built`, and no text-model dispatch. The gap is
  between conversion and description. The panel displays the Markdown as text, so source
  navigation also needs a focused app change. XLSX and CSV still have conversion-only routes.
- 2026-11-26 · Implementer. Routed new PPTX conversions into the compact guide. The description
  re-derives the saved conversion and filters native material by slide authorization. Dispatch and
  durable publication check source identity. The panel resolves each valid Contents evidence span
  and focuses its source line, including separate positions on a wrapped line. Targeted Python
  regression passed 97 cases, with the HTTP case deselected in the restricted shell. Web TypeScript
  checking and six navigation regressions passed. Loopback reader tests require network binding
  outside that shell. Independent acceptance and criterion sign-off remain with the Verifier.
  Deviations: none.
- 2026-11-26 · Orchestrator. Closed the local slice after independent live acceptance of all four criteria.
  The accepted work remains in the formats worktree at the recorded base revision.
  The full locked Python suite, TypeScript check, workspace tests and app build passed.
- 2026-11-26 · Orchestrator. The patch on published base
  `0a9bb655a7289630eff3916fbb2fcb357eefc38d` passed both independent code re-reviews.
  The Verifier then ran one invented deck with the real text model in Chrome against the
  final runtime. The note reached Ready after four successful requests with no failures
  or retries. Browser, host, and read-only SQLite agreed on the note digest, and its
  original body recovered byte for byte. The measurement and instruction citations
  focused the corresponding source lines. The [final live record](../../scenarios/T-035-enrich-pptx-through-the-app.md#final-real-model-recheck-after-pre-commit-review)
  carries the runtime fingerprint and correlated evidence.
- 2026-11-26 · Publication. PowerPoint enrichment was published in `origin/main` as [`bedca9d`](https://github.com/rubywwwilde/knowledge-os/commit/bedca9dc4200605ad5b88a04227ee3523f03b903). The combined revision [`0c56327`](https://github.com/rubywwwilde/knowledge-os/commit/0c56327cebe12b643b3cfb45d17c9ea62aecaa98) passed [GitHub Actions CI](https://github.com/rubywwwilde/knowledge-os/actions/runs/45857627435) on its first attempt.
