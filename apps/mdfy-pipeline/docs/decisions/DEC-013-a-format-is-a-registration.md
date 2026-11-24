---
id: DEC-013
title: A format is one registration on each side and declares how its eligible text is bound to the source version
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

The owner wants format converters built in parallel by separate teams, in the order recorded in owner request Q-013 (standalone images and scans, then DOCX and PPTX). He prefers one general mechanism to per-format code. Today the kind literals `pdf`, `text` and `media` are tested in about twelve shared module and host files, so three formats built at once would edit the same lines. [SPEC-013](../specs/SPEC-013-one-registration-per-format.md) specifies the seam.

## Options

Criteria: a new format touches no shared line except one list entry on each side; PDF, text and speech stay byte-identical; the host keeps refusing unknown kinds, reasons and log keys; nothing is reworked when a fourth format comes.

1. **A record per format, listed once in the module and once in the host (chosen).** Shared code reads declared fields: admission, lane, conversion, re-verification, description adapter, reasons and trace keys. It costs one refactor of the shared files, the host's included, and a golden capture to prove that nothing changed.
2. **Formats discovered by scanning a package folder.** This removes even the list line. But the closed sets on the host become whatever files happen to be present, so the trust boundary is harder to review. TypeScript has no equivalent without a build step. It lost.
3. **Keep the branches and merge the formats one after another.** No refactor now. Each format edits the same five host files and seven module files, so the teams cannot work at once and every merge is a conflict. This is the rework the owner wants to avoid. It lost.

Before description, each of the three current routes proves that the stored base note still matches the source:
- text reconverts the source and compares the whole note;
- PDF rebuilds its body and spans from the native layer plus the saved model answers;
- speech parses the base note, binds its transcript and timeline digests, and rebuilds its spans.

None of them trusts the stored spans. A shortcut was considered and rejected at the first reading of SPEC-013: re-hash the source and trust the stored spans. That would let stored `eligible` flags alone decide what text goes to a model.

Formats that share a container (DOCX, PPTX, any ZIP) cannot be told apart by a byte prefix. A prefix signature outranks a hint, so registering the ZIP prefix would change how today's sources are admitted.

## Decision

Option 1. Speech's intake is a **lane** (`media`), not a format exception. A lane is a declared property; a second user of the media lane, or a new lane, needs its own specification.

Each format binds the text it offers a model to the source version by one of two declared methods:
- **re-derivation**, used by PDF and text and the default for new formats: the native layer is converted again from verified bytes, the saved model readings are re-placed, and the stored note and spans must be reproduced exactly. Shared code then checks the spans against the model-reading ranges that the format returns.
- **a stored local reading**, used by speech: the source is re-hashed, and the checkpointed reading is checked against the digests in the base note.

A new format may use the second method only through its own specification. Each kind keeps its own mismatch reason. Re-derivation requires a deterministic native layer.

A container format registers no signature. It is admitted by its suffix's hint and its own inspection of the verified bytes. Visual reading becomes one shared service, used through the existing `page` role. Its egress binding counts the declared unit ordinal, and the existing allowed-pages list is read as that list.

## Consequences

A format is its own files plus one line on each side. The registration lists, `pyproject.toml`, the lockfiles and the map remain merge points, under the rule in SPEC-013. Model roles, the status contract and the store schema do not grow per format. Changing the host files needs the host maintainer's agreement first; the module slices do not depend on it. For a format that re-derives, each description costs one more conversion of its native layer. The host's log filter still drops any line with a field it does not know, so each format's host entry must declare its trace keys.
