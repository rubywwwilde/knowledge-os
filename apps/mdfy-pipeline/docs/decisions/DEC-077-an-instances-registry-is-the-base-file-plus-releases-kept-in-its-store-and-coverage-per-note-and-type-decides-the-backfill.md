---
id: DEC-077
title: An instance's registry is the base file plus releases kept in its store; a release only adds, raises the version once, and coverage per note and type decides what a backfill reads; fill and backfill batches only add
status: accepted
date: 2026-12-03
decided_by: architect
---

## Context

Product decision `DEC-339` lets the owner approve new object and link types for his own instance, fill them from the
kept drafts and read again, with a narrow request, only the notes read before a type existed. SPEC-070's registry is
files only: the base file in the repository (`0.1`) and extension files given with `--registry`; keys are unique across
files, so a file cannot widen a class another file holds. Each run already records the registry version it was read
with, and SPEC-069's shortcut extracts a note again whenever that version changes. Every run's batch is complete, so a
later complete batch of the same file withdraws what it no longer claims. The specification that needs the choice is
[SPEC-074](../specs/SPEC-074-new-types-through-the-owners-inbox-and-extraction-in-stages.md).

## Options

Criteria: the owner's types never enter the repository; one writer and one history for decisions and types; versions
only rise (SPEC-070 refuses a registry older than the Lake's); a backfill reads each note once per type and never writes
an assertion twice; earlier objects and assertions are not touched; SPEC-070's loader and ensure are reused.

- **Types in the base file of the repository.** Every instance would get the owner's types; his decisions would be
  commits. Lost on the first criterion.
- **An extension file per instance, written by code into the data folder.** Reuses `--registry`, but a file cannot widen
  a base class (About, Part of, Mentioned in), the decisions that made it would live elsewhere, and a hand edit of the
  file would bypass the inbox.
- **Releases kept in the store**, composed after the files at every load: entries of kinds `object_type`,
  `link_class`, `type_alias` and `widen`, each tied to the decision that made it; the version `F.N` (files' version, N
  applied releases); a coverage row per (content, note content ID, type) written by a fill or a backfill; fill and
  backfill batches `complete: false`. Costs: every command that loads a registry must compose with the store, and the
  registry of an instance is read with `registry show` rather than in a file.

## Decision

Releases kept in the store. A release is made only by `types apply`, from the accepted and merged entries, and only
adds: new roots or subtypes (two levels at most), new link classes, aliases, and widened domains and ranges of existing
link classes (code also widens Mentioned in, Same as and Possibly same as to each new root). The version rises once per
release and never goes back. A type (an object type or a link class) is new for a note when its `since` is higher than
the registry version of the note's latest full run, so types added by a file and by a release are treated alike; a note
is covered for a new type when a fill or a backfill of the same note recorded it. A backfill reads exactly the notes
with a type new and not covered, for those types. A widening is never such a type: its links come through the fill of
links that were out of range and through the link classes a backfill shows for the types new to that note. The
registry version leaves SPEC-069's shortcut, so a new release does not extract read notes again. Fill and backfill
batches are `complete: false`: they add and withdraw nothing, and never rename, retype or add an alias to an object
made before the apply. Instances of a proposed subtype, already written as their root, are never filled again.

## Consequences

- SPEC-070's commands (`schema ensure`, `enter`, `project`, `history`) compose the registry with the store, or they would
  see an older version than the Lake and be refused.
- A lost store loses the instance's types as well as its refs (SPEC-070 already names the store as the manifest); the
  Lake keeps the types themselves.
- A later full run (`process --again`) of a note makes a complete batch at the current release: it may withdraw what an
  earlier fill or backfill of that file added and it does not repeat, as SPEC-070's withdrawal says for any source.
- A widened class keeps the expected type it was created with on the Lake; values of the new types log
  `TYPE_UNEXPECTED` and are entered.
- Types are never removed or renamed (`DEC-326` 3.5): a wrong release is answered by a later one (an alias, a widening),
  not by an edit.
- When a file later holds a release's key with the same kind and parent, the file's entry wins and the release's is
  skipped (keeping the release's `since`); with another kind or parent, every command refuses (`release_conflict`)
  until a person resolves it.
- The store also records the instance's extension files (path and SHA-256); every command and tool composes with that
  recorded set, a writing command's `--registry` sets it, and a missing or changed file refuses before any write. So
  the preview, the apply, the inbox's checks and `registry show` all see one registry.
