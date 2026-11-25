---
id: DEC-051
title: An uploaded file's kind is told by the name recorded at its upload, then by the service's item; every version not read because of its kind reads "Not supported"
status: accepted
date: 2026-11-24
decided_by: architect
---

## Context

[SPEC-051](../specs/SPEC-051-a-file-uploaded-in-the-app-is-processed.md) has a file uploaded with the app's "Upload file" button processed like a file of a watched folder. The hand-off's rule tells text and media by the end of a path (`placementOf`, `apps/server/src/FolderWatch.ts`) and a PDF by the bytes' `%PDF-` prefix. Checked in the code on 2026-11-24 at `29afeb0`:

- An upload has no folder and no path. `Upload.ts` records it with `Files.record({ name, version })`; the name the browser sent becomes the Lake object's name, which a person can rename, and is kept nowhere else.
- The pipeline service keeps every version it has taken in, with its kind, in its own SQLite; reconciliation at every worker start asks it about each current version.

Criteria: no change to `packages/lake`, its schema or its events (the app's author and the owner decide those); the kind must be told after a server restart; a rename must not turn a processed file into "Not supported"; the rule stays one value shared by the folder watch, uploads, reconciliation and the view.

This record states what the application side weighed. The name rule belongs to the pipeline layer, and its owner, the shared-pipeline session, chose it in its own specification for uploads.

## Options

**A. The name sent at upload for the hand-off only, then the service's item, and otherwise the object's current name (the application side's first draft).** Nothing stored. Residual case: an upload not yet taken in when the server restarts, or dropped, is judged by its current name, so a rename in that window changes its kind.

**B. A record of upload names kept by the pipeline layer in the server's data directory, by file ID (chosen by the layer's owner).** The rule's input for an upload is the name recorded at upload; for an upload made before this change, its object's current name; with no name, the bytes only. Once the service knows the digest, its item is the authority. The trash changes nothing.
- Costs: a small store and its recovery, owned by the layer.
- Sounder than A: a rename before the take-in that is carried over a restart no longer changes the kind; a picture renamed `x.txt` in the app is not submitted as text; the view and the queue judge from the same recorded input, so they cannot disagree.

**C. A Lake fact (the uploaded name as a recorded field of the file).** Changes `packages/lake`'s schema and events: not ours, not for this run; the long-term home if the owner wants an upload's original name kept apart from its object's name.

**D. Tell text from its bytes** (valid UTF-8 with no NUL in the first bytes), so a text without its extension is read. A change of the hand-off rule, owned by the shared-pipeline and formats sessions; one more byte read per non-candidate; can take a short binary file for text. Put to the owner, not built.

**The label for a version not read because of its kind.** The host answers `not_a_candidate` both for a kind the pipeline does not read (a PNG today) and for a kind the name does not tell (a text without its extension); after the formats session's rework both may end the service's `unsupported_source`. Options: (i) one label, "Not supported", for every version not read because of its kind — the host's `not_a_candidate` and the service's `unsupported_format` / `unsupported_source` — with a sentence true of both and of the remedy (chosen); (ii) a second label true of both, such as "Not recognised". Why (i): it keeps the owner's words ("show it as not supported" for a file not handed over because of its kind; "'Not supported' only for a kind the pipeline does not read"), with the reason worded honestly in the sentence; it is stable, since under (ii) the same file would read "Not recognised" now and "Not supported" once the formats session's rule gives it an item ending `unsupported_source`; and the folder page accepted in SPEC-050 keeps its word.

## Decision

B for the name, as the layer's owner decided; the application side's A is superseded by it before either was built. (i) for the label, with the sentence: "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)." D is a question for the owner; C stays his and the app's author's.

## Consequences

- Renaming an uploaded file in the app changes neither how it is read nor its state or note; the remedy for an upload without its extension is to upload it again under a name with it. A PDF is read by its bytes whatever its name.
- A placed file renamed in its folder to a name the rule takes is read at the pipeline's next start (no new version, so no new hand-off), sooner once the other session's re-hand-off of dropped candidates lands; the page asks again when its path changes (SPEC-050's store, SPEC-051 U2a).
- With reconciliation walking uploads, every upload made before this change, of a kind the rule takes, is processed at the pipeline's first start after the upgrade (judged by its object's current name), and with a text model configured its text goes to that model — as `docs/development.md` already says for watched folders.
- When the formats session's rule changes, uploads follow it with no work here, because they use the same rule value.
