# File-to-Markdown pipeline

A person opens a watched or uploaded file in Knowledge OS and can see what
happened to that version, read its note and locate the source behind a claim.
Agents need the same version and evidence when they retrieve the note.

## Contract

- Knowledge OS owns each original and its versions. The host submits a path on
  the shared local filesystem. Read the original in place and verify its digest.
  Do not copy, move, change or store the source during intake.
- Return Markdown with metadata and a processing history. Keep source text distinct
  from descriptions. Preserve addresses such as page, slide, row and time ranges
  so readers can verify evidence. Report missing or unread content explicitly.
- Identical bytes identify one item. A restart creates a new processing history
  segment and preserves earlier events. Unsupported or damaged files get a reason
  and leave other items processable.
- Permit enrichment only under the configured model and data rules. A reader
  should be able to recover the supporting passage for a claim offline.
- The host controls file management, versions, the UI and the tools exposed to
  callers. Search and graph consume notes as separate modules.

The [approved baseline](archive/VISION.md) and [its scope decision](archive/OWNER.md#q-048--decision--closed--bring-the-vision-and-roadmap-in-step-with-the-owners-decisions)
describe longer-term aims, including interface parity. For actual capabilities
consult [state](STATE.md) and [acceptance](ACCEPTANCE.md).
