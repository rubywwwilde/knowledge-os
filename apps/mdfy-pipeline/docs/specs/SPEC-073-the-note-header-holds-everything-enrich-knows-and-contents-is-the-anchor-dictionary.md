---
id: SPEC-073
title: The note's header holds everything Enrich knows, with the body anchors of every item; Contents is only the dictionary of topics to anchors; Brief and Outcomes leave the body
roadmap: R-04
status: ready
created: 2026-12-03
updated: 2026-12-03
---

Task: [T-089](../../tasks/done/T-089-the-note-header-holds-everything-enrich-knows.md).
Decisions: [DEC-074](../decisions/DEC-074-header-items-name-body-anchors-and-their-evidence-stays-in-the-index-by-item-id.md)
(what an anchor is, where exact evidence lives, readers keep their result shape) and
[DEC-075](../decisions/DEC-075-the-new-header-is-compact-version-6-speech-version-5-and-pdf-fact-version-2.md)
(the version markers). Source: the owner's decision of 2026-12-03 at the product level (translated:
"I would like as much as possible in the header"; "I would keep Contents, since it is the dictionary of
paired anchors"). The owner's clarification of 2026-12-03, given to a structured question in the product
session on the meaning of `summary` (translated: "Paragraph + summary_points"), settles that the
catalog's paragraph stays in `summary` and the Brief's statements go to `summary_points`. This
specification changes the writer side of
[SPEC-009](SPEC-009-compact-source-linked-markdown.md), [SPEC-011](SPEC-011-readable-timed-speech-guide.md),
[SPEC-020](SPEC-020-the-header-keeps-five-kinds-of-fact.md) (where facts are shown) and
[SPEC-058](SPEC-058-direct-terra-summary-for-native-markdown.md) (where its Brief goes) for new notes;
their grammars stay the reading rules of the earlier versions.

## Why

The graph module seeds its object extraction from the note's header and its outcomes, and saves a model
call whenever the seed already holds the facts. Today the facts, outcomes and Brief live in visible rows
of the body, and a reader has to parse three generated sections to get them. In the new form the header
holds them as records, each naming the body anchors that support it, and the body is the source with its
paired anchors and a Contents that maps topics to anchors.

## What is there today (checked by reading the code at `fbc04d2` on 2026-12-03)

Read: `notes.py`, `text_guide.py`, `compact_wire.py`, `compact_index.py`, `facts.py`, `section_render.py`,
`direct_summary.py`, `door_steps.py` (describe and packaging), `speech/guide.py`, `speech/brief.py`,
`speech/brief_rules.py`, `speech/guide_wire.py`, `speech/timeline.py`, `speech/timecodes.py` (in part),
`text_synthesis.py` and `text_source_review.py` (schemas and outcome fields), the offline readers in
`scenarios/`, `scenarios/replay_provider.py` (its header), `apps/search/src/kos_search/cut.py` and
`store.py`, `apps/server/src/PipelineSpeech.ts`, `PipelineResult.ts`, `McpPipeline.ts`,
`apps/web/src/noteContents.ts`, the graph module's note reader (another session's uncommitted work, not
in this base), DEC-009, DEC-010, DEC-023, SPEC-008/009/011/020/058/062/063, and notes written on invented
data by the build of 2026-12-02.

- **Three writers.**
  - The shared fragments writer (`text_guide.publish_text`, then `notes.enrich_note`) serves native
    text and Markdown, the direct summary, DOCX, pictures, PPTX, XLSX, CSV, HTML, EPUB and the
    development Docling route. It writes a YAML **flow mapping** header (`_compact_header`, one group of
    keys per line, last line `section_map_version: 4, evidence_version: 2, unmarked_body_sha256: …`),
    then `<!--mdfy-v3-N-guide-->` with `## Brief` (`bN` rows), `## Contents` (identity `kN` rows, topic
    `tN` rows `title · description · keywords`, nested `kN` fact rows), `## Outcomes` (`oN` rows
    `**kind** statement · Qualifier=Value`), then the fragments between paired markers
    `<!--mdfy-v3-N-open-fK--><a id="mdfy-v3-N-fK"></a>` … `<!--mdfy-v3-N-close-fK-->`, then the trailing
    index `<!--mdfy-v3-N-index … -->` whose `guide` records bind each visible row's fields to span ids,
    in visible order. Visible links are fragment-level `[§K](#mdfy-v3-N-fK)`. Identity rows come from the
    discovered credits (`source: credit`) and from identity facts (`source: fact`).
  - The speech writer (`speech/guide.py` `_publish`, `speech/timeline.build_enriched`) writes a
    **block** YAML header (`yaml.safe_dump`) with `speech_guide_version: 3`, the guide block
    `<!--mdfy-speech-guide-->` with `## Brief`, `## Contents`, `## Outcomes`, then `## Time Contents`
    (one row per five minutes), `## Transcript` (rows with `speech-sN` anchors) and the timeline index
    with `span` and `guide` records. Visible links are derived timecodes `[h:mm:ss–h:mm:ss](#speech-sN)`,
    at most three per row.
  - The PDF writer (`section_render`, `facts.finish_pdf`) writes a block header with
    `section_map_version: 1`, `fact_version: 1`, `section_toc` (sections with title, summary, keywords,
    claims, byte ranges and their shown `facts`, each record `{id: <section>.kN, kind, statement,
    evidence: [...], <field>: {value, evidence}}`), `document_credits`, and a visible `## Contents` with
    identity rows (native credits and identity facts, built by `facts.identity_rows`; credit rows have no
    id) and numbered section rows with nested fact rows. No Brief, no Outcomes, no trailing index.
- **Model requests.** Discovery returns fragments, signals and the five fact lists; synthesis returns
  the catalog (`doc_type`, `topic`, `summary`, `tags`, `people`, `organizations`, `places`),
  `chapters` (topics with facts by id), `synthesis.overview` (Brief) and `synthesis.outcomes`; source
  review edits them. Speech adds a nullable `kind` to overview items. The direct route asks once for
  statements with quotes. The header's `summary` is the catalog's paragraph (at most 2,000 characters);
  the Brief is a separate list.
- **Outcomes exist for text notes too**, not only speech: the five kinds `agreement`, `proposal`, `goal`,
  `action`, `open_question`, with `statement`, `modality`, `certainty` and optional `attribution`,
  `actor`, `due`, `condition`, `scope`.
- **Dates.** No explicit dates list exists. Dates are values of facts (`date` of event, requirement and
  identity; `period` of identity) and the `due` of outcomes.
- **DEC-009** (speech): a Brief row keeps its kind only when an outcome of the same kind has a statement
  span overlapping the Brief row's statement span; the writer clears unmatched kinds (`_typed_brief`) and
  every reader (`guide_wire`, the offline speech reader, `PipelineSpeech.ts`) refuses an unmatched one.
- **Caps** bind the writer, not the reader (DEC-010); what each does at its bound is in "Caps" below.
- **A layout rule** in `door_steps.py` refuses a fragments-route note whose first guide heading is below
  physical line 20 (`section_map_limit`, from SPEC-009).
- **YAML.** PyYAML (YAML 1.1 resolver) leaves strings such as `1e3` and `0o17` unquoted, and the host
  parses note headers as YAML 1.2 (`PipelineResult.ts`), which reads them as numbers. This is a latent
  defect of today's headers too (`tags`, `people` and other strings).
- **Range dispatch.** `guide_wire.py` (`version >= 2` at its Brief-kind and kind-match checks,
  `version != 3` for fact rows), `speech_note_reader.py` (`version >= 2` for timecode tokens, `version == 3`
  for fact rows) and `PipelineSpeech.ts` (`version >= 2`, `version === 3`, `version !== 1`) dispatch by
  ranges that would put version 5 into earlier rules.
- **Host schema.** `SpeechHeaderFields` is an Effect `Struct`; on decode it drops keys it does not list.

Not checked: the web Note panel's rendering beyond `noteContents.ts`; how Obsidian displays a flow
mapping header (only that it is valid YAML); the graph module's code beyond its note reader; notes outside
the repository's fixtures and the invented evidence named above.

## What we build

### Which notes get the new form

| Family | Writer | Marker today → new | Generated body today → new |
|---|---|---|---|
| Native text and Markdown, DOCX, pictures, PPTX, XLSX, CSV, HTML, EPUB, Docling (development) | fragments writer | `section_map_version: 4` → `6`; `evidence_version: 2` stays | Brief, Contents with facts, Outcomes → Contents of topics only |
| Direct summary (`summary_method: direct_v1`) | fragments writer, one request | `4` → `6` | Brief and outline Contents → outline Contents only |
| Speech | speech writer | `speech_guide_version: 3` → `5` | Brief, Contents with facts, Outcomes → Contents of topics only; Time Contents and Transcript unchanged |
| PDF (text, scan, hybrid) | PDF writer | `fact_version: 1` → `2`; `section_map_version: 1` and `evidence_version: 1` stay | Contents with identity rows, summaries, keywords and fact rows → Contents of section titles only |

Base (conversion-only) notes do not change. Numbers 5 (compact) and 4 (speech) are skipped (DEC-075).
The PDF Contents grammar changes while `section_map_version` stays 1: readers tie the new grammar to
`fact_version: 2`.

### The header

All the header keys of today stay, with their meanings. New keys come right after the catalog keys
(`doc_type`, `topic`, `summary`, `tags`, `people`, `organizations`, `places`, `enriched_by`,
`summary_method`) and before every other key of today that follows them (`eligible_runs`, PDF's
`evidence_version`, `document_credits`, `section_map_version`, `fact_version`, `section_toc`; the compact
version line stays last). Each new key is written only when it has at least one item, in this order:

1. `summary_points` — what the Brief showed, one record per statement:
   `{id: bN, kind?, statement, anchors}`. `kind` only in speech notes, only where DEC-009 keeps it.
   `summary` stays the catalog's paragraph, as the owner's clarification of 2026-12-03 decided
   (translated: "Paragraph + summary_points").
2. `topics` — what the Contents topic rows showed: `{id: tN, title, description, keywords?, anchors}`.
   `keywords` is a list of strings; the direct route's outline topic has `description` `Строка N` as
   today, no keywords. PDF notes have no `topics` key: their sections stay in `section_toc`.
3. `facts` — every fact the Contents showed, identity first, then content facts:
   `{id: kN, kind, topic?, statement?, <values>, anchors}`. `kind` is one of `identity`, `event`,
   `quantity`, `requirement`, `target` (SPEC-020). Compact and speech: the order and numbering of today
   (`facts.sequence`: identity rows by group title, author, date, period, party, each group by smallest
   span id; then content facts per topic in topic order); `topic` is the `tN` id the fact was nested under
   (absent for identity); `statement` is absent for identity; values use the field names of SPEC-020 in
   its order (`title`, `force`, `target`, `value`, `amount`, `date`, `author`, `period`, `party`,
   `role`), each a string. PDF: see "PDF facts".
4. `outcomes` — what the Outcomes section showed, for every family that has outcomes (text and speech):
   `{id: oN, kind, statement, attribution?, actor?, due?, condition?, scope?, modality?, certainty?,
   anchors}`, field order as listed, values strings.
5. `dates` — derived by code, no model request: one record per distinct date literal among the
   published items' `date` and `period` (facts) and `due` (outcomes), compared after whitespace is
   collapsed: `{id: dN, date, items, anchors}`. `date` is the literal as the source wrote it, not
   normalized; `items` lists the ids that carry it, in header order; `anchors` is the union of those
   items' anchors, in anchor order. Numbered in order of first appearance in header order.

**What stays out of the header**, by choice: the fragments' claims, concepts, mentions and cues, and the
compact `credit` records (they stay in the trailing index, where they are today); the facts that the caps
trim or drop (counted in the log, as today); the speech timeline. The header holds what the generated
sections showed, plus `dates`.

**Common rules.**
- Every item of `summary_points`, `topics`, `facts`, `outcomes` and `dates` has a non-empty `anchors`
  list. Compact and speech ids are `bN`, `tN`, `kN`, `oN`, `dN`, unique, numbered from 1 per letter
  without gaps; the letters are those of the rows they replace, so a reader of today's `guide` entries
  finds the same ids. PDF fact ids follow the same rule (`kN`, see "PDF facts").
- **Anchors** (DEC-074), one rule for the writers, the offline readers, `guide_wire` and
  `PipelineSpeech.ts`:
  - compact: the fragment anchor `mdfy-v3-N-fK`, matching `^mdfy-v3-(0|[1-9][0-9]*)-f[1-9][0-9]*$`;
  - speech: the passage `speech-sA..speech-sB`, matching `^speech-s[1-9][0-9]*\.\.speech-s[1-9][0-9]*$`,
    `A ≤ B`, written in this pair form also when `A = B` (`speech-s4..speech-s4`). An item's passages are
    all the passages that `timecodes`' grouping (its `GAP_MS` and `PASSAGE_MS`) forms from the segments of
    all the item's evidence spans, before the ranking that keeps three for display;
  - PDF: the section anchor `mdfy-smap-N-K`, matching `^mdfy-smap-(0|[1-9][0-9]*)-[1-9][0-9]*$`: every
    section whose byte range holds a byte of the item's evidence.
  - An item's anchors have no repeats and are in the numeric order of the ordinals (`K`; speech `A`, then
    `B`), never in string order (`f2` before `f10`).
- Values are plain YAML strings with the source's characters; the visible-row escaping into decimal
  entities (`&#46;`) is not applied in the header.
- **Quoting rule** (both writers, every string value of an enriched note's header, the existing keys
  `tags`, `people`, `organizations`, `places`, `topic`, `summary`, source keys such as `docx_properties`
  included): a string is written plain only when its plain form resolves to that same string under both
  the YAML 1.1 resolver (PyYAML) and the YAML 1.2 core schema; otherwise it is quoted (single quotes, or
  the double quotes the image dumper already uses). The 1.2 core patterns that PyYAML leaves plain today
  and must now be quoted are numbers with an exponent and no dot (`1e3`, `2E-5`), `0o` octals (`0o17`)
  and any other string the 1.2 core schema reads as null, bool, int or float. Implemented once, in a
  string representer of the module's literal header dumper, used by the compact header, by the speech
  header and by the PDF header.
- **The speech base header stays byte-identical.** `timeline.read_base` re-renders a base note's header
  and compares bytes, and `describe` re-derives a kept note's base digest for its provenance check. So
  the base header, and the base keys at the head of an enriched speech header, are rendered exactly as
  today (today's `yaml.safe_dump` call, `sort_keys=False`, `allow_unicode=True`, the default line
  width). The keys from `speech_guide_version` on are dumped by the literal dumper with the quoting
  rule, with the same `allow_unicode=True` and default width, and appended as further lines of the same
  block mapping. A test renders the base header of every speech golden and of the AC-1 recording at base
  and at the build and finds the bytes equal, and `read_base` accepts the version-5 notes of AC-1.
- **YAML style.** Compact notes keep the flow mapping. Each new list key opens a flow sequence on its own
  line and each item is one flow mapping on its own line, written like today's other keys (`width`
  infinite, the literal dumper, no aliases); `eligible_runs` and `summary_method` stay one line each:

  ```
    summary_points: [
      {id: b1, statement: '…', anchors: [mdfy-v3-0-f1]},
      {id: b2, statement: '…', anchors: [mdfy-v3-0-f1, mdfy-v3-0-f2]}
    ],
  ```

  The first two lines (source keys) and the last line (version keys) keep today's layout. Speech and PDF
  notes keep block YAML (`sort_keys=False`): lists of records are block sequences.
- The header stays one header: exactly two fence lines `---`; no line inside the header equals `---`
  or `...`. It parses with PyYAML `safe_load` and with the host's YAML 1.2 parser (`strict`,
  `uniqueKeys`, no alias expansion) to the same values; every value written as a string reads back as
  that string in both.
- Obsidian: the flat keys (`doc_type`, `topic`, `summary`, `tags`, `people`, `organizations`, `places`)
  stay scalars or lists of scalars; the new nested keys are shown by Obsidian as raw text, which the
  owner accepted.

### PDF facts (fact version 2)

- `section_toc` entries lose `facts`; everything else in them stays (title, summary, keywords, claims,
  byte and page ranges, `anchor`).
- Top-level `facts` lists:
  1. the identity rows of today, in the order `facts.identity_rows` returns them (group title, author,
     date, period, party; in a group by source position, then tie key). A credit-sourced row becomes
     `{id, kind: identity, source: credit, <field>: {value, evidence}, anchors}` with the value and the
     evidence object of its `document_credits` item. A fact-sourced row is its fact version 1 record,
     with `source: fact` and `topic` (the key of the section it was kept in); it is listed only here, not
     again among the content facts;
  2. the content facts, section by section in `section_toc` order, in a section in today's kept order
     (position, then tie key): the fact version 1 record with `topic` set to its section's key.
- Every record keeps its fact version 1 body (values `{value, evidence}`, the `evidence` list where it has
  one) and gets `id` `k1`, `k2`, … in the list's order (the section-local id `<section>.kN` is not
  kept) and `anchors`.
- `document_credits` stays in the header unchanged; search's credit cards and the identity check read it.
- `dates` as for the other families, from the records' `date` and `period` values.
- The visible Contents: the section rows `N. [title](#mdfy-smap-N-K)` only.

### The body

- The source between its paired anchors, the trailing index (compact) or timeline index (speech) and
  the PDF section markers stay as today.
- The guide block keeps its framing markers and holds only `## Contents`:
  - compact: `- {title} [§K](#mdfy-v3-N-fK)… <!--mdfy-v3-N-tM-->`, one row per topic, the links being
    the topic's `anchors` in anchor order, the title escaped as today, no description, keywords, indent
    or fact rows;
  - speech: `- {title} {timecodes} <!--mdfy-speech-tM-->`, timecodes chosen by today's rule (at most
    three); `## Time Contents` and `## Transcript` follow, unchanged byte for byte;
  - PDF: `N. [title](#mdfy-smap-N-K)` per section.
- No generated `## Brief` or `## Outcomes` section and no `bN`, `kN`, `oN` row in the body. A heading
  of that text inside the source stays where the source has it.
- At least one topic row (compact and speech) or section row (PDF), as today.
- The trailing index keeps its grammar. Its `guide` and `guide-more` records follow the header items,
  one per `summary_points`, `topics`, `facts` and `outcomes` item, in header order, with field-level span
  ids exactly as today. `dates` have no record. Every span is used, as today.
- The layout rule of line 20 becomes: in a compact note the `summary` key (or, without it, the first new
  list key) starts by physical line 20 (`section_map_limit` otherwise); the Contents heading has no line
  bound.

### How a reader checks an item against the source

For an item with id X: the index record `guide X` gives span ids per field; each span's bytes are read
from its fragment (compact) or segment (speech); the item's `anchors` must equal the anchors those spans
derive by the rule above; each fact value must hold literally in the text of its field's spans
(SPEC-020's literal rule, the same code); a statement is checked only for its spans. A PDF record is
checked against its evidence bytes, its anchors against the sections holding them, a credit-sourced
identity record against its `document_credits` item. A date is checked through each item it names: the
item has that literal in `date`, `period` or `due`.

### DEC-009 in the new form

The writer keeps a speech summary point's `kind` only when an outcome of that kind has a statement span
overlapping the point's statement span, as today (`brief_rules.matched_kinds` over the header items'
index records). Every speech reader refuses a version-5 note with a typed point without such an outcome.

### Caps

The same numbers as today, applied to the header items that replace the rows, with the same handling. B is
the transcript's UTF-8 bytes, E the eligible bytes.

| Item | Bound | At the bound, as the code does today |
|---|---|---|
| speech `summary_points` | `min(12, 2 + B // 1000)` | It is the answer schema's `maxItems`: a longer answer is invalid, asked once more (SPEC-065), then the description fails `section_map_invalid`. A count over it after review fails `section_map_limit` (`speech/guide._publish`). |
| speech `topics` | `min(24, 2 + B // 500)` | As speech `summary_points`. |
| text `summary_points` / `topics` / `outcomes`, speech `outcomes` | 128 / 512 / 512 / 512 | Schema maxima: invalid answer, asked once more, then `section_map_invalid`. No length dependence; outcomes have no other cap. |
| content `facts` per topic | 8 | Schema maximum of `chapters[].facts`: as above. |
| content `facts` per note | `min(48, 4 + E // 500)` | Trimmed round-robin (first fact of each topic, then the second…), counted `facts_trimmed`; duplicates dropped, counted `facts_duplicate`; the note is published. |
| identity `facts` | title 1, date 1, period 1, authors 8, parties 12 | Dropped, counted `identity_dropped` (later title or date facts, title/date facts that conflict with a credit — `identity_conflict` —, fact-sourced rows over the group's bound); authors, periods and parties are de-duplicated; credit-sourced rows are not capped. The note is published. |
| direct `summary_points` | 12 | Schema maximum: the answer is refused as today. |
| direct `topics` (outline) | 64 | The first 63 headings and the last one are kept; the note is published. |
| `dates` | none of its own | Bounded by the items above. |

The discovery bounds per window (content facts `min(16, 6 + chars // 1000)`, identity 6) are request-side
and unchanged. A reader does not refuse a note over a cap (DEC-010).

### Model requests

Unchanged: the same requests, prompts and schemas byte for byte, the same number per phase. Only
rendering moves. `FINAL_PROMPT`, `text_editorial.PROMPT`, `FINAL_SCHEMA`, `EDITORIAL_SCHEMA`, the
review schema, the discovery and fact prompts, the speech overlay and `DIRECT_SUMMARY_PROMPT` are not
edited.

### Earlier notes and `again`

- Every reader reads compact 3 and 4, speech 1, 2 and 3 and PDF fact version 1 by their own rules,
  unchanged. Compact 5 and speech 4 are refused as unknown versions. Range checks that would take
  version 5 into earlier rules (`version >= 2`, `version != 3`, `version !== 1` in `guide_wire.py`,
  `speech_note_reader.py` and `PipelineSpeech.ts`) are rewritten as explicit lists of versions.
- Nothing rewrites a stored note in place. `POST /v1/notes/{sha256}/again` (and speech
  `"step": "describe"`, which reads the kept note through `guide_wire.read_note`) publishes the new
  version; the earlier version's bytes remain whatever the store keeps for history today.

### Log

- `NOTE_HEADER_WRITTEN` (importance 9, emitted once per enriched note by the packaging step of each
  writer, with the item's digest): `family` (`compact`, `speech`, `pdf`), `version` (6, 5, 2),
  `summary_points`, `topics`, `facts`, `facts_identity`, `outcomes`, `dates`, `anchors` (distinct
  anchors cited), `header_bytes`, `header_lines`, `quoted` (string values the quoting rule quoted
  beyond PyYAML's own). Counts only.
- `TEXT_NOTE_PACKAGED` replaces `guide_heading_line` with `summary_line` for version 6.
- `SPEECH_GUIDE_VALIDATED` says `guide_version=5`. `SPEECH_REFERENCES_SELECTED` keeps its keys; in
  version 5 `rows` counts the header items with an index record (`b`, `t`, `k`, `o`) and `shown` the
  timecodes shown in Contents; `typed_brief` and `brief_kind_unmatched` count summary points.
  `TEXT_GUIDE_VERIFIED` and `HEADER_FACTS_PUBLISHED` keep their keys and meanings.
- The host relays the new event and keys (`decodePipelineTrace` allowlist in
  `apps/server/src/PipelineProcess.ts`, and `tests/fixtures/host_vocabulary.json`).

### Readers: what each must do

| Reader | Where | Change |
|---|---|---|
| Compact offline reader | `scenarios/compact_note_reader.py` `read_note` | Accept 6: header items, Contents of topic rows only, index records in header order, anchors by the rule; refuse a generated Brief/Outcomes or `b`/`k`/`o` row in v6. Return the same keys; `guide` entries (`id`, `kind`, `fields`, `links`, `evidence`, and `indent` true for content facts) are built from header items; content fact entries also carry `topic`; add `dates`. 3 and 4 unchanged. |
| Speech offline reader | `scenarios/speech_note_reader.py` `read_speech_note` | Accept 5 by an explicit list; `rows` built from header items with the same keys (`section` `brief`, `contents`, `fact`, `outcomes` as before; `visible` the item's values; `tokens` its anchors); Contents topic rows checked against `topics`; DEC-009 check over items. |
| Speech writer-side reader | `src/memory_os/speech/guide_wire.py` `read_note` | Accept 5 by an explicit list (the writer reads its own bytes back; `again step=describe` reads kept notes of 1, 2, 3 and 5); the range checks named above become lists. |
| PDF offline reader | `scenarios/pdf_note_reader.py` | Accept fact version 2: top-level `facts` (order, ids `kN`, `source`, `topic`), anchors by the rule, credit-sourced identity records equal to `document_credits`' native items, `dates`, and a visible Contents of section rows only; refuse the mutations of AC-5. |
| Search cards | `apps/search/src/kos_search/cut.py` | Dispatch compact on `section_map_version in (3, 4, 6)`. Compact and speech cards still come from the readers' entries, so their types and the MCP `via` values (`brief`, `contents`, `fact`, `outcome`) do not change; `dates` get no card; topic context titles come from `topics`. `cut_pdf` reads the header itself: for fact version 2 it makes one `fact` card per top-level `facts` record except credit-sourced identity records (their values are already `credit` cards from `document_credits`, as today), with the text of today (statement, then values) and the unit of its first evidence byte, card id the record's `kN`; section and credit cards as today; fact version 1 exactly as today. `CUT_VERSION` in `apps/search/src/kos_search/store.py` stays 4, because the cut of every existing note is unchanged (AC-9); if the build changes any earlier note's cut, it becomes 5 and the index is rebuilt. |
| Host speech check | `apps/server/src/PipelineSpeech.ts`, `PipelineResult.ts` | `speech_guide_version` literals 1, 2, 3, 5. `SpeechHeaderFields` gains optional `summary_points`, `topics`, `facts`, `outcomes`, `dates` with their schemas (a `Struct` drops unlisted keys, so without this the check never sees them). For 5: Contents topic rows only; header items checked (ids, anchors re-derived from spans by the rule, literal rule, DEC-009, every span used, index in header order). The catalog check of an unenriched note includes the new keys. Version branches become explicit lists. Text and PDF headers: no change (the host checks no version there). |
| MCP | `apps/server/src/McpPipeline.ts` `read_note`, `Search.ts` | No parsing: bytes in pages; only sizes change. The repository's `docs/mcp-schema.md` says "summary point" where it says "Brief". |
| Web Note panel | `apps/web/src/noteContents.ts` | Accept the version-6 digest line; guide starts with `## Contents`; one control per topic row, jumping to the lines its index spans cite; keep version 4 as today. |
| Graph seeds (another session; hand-over, not built here) | the graph module's `extraction/note.py` | It loads the compact reader by path from its own checkout (`parents[4]/mdfy-pipeline/scenarios`): it gets the new reader when that checkout has this change. With the reader's `guide` shape kept, `build_seeds` keeps working: identity `title`/`date`/`party`+`role`, event and requirement `date`, outcome `kind`/`statement`/`actor`/`due`. It may take `dates` from the result instead of collecting dated facts. Its fixture `text_v4/facts.md` stays valid; a `text_v6` golden is added beside it, and its stub reader's result gains `topic` and `dates`. No 80% threshold logic was found in its source; the product layer's threshold is not in this reader. |
| Scenario checks and tests | `scenarios/check_*.py`, `tests/` | Assertions on `## Brief`, `## Outcomes`, versions `in (3, 4)` / `== 4` / `== 3` follow the new version; earlier goldens stay and new ones are added (see AC-9). |

## Acceptance criteria

Acceptance uses invented data only (the synthetic persona's files, kept outside the repository; never the
owner's material). Model behaviour is accepted with real calls to OpenAI models only: the text role and
the page role at the OpenAI endpoint as configured today (pictures and scanned PDFs need the page role);
speech recognition runs on the local recognizer; search's `embed` and `rerank` run on the local runtime,
or search runs by words only when no embed job is configured — no other cloud model is called. "Base"
below is the commit this build starts from; when the meeting-type work lands first, it is that commit.

**Replay wiring** (AC-2, AC-4, AC-7, AC-8): a standalone `memory-os serve` per build, started with
`scenarios/service_env.py` (no models file), its `MEMORY_OS_TEXT_ENDPOINT`, `MEMORY_OS_PAGE_ENDPOINT` and
`MEMORY_OS_SPEECH_TEXT_ENDPOINT` set to the `base_url` of `scenarios/replay_provider.py`, the same model
names in record and replay, and the invented recordings' digests in `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`.
The recording is made once by running the **base** build in `record` mode against the OpenAI endpoint
(real calls) on the AC-1 inputs; the base and new builds are then run in `replay` mode on the same inputs.
A changed request shows as an unknown request (HTTP 503) and fails AC-8. The older recordings in
`tests/fixtures/replay/` are not used.

### AC-1 · A new enriched note of every family carries its new version marker and a header both YAML parsers read the same way

- **Verified by:** one invented file per family (TXT, Markdown, Markdown on the direct route, DOCX,
  picture, PPTX, XLSX, CSV, HTML, EPUB, text PDF, scanned PDF, a short recording) placed in a watched
  folder of the running app with real model calls; each note read from the app and parsed with PyYAML
  `safe_load` and with the host's YAML 1.2 parser. The Docling route and hybrid PDF are covered by tests
  only. The quoting rule: a writer test per writer over string values `1e3`, `2E-5`, `0o17`, `0x1F`,
  `+12`, `.inf`, `.NaN`, `True`, `null`, `~`, `2026-12-03`, `1_000`, `12:30`, placed in `tags`, `people`,
  a fact `amount`, an outcome `due`, a summary point and a PDF fact value; and one speech note made by
  the replay wiring (a standalone `serve` of the new build, not the app) from the AC-1 recording's
  answers, edited so that a tag is `1e3` and one summary point's whole statement is `1e3` (values the
  literal rule does not check); its bytes, read from `GET /v1/notes/{sha256}`, are given to the host's
  note check (`verifyNote` with `validateSpeechBody`) by a server test.
- **Passes when:** compact families show `section_map_version: 6, evidence_version: 2`, speech
  `speech_guide_version: 5`, PDF `fact_version: 2`; both parsers give equal values and every one of the
  listed strings reads back as the same string in both; the host's check accepts the replayed speech note and reads the tag and the statement as the string
  `1e3`;
  the note has exactly two `---` fence lines before the body and no header line equals `---` or `...`;
  the flat keys are scalars or lists of scalars.
- **Trace:** one `NOTE_HEADER_WRITTEN` per note with the right `family` and `version`; `quoted` ≥ 2 for
  the replayed speech note.

### AC-2 · The header holds every item the earlier form showed, with its evidence, nothing lost or added

- **Verified by:** the replay wiring above, for each family of AC-1 except the scanned PDF and the
  picture if their page requests do not replay identically (then they are compared on the real run's
  counts only); the base note's rows compared with the new note's header items by a script.
- **Passes when:** count of base `bN` rows = `summary_points`, `tN` = `topics`, `kN` = `facts` (identity
  included), `oN` = `outcomes`, per note; ids, kinds, statements, titles, descriptions, keywords,
  qualifiers and fact values are equal after removing the visible entity escaping; each content fact's
  `topic` is the topic it was nested under; each item's index record binds, per field, spans with the
  same bytes as the base row's record (span ids may renumber); the catalog keys are equal; PDF: the base
  identity rows and section facts equal the new `facts` in order and values. For every real-call note of
  AC-1 the header counts equal `NOTE_HEADER_WRITTEN`, and `facts`/`facts_identity` equal
  `HEADER_FACTS_PUBLISHED`'s `facts`/`identity_rows`; compact `summary_points`/`topics`/`outcomes` equal
  `TEXT_GUIDE_VERIFIED`'s `overview`/`chapters`/`outcomes`.
- **Trace:** `NOTE_HEADER_WRITTEN` counts equal the header counts.

### AC-3 · Every header item's anchors resolve in the body and its values occur in the source it cites

- **Verified by:** the updated offline readers and an independent script on every note of AC-1 and AC-2.
- **Passes when:** every item has non-empty `anchors` matching its family's pattern, without repeats, in
  numeric order; each anchor exists in the body (compact: the `open-fK`/`close-fK` markers and `<a id>`;
  speech: segments A and B exist and `A ≤ B`; PDF: the section markers); the anchors equal those derived
  from the item's index spans (PDF: from its evidence bytes) by the rule; every fact value holds
  literally in its field's spans (PDF: in its evidence quote); every `dates` literal equals a `date`,
  `period` or `due` of each item it lists, and every such literal of a published item is in `dates`;
  0 failures.
- **Trace:** none beyond the reader's result.

### AC-4 · Contents is only the dictionary of topics to anchors, and no Brief or Outcomes is generated

- **Verified by:** the notes of AC-1 and the readers; for the speech note, the replay wiring.
- **Passes when:** the guide block holds only `## Contents`; its rows are one per `topics` item (PDF: one
  per section) in header order, each showing the title and the links of its anchors (speech: today's
  timecodes), with no description, keywords, indent, `kN`/`bN`/`oN` row or `**kind**`; a source that
  contains its own `## Brief` heading keeps it in its fragment; a speech note's `## Time Contents` and
  `## Transcript` are byte-equal to the base build's for the same recording and replayed answers.
- **Trace:** none.

### AC-5 · A malformed new note is refused by every strict reader, and the forgiving readers degrade quietly

- **Verified by:** mutations of a v6, a v5 and a PDF fact-version-2 golden: an anchor to a missing
  fragment, segment or section; anchors that differ from the spans; anchors in string order (`f10`
  before `f2`); a one-segment speech passage written `speech-s4`; a fact value not in its spans; a
  generated `## Brief` or `## Outcomes` section; a Contents row with a description; a typed speech point
  without a matching outcome; compact version 5; speech version 4; a duplicate item id; a `guide` record
  out of header order; a PDF credit identity record that differs from `document_credits`.
- **Passes when:** the compact reader, the speech reader, `guide_wire.read_note`, the PDF reader (its
  mutations) and `PipelineSpeech.ts` refuse each with a stable reason; search cuts the note by headings
  with its refusal named; the web panel shows no controls and no error.
- **Trace:** the host's existing `invalid_note_header` / `invalid_speech_timeline` outcome for speech.

### AC-6 · The speech kind check of DEC-009 is carried by the header

- **Verified by:** a real-call invented recording in which one speaker proposes, both agree aloud, and
  one promises a dated action; and two replayed answers, one typing a summary point that an outcome of
  its kind overlaps, one typing a point that no outcome overlaps.
- **Passes when:** the real note has at least one typed summary point and each typed point has an outcome
  of its kind whose statement span overlaps (if the model types none in two recordings, this is recorded
  and the replayed matching case stands for it); the replayed matching point keeps its `kind`; the
  unmatched point is published without `kind` with `brief_kind_unmatched=1`; all speech readers accept
  the three notes.
- **Trace:** `SPEECH_REFERENCES_SELECTED typed_brief=… brief_kind_unmatched=…`.

### AC-7 · Counts stay within today's caps on long sources, and each cap acts as the code does today

- **Verified by:** a real-call invented recording whose transcript is at least 11,000 bytes; a real-call
  invented text of at least 22,000 eligible bytes; and tests with scripted answers for each row of the
  caps table.
- **Passes when:** the recording's `summary_points` ≤ `min(12, 2 + B // 1000)`, `topics` ≤
  `min(24, 2 + B // 500)` and content facts ≤ `min(48, 4 + B // 500)` (26 at B = 11,000); the text's
  content facts ≤ 48; in both, ≤ 8 facts per topic and identity within its bounds; scripted cases: a speech review result with 13
  summary points at B ≥ 10,000 fails `section_map_limit` and the base note stays readable; 60 grounded
  content facts over 8 topics (at most 8 each) at E = 22,000 publish exactly 48 with `facts_trimmed=12` and every topic
  keeping at least its first fact; three title facts without a title credit publish one title with
  `identity_dropped=2`; 10 distinct fact-sourced authors publish 8 with `identity_dropped=2`; a direct outline of
  70 headings publishes 64 topics whose last is the 70th heading; an answer with 13 direct statements is
  refused as today.
- **Trace:** real text note `HEADER_FACTS_PUBLISHED facts_cap=48` with `facts` ≤ 48; real recording
  `HEADER_FACTS_PUBLISHED facts_cap` = `min(48, 4 + B // 500)` with `facts` ≤ that cap; scripted facts
  case `facts_cap=48 facts_trimmed=12 facts=48`; scripted identity cases `identity_dropped=2`; failing
  speech case `MEDIA_BOUNDARY_FAILED stage=speech_description_packaging reason=section_map_limit`, as
  today.

### AC-8 · The model requests do not change

- **Verified by:** the replay wiring (base recording replayed to the new build) on the AC-1 inputs, and
  SHA-256 digests of `FINAL_PROMPT`, `text_editorial.PROMPT`, `FINAL_SCHEMA`, `EDITORIAL_SCHEMA`, the
  review schema, the discovery and fact prompts and schemas, the speech overlay and
  `DIRECT_SUMMARY_PROMPT`, computed at base and at the build (where the meeting-type work's pins exist,
  they hold too).
- **Passes when:** the replay provider counts 0 unknown requests for the new build and the same number of
  requests per phase as the base build; the digests are equal.
- **Trace:** equal `SECTION_MODEL_REQUEST` counts per phase.

### AC-9 · Earlier notes still read as before

- **Verified by:** the earlier-version notes, which exist or are created at base before the change:
  existing `tests/fixtures/text_v4/facts.md`, `speech_v2/*.md`, `speech_v3/*.md`, `pdf_facts/facts.md`,
  `apps/server/src/fixtures/speech-meeting-{base,v1,editorial}.md`; created at base and added as fixtures:
  one version-4 note per compact family of AC-1 written by the base build from the replayed answers, a
  version-3 compact note (a base-build version-4 note without fact rows, its version set to 3), and the
  base build's fact-version-1 notes of the text and scanned PDF. Each is read by every reader; search's
  golden cut; the graph's `text_v4` fixture through the new compact reader; the web panel on a version-4
  note in a real browser.
- **Passes when:** every reader accepts every earlier note; the readers' results for them equal the base
  build's; search's units and cards for them equal the base build's (so `CUT_VERSION` stays 4); the web
  panel shows the same controls for the version-4 note.
- **Trace:** none.

### AC-10 · `again` moves an earlier note to the new version, and nothing else rewrites stored notes

- **Verified by:** a running service holding notes written by the base build (a version-4 text note, a
  version-3 speech note, a fact-version-1 PDF); the new build started on the same store; the notes read
  before and after start; then `again` on each (speech also with `"step": "describe"`).
- **Passes when:** before `again` the stored notes' bytes and digests are unchanged; after `again` each
  note carries the new version and passes AC-3 and AC-4; the speech describe step reuses the kept
  transcript.
- **Trace:** `again`, `SPEECH_BASE_REUSED` for speech, then `NOTE_HEADER_WRITTEN`.

### AC-11 · The app and its readers serve the new notes

- **Verified by:** the running app with the notes of AC-1: the MCP `read_note` tool; MCP search (local
  runtime or words only, as stated above) for a fact value and an outcome statement of a new text note
  and for a fact value and a credit of the new text PDF; the host's check of the new speech note; the
  Note panel in a real browser.
- **Passes when:** `read_note` pages join to bytes whose SHA-256 equals the stored note's; search finds
  the new text note with `via` `fact` and `outcome`, and the new PDF with `via` `fact` (its passage the
  section unit holding the fact's first evidence byte) and `credit`; the speech item reaches the host's
  accepted outcome; the Note panel shows one control per Contents row of a version-6 text, PPTX and XLSX
  note, and each jumps to the cited source lines.
- **Trace:** the host's `OUTCOME` accepted for the speech item; search's request log.

### AC-12 · The new log events are written and relayed

- **Verified by:** the logs of the AC-1 run on the running app.
- **Passes when:** every enriched note has one `NOTE_HEADER_WRITTEN` with the keys listed under "Log",
  counts only, relayed by the host with no dropped keys; compact notes log `TEXT_NOTE_PACKAGED` with
  `summary_line` ≤ 20.
- **Trace:** as stated.

## Scope of change

**May change:** `notes.py` (header writing, the quoting representer), `text_guide.py`, `compact_wire.py`,
`compact_index.py` (order of guide records), `facts.py` (rendering and PDF placement, not choice),
`section_render.py`, `door_steps.py` (packaging, PDF fields, line rule), `direct_summary.py` only where it
hands Brief rows to packaging, `speech/guide.py` (`GUIDE_VERSION`, `_publish`), `speech/timeline.py`
(header dumping), `speech/timecodes.py` (exposing the grouping), `speech/guide_wire.py`,
`speech/brief_rules.py` (only to take items), the offline readers in `scenarios/`, the scenario checks and
tests, golden fixtures (added, not replaced), `apps/search/src/kos_search/cut.py` and its tests,
`apps/server/src/PipelineSpeech.ts`, `PipelineResult.ts`, `PipelineProcess.ts` (allowlist) and their
tests, `apps/web/src/noteContents.ts` and its tests, the repository's `docs/mcp-schema.md`, the module's
`AGENTS.md`, `docs/architecture/MAP.md`, and SPEC-063's card wording by an in-place correction named in
the task's work log (DEC-063 is not edited: the card vocabulary does not change).

**Must not change:** model requests (see "Model requests"), `description.py`, `text_synthesis.py`,
`text_editorial.py`, `text_type.py`, `text_source_review.py` schemas and prompts, the readers' rules for
earlier versions, the source bytes, paired markers, index grammar, the speech timeline, the store schema,
`apps/search/src/kos_search/store.py` (unless AC-9 forces `CUT_VERSION` 5), the graph module's code
(another session's), `model_config.py`. Repository files name no machine, path, person or the owner's
material.

**Keeps working:** every earlier note in every reader; `again`; search over old and new notes; the MCP;
the host's acceptance of speech results; the web panel for version-4 notes; the graph's seeds once its
checkout has the new reader.

**Overlap with uncommitted work in other working copies** (both start from `fbc04d2`):
- The meeting-type work (a separate type request decides `doc_type`; then per-call time limits) touches
  `speech/guide.py` (`_Dispatch.ask`, imports), `description.py`, `text_synthesis.py`, new `text_type.py`,
  `apps/server/src/PipelineProcess.ts` and `Pipeline.test.ts`, `tests/fixtures/host_vocabulary.json`,
  `docs/LESSONS.md`, and these tests and scenarios, which script model answers: `tests/header_fact_cases.py`,
  `tests/speech_guide_harness.py`, `test_door_models.py`, `test_pptx_describe.py`, `test_sheet_describe.py`,
  `test_speech_golden_notes.py`, `test_text_route.py`, `test_text_encoding_route.py`,
  `test_text_synthesis.py`, `test_discovery_recovery.py`, `test_speech_native_unchanged.py`,
  `test_speech_row_selectors.py`, `scenarios/check_semantic_text.py`, `check_text_acceptance.py`,
  `check_text_host_versions.py`, `check_watched_text.py`, `speech_controlled_provider.py`,
  `speech_egress_audit.py`, `text_watch_egress.py`. This change does not touch its source files except
  `speech/guide.py` (a different function), `PipelineProcess.ts` (the same allowlist: both sides only add
  entries) and `host_vocabulary.json` (both add keys). Resolution: whichever lands second rebases; in
  shared tests the type request's scripted answer is kept and the expected note shape is this change's;
  `doc_type` is decided by the type request and written to the same header key under the new version;
  AC-8 counts the type request on both sides when it is present.
- The graph module's work changes `model_config.py` only (it adds a job and changes a search consent
  check); no overlap with this change. Its note reader is the hand-over row above.

## Open questions

- [non-blocking] Topic descriptions and keywords move into `topics` in the header, so Contents shows
  titles only. Recommended default: as chosen; the alternative keeps `title · description` visible.
  Only the owner can ask for more on the visible line.
- [non-blocking] `dates` keep the literal as written, with no calendar normalization (SPEC-020: nothing
  computed or resolved). A normalized form would need a resolver and a reference date. Recommended
  default: literal only; owner's word for a normalized form.
- [non-blocking] Caps are today's numbers and handling; outcomes stay without a length cap. Recommended
  default: unchanged. A new cap (for example on outcomes of long recordings) is the owner's.
- [non-blocking] What the owner will see change in the app and in Obsidian: the Note panel loses the
  direct note's Brief controls and every fact control of text, PPTX, XLSX and CSV notes (it builds
  controls for `[tk]` rows today); topic descriptions and keywords leave the visible line; the Contents
  starts below a header that can run to hundreds of lines (the line-20 rule now binds `summary`, not
  Contents). Showing header items as panel controls would be a later change. Recommended default: accept,
  as the owner's decision implies; the product session tells him.
- [non-blocking] PDF is in this change (fact version 2) to keep "Contents has no fact rows" true for
  every note. If the Orchestrator wants a smaller first cut, the PDF parts of AC-1 to AC-5, AC-9, AC-10
  and AC-11 can be a separate task; nothing else depends on them.
- [non-blocking] The app's author gets a notice of the new form from the product session; no step waits
  for an answer.

- [non-blocking] AC-1's replayed speech case: an edited answer changes every later request that carries
  it (the final synthesis answer is part of the source review's request, `text_source_review.review_guide`),
  so `scenarios/replay_provider.py` would answer those 503. Edit only the last answer whose content no later
  request carries (a review answer that revises the statement and the catalog), or use a forwarding
  provider that tampers one answer in flight, as `scenarios/speech_controlled_provider.py` does.

Read once by a Verifier on 2026-12-03 and corrected by 23 findings in that reading and its confirmation
(6 blocking, 17 non-blocking), checked against the code at `fbc04d2`. The blocking finding on the meaning
of `summary` was answered by the owner on 2026-12-03 (option A; translated: "Paragraph + summary_points").
No blocking line remains.
