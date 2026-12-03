---
id: DEC-074
title: A header item names the body anchors that hold its evidence, its exact evidence stays in the trailing index under the item's id, and the readers keep the shape of their result
status: accepted
date: 2026-12-03
decided_by: architect
amended_by: DEC-078
---

## Context

The owner decided on 2026-12-03, at the product level, that the note's header holds everything
Enrich knows about the document, that every header item names the body anchors that support it, and
that Contents is only the dictionary of topics to anchor pairs ([T-089](../../tasks/done/T-089-the-note-header-holds-everything-enrich-knows.md)).
[SPEC-073](../specs/SPEC-073-the-note-header-holds-everything-enrich-knows-and-contents-is-the-anchor-dictionary.md)
has to say what an "anchor" is in the header and where the exact evidence of each item lives.

Today each visible guide row (Brief `bN`, Contents topic `tN`, fact `kN`, outcome `oN`) shows
coarse links (`[§N](#mdfy-v3-0-fN)` to a fragment in text notes, derived timecodes to `speech-sN`
in speech notes), and its exact, field-level evidence is a `["guide", id, kind, {field: [span ids]}]`
record in the trailing machine index, one per visible row in visible order. Every strict reader
(the compact and speech offline readers, `speech/guide_wire.py`, the host's `PipelineSpeech.ts`)
checks those bindings, applies the literal rule of [SPEC-020](../specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md)
to fact values, and refuses an unused span or an unbound record. Search and the graph module take
the offline readers' result (`guide` entries with `id`, `kind`, `fields`, `links`, `evidence`;
speech `rows`) as their interface. PDF notes have no trailing index: their facts carry their quotes
and byte ranges inside `section_toc`.

Criteria: an agent can check every item against the source without a model; Obsidian and other YAML
readers parse the header; the header does not grow by repeating evidence; readers outside this
module (search, the graph module, the host) change as little as possible.

## Options

1. **Visible anchors only.** Each item lists the body anchor ids (fragment, speech passage, PDF
   section) and nothing more. Cheap and readable, but a 60,000-character fragment is a weak check:
   a fact value can only be checked against the whole fragment, and the literal rule of SPEC-020,
   which today checks the cited span, becomes looser. Lost.
2. **Byte ranges in the header.** Each field carries its start and end bytes in the unmarked
   source, as PDF facts do. Self-contained and precise, but it moves the whole index into the header,
   at least doubles its size, duplicates the span table, and every reader and the graph module
   rewrite their evidence code. Lost.
3. **Visible anchors in the header, exact spans in the index under the item's id.** Each item has an
   `id` (`bN`, `tN`, `kN`, `oN`, as the rows had) and `anchors`; the trailing index keeps one `guide`
   record per header item, in header order, with field-level span ids exactly as today. A reader
   checks that the anchors equal the anchors derived from the item's spans, and checks values against
   the span text. The index grammar and the span checks stay; the readers build the same result
   entries from the header instead of from visible rows. Chosen.

## Decision

Option 3.

- **Anchors** are the visible ids a person or agent can jump to: in compact notes the fragment anchor
  `mdfy-v3-N-fK`, whose paired markers `open-fK`/`close-fK` bound the cited bytes; in speech notes the
  passage `speech-sA..speech-sB`, its first and last transcript segment, written in this pair form
  also when `A = B`; in PDF notes the section anchor `mdfy-smap-N-K`, bounded by its section markers.
  An item's anchors are all the anchors its evidence touches, not a shown selection, without repeats,
  in the numeric order of their ordinals (`K`; for speech `A`, then `B`), never in string order.
- **Exact evidence** of compact and speech items stays in the trailing index as `guide` and
  `guide-more` records keyed by the item's id, one per item, in header order. PDF facts keep their
  evidence objects in their records, as in fact version 1.
- **The readers' result keeps its shape.** The compact reader still returns `guide` entries with
  `id`, `kind`, `fields`, `links`, `evidence`, and the speech reader still returns `rows`; they are
  built from the header items. Search and the graph's seeds therefore keep working once they load
  the new reader; card types and the MCP `via` vocabulary do not change.
- The visible Contents rows keep their marker `<!--…-tN-->`, which names the header topic they show.

## Consequences

- No new record type in the index; the index's order changes from visible order to header order.
- Dates derived from facts and outcomes carry no index record of their own: a date names the items
  that state it and their anchors, and is checked through those items.
- A reader that wants only the header can follow anchors without the index; a reader that checks
  values needs the index, as today.
- If a later version drops the trailing index, this decision is superseded, not edited.
