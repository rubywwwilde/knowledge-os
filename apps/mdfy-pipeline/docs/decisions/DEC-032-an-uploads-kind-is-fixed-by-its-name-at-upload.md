---
id: DEC-032
title: An uploaded file's kind is fixed by the name it was uploaded with, kept by the host per file ID
status: accepted
date: 2026-11-24
decided_by: architect
---

## Context

The owner asked that files uploaded with the app's button be processed too ([Q-061](../archive/OWNER.md#q-061--decision--closed--process-files-uploaded-in-the-app)); the pipeline side is [T-047](../../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md), specified in [SPEC-032](../specs/SPEC-032-uploaded-files-are-handed-to-the-pipeline.md). Today's hand-off rule decides a version's kind from its name (text and media suffixes) or, failing that, from its bytes (a PDF prefix). A watched file's name is its path, which changes only with a pass over the folder. An upload has no path: its name is its object's name in the Lake, which anyone can change at any time in the app, and the rule is asked about it at four moments — the hand-off at upload, reconciliation at every worker start, the view on every poll, and `recover`.

Criteria: one answer at all four moments; a rename in the app must not change what the pipeline does with an upload (T-047's goal); no change to the Lake; nothing lost when the server restarts before the service has taken the version in; the rule stays one value.

## Options

- **A. The object's current name until the service takes the version in; the service's item after.** Proposed by the app session. No new storage. The hand-off at upload reads the name once, so a rename usually comes too late; but reconciliation, the view and `recover` read the current name. An upload renamed before take-in and carried over a server restart is decided by the new name: never processed (`a.txt` → `a.png`), or processed in the other lane (`a.mp3` → `a.txt`). A non-candidate upload renamed to a candidate name (`scan.bin` with PNG bytes → `scan.txt`) is submitted as text at the next worker start. The view and the queue can disagree about the same version. Lost: these are defects of the rule, not of timing.
- **B. The name at upload, recorded by the host per file ID.** One small SQLite file, `upload-names.sqlite`, in the server's data directory, one row `(fileId, name | null)` per upload, written by the upload hand-off and read by every caller of the rule. All four moments agree and a rename changes nothing. Cost: one module, one file that is the truth for the rule (so it is kept, migrated and never deleted by the server, unlike `watched-files.sqlite`), and the upload route makes the record and the hand-off one uninterruptible step. **Chosen.**
- **C. The name recorded with the version in the Lake.** Rename-proof and synced. It changes the Lake's events, shared with every device and owned by the app's author; the app session and the Orchestrator agreed not to change the Lake for this. Lost.

## Decision

B. An upload's kind is decided by the name it was uploaded with, or by its bytes; once the service knows the digest, its item is the authority. A row with no name means bytes only. Where no row exists (an upload made before this change, or a row lost with a file set aside), the object's current name is used. So renaming an uploaded `notes` to `notes.txt` changes nothing; the remedy is to upload it again with its extension (a PDF is read by its bytes whatever its name). When the formats session's change of the hand-off rule lands, the recorded name feeds that change's name function in the same way.

## Consequences

- Uploads before this change follow their current names; the first worker start after the upgrade converts every past upload the service lacks.
- `upload-names.sqlite` must not be deleted by hand: without it past uploads follow their current names. The deployment and development docs say so.
- A person who uploads a file under the wrong name cannot fix its kind by renaming it; they upload it again.
- Pruning rows is left out: one short row per upload.
