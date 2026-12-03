---
id: DEC-078
title: A long text's parts ride on compact section map version 6 as optional keys, without a new version, and a part's anchors are the range of its topics
status: accepted
date: 2026-12-03
decided_by: architect
---

## Context

The owner decided on 2026-12-03, at the product level, that a long text's Contents is assembled by code from
all its sections as a tree of parts and topics, and that the model writes only the summaries of the parts
and of the whole (translated: "Yes, by my scheme"). The long-text synthesis specification, built in another working copy and not yet in this
tree, proposes the note's shape: a header list `parts` (`id`, `title`, `summary`,
`anchors`), a `part` on each topic, a Contents tree (part rows with indented topic rows), a topics bound of
2,048 for topics made by code, and a `guide` record per part in the trailing index. It leaves open, as a
blocking question, whether these ride on compact version 6 or take a version of their own
([T-097](../../tasks/done/T-097-a-long-text-note-carries-its-parts-in-the-header-and-a-contents-tree.md)).

Compact version 6
([SPEC-073](../specs/SPEC-073-the-note-header-holds-everything-enrich-knows-and-contents-is-the-anchor-dictionary.md),
[DEC-075](DEC-075-the-new-header-is-compact-version-6-speech-version-5-and-pdf-fact-version-2.md)) is built
and accepted in this working copy but not committed. No note of version 6 exists outside test stands and
fixtures; no reader outside the repository has been handed it.

[DEC-074](DEC-074-header-items-name-body-anchors-and-their-evidence-stays-in-the-index-by-item-id.md) says an
item's anchors are all the anchors its evidence touches. A part's evidence (the spans of its title and
summary) touches only some of its fragments, while a reader of the tree needs where the part starts and ends.

Criteria: a note without parts stays what SPEC-073 writes, byte for byte; readers dispatch by an explicit
list of versions (DEC-075) and every reader keeps one branch per grammar; the change is reversible until the
first commit; a part can be followed from the header without the index.

## Options

1. **A new compact version 7 for notes with parts.** Every reader gains a branch and a version number that
   differs from 6 only by optional content; the writer chooses the version by whether parts are given, so
   two version numbers describe one family of notes. Readers outside the module (search, the web panel)
   dispatch on the literal and would refuse 7 until changed, which is the same work as accepting optional
   keys. Lost: a version number for a difference that version 6 can express before anything depends on it.
2. **Optional keys of version 6.** `parts` and topic `part` are written only when the writer is given parts;
   without them the note is SPEC-073's, byte for byte. Readers of version 6 learn the optional keys before
   version 6 is committed, so no reader ever exists that knows 6 without them. Chosen.
3. **Parts outside the header** (only as Contents rows, or only in the index). The header would no longer
   hold everything Enrich knows (SPEC-073's premise), and an agent reading the header alone would not see
   the parts. Lost.

For anchors:

- **(a) A part's anchors are all the fragments its spans touch** (DEC-074 as written): the visible part row
  would link a scattered subset of its fragments and say nothing of where the part starts and ends. Lost.
- **(b) A part's anchors are its first and last fragment**, derived from its topics; its index spans must lie
  within that range. Chosen.

## Decision

Option 2 with anchors (b).

- `parts` and the topic key `part` are optional keys of compact `section_map_version: 6`; there is no
  version 7. A note without parts is byte-identical to SPEC-073's form; DEC-075's version lists do not
  change.
- This holds because version 6 is not yet committed and no version-6 note exists outside stands. Once
  version 6 is committed, any further change of its grammar takes a new version under DEC-075.
- For parts only, DEC-074's anchor rule is amended: a part's `anchors` are the fragment anchors of its first
  and last fragment (one anchor when they are the same), the first and last being the smallest and largest
  fragment its topics name; its `guide` record's spans lie within that range. Every other item keeps
  DEC-074's rule. The exact rules are in
  [SPEC-076](../specs/SPEC-076-a-long-texts-note-carries-its-parts-in-the-header-and-a-contents-tree.md).

## Consequences

- Every reader of version 6 must accept and check the optional keys from the start; the readers built for
  SPEC-073 are amended before their first commit, not given a second branch.
- The trailing index's field vocabulary gains `summary` for part records; the fact and qualifier fields stay
  pinned to their names.
- A reader that wants a part's extent reads two anchors; one that wants what supports its title and summary
  reads its index record.
- DEC-074 is amended for parts by this record; its header should name `amended_by: DEC-078`.
- If parts or the tree change after version 6 is committed, this decision does not stretch to cover it: that
  change takes a new version.
