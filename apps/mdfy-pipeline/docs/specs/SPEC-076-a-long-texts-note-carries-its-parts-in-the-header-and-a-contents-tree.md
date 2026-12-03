---
id: SPEC-076
title: A long text's compact note carries its parts in the header and its Contents as a tree of parts and topics, as optional keys of version 6
roadmap: R-04
status: ready
created: 2026-12-03
updated: 2026-12-03
---

Task: [T-097](../../tasks/done/T-097-a-long-text-note-carries-its-parts-in-the-header-and-a-contents-tree.md).
Decision: [DEC-078](../decisions/DEC-078-parts-ride-on-compact-version-6-as-optional-keys.md) (optional keys
on version 6, no new version; what a part's anchors are). This specification amends
[SPEC-073](SPEC-073-the-note-header-holds-everything-enrich-knows-and-contents-is-the-anchor-dictionary.md)
(the compact form of version 6) and leaves every other part of it as written. Source: the product layer's
owner decision of 2026-12-03 on long texts (translated: "Yes, by my scheme": Contents of a long text is
assembled by code from all its sections as a tree of parts and topics and grows with the text; the model
writes only the summaries of parts and of the whole), and the long-text synthesis specification,
built in another working copy and not in this tree, which fills these keys. The names are the ones that
specification proposes in its section "The note"; this one decides its blocking question on the format.

## What is there (checked by reading this working copy on 2026-12-03, SPEC-073 built over `fbc04d2`)

- `text_guide.publish_text` builds the header items from `fields["chapters"]` and `fields["synthesis"]`
  through `header_items` (`ITEM_KEYS` = `summary_points`, `topics`, `facts`, `outcomes`, `dates`) and
  renders Contents with `compact_wire.render_wire(..., topics_only=True)`: one unindented row per topic.
  It writes `eligible_runs` for a note of kind `text` only when it has `summary_method`, and always for
  other kinds.
- `notes._compact_header` writes every key in `header_items.ITEM_KEYS` as a flow sequence of one flow
  mapping per line, in the order of the dict `publish_text` returns; a new key listed there is written the
  same way without a change to `notes.py`.
- `compact_index.FIELDS` and the reader's own `FIELDS` are the field vocabulary of `guide` records;
  `QUALIFIERS` and `FACT_FIELDS` are slices of it (`[4:11]`, `[11:]`). There is no `summary` field.
  `speech/guide_wire.py` imports the same `FIELDS` and limits each row kind's fields by its own `_ALLOWED`,
  and refuses a version-5 speech header in which any `ITEM_KEYS` key is not a list.
- `scenarios/compact_note_reader.py` (version 6) refuses any indented Contents row, builds guide entries from
  `ITEM_ORDER` in header order, and requires each entry's anchors to equal the fragments of its index spans.
- `apps/search/src/kos_search/cut.py` makes cards from the reader's guide entries by the letter of their id
  (`CARD_TYPES`: `b`, `t`, `k`, `o`); an entry of another letter gets no card.
- `apps/server/src/PipelineResult.ts` checks a text note's header only by the YAML 1.2 parse and the
  `Struct` of the source keys (unlisted keys dropped); it reads no compact body.
- `apps/web/src/noteContents.ts` serves compact notes of kind PPTX, XLSX and CSV, and of kind `text` only with
  `summary_method` and `eligible_runs`; a version-6 text note without them, and every DOCX, HTML, EPUB or
  picture note, gets no controls (its own test pins this on `text_v6/facts.md`). In version 6 it accepts
  only unindented `tN` rows; any other row in Contents gives no controls at all.
- `NOTE_HEADER_WRITTEN` counts every `ITEM_KEYS` name. `parts` is already a counter key in the host's
  trace allowlist (`PipelineProcess.ts`) and in `tests/fixtures/host_vocabulary.json`.
- `MAX_SECTIONS` (`section_map.py`) is 2,048: discovery's total of fragments. The note's content-fact cap
  (`facts.plan_rows`, at most 48, round-robin over chapters) is applied inside `publish_text`.
- The graph module's note reader (another working copy) reads guide entries of letters `k` and `o` only.

## What we build

### The header

Two optional keys of compact `section_map_version: 6` (DEC-078). A note without parts has neither and is
byte for byte what SPEC-073 writes.

- **`parts`**, written only when the writer is given parts, right after `topics` and before `facts`
  (header order: `summary_points`, `topics`, `parts`, `facts`, `outcomes`, `dates`):
  `{id: pN, title, summary?, anchors}`, keys in this order, one flow mapping per line as SPEC-073's other
  lists.
  - `id`: `p1`, `p2`, … in order, without gaps or repeats.
  - `title`: always present. `summary`: optional (a part whose summary the long route withholds keeps its
    title and its topics). Each present value is a non-empty string, whitespace collapsed, no control
    characters, written by SPEC-073's quoting rule. No length bound in the note (the request that writes
    them sets one).
  - `anchors`: the fragment anchor of the part's first fragment and of its last, `[mdfy-v3-N-fA,
    mdfy-v3-N-fB]` with `A < B`; a part that spans one fragment has the one anchor `[mdfy-v3-N-fA]` (no
    repeats, DEC-074). The first fragment is the smallest fragment any of its topics' anchors names, the last
    the largest.
- **`part`** on a topic, right after its `id`: `{id: tN, part: pM, title, description, keywords?, anchors}`.
  When `parts` is present every topic has `part`; when it is absent no topic has it.
- **Membership.** Every part has at least one topic. The topics of `p1` come first, then those of `p2`, and
  so on: the sequence of the topics' `part` values is non-decreasing and starts at `p1`, and each next value
  is the same part or the next one. Parts do not overlap: the last fragment of `pN` is smaller than the first
  fragment of `pN+1`. Fragments between parts, if any, are allowed (no coverage rule; the long route covers
  every fragment).
- `dates` take nothing from parts. `summary`, `summary_points`, `facts` and `outcomes` are unchanged.

### The Contents tree

With `parts`, the guide block's `## Contents` holds, for each part in order, its part row and then its topic
rows indented by two spaces; topic numbering runs on across parts:

```
## Contents

- {part title} [§A](#mdfy-v3-N-fA) [§B](#mdfy-v3-N-fB) <!--mdfy-v3-N-p1-->
  - {topic title} [§A](#mdfy-v3-N-fA) <!--mdfy-v3-N-t1-->
  - {topic title} [§B](#mdfy-v3-N-fB) <!--mdfy-v3-N-t2-->
- {part title} [§C](#mdfy-v3-N-fC) <!--mdfy-v3-N-p2-->
  - {topic title} [§C](#mdfy-v3-N-fC) <!--mdfy-v3-N-t3-->

```

- A part row is `- {title} {links} <!--{prefix}pM-->`: the title escaped as topic titles are, the links
  exactly the part's `anchors` (one or two), nothing else. The summary is not shown.
- A topic row is SPEC-073's row with the two-space indent in front, and only under a part row. With any
  part row, the first Contents row is a part row.
- Without `parts`, Contents is SPEC-073's: no part row and no indent.
- **How a reader checks it.** The part rows, in order, equal the header `parts` (ids, titles, links equal
  to `anchors`); the topic rows after part row `pM` and before the next part row are exactly the topics
  whose `part` is `pM`, in header order; every visible link is active, in visible order (as SPEC-073).

### The part record in the trailing index

One `guide` record per part, keyed by the part's id, with `kind` null:
`["guide","pN",null,{"title":[span ids],"summary":[span ids]}]`, the `summary` field present exactly when
the header part has `summary` (and `guide-more` continuations when the line passes 2,048 bytes, exactly as for
other items). The records follow the header order: after the last topic record and before the first fact
record.

- Each bound field is non-empty: the spans that support the part's title and, when present, its summary.
- Every span of a part's record lies in a fragment from the part's first to its last fragment. This
  replaces, for parts only, SPEC-073's rule that an item's anchors equal the fragments of its spans
  (DEC-078): a part's anchors are a range, derived from its topics.
- No literal check applies to a part's title or summary (they are model-written, as topic titles are).
- The index field vocabulary gains `summary`, appended at the end of `FIELDS` in the writer and in the
  reader; `QUALIFIERS` and `FACT_FIELDS` are pinned to their present names, so no earlier rule widens. An
  earlier version's record or a topic, fact or outcome record with a `summary` field is refused as today
  (its fields must equal the item's).

### The writer renders parts when given them

`publish_text` (and so every route of the fragments writer) takes optional parts in its `fields`; this
change builds their header, rendering and index. The long-text synthesis specification only supplies the
data and edits no rendering or reader line (see "Overlaps").

Input, `fields["parts"]`, a list in order; each part is
`{"title": str, "summary"?: str, "chapters": [first, last], "evidence": [...], "title_evidence"?: [...],
"summary_evidence"?: [...]}`:

- `chapters`: 1-based inclusive positions in `fields["chapters"]`; the first part starts at 1, each next one
  at the previous `last + 1`, the last ends at `len(fields["chapters"])`.
- Evidence objects have the shape of a chapter's (`fragment_id`, `source: native`, `start_byte`,
  `end_byte`, `quote`). `title` binds `title_evidence` when given, else `evidence`; `summary`, when given,
  binds `summary_evidence` when given, else `evidence`. The long route sends `evidence` only, which then
  binds both.
- **Out-of-range spans are dropped.** A resolved span outside the part's fragments (for example one that
  source review's overlapping windows carried in from a neighbouring part) is dropped from that field and
  counted; the writer refuses only when a field is left with no span.
- The writer refuses with `section_map_invalid` (a `SectionMapError`, which the describe step reports as
  `DESCRIPTION_FAILED reason=section_map_invalid`): `fields["parts"]` that is not a list, or an empty list; a
  part with no chapters; positions that skip, overlap, run backwards or do not cover every chapter; parts
  whose fragment ranges overlap (a chapter of one part citing a fragment at or past the first of the next);
  evidence that does not resolve; a field left with no span after the drop; a title missing, empty or not a
  string; a summary given but empty or not a string.
- Without `fields["parts"]` the writer's output is unchanged.
- The facts are chosen as today (`facts.plan_rows`, round-robin over chapters, at most 48 per note); this
  change does not make that choice part-aware. Spreading facts over parts is the long route's, by
  pre-selecting each chapter's facts in its own files before `publish_text` is called.

### Caps

SPEC-073's caps table stays, with two lines added:

| Item | Bound | At the bound |
|---|---|---|
| `topics` in any compact note | 2,048 (`MAX_SECTIONS`) | The writer fails `section_map_limit`. Topics a model chose stay bounded at 512 by the schema maximum, unchanged. |
| `parts` | none of its own | At least one topic each, so at most the topics' count. |

The content-fact cap stays 48 per note for long texts too (today's caps stand by the owner's decision). The
answer schemas' maxima (128 summary points, 512 topics, 512 outcomes), the prompts and the request digests
pinned by SPEC-073's AC-8 (`tests/fixtures/request_pins.json`) do not change. Readers refuse no note over a
cap (DEC-010).

**A known limit, not changed here.** The Note panel shows at most 2,000,000 characters. A note near 2,048
topics may have a header of roughly 1.2–2 million characters (an estimate at 0.6–1 KB per topic, not
measured); its body, and with it the topic controls' citations, would then fall past the display limit. At
600 topics this does not arise.

### Readers

| Reader | Change |
|---|---|
| Compact offline reader (`scenarios/compact_note_reader.py`) | Version 6 accepts `parts` and topic `part` by the rules above and checks the Contents tree and the part records. Its result for a parts note: the guide entries gain one entry per part (`id` `pN`, `kind` None, `fields` `{title}` or `{title, summary}`, `indent` False, `evidence`) in header order after the topics; a part entry's `links` are its first and last fragment numbers (a range, one number for a one-fragment part), not the fragments its spans cite as for other entries; each topic entry gains `part`; the result gains `parts` (the header items). For a note without parts the result is SPEC-073's, without a `parts` key or `part` fields. Refuses the mutations of AC-4 with a stable reason. |
| Search (`apps/search/src/kos_search/cut.py`) | Topics, facts, outcomes and summary points are cut as today. A part gets one card of the existing type `contents` (card id `pN`, text `title · summary`, or the title alone when it has no summary; its unit that of its first span), so the MCP `via` vocabulary does not change. A unit's context is `topic · part title · topic title · sheet` for a parts note; as today otherwise. `CUT_VERSION` stays 4: no earlier note's cut and no cut of a note without parts changes. |
| Host (`PipelineResult.ts`) | No code change: the YAML 1.2 parse covers the new keys and the text `Struct` ignores them. A server test gives a parts note to `verifyNote`. |
| Web Note panel (`apps/web/src/noteContents.ts`) | The panel keeps the kinds it serves. For a version-6 note of kind PPTX, XLSX or CSV, and of kind text with `summary_method` and `eligible_runs`, it accepts the tree: part rows are shown as text and are not controls; topic rows are controls as today, indented exactly when the Contents has part rows, and a topic control's text carries its indent (`"  - {title}"`). Rules it checks: with any part row the first row is a part row; part rows are numbered `p1…` in order, each well formed with one or two increasing links within the note's fragments, each followed by at least one topic row whose links lie between its first and last link; one part's last link is smaller than the next part's first. Any fault in Contents still gives no controls and no error. A parts note of kind text without `summary_method`, DOCX, HTML or EPUB shows its tree as plain text with no controls, as such notes do today. Version 4 and version 6 without parts: as today. |
| MCP schema (`docs/mcp-schema.md`) | Wording only: the guide rows searched include "a Contents part"; `via` values are unchanged; the schema documents no header keys. |
| Graph seeds (another working copy; note only) | No change expected: it reads guide entries of letters `k` and `o`; part entries and the topic `part` field are ignored. |
| Speech and PDF readers, `PipelineSpeech.ts` | No change of their own; `parts` is a compact key, which the speech and PDF writers never write. The shared constants reach them: `NOTE_HEADER_WRITTEN family=speech` and `family=pdf` gain `parts=0`; `guide_wire`'s list check over `ITEM_KEYS` now also refuses a version-5 speech header whose `parts` is not a list; `summary` in `FIELDS` reaches `guide_wire` without widening anything, since its `_ALLOWED` limits each row kind's fields. |

### Log

- `NOTE_HEADER_WRITTEN` gains `parts`, the count of `parts` items (0 without), in every family, since its
  counts follow `ITEM_KEYS`; `anchors` counts the part anchors among the distinct anchors cited. It also gains
  `part_spans_dropped`, the count of part evidence spans dropped as out of range (0 without parts). The host
  already relays `parts` as a counter; `part_spans_dropped` is added to the host's trace allowlist
  (`PipelineProcess.ts`) and to `tests/fixtures/host_vocabulary.json` as a counter.
- No other event changes here. `TEXT_NOTE_PACKAGED groups` is the long-text synthesis specification's.

## Acceptance criteria

All criteria are model-free: notes are written by the writer from scripted fields, as SPEC-073's module tests
do, and by hand; invented data only.

- **Small parts golden**, committed beside `tests/fixtures/text_v6/`: 9 topics over 9 fragments in 3 parts,
  one part of one fragment, one part without a summary, written by the writer.
- **Long parts note**, generated at test time by the writer from a seeded generator (not committed): 600
  topics over 600 fragments in 65 parts.
- **Panel kinds.** The notes the web panel is tested on (AC-6) are written by `publish_text` with kind PPTX or
  CSV (the Implementer's choice, on a base note the module's converter writes from an invented source), so
  they carry `eligible_runs`; a small and a 600-topic one, generated the same way.
- **Baseline (for AC-2).** Before the first code edit of this change, the Implementer records outside the
  repository, in the evidence folder named in the task's work log: the SHA-256 of every version-6 note the
  module tests and `tests/header_fact_cases.py` write, and search's `cut_note` units and cards for each, as
  JSON. AC-2 compares against that record.

### AC-1 · The writer renders given parts into the header, the Contents tree and the index

- **Verified by:** module tests calling `publish_text` and `enrich_note` with scripted `fields` including
  `parts` for the small golden and the long note, the long route's shape included (`evidence` only, no
  `title_evidence` or `summary_evidence`, one chapter per fragment) and one part whose `evidence` holds a span
  in a neighbouring part's fragment; both parsed with PyYAML `safe_load` and with the host's YAML 1.2 parser
  (by the existing stand-in of `tests/test_note_header.py` and by the server test of AC-5).
- **Passes when:** header order is `summary_points`, `topics`, `parts`, `facts`, `outcomes`, `dates`; ids
  `p1…p65` and `t1…t600` without gaps; every topic has `part` after `id`, the membership rule holds; each
  part's anchors are its first and last fragment (one anchor for the one-fragment part); the part without a
  summary has no `summary` key and its index record binds `title` only; Contents has one part row per part,
  each followed by its indented topic rows, links equal to the anchors; the index has a `guide` record `pN`
  per part after the topic records, every span inside the part's fragments, both fields bound to the
  `evidence` spans when only `evidence` was given; the neighbouring span is dropped and the note published;
  both parsers give equal values; the long note is published (no `section_map_limit`).
- **Trace:** `NOTE_HEADER_WRITTEN family=compact version=6 topics=600 parts=65` for the long note;
  `topics=9 parts=3` for the small golden; `part_spans_dropped=1` for the case with the neighbouring span.

### AC-2 · A note without parts, every earlier note and every request stay as they were

- **Verified by:** the writer at the build run on the same scripted inputs as the baseline, compared with the
  baseline record; SPEC-073's earlier-notes test (`tests/earlier_notes.py`, `fixtures/earlier_results.json`);
  the byte-pinned `text_v6/facts.md`; the request pins test (`tests/request_pins.py`); `cut_note` on the same
  notes compared with the baseline record.
- **Passes when:** every version-6 note in the baseline has the same SHA-256; every earlier note reads with
  results equal to `earlier_results.json`; every request digest equals `request_pins.json`; search's units
  and cards for the baseline notes equal the record and `CUT_VERSION` is 4.
- **Trace:** `NOTE_HEADER_WRITTEN` of a note without parts has `parts=0`, `part_spans_dropped=0` and every
  other key and value as before.

### AC-3 · The writer refuses parts it cannot render and topics over 2,048

- **Verified by:** module tests calling `publish_text` with: `fields["parts"]` = `None`; an empty `parts`;
  positions that skip a chapter, overlap, run backwards or stop short of the last chapter; a part with no
  chapters; valid positions whose fragment ranges overlap (a chapter of `p1` citing a fragment later than the
  first of `p2`); evidence that does not resolve; a part whose every span lies outside its fragments; a title
  missing, empty or not a string; a summary given but empty or not a string; 2,049 topics.
- **Passes when:** each fails with `SectionMapError` reason `section_map_invalid`, and the 2,049 topics with
  `section_map_limit`; no note is written.
- **Trace:** through the describe step, `DESCRIPTION_FAILED reason=section_map_invalid` (or `section_map_limit`).

### AC-4 · The compact reader returns the parts and refuses every malformed tree

- **Verified by:** `read_note` on the small golden and the long note, and on hand-made mutations of the small
  golden:
  - header: a topic without `part` while `parts` is present; a topic with `part` in a note without `parts`;
    a topic `part` naming no part (`p9`); part ids `p1, p3`; a duplicate `pN`; a part item with an extra key
    or with keys out of order; a part's anchors not its first and last fragment (one inside, one past, `f3`
    and `f3` repeated, string order); parts out of order; overlapping parts; a part with no topic; a topic of
    `p1` after a topic of `p2`;
  - Contents: a topic row not indented under its part; an indented row in a note without parts; a part row
    in a note without `parts`; a part row whose title differs from the header; a part row whose links differ
    from its anchors; a part row missing from Contents;
  - index: a part's `guide` record missing, out of header order, with `title` unbound, or with a span
    outside the part's fragments; `summary` bound in the record but absent from the header, and present in
    the header but not bound; a `summary` field in a topic's record.
- **Passes when:** both notes are accepted, the result holds `parts` equal to the header, one part entry per
  part in header order after the topics with `links` its range, and `part` on each topic entry; each mutation
  is refused with a stable reason, 0 accepted.
- **Trace:** none beyond the reader's result.

### AC-5 · Search and the host read a parts note

- **Verified by:** `cut_note` on the small golden, the long note and three of AC-4's mutations; a server test
  giving the long note to `verifyNote` as a text note.
- **Passes when:** the cut holds today's units and cards for topics, facts, outcomes and summary points,
  plus one `contents` card per part (65 for the long note), with text `title · summary`, or the title alone for
  the part without a summary; fragment units' context includes their part's title; each mutation is cut by
  headings with its refusal named; `verifyNote` accepts the long note.
- **Trace:** none.

### AC-6 · The web Note panel shows the tree with a control per topic

- **Verified by:** `apps/web` tests of `noteContents` on the small and the 600-topic PPTX- or CSV-kind parts
  notes, on the small text golden, on a note without parts and on mutations (an unindented topic row under a
  part, an indented row without parts, a part row first preceded by a topic row, a part row with three links,
  a part row with no topic row after it, `p2` before `p1`, two parts whose link ranges overlap); and the Note
  panel in a real browser in the running app showing the 600-topic PPTX- or CSV-kind parts note. How the note
  reaches the app is the Verifier's choice, recorded in the evidence: the page's note response substituted
  with the note's bytes (as the previous re-acceptance of the panel did), or the note placed in the stand's
  pipeline store.
- **Passes when:** a PPTX- or CSV-kind parts note gives one control per topic row (9 and 600) and none for
  part rows, each topic control's text carrying its indent and jumping to the lines its index spans cite; the
  small text golden gives no controls, as text notes without `summary_method` do today; in the browser the 65
  part titles show as text with their topics indented under them, and a click on a topic control of the first,
  a middle and the last part shows its cited source lines; each mutation gives no controls and no error; a
  version-4 note and a version-6 note without parts give the controls they give today.
- **Trace:** none.

## Scope of change

**May change** (this working copy): `src/memory_os/header_items.py` (`parts`, topic `part`, `ITEM_KEYS`,
counts), `text_guide.py` (`publish_text`: parts input, the span drop, part rows, part records in header
order, the 2,048 bound), `compact_wire.py` (the tree rendering), `compact_index.py` (`FIELDS` gains
`summary`, slices pinned), `scenarios/compact_note_reader.py`, tests and fixtures (the small parts golden
added, none replaced; the long note's generator), `apps/search/src/kos_search/cut.py` and its tests,
`apps/web/src/noteContents.ts` and its tests, a server test for `verifyNote`,
`apps/server/src/PipelineProcess.ts` and `tests/fixtures/host_vocabulary.json` (the one counter
`part_spans_dropped`), the repository's `docs/mcp-schema.md`, the module's `docs/architecture/MAP.md`.

**Must not change:** prompts, schemas and request digests (SPEC-073 AC-8 pins); `notes.py`; `facts.py`; the
speech and PDF writers and readers (beyond the shared constants named under "Readers"); `PipelineResult.ts`
code; `apps/search/src/kos_search/store.py` (`CUT_VERSION` stays 4); the readers' rules for compact 3 and 4;
the bytes of any note without parts. Repository files name no machine, path or person.

**Keeps working:** every note SPEC-073 accepted, in every reader, with the same result; search over them;
the host's checks; the web panel's controls for them; the graph's seeds.

### Overlaps with the long-text synthesis working copy

- That specification lists `text_guide.py`, `section_render.py`, `compact_wire.py`, `notes.py`,
  `header_items.py`, `scenarios/compact_note_reader.py`, `tests/test_note_header.py` and its fixtures, and
  the readers outside the module, for "the note's rendering and readers for `parts`". With this specification
  built, that work only fills `fields["parts"]` (with `evidence` binding title and summary) and the chapters
  (one per fragment, each with its pre-selected facts) before `publish_text` is called, in its own files; it
  edits none of the files above (`section_render.py` is the PDF writer and is not touched by either). Its
  notes are read with this change's compact reader. Whichever lands second rebases; the shared test file is
  `tests/test_note_header.py` only if that work adds cases there.
- That specification's AC-6 expects `docs/mcp-schema.md` to name `parts` and `part`, and search to keep each
  topic's part on its card. Here the schema changes its wording only (it documents no header keys), and
  search gives each part a `contents` card and puts the part's title in its units' context. That session
  aligns its AC-6 with this.

## Open questions

- [non-blocking] Part rows are not controls in the Note panel: a jump to a part's start needs a reference
  to a fragment's first line, which the panel does not have; its first topic's control is on the next line.
  Recommended default: accept; a part control is a later change. The owner sees part titles as plain lines.
- [non-blocking] The owner's long texts are mostly TXT, Markdown and DOCX, and the panel gives no controls to
  a version-6 note of kind text without `summary_method`, nor to DOCX, HTML or EPUB notes, with or without
  parts. Whether the panel should give them controls (deriving runs as the reader's `eligible_start` does) is
  a later task, not this one; recommended default: propose it to the owner as its own task.
- [non-blocking] A part is found in search as a `contents` card. A separate `via` value `part` would change
  the MCP vocabulary and `docs/mcp-schema.md`. Recommended default: `contents`.
- [non-blocking] The content-fact cap stays 48 per note for long texts (today's caps stand by the owner's
  decision). Raising it for long notes needs his word; recommended default: keep 48 until he asks.
- [non-blocking] DEC-078 departs from DEC-074's anchor rule for parts only; DEC-074's header should gain
  `amended_by: DEC-078` (an edit for the Orchestrator).

Read once by a Verifier on 2026-12-03 and corrected by its findings (3 blocking, 12 non-blocking; the
Enrich session's answer on the fit taken in): a part's `summary` became optional, with its record binding and
the reader, search and web cases; the web panel's served kinds are stated, AC-6 runs on PPTX- or CSV-kind
parts notes and text-kind notes keep no controls (a later task is an open question); AC-2 compares against a
baseline recorded before the first edit; `evidence` binds both title and summary when the long route sends
only it; out-of-range part spans are dropped and counted (`part_spans_dropped`) rather than refused; the fact
cap stays 48 and facts over parts are the long route's; the shared constants' reach into speech and PDF, the
web panel's rules, the part entry's range `links` and further malformations are stated; the 600-topic note is
generated at test time and is shown in a real browser; the display limit near 2,048 topics is stated; the
long-text session aligns its AC-6. The Enrich session's answer closed the open question on part evidence and
the refinements of names. No blocking line remains.
