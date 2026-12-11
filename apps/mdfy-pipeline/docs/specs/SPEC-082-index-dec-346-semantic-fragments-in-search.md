---
id: SPEC-082
title: Index anchored semantic fragments with source locations in Search
roadmap: R-07
status: ready
created: 2026-12-05
updated: 2026-12-05
---

## What we build

Search reads the published note produced by the Harness, resolves each semantic anchor to the
corresponding text, and constructs a JSON fragment bound to that note version. It indexes one or
more bounded Search units per fragment. A result opens the exact passage in the published note
and can point to the original page, slide, sheet cell or transcript time when that location has
verified provenance. The current index is built from notes by version and remains reproducible.

Today the [Search child](../../../search/docs/child-interface.md) takes `note_content_id`, `epoch`
and `markdown` on `PUT /v1/notes/{contentId}`. The current readers know earlier note formats.
Static inspection of the new trial output selects the existing heading fallback. The converter's
`CHUNKS` are proposals for the model segmenter. The published anchors describe the final semantic
fragments. The agent's working `fragments.json` is diagnosis for a run. Its `chars` field and the
working directory are unsuitable as a durable interface.

### Read the published note

Select the reader only for `enrich_format_version: 1` in the leading YAML envelope. The companion
Harness specification draft defines `source_sha256`, `source_bytes`, a blank line after YAML,
an LF-framed guide ending with `<!--mdfy-v3-N-guide-end-->`, and the first opening marker
immediately after the guide end. Use that one framing rule. Validate one marker namespace,
ordered nonempty payloads, paired markers and a single matching HTML anchor ID on each opening
line. Anchor IDs are unique. Generated marker lines end with LF.

Concatenate only the bytes inside the marker pairs. The publisher places source separators in
the preceding payload and leading source bytes in the first. Bytes between marker pairs are
a framing failure. Use `source_bytes` to remove at most the sole framing LF at the end of the
last payload and only when the result has no final LF. Verify the resulting byte length and
SHA-256 before exposing source ranges. The original line endings inside the payloads remain
literal. Verify the published note's `note_content_id` from `markdown` as the existing `PUT`
already does. The original file's `content_id`, canonical Markdown `source_sha256` and published
`note_content_id` name three different byte streams.

Apply existing readers to older formats and keep heading fallback for unversioned trial
output. For a versioned note, verify that the trusted envelope's original-file `sha256` matches
the path `content_id`, normalizing the prefix according to the existing note contract. A mismatch
is HTTP 409 `source_content_mismatch` and does not write an index row. An incorrect outer
`note_content_id` still gives HTTP 409 `note_digest_mismatch`. A valid outer digest with an
unrecognized format version, broken framing or a failed `source_sha256` restore takes the
fallback with a reader refusal. Fallback results carry only locations the fallback can
independently establish. A verified note with refused optional metadata indexes from Markdown
and reports that refusal separately.

### Semantic fragment record

Build one logical JSON object per validated semantic anchor. Identify it by original content ID,
published note content ID and anchor. The two ranges are zero-based half-open UTF-8 byte spans. A
`note_range` selects payload bytes between the marker lines, excluding any final framing LF.
`source_range` selects the exact same text after restoration. The example uses abbreviated
digests and offsets for a fictional note.

```json
{
  "content_id": "sha256:original-file…",
  "note_content_id": "sha256:published-note…",
  "source_sha256": "sha256:canonical-markdown…",
  "anchor": "mdfy-v3-0-f3",
  "note_range": {"start_byte": 1200, "end_byte": 1220},
  "source_range": {"start_byte": 720, "end_byte": 740},
  "text": "Valve pressure rose.",
  "metadata": {
    "title": "Valve pressure",
    "heading_path": ["Inspection", "Pressure"],
    "topic_ids": ["t2"],
    "mention_ids": ["m1"],
    "keywords": ["pressure"],
    "locations": [
      {"kind": "page", "number": 3, "source_range": {"start_byte": 720, "end_byte": 740}}
    ]
  }
}
```

`text` is the exact decoded slice. Topic and mention IDs point to entries in the same published
note. Resolve links using the entry's `anchors`, deduplicate references and keywords in note
order, and omit an invalid link. This supplies semantic context with no new model call during
reading or assembly. Keep the document-level title, author, date, summary and document type in
the note. Topic keywords help retrieval through the existing indexed context and cards.

For this reader map the validated literal `mentions[].name` for registry types `Person`,
`Organization` and `Place` to the existing note-level `people`, `organizations` and `places`
filters, using the current exact-term normalization. The mention must have at least one valid
anchor. Other registry types can appear as typed mention references on results. They do not
feed those filters. The new header supplies no `tags` terms. Topic keywords are searchable
context and never satisfy a `tags` filter.

Map validated `summary_points[].statement`, `topics[].title` / `description` / `keywords`,
and `outcomes[].statement` to the existing Brief, Contents and outcome card families. Create
one card for each unique entry ID and valid anchor. It targets the first search unit of that
anchor, including when a long fragment was split. Card IDs incorporate the entry ID and
anchor. The general note summary continues to use the existing note card. Discard links to
unknown fragments and leave unrelated units without that entry's attribution.

### Source metadata and delivery

The mandatory path stays the Markdown `PUT` used by the host today. It yields verified ranges,
text, anchor links to topics and mentions, and heading context from actual Markdown headings.
Use a heading on or before the first content of the fragment when the path is unambiguous. An
optional verified title is the semantic title generated for the fragment. If unavailable, use
the relevant literal heading as context and omit the semantic title. Do not derive physical
locations from a heading that happens to say "Page 3" or "Slide 2".

The pipeline publisher owns the optional metadata. It assembles and validates it outside the
Harness, then stores it beside the accepted note in pipeline SQLite, keyed by `(content_id,
note_content_id)`. When metadata is available at publication, the note, metadata and
`note_written` event commit together in the accepted epoch. Markdown and its digest stay
independent of the optional object. Rejected or superseded outputs produce no metadata.
A valid note can publish while metadata is unavailable. Harness scratch files stay outside
the publication contract.

For a later fill, the publisher checks that the same note version is still current and has
no accepted metadata. The fill writes the object and a durable `fragment_metadata_written`
event in one transaction. The event has the item ID, epoch, note digest and metadata digest.
An identical retry is a no-op. A different object for an occupied slot is refused and a
superseded version receives no fill. Consumers read the currently committed note version after
the notification.

The existing authenticated internal pipeline note read returns the optional object as
`note.fragment_metadata` for exactly the note in that response. The host reads the Markdown
and metadata together through its internal note view and forwards the object alongside
`markdown` on the existing Search `PUT`. Search advertises support for version 1 as
`capabilities.fragment_metadata_versions` on its existing status route, with
`capabilities.max_note_request_bytes` reporting its request body limit. The host omits the
object for a child without metadata support. Earlier producers and callers can use the
Markdown-only contract. The public note read continues to use its current projection.

### Publication order and feed compatibility

The upgraded pipeline advertises a persistent `publisher_id` for its SQLite change stream.
Its internal note read returns `publication_seq`, the sequence of the last `note_written`
that selected the returned note, from the same snapshot. A metadata fill keeps that sequence.
Conversion and description may publish different note hashes in one epoch and get different
sequences. For upgraded publication, the host sends `publication: {publisher_id, seq}` on the
same `PUT`. An ordered `PUT` is required for metadata ingestion. Serialize intake, including
metadata fills, under the Search index's writer transaction and compare the order against the
stored publication for that content. An older sequence is an ignored stale write. The same
sequence may replay the same note or fill its missing metadata. A different note digest at
the same sequence is HTTP 409 `publication_conflict`. A higher sequence may replace the note
even when its epoch is the same. A legacy `PUT` still indexes unordered content and can replay
the same bytes of an ordered note. It cannot replace an ordered row or roll back its epoch.

The host pins the publisher identity when it prepares the ordered Search index through
`kos-search prepare --index DIR --publisher-id ID`. Search rejects an ordered `PUT` for another
publisher identity. Before `prepare`, the host runs the read-only `kos-search capabilities`
command on the candidate child executable. It requires a successful JSON reply advertising
`ordered_publication: true` and metadata version 1. A command that is unavailable or whose
reply cannot be read is treated as legacy. The host opts into ordered publication only when
both that child and the pipeline advertise the protocol. Otherwise it uses the original
`prepare` invocation and sends the original three-field Markdown `PUT`, omitting both
`publication` and `fragment_metadata`. A capable child's plain `prepare` opens a legacy-mode
index and rebuilds an index previously bound to an ordered publisher. Earlier children keep
their usual index version checks.

If the host detects a different SQLite stream, it stops the old child and prepares its derived
index for the new publisher identity before starting the next child. Preparing for a changed
identity rebuilds the derived index. Old in-flight requests cannot write into the new child.
On one stream, retries and startup reconciliation refetch the current note snapshot instead
of replaying a previously captured request body.

The pipeline status advertises support for the new feed projection. A capable host requests
`GET /v1/changes?include_fragment_metadata=1` when following the global feed and decodes the
`fragment_metadata_written` event there. The default feed and all per-item history projections
omit that event, so older decoders and the per-step history checker still see their existing
sequence of processing events. Cursors advance over hidden events on every projection, and
pagination does not lose an ordinary event that follows a hidden one. An earlier host against
a newer pipeline continues to use the default projection. The metadata event affects Search
reconciliation only and does not reopen or change a completed processing step.

The envelope has `version: 1`, `sha256` and `json`. The publisher stores the UTF-8 JSON in
`json` and computes `sha256` as `sha256:` followed by the hash of those exact bytes. The host
forwards the string unchanged, so escaping and key order in the outer request do not alter
the digest. The encoded object contains `content_id`, `note_content_id`, `source_sha256` and
`fragments`. Each fragment entry has `anchor`, `source_range` and optional `title`,
`heading_path` and `locations`. At least one metadata field is present. The base Markdown
size limit and overall request size limit still apply.

For upgraded requests the existing success reply has an optional `publication_outcome`
(`applied`, `unchanged` or `stale`) and `metadata` with `outcome` (`accepted`, `unchanged`,
`refused` or `conflict`), `accepted_sha256` when present, `offered_sha256` when supplied, and a
`reason` for refusal or conflict. The main `outcome` still describes the note write. A metadata
fill for unchanged bytes can report `outcome: "unchanged"` for the note and `accepted` for
metadata. Stale publications cannot apply an offered envelope. The Search listing reports a
permanent refusal keyed by the offered digest and reader version, separately from the accepted
digest. The host uses this after restart to skip a permanently refused offer for the same note,
metadata digest and reader version.

The host compares the outgoing serialized bytes with the child's advertised limit. If the
optional envelope cannot fit, send the same ordered note without the metadata payload.
Use the same fallback after a combined HTTP 413. On that fallback send a compact
`fragment_metadata: {"version": 1, "sha256": "sha256:<offered digest>", "omitted": "too_large"}`
when it fits. The child records a permanent `metadata_request_too_large` refusal, independently
of indexing the bare note. If even the compact object does not fit, send the Markdown-only
request and let reconciliation recompute the same publisher digest and preflight after restart.
It can skip sending the bare note again when the child already holds that publication. Preserve
the existing status when the Markdown-only request itself exceeds the limit. The host and child
never report an omitted offer as accepted.

Fragment entries form an ordered subset of the note's final anchors. Each anchor occurs at
most once, at its own exact `source_range`. Omit entries with no title, heading path or
locations. `title` is a nonempty string and `heading_path` is a list of nonempty literal
labels when present. The publisher verifies semantic titles against the final anchors. For structured inputs it
matches the conversion map's original-file digest to `content_id` and its Markdown digest
to `source_sha256`, then intersects the source item spans with each final fragment. Each
location carries the intersected half-open `source_range` and a typed address. Emit locations
in source order, removing exact duplicates. The address forms are:

- `page` with one-based `number`. Optional `bbox` uses PDF points, `origin: "top_left"`,
  `unit: "pt"` and finite `left`, `top`, `right`, `bottom`, `page_width` and `page_height`.
  Horizontal coordinates increase rightward, vertical coordinates downward. Both box dimensions
  must be positive and the box must fit in the recorded page dimensions.
- `slide` with one-based `number`.
- `sheet` with one-based `number` and nonempty `name`. Supply `from_cell` and `to_cell` together,
  using uppercase A1 addresses within the supported sheet bounds. End row and column are at least
  the respective start values. Use the same cell twice for a single cell. If the source map only
  identifies an entire table, keep that range even when the text span is clipped.
- `time` with nonnegative integer `start_ms` and greater integer `end_ms` in the verified
  recording timeline for the same canonical bytes. Both bounds must fit the known duration.

Omit physical locations with unavailable evidence. The source range alone cannot establish a
more precise physical address.

Search verifies the envelope digest and version, compares the three content digests, checks
each anchor and its exact range against the restored note, and requires each location's source
range to be a valid UTF-8 subrange of its fragment. Refuse the optional envelope as a whole
when it fails those checks, with a specific reason. Retain the independently valid note and
any metadata previously accepted for it. Do not record a refused digest as accepted.

The host follows `note_written` and `fragment_metadata_written` through the existing change
feed. The pipeline's internal item listing and a capable Search child's note listing expose
`fragment_metadata_sha256` for the listed note version when it has accepted metadata. Capable
listings also expose the ordered publication identity and sequence for that version. On
reconciliation compare content ID, note content ID, epoch, publisher ID, publication sequence
and metadata digest. A later publication sequence must be sent even when the note bytes,
epoch and metadata are unchanged. The child advances its stored publication sequence without
rebuilding those units. A publisher-only digest or unequal digests schedule replay through
the same versioned note read. A missing publisher object never removes an accepted index
object for the same note. A permanent refusal is recorded for that offered digest. It is
eligible for another attempt when the accepted publication or reader version changes.
A rebuild uses the same stored note and metadata without accessing Harness scratch or calling
a model to recreate the metadata.

For identical note bytes, a retry without metadata keeps already validated metadata. Identical
accepted metadata is idempotent. A later valid object may fill an index entry without metadata.
Different accepted objects for the same note version are diagnosed as a conflict and preserve
the first. Apply the fill and affected index records in one transaction. Unit IDs and byte
ranges stay stable. Refresh postings and vector jobs whose indexed text changed. An update
confined to physical addresses does not change indexed text. When note bytes change, replace
the old units and cards atomically and take only metadata for the new version. A superseded
update cannot attach metadata or vectors to the new version. Earlier versions remain governed
by the existing Search versions contract.

### Search units and result JSON

Keep logical fragment boundaries even for a large table or code block. Apply the existing
2,000-character bound to Search units. A fragment within the bound yields one unit. Split an
oversized fragment deterministically inside its own anchor, preferring paragraph and table-row
boundaries and using valid UTF-8 character boundaries as a final limit. Every unit has a stable
ID for the same note bytes and ordinal, its own exact note and source ranges, and the parent
anchor. Preserve table headers as context when needed. Generated context stays outside both
ranges. Units cover source content in order without overlap, with the existing allowance for
markup and blank lines. Attach only source locations whose provenance spans intersect the unit.
Each unit location's source range is that intersection. A vector completion may attach to a
unit only if its job still matches the current note version, index generation and digest of
the exact indexed text. This includes a late fill that changes context without changing the
note digest or unit ID.

Keep the existing `POST /v1/search` range, anchor, snippet and ranking fields. For a unit from
the new reader, expose its exact `sourceRange`, its own `locations`, and a `fragment` object
with the parent `noteRange`, `sourceRange`, `sourceSha256` and `metadata`. Each range in the
response uses `{offset, bytes}`. Parent `metadata` uses `title`, `headingPath`, `topicIds`,
`mentionIds`, `keywords` and `locations` for the full fragment. Locations in both projections
use `sourceRange`, `fromCell`, `toCell`, `startMs`, `endMs`, and `bbox.pageWidth` / `.pageHeight`
for their corresponding snake-case wire fields. Other keys keep their names and values. The
host's public MCP passage schema accepts these additive fields. Keep `range` in the published note so callers can pass it with
`noteContentId` to `read_note`. Continue the existing compact fields for a page, slide, sheet,
cells or time where the verified address fits them. Derive the fragment JSON through the Search
index and its result projection. Reuse the existing indexing, vector and reranking jobs.
Physical addresses and hashes stay in result metadata. Rebuild the derived index on the changed
cutting version and increment the schema version if tables change.

For the versioned reader, one guide entry linked to several anchors contributes once per
retrieval engine, through the strongest matching passage among its links. When copied entries
would suppress every exact term, retry the threshold with distinct guide entry occurrences.
For the last per-note slot, semantic passages with equal exact evidence and fused scores
within 0.02 can use the stronger direct passage vector. The candidates still use the existing
overall limits and ordered reranker scores. The reranker can use the authenticated source
title and a valid authored source date as context. Keep the context outside the cited bytes.

## Acceptance criteria

### AC-1 · Search indexes the meaning-based anchors of a published note

- **Verified by:** submit invented published notes through the normal Markdown `PUT`, query the
  actual Search interface and fetch the returned passage with `read_note` and `noteContentId`.
  Inspect the independently read index rows and compare note and source byte slices. Include
  multibyte text, source separators at fragment edges, a final line without LF, a heading-free
  note and a table exceeding the unit bound. Use a verified Harness note from the structured
  converter for the handoff check.
- **Passes when:** each hit uses the intended semantic anchor and exact versioned range. Restored
  Markdown matches `source_sha256`, including source separators and line endings. Long fragments have
  stable, non-overlapping bounded units under the same anchor. Search can find a frozen value in
  the long table and the returned passage shows its original row.
- **Trace:** correlate reader, content and note digests, epoch, counts, query and returned unit IDs.

### AC-2 · Metadata joins by verified fragment identity and source range

- **Verified by:** ingest the same note with and without optional metadata and query with MCP
  `search`. Use a long anchor whose units lie on two different pages, a topic linked to several
  anchors, an unrelated topic, verified sheet and time projections, a typed person and a literal
  name of an unrelated type. Apply the public people and tags filters. Replay the same long
  anchor with a stale digest, duplicate anchor metadata and malformed address bounds.
- **Passes when:** matching metadata reaches the relevant units and supports a query on a linked
  topic. The hit on the second page has only that page's coordinates, while its parent carries
  both pages. Each address is supported by the converter map or timeline. The person filter
  matches the typed person, an unrelated type does not match, and topic keywords do not satisfy
  a tags filter. Markdown-only indexing still supplies exact ranges and linked semantic metadata.
  Each rejected envelope leaves no false source location.
- **Trace:** record metadata version and digest, accepted or refused status and reason codes.

### AC-3 · The index handles reprocessing and compatibility

- **Verified by:** replay the same note with no metadata, then fill it through the publisher at
  the same note digest. Read the default feed, capable global feed and per-item history after a
  fill followed by an ordinary processing event. Drop the capable feed cursor and reconcile.
  Repeat, omit and conflict with the same metadata. Delay a conversion `PUT` until after the
  description's `PUT` in the same epoch. Reconcile a later publication of the same note, epoch
  and metadata, then submit an intermediate `PUT` that arrives after that reconciliation.
  Delay an old vector completion until after a fill that changes its input text. Exercise the
  oversized optional payload, an earlier child executable and an earlier publisher. Rebuild
  from retained notes and replay an ordered request from an earlier publisher identity. Query
  legacy and unversioned notes. Submit an incorrect outer note digest, a mismatched trusted
  original-file digest, broken markers, an invalid embedded source digest and invalid optional
  metadata with otherwise verified Markdown.
- **Passes when:** the metadata-only event reloads the unchanged Markdown, the ordinary follow-up
  event remains visible to both feed versions, and per-item history still validates. Digest
  reconciliation fills a child that missed the event. Retries preserve metadata and unit IDs,
  oversized offers still allow an eligible Markdown-only index entry, and the host does not
  resend an identical permanently refused offer after restart. The late conversion and delayed
  intermediate publication cannot replace the current note and the old vector never attaches
  to changed context. Incompatible peers receive the original prepare invocation and Markdown
  `PUT`. A rebuild
  restores the current units and accepted metadata digest, and the old publisher cannot replace
  them. Earlier notes keep their own readers. Either bad outer identity returns its own HTTP
  409. Broken anchors and invalid embedded source digests take fallback without source claims.
  Refused optional metadata leaves verified semantic anchors searchable.
- **Trace:** correlate the commit or fill event, metadata digest, host delivery or reconciliation,
  `PUT`, reader selection or refusal and index version.
  Logs exclude note text, keywords, generated titles and credentials.

### AC-4 · Search retains retrieval quality on the frozen persona questions

- **Verified by:** before integrating the Harness service, run a paired Search evaluation on
  the same fictional sources and frozen question sets from AC-16 of the [Search baseline
  specification](SPEC-063-agents-search-notes-by-words-and-meaning-over-mcp.md). Index the retained
  earlier-format notes with the current reader as the reference and separately index verified
  notes with the new reader. Pin query limits, models, ranking and the reference's indexable
  subset before running. Wait for both ranking jobs and vectors to be ready and follow the
  existing retry and reporting rule for degraded answers. Use the existing persona oracle for a correct result and require the
  winning candidate's anchor and source range to resolve to the expected evidence. Retain ranked
  answers and MRR, @1, @8 and @50 for each set.
- **Passes when:** candidate MRR on the indexable stand and cross-language sets is at least the
  paired reference and meets the existing respective floors of 0.85 and 0.70. Candidate stand
  @8 loses no hit relative to the paired reference. Report chat and quoted results through the
  same evaluation. A candidate citation that does not lead to its supporting passage cannot
  count as a successful hit. This verdict is evidence for the downstream comparison in the
  companion Harness specification.
- **Trace:** fixture and note-version digests, query operation IDs, reader, ranking job states and
  counts of verified citations. Preserve the per-question scores and source checks as evidence.

## Scope of change

Search format recognition, byte mapping, JSON fragment metadata, indexing and result projection.
The optional metadata path covers its narrowly scoped producer and forwarding contract. The
ranking of earlier formats, reranker order, media authorization, query and model configuration
stay in force. Model
segmentation, Enrich prompts and repairs, graph extraction and converter defaults are outside
the work. Acceptance uses invented fixtures and existing approved model roles where needed.

## Open questions

- 2026-12-05 · An independent Verifier read the draft and confirmed the Architect's corrections
  for all seven findings. The specification is ready.
- [non-blocking] The companion Harness specification supplies the same versioned framing and
  still has its own runtime decisions. Validate the shared fixtures through the publisher before
  accepting the integrated Search path.
