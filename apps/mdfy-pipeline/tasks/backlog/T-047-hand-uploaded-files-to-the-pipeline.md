---
id: T-047
title: Hand uploaded files to the pipeline
status: backlog
roadmap: R-05
spec: SPEC-032
created: 2026-11-24
updated: 2026-11-24
---

## Goal

A file added with the app's "Upload file" button is processed like a file of a watched folder when its kind is one the pipeline reads: it is handed over, shows the same stages, gets its note, and is picked up again after a server restart (owner, [Q-061](../../OWNER.md#q-061--decision--closed--process-files-uploaded-in-the-app)). Today an upload is in no folder, so reconciliation never walks it and the view answers `not_watched`.

## Acceptance criteria

The criteria are those of [SPEC-032](../../docs/specs/SPEC-032-uploaded-files-are-handed-to-the-pipeline.md). The app side's acceptance from the upload button (its own task) is checked together with them.

- [ ] AC-1 · An upload of a kind the pipeline reads is handed over at once and converted
- [ ] AC-2 · An upload of a kind it does not read stays `not_a_candidate` and is never submitted
- [ ] AC-3 · After a restart every upload's current version is found, and nothing is converted twice
- [ ] AC-4 · A rename in the app before take-in changes nothing
- [ ] AC-5 · A rename after take-in changes nothing
- [ ] AC-6 · Duplicates of a watched file's bytes share one item
- [ ] AC-7 · `not_watched` is never an upload's answer; an upload not yet handed over is never `dropped`; only the service's `null` makes `not_a_candidate`
- [ ] AC-8 · The name record is kept as the truth
- [ ] AC-9 · The hand-off rule stays one value for all its upload callers
- [ ] AC-10 · `recover` re-offers an upload
- [ ] AC-11 · The watched path behaves as before
- [ ] AC-12 · An upload interrupted after its record is still handed over

## Evidence

## Work log

- 2026-11-24 · Orchestrator. Opened from the owner's answer relayed by the product and app sides. The app builds the call from its upload path, its labels and the live acceptance; this module's side is the reconciliation, the view's decision and the rule. Ordered after T-046 and T-040; the format converters' work also changes the hand-off rule.
- 2026-11-24 · Architect (Claude Opus 5.5). Drafted [SPEC-032](../../docs/specs/SPEC-032-uploaded-files-are-handed-to-the-pipeline.md) (draft, 11 criteria): an upload's kind is fixed by the name it was uploaded with, kept by the host per file ID (`upload-names.sqlite`), the object's current name only when no row exists; reconciliation and the view take uploads; `Upload.ts` makes one call, `UploadHandoff`; P1–P4 of the app's draft specification 051 answered. Next: one Verifier reading.
- 2026-11-24 · Architect (Claude Opus 5.5). Answered the Verifier's reading of SPEC-032 in its text (4 blocking, 11 non-blocking): the name record is the truth (kept, migrated, set aside, never deleted; pending rows retried); a row with no name means bytes only; `Files.record` and the hand-off are one uninterruptible step in `Upload.ts`, `UploadHandoff` read once when the route is built (new AC-12); `not_a_candidate` only on the service's `null`, otherwise `given`; what the formats session's change of the rule replaces. The name rule is [DEC-032](../../docs/decisions/DEC-032-an-uploads-kind-is-fixed-by-its-name-at-upload.md); one-line banners added to SPEC-030 and SPEC-031. Status stays draft until the Verifier confirms.
- 2026-11-24 · Orchestrator. SPEC-032 read once (4 blocking and 11 non-blocking findings answered) and set ready; its AC-1 to AC-12 replace the provisional criteria. Built right after T-040 (Q-046).
- 2026-11-24 · Orchestrator. For the Implementer: the app side carries a stand-in `apps/server/src/UploadNames.ts` holding only the Reference keyed `knowledge-os/server/UploadHandoff`; the real file must use that exact key. The app side re-applies its own rows in `ProcessingRoutes.test.ts` on top of T-040's `Layer.mock` fakes after T-040 lands.
