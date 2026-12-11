---
id: SPEC-093
title: The model places the section anchors before the Harness describes, code checks the map, and a Word table's text is not repeated
roadmap: R-04
status: ready
created: 2026-12-08
updated: 2026-12-08
---

> Superseded by SPEC-099 (2026-12-10); kept as history.

## What we build

Before the Harness describes a stored base, one small model call proposes the base's section map:
where each section starts, its level, and a short title the model writes. It runs for every base the
Harness takes except media, whether or not Docling found headings. Docling's headings are given to
it as a hint, not as the authority. Code checks the map. An accepted map gives every section its
own fragment, anchor and Contents row, and its title is checked by code before it is used. With a map, fragments start only at section starts and at
reading-window starts, and the windows follow the sections. A map that fails the checks is not
used. The note then keeps Docling's headings, or, when there are none, today's size cut, and the
log says why.

The same specification removes the repeated table text of a Word file. The cause is in the Docling
child, and the fix is made there. It also reads one evidence form the agent writes as written,
because that form emptied the owner's Contents.

This follows the owner's product decision 369 and his clarification of the same day,
marked translation: "Docling here is basically made for convenience, for the splitting, but in fact
after its processing the model itself places the anchors. And again, if Docling did not manage, the
model itself must understand where these anchors can be." It applies product decision 365: the
Harness takes only the Markdown base. It also follows the owner's standing direction of 2026-11-17
for ingestion: paired anchors over the whole text and a table of contents that carries them, placed
by a model and checked by code.

Product decision 369 says that a failed check "keeps the size-based cut". This specification falls
back to Docling's headings first, and only then to the size cut. That follows his clarification,
which makes Docling's headings the hint the model starts from. On a file without headings, such as
his, the two readings give the same note.

Status `ready`: read by a Verifier on 2026-12-08, with closing checks of the answer and of the title change.
It is built after SPEC-081 amendment 11.

### The case

The owner placed a test Word file on a local stand. The stand runs the main working copy
(`apps/mdfy-pipeline`). Its code is byte-identical to this copy's in
`harness_enrich.py`, `harness_validation.py`, `harness_structured.py`, `harness_broker.py`,
`harness_worker.py`, `harness_note_reader.py` and its twin `scenarios/harness_note_reader.py`,
`converters/docling_structured_child.py` and `converters/docling_comparison.py`. `door_steps.py`
differs only in the route choice: the main copy asks `model_config.describe_routes` and
`model_config.harness_media_allowed`, where this copy tests the profile and the layer itself.
`_describe_harness` is the same in both. So "every Harness input" below means every item that the
copy's route choice sends to the Harness.

The file's Docling receipt (digest `425baeea…`, epoch 0) holds 175 items: 174 `paragraph` and
1 `table`. It has no heading item, its `chunks` are null, and its status is
`failed / comparison_chunk_coverage_invalid`, which `load_receipt` accepts (part 3 of SPEC-081
amendment 10). The visible headings are set by font, not by Word's heading styles. The file has a
title line, two part lines, ten principles, and three capitalised sub-heads in each principle. The
body is 26,017 bytes (14,973 characters) and has no Markdown heading line.

The published note (attempt 2, diagnostics `01a256ef-…-0/a2`) has these faults:

- **Fragments cut by size.** The agent proposed `fragment_starts` [0, 12686], and the host added
  the second reading window's start, 17517. This is the rule of amendment 5, part 2: on a long text
  source a fragment begins at 0, at every Markdown heading line, and at every window start. The
  body has no heading line, so only the window start was added. Byte 12686 is the start of the
  second part's line. Byte 17517 lies inside the eighth principle, which runs from byte 16655 to
  byte 18528, so the boundary of fragments 2 and 3 cuts it. No principle has an anchor of its own.
- **Contents is empty.** Contents mirrors the topics, and all 5 topics and all 19 summary points
  were dropped with `harness_evidence_shape` (decided by `format`): 24 drops. Each of them wrote its
  evidence as a bare pair, `"evidence": [220, 254]`, not as a list of refs `[[220, 254]]`. The
  summary wrote the list form and was kept. So the empty Contents is caused by the evidence shape
  (part 6). The missing headings did not cause it. Part 4 also gives Contents section rows that do
  not depend on the topics.
- **The table text is repeated.** The table is item 143 (11 rows × 4 columns). Items 144–157 follow
  it: 14 short paragraphs, each equal to one cell's text. They are the 4 header cells and the 10
  cells of the third column, all set in bold (part 5).

### What the Harness does with anchors today

This was checked in the code, under the profile, after amendment 10.

- **Input.** Every kind goes to `harness_enrich.run` with `structured=None`, which is the text
  route. So `harness_validation.prepare` gets no `CHUNKS`, and Docling's item headings are not
  given. The only structure the host sees is the Markdown heading lines in the body
  (`heading_starts`, markdown-it `heading_open`). Docling writes those only for its `heading`
  items.
- **Allowed starts.** These come from `_boundaries`: a non-blank line after a blank line, outside
  protected blocks (fence, code, table, list, HTML block, blockquote, front matter), and in
  eligible text. For a Docling body they are, in practice, the item starts.
- **Required starts.** On a short source (one reading window) the only required start is 0. On a
  long source the required starts are 0, every heading line that is an allowed start, and every
  reading-window start (amendment 5, part 2). The structured route's per-heading-path starts
  (`_section_starts`) are not reached under the profile.
- **Reading windows.** `reading_windows` packs the spans between allowed starts, in order, while a
  window stays within 10,000 characters. Windows ignore sections. The block files `chunks/wNN_…md`,
  the `INDEX.md` heading path (the nearest Markdown heading), the review windows and the BOUNDARIES
  `parts` table all follow these windows.
- **Fragments and anchors.** The fragment starts are the agent's allowed `fragment_starts` joined
  with the required starts (`text_starts`). Each fragment is framed as
  `<!--mdfy-v3-N-open-fK--><a id="mdfy-v3-N-fK"></a>` … `<!--mdfy-v3-N-close-fK-->`. A fragment has
  no title in the note. An item's anchors are derived from its evidence.
- **Contents.** `_render` writes one row per final topic,
  `- {title} [§K](#mdfy-v3-N-fK) <!--mdfy-v3-N-tI-->`, and nothing else. The link text is the
  fragment number alone, `[§1](#mdfy-v3-0-f1)` (`_render` line 1074, `_guide_matches` line 154).
  `harness_note_reader._guide_matches` requires the guide to be exactly those rows. Without topics,
  Contents is empty.
- **`harness_item_map`.** For a Docling html or pdf base, `_describe_harness` hands
  `harness_structured.publication_map(report)`, which maps receipt items to body bytes with page
  and rectangle. It does not depend on fragments, and it does not change here.

### What changes, in short

| | Today | With this specification |
|---|---|---|
| Who decides section starts | The Markdown heading lines, and only on a long source | The model's map, checked by code. Without one, the heading lines. Without those, the size cut. On every source size |
| Docling headings | The only structure | A hint shown to the model, and the fallback map |
| Fragment starts | The agent's allowed starts, plus 0, headings and window starts on a long source | With a map: exactly 0, every section start and every window start. The agent's other starts are dropped and counted. Without a map: as today |
| Reading windows | Packed from blocks, ignoring sections | Packed from whole sections. Only a section over 10,000 characters is cut inside |
| Contents | Topic rows only | Section rows (title, level, anchor), then the topic rows as now. A section's title is written by the model and checked by code; a title that fails is replaced by the copied source line |
| A Markdown source with headings, when the call is skipped or falls back | Headings are required starts on a long source only; windows ignore them; the agent's other starts kept | The headings map: every heading line is a section and a required start on every source size, deeper levels clipped to `STRUCTURE_DEPTH`; windows packed by sections; the agent's other starts dropped; `section_map: headings`, `sections` and section rows in Contents |
| Header | No sections | `section_map` and `sections` (optional keys, as `eligible_runs` was added) |
| Model calls per file | Harness generation and review | Plus one structure call (two at most) for a base of 2,000 or more eligible characters |

### 1 · When the structure step runs

- **Which inputs.** It runs on every Harness input of `_describe_harness` except media: text and
  Markdown, and every Docling base (pdf, docx, pptx, xlsx, csv, html, epub, image) that the route
  choice sends to the Harness. This is the owner's clarification: the model places the anchors in
  every case, and Docling's headings are a hint. Media keeps today's starts and is out of scope,
  also where SPEC-081 amendment 11 sends media to the Harness.
- **When the call is skipped.** The host builds the map from the heading lines alone (part 3,
  "headings map") and makes no call in each of these cases:
  - `source_short`: the eligible text is under 2,000 characters, or there are fewer than 4 units.
    A note this short gains nothing from sections.
  - `units_many`: there are more than 1,500 units, or the prompt, as UTF-8 with JSON escapes, would
    pass 90,000 bytes. A unit's text is at most its own bytes, so the prompt is at most the body
    (64 KiB, `MAX_WINDOW`, which `source_view` line 298 and `prepare` enforce) plus about 20 bytes a
    unit. This happens only for a body near that size made of many short blocks.
  - `no_time`: less than 600 s of describe's deadline remains.
- **When the step does not start.** When `authorize` does not admit `harness_generate` for the
  digest, or `preflight` refuses (amendment 11, part 2), `_describe_harness` ends the item before
  `run`. The step does not start, logs no `STRUCTURE_*` line, and sends nothing.
- **Units.** A unit is the span from one allowed start to the next. On a Docling base an allowed
  start that falls inside a receipt item is not a unit start, so a unit is never smaller than an
  item and a boundary is always an item start. `_describe_harness` passes the receipt items' start
  bytes to `run`. On a text base every allowed start is a unit start. A unit with no eligible byte
  is shown to the model as `[not shown]`, with its character count, and can never start a section
  or hold a title.
- **How headings are counted, for the log only.** `hint_headings` is the number of heading lines
  that are unit starts. `hint` is `none` when there are none. It is `sparse` when there are fewer
  than one per 6,000 eligible characters (for example, 2 headings in 20,000 characters). Otherwise
  it is `present`. These values do not decide whether the call runs.

Why every input, and not only "no headings or too few": options considered were (1) call only when
there are no headings or they are sparse, which was the first brief, and (2) call always and let the
model confirm or correct the headings, which is the owner's clarification. Option 2 was chosen. A
Docling heading can be wrong: a running header, a bold caption, or a level that is off. Only a
model can tell. The cost is one small call per file (part 9). The 2,000-character floor keeps the
call off notes where it cannot matter.

### 2 · The model call

- **Which job.** The call uses the `harness_generate` job: its model, its key (`keys[0]`) and its
  egress grant for this digest (`deepseek/deepseek-v4.1-flash` through OpenRouter on the stand).
- **How it is sent.** Through a new carrier mode `structure`, a single non-streamed call shaped
  like review's:
  - `harness_worker.structure(*, prompt, key, deadline, cancelled, event)` stands beside `review()`.
    It runs a carrier container of the pinned Harness image, with the broker bind-mounted and
    `_trusted`'s flags, as review does: `/carrier.py structure`. It reserves against the process
    ceiling through `_reserve(STRUCTURE_LIMIT)`. Its own time limit is
    `MAX_STRUCTURE_SECONDS = 120`.
  - `harness_broker._bootstrap` gains the mode `structure`, which runs `_structure(key, deadline,
    prompt)`: `_review`'s single call with `_base_request`, not streamed, with
    `Budget(STRUCTURE_LIMIT, 1)`, `STRUCTURE_OUTPUT = 4000` output tokens and the role `structure`.
    It sends no `listed_prices`, as review does not, so it reserves at the ceiling price (part 9).
  - The image, its pin, the overlay and `_trusted`'s flags do not change. The generation container
    is not started.
- **Why not a new job.** A new `structure` job would need a models-file schema change,
  `config check`, a row on the Models page (SPEC-092) and an edit of the stand's file. The call
  sends a subset of the same text to the same recipient under the same rule, and the generator
  already chooses `fragment_starts` today. The owner chose the same job (product decision 369,
  his answers).
- **Why a call of its own, before generation, and not the agent's `fragment_starts`.** The
  reading windows, the block files and the required starts are fixed before the agent starts, so
  the map must exist before it. The agent's starts are unchecked for meaning and get lost in a large
  task: on the owner's file it proposed one start. A small call with a checkable reply costs
  little, and the map is the same for every attempt of the epoch.
- **Request.** One user message. It holds a fixed instruction text (English), the line
  `units: U, characters: C`, and one line per unit:
  `[i] <mark> <chars> | <text>`. As UTF-8 with JSON escapes it is at most 90,000 bytes (part 1).
  - `<mark>` is `h1`…`h6` for a Markdown heading line (Docling's heading, the hint). For a unit
    whose first line is a table, list or code block it is `table`, `list` or `code`. Otherwise it
    is `-`.
  - `<text>` is the unit's eligible text with every line break as one space, cut to its first 160
    characters, then `…` when it was cut.
  - Masked bytes are never sent. A unit with no eligible byte reads `[not shown]`.
- **The instruction says:**
  - The lines are the units of one document, in order. Docling's headings are marked `hN` and may be
    wrong or missing. Many documents set headings by font only, as short lines.
  - Return the sections where the document's own structure begins them. Use at most
    `STRUCTURE_DEPTH` levels (2, the owner's answer). Level 1 is for the document's largest
    divisions: its title block, its parts or, without parts, its chapters. Level 2 is for the
    divisions directly inside them, such as numbered items or chapters. Do not return smaller
    divisions.
  - The first section starts at unit 0, with level 1. A level rises by at most one from the
    previous section.
  - `title_unit` is the unit whose first line is the section's title. It is the start unit, or the
    next one when the start unit is only a number or a label, or `null` when the section has no
    title line.
  - `title` is a short title of the section that you write: at most 60 characters, in the
    language of the section, plain text on one line. It names what the section is about, and starts
    from the words of the section's title line when it has one. It has no Markdown, no brackets, no
    list number followed by a dot, and no link. Write it in plain UTF-8 characters, not `\u`
    escapes.
  - Return only JSON:
    `{"sections": [{"unit": i, "level": n, "title_unit": j|null, "title": "…"}, …]}`. Return at
    most 64 sections. Write no other text of the document. A table's cells are not sections.
- **Reply.** Unit indexes, levels and one short title per section. The model never writes the
  body, so the map cannot change a byte of the base. A section's title is model text, by the
  owner's answer (product decision 369), and code checks every title before it enters the note
  (part 4). A title that fails is replaced by the copied source line; it never refuses the map and
  never causes a re-ask.
- **One re-ask.** When the reply fails a check of part 3, one more call is made. It carries the
  same request plus the line `Your previous reply failed: <check code>.` No other re-ask is made.
  When the second reply also fails, or a call fails as part 3's "Fallback or stop" lists, the map
  is not used.
- **Diagnostics.** On the synthetic layer only, under amendment 4, part 6's rule, the keeper stores
  `structure.prompt.txt`, `structure.reply1.txt` (and `reply2`) and `structure.map.json` (the
  checked map in byte offsets). They go to an epoch-level folder, `<epoch>/structure/`, beside the
  attempt folders `a<N>/` that `Keeper` writes today. On any other layer `Keeper` writes nothing,
  as now.

### 3 · Code checks on the map, and the fallback

The host checks the reply in this order. The first failure is the refusal code, at most 30
characters, `[A-Za-z][A-Za-z0-9_]*`.

| Check | Refused as |
|---|---|
| The reply is one JSON object with exactly the key `sections`, a list of 1–64 objects with exactly `unit`, `level`, `title_unit` and `title` (any JSON value; `title` is checked per section in part 4) | `structure_reply_shape` |
| Every `unit` is an integer index of a unit with eligible text, so a boundary falls only at a unit start, which is an item start on a Docling base | `structure_unit_unknown` |
| The units are strictly ascending, so the sections are ordered and do not overlap | `structure_order` |
| The first section is at unit 0, or at the first unit with eligible text | `structure_first_unit` |
| Every level is 1–`STRUCTURE_DEPTH`, the first is 1, and each level is at most the previous level plus 1 | `structure_level` |
| `title_unit` is `null`, the start unit, or the next unit inside the same section. That unit has eligible text, and its first line is at most 200 characters, so it is a title line and not a paragraph | `structure_title_unit` |
| Size: the number of sections is at most ceil(U / 2), where U is the number of units with eligible text (the shape check already bounds the list at 64) | `structure_too_many` |
| Size: on a map of 3 or more sections, the median section length (from its start to the next section start) is at least 120 characters | `structure_too_small` |
| The view's digest, computed again after the reply, equals the one the request was built from (the bytes are unchanged) | `structure_view_changed` |

- **Covering.** By construction the sections cover the body. Section 1 owns every byte from 0, so
  leading bytes such as front matter belong to the first fragment, as the note rule says. Each
  section runs to the next section's start, and the last one runs to the end. The host still
  asserts that the spans are contiguous and that they sum to the body's length. A failed assertion
  is a defect, refused `structure_order`.
- **A map of one section** passes. It is logged `outcome=flat` and adds no start. A large
  section is not a failure: the windows cut it (part 4).
- **The headings map.** This map is used when the call is skipped (part 1) and as the fallback.
  Its sections are the Markdown heading lines that are unit starts: every one of them begins a
  section. A heading's level is shifted so that the smallest heading level present becomes 1. A
  shifted level over `STRUCTURE_DEPTH` is clipped to `STRUCTURE_DEPTH`, not dropped, so no start
  that amendment 5, part 2 requires today disappears. Only the model's map leaves out deeper
  divisions. The first section's level is 1, and every other level is lowered to at most the
  previous level plus 1. The title is the heading line. When the first
  heading is not at the first unit, a level-1 section with `title_from: lead` (part 4) is put at
  the first unit. With no heading line there is no map, and the required starts are exactly today's:
  0, plus the window starts on a long source.
- **Fallback or stop.** The structure step never fails a unit by itself. A failure of a call either
  falls back or is one of today's stops:

  | What failed | Result | Logged |
  |---|---|---|
  | The reply fails a check, twice | Fallback | `STRUCTURE_FALLBACK reason=<check>` |
  | The carrier's per-call reservation is refused (broker reason `budget` against `STRUCTURE_LIMIT`); `structure()` raises `structure_budget` | Fallback | `outcome=budget`, `reason=budget` |
  | The carrier reports `upstream`, `upstream_stream`, `provider`, `transport`, `timeout`, `size`, `input`, `review_incomplete` or `review_shape` (the reply was cut or is not text), or the call's own 120 s pass while describe's deadline has not; `structure()` raises `structure_<reason>` | Fallback | `outcome=transport`, `reason=transport` |
  | `_reserve` raises `harness_budget` or `harness_budget_config` (the process ceiling, per UTC day under amendment 11's `owner` profile) | Stop, as today | Today's result for that code |
  | Cancellation (`harness_cancelled`), or describe's own deadline (`harness_timeout`, `harness_deadline`) | Stop, as today | Today's result for that code |
  | Any other failure of `structure()`, named or not: `harness_runtime_unavailable` (no `docker`, or no verified endpoint, part 10), a carrier exit with no reason (`structure_failed`), `key`, `mode`, the worker's own input limit, or anything else | Fallback | `outcome=transport`, `reason=transport`, the code in `harness_reason` |

  Only the two stop rows stop. Every other failure falls back, so the Harness then meets the same
  fault as it does today, and ends with today's result for it. `structure()` raises the carrier's
  reasons as `structure_<reason>`, and passes `_reserve`'s and `_guard`'s errors on unchanged. The
  host tells the call's own 120 s from describe's deadline by checking describe's deadline when
  `harness_timeout` arrives. On a fallback the note uses the headings map, and when that is empty,
  today's size cut. `STRUCTURE_FALLBACK` names the reason and which map was used, and description
  goes on. `model_budget`, `harness_attempt_budget` and the other stops keep their meaning.

### 4 · Sections become anchors, Contents rows and windows

- **Fragment starts.** With a map (from the model or from the headings), `prepare` takes it, and
  the required starts become 0, every section start (section 1 at 0), and every reading-window
  start. This holds on every source size, short ones included, which today require only 0.
  `text_starts` then keeps only the required starts: an allowed start the agent proposed that is
  not a required start is dropped, and `HARNESS_FRAGMENT_STARTS` counts it in `starts_dropped`.
  So the fragments are exactly the sections, with a long section also cut at its window starts,
  and a section's anchor is its first fragment, `mdfy-v3-N-fK`. Without a map, `text_starts` works
  as today.
  - Why the agent's other starts are dropped: the owner asked that each principle sit in its own
    tag, and that the model places the anchors and code checks them. The map is that checked
    model; the agent's `fragment_starts` are not checked for meaning, and on the owner's file its
    start 12686 was kept without a check. With the agent's starts kept, AC-10 and AC-11 would depend
    on the generation model and could not be met by the host.
  - Sections are flat in the body, as fragments are. Nesting is given by the levels: a section's
    range in the tree runs to the next section of the same or a smaller level number.
- **Reading windows follow sections.** Windows are packed from whole sections in order. A window
  takes the next section while it stays within 10,000 characters. A section longer than 10,000
  characters is cut inside at allowed starts by today's packing, so only such a section can hold a
  window start inside it. `WINDOW_MAX_CHARS`, the 6,000–10,000 aim, the block files, the review
  windows and the BOUNDARIES `parts` table keep their rules and now fall on section starts.
  `INDEX.md`'s heading path for a window is the titles of the window's first section and its
  parents, joined with ` > `. `parts_table`'s `heading` is the section title when a part begins a
  section, otherwise `-`.
- **What the agent is told.** BOUNDARIES gains `sections`:
  `[{id: sK, level, title, start_byte, end_byte}]`. The ranges are in the view, and a section with
  `title_from: none` shows `title: "-"`. The first, repair and structured prompts add, when
  BOUNDARIES has `sections`: "BOUNDARIES sections are the work's sections. The fragments are fixed:
  they start at the required starts only, and any other start you propose is dropped. Cite
  passages that lie within one fragment." Amendment 5, part 2's task line on topics per chapter
  stays for long sources, and its heading paths now come from the sections. The agent is not asked
  to write a topic per section. Topics stay its own choice, within the claim budget of amendment 6,
  part 2.
- **Titles: the model writes them, and code checks each one.** For each section of an accepted
  model map, the host checks the reply's `title` in this order. The first failure is the check code.

  | Check on a model title | Refused as |
  |---|---|
  | It is a string. After trimming white space at both ends it is nonempty and at most 60 characters. It holds no line break, no U+2028 or U+2029, and no other control character | `structure_title_shape` |
  | It holds none of these characters: less-than, greater-than, square and curly brackets, backslash, backtick, vertical bar, asterisk, underscore, tilde, `#` and `§`. It holds neither the text `mdfy-` nor `://`. It does not start with `-`, `+` or `=`, nor with digits followed by `.` or `)`. So it cannot open Markdown, a list, a link, an anchor or an HTML comment in the header or in a Contents row | `structure_title_markup` |
  | Language: the rule below | `structure_title_language` |
  | Grounding: the rule below | `structure_title_ungrounded` |

  The language and grounding rules:
  - **Normalising.** The title and the pool are read as NFC, case-folded, with `ё` read as `е`.
  - **Letters and words.** A letter is a character whose Unicode category starts with `L`. A word
    is a maximal run of letters, so a hyphen or an apostrophe splits words.
  - **Script.** A letter's script is the first word of its `unicodedata.name`, such as `LATIN` or
    `CYRILLIC`. Kazakh letters are `CYRILLIC`.
  - **Pool.** The section's text for both checks is its tree range: from its start to the next
    section of the same or a smaller level number, or the body's end. Only its eligible bytes count.
    So a level-1 section is checked against its level-2 children's text too. The flat range stays
    for the size checks and the copy rules.
  - **Language** (`structure_title_language`). The title has at least one letter. When the pool has
    letters, at least half of the title's letters are in the pool's most frequent script. When the
    pool has no letter, the check passes.
  - **Grounding** (`structure_title_ungrounded`). A title word `w` of 4 or more letters matches a
    pool word `v` of 4 or more letters when their first `n` letters are equal, where
    `n = min(4, len(w) − 1, len(v) − 1)`, so `n` is 3 or 4. The title passes when at least one of
    its words of 4 or more letters matches. A title with no such word passes only when every word of
    it is a word of the pool.

  A title that passes is used as written, trimmed, with `title_from: model` and no `title_range`.
  A title that fails is not used. The section's title is then copied from the source by the rules
  below, `STRUCTURE_TITLE_REFUSED` logs the check and the section's number, and `titles_copied`
  counts it. The map itself
  stays accepted. The headings map (part 3) has no model, so its titles are always copied.
- **Copied titles.** Where a model title fails, or the map is the headings map, the title is copied.
  Where `title_unit` is a unit, the title is that unit's first line, cut by these rules, in this
  order:
  1. leading `#` marks and the space after them are removed, and so are trailing ` #` marks;
  2. surrounding white space is trimmed;
  3. the line is cut before the first `<!--` or `-->`;
  4. it is cut to at most 120 characters, on a character boundary.

  `title_range` is the half-open byte range of what is left, so the title equals
  `source[title_range]` exactly, Markdown escapes included. That is `title_from: line`. Where
  `title_unit` is `null`, the same rules apply to the section's first unit, cut to 60 characters,
  with `title_from: lead`. Where nothing is left, the title is `§K` (its fragment number), with no
  `title_range` and `title_from: none`. A title range always lies inside one eligible run.
- **Header.** Two optional keys are written after `credit_ranges` (or after `eligible_runs`):
  - `section_map: model` or `headings`;
  - `sections: [{id: s1, level: 1, title: …, anchor: mdfy-v3-N-f1, title_from: model}, {id: s2, …, title_from: line, title_range: [a, b]}, …]`.

  `sections` is written in the header as `eligible_runs` is, by `_front`, but with
  `ensure_ascii=False`, and then every character from U+007F to U+009F is written as a `\u00XX`
  escape, so the header stays YAML that reads back unchanged. So a Cyrillic title stays readable
  and is not written as `\u` escapes.
  `title_from` is `model`, `line`, `lead` or `none`. The section titles live in three places, and
  all three hold the same string: the header's `sections`, the section rows of Contents, and, for
  the agent, BOUNDARIES `sections` with the `INDEX.md` heading paths. Logs never hold a title.

  `enrich_format_version` stays 1, as amendments 8 and 9 added `eligible_runs` and
  `credit_ranges`. A note with no map has neither key, exactly as today. `prepare`'s envelope check
  (`harness_envelope`, line 707) also refuses `section_map` and `sections` in a base's header.
- **Contents.** The guide holds the section rows first, then today's topic rows. A section row is
  `{two spaces × (level − 1)}- {title} [§K](#mdfy-v3-N-fK) <!--mdfy-v3-N-sI-->`: the indent goes
  before the dash, which is the nesting form SPEC-076 uses (`noteContents.ts` line 695,
  `^(  )?- `). Each row is one line ending in LF. `## Contents`, the guide markers and the
  topic-row grammar do not change. With topics dropped, as in the owner's case, Contents still
  lists the sections.
- **The reader** (`harness_note_reader.read_note`, and its byte-identical twin
  `scenarios/harness_note_reader.py`) accepts the two keys only together. When they are present it
  checks:
  - the ids are `s1…sN` in order;
  - the levels are 1–4, the format's bound, the first is 1, and each is at most the previous plus
    1. The reader does not use `STRUCTURE_DEPTH`, the producer's setting, so a note written under
    one setting stays readable under another. Only the reply check `structure_level` uses it;
  - every anchor is a fragment id, the anchors are strictly ascending in fragment order, and `s1`'s
    anchor is `f1`;
  - every title is one line without CR, LF, `<!--` or `-->`, nonempty, and at most 120 characters;
  - `title_from` is one of `model`, `line`, `lead` and `none`;
  - for `model` there is no `title_range`, the title has no white space at either end, and it
    passes the `structure_title_shape` and `structure_title_markup` rules with the format's length
    bound of 120 characters. The reader does
    not re-run the language and grounding checks: like `STRUCTURE_DEPTH`, they are the producer's
    checks, so a note stays readable if they are tuned later;
  - for `line` and `lead`, `title_range` is two integers on UTF-8 boundaries, inside the section's
    flat range (from its anchor's fragment start to the next section's anchor's fragment start, or
    the body's end), inside a run of `eligible_runs` when the header has them, and its bytes decode
    to the title;
  - for `none` there is no `title_range` and the title is `§K` of its anchor;
  - the guide equals the section rows followed by the topic rows.

  It refuses with `harness_sections` (a header fault) or `harness_guide_topics` (a guide mismatch,
  as now). It returns `sections` (or `None`) beside today's keys. A note without the keys reads as
  today. The graph (`extraction/note.py`) and search (`readers.py`) load the `scenarios/` twin, and
  they read the note only through `read_note` and use its fragments. The twin changes with `src`,
  byte for byte, as the amendment 8 and 9 tests require. Their own code does not change (AC-7).
- **`harness_item_map`** does not change. The publication map binds receipt items to body bytes,
  which do not move.

### 5 · The repeated table text: its cause and fix

- **The cause.** `converters/docling_structured_child.render_items` walks
  `doc.iterate_items(traverse_pictures=…)`. In docling-core 2.82 that walk descends into every
  node's children, a `TableItem`'s included. Only a picture's children are skipped, and only when
  `traverse_pictures` is false. The pinned Docling 2.99 Word backend
  (`msword_backend._handle_tables`) makes a cell a `RichTableCell` when it holds formatted runs,
  more than one paragraph, or a block other than a paragraph (`_is_rich_table_cell`). Bold text is
  a formatted run. For such a cell, `_group_cell_elements` adds a group under the table and moves
  the cell's paragraphs into it. `render_items` records the table, whose `table_rows` already hold
  each cell's `cell.text`. It then meets those moved paragraphs as `TextItem`s and appends each as
  a `paragraph` after the table. On the owner's file these are the 14 bold cells. The plain cells
  are not repeated, which confirms the cause. The unchecked office path (`_unchecked_reconcile`)
  keeps Docling's items as they come, so they reach the base. The checked Word path holds any table
  (`word_table_ownership`) and never sees them. The HTML backend groups rich cells under the table
  the same way (`process_rich_table_cells`).
- **The fix.** `render_items` first collects the `ref` of every `RichTableCell` in every table's
  `data.table_cells`. It then skips a `TextItem`, `ListItem` or `CodeItem` whose parent chain
  passes through one of those groups. The skip is not recorded, and nothing is appended for it.
  - A caption or footnote of the table is not under a rich-cell group, so it stays.
  - A `PictureItem` or `TableItem` under such a group is kept as today: its content is not in the
    cell's text, so dropping it would lose it.
  - `metrics["table_cell_items"]` counts the skipped items. The receipt keeps it in `metrics`, and
    `door_steps.convert` carries it to `CONVERT_ROUTE_FINISHED` (part 8).
  - The rule is by Docling's tree, not by kind, so html, pptx and xlsx tables with rich cells are
    fixed the same way.
- **What it changes.** A new conversion of such a file has the table once. Stored bases are not
  rewritten. Starting the file again (a full epoch) converts it again. The Docling version and its
  fingerprint do not change. The child's own output changes, so `worker_versions` is unchanged,
  and the receipt's `metrics` show the count.
- **Not claimed.** The receipt's `comparison_chunk_coverage_invalid` may share this cause, because
  the chunker sees the same moved items. AC-11 reports the receipt's status after the fix, but this
  specification does not require it to change.

### 6 · A bare byte pair is read as one range

On the text route a claim's `evidence` is a list of refs. The agent wrote `[220, 254]`, a list of
two integers, which is refused `harness_evidence_shape` because an integer is never a ref. In
`resolve_text_proposal`, an `evidence` value that is a list of exactly two integers is read as
`[[a, b]]`, and `HARNESS_SHAPE_TOLERATED` logs `form=evidence_bare_pair`. This is read as written,
in the same way as amendment 7, part 2's forms. Nothing else is unwrapped. A list of three or more
integers, or of mixed integers and refs, is still refused. The pair then meets every existing
evidence check. This is the root cause of the empty Contents (see "The case").

### 7 · Data rules

- The call sends `text` material: the eligible text of the units, cut to 160 characters each. It
  goes to the recipient, model and route of `harness_generate`, and only after `authorize` admitted
  that job for this digest under the instance's models-file egress rule. That is the same grant the
  generation already uses for the whole body. No new recipient, job or rule is added.
- Nothing defaults to sending. The step sends only where `authorize` admits the Harness: the
  `synthetic` layer today, and the `owner` layer once SPEC-081 amendment 11 is built, under product
  decisions 352 and 368, which name Flash for Enrich there. An instance without the Harness
  profile, the `customer` layer, a missing job or a refused digest makes no call. Masked bytes,
  local-only spans and picture links are never sent.
- The section titles are model text derived from the source, like the topics the Harness writes.
  They enter only the note (header and Contents) and the agent's BOUNDARIES, never a log line.
- The structure diagnostics stay synthetic-only (part 2). On the `owner` layer the log lines carry
  counts and codes only, as amendment 11, part 6 requires.
- Media is not touched. A recording's transcript is not sent by this step.
- Tests and the invented fixtures stand on the synthetic layer. The owner's file is a test file he
  placed on his synthetic stand (product decision 364). Only its counts and byte offsets enter the
  records, never its text.

### 8 · Logs

All lines carry counts, codes and identifiers, never text or titles. Block names are at most
32 characters, and code values follow the code form.

| Block | Keys | When |
|---|---|---|
| `STRUCTURE_STARTED` (17) | `units`, `eligible_bytes`, `hint`, `hint_headings`, `kind`, `reader` | Before the call |
| `STRUCTURE_SKIPPED` (17) | `reason` (`source_short`, `units_many`, `no_time`), `map` (`headings`, `size`) | Instead of the call |
| `STRUCTURE_CALL_FINISHED` (23) | `call` (1 or 2), `request_bytes`, `input_tokens`, `output_tokens`, `cost_usd`, `duration_ms`, `outcome` (`replied`, `transport`, `budget`), `harness_reason` (`structure_<reason>` or `-`) | After each call |
| `STRUCTURE_MAP_REFUSED` (21) | `call`, `check` | Each failed check |
| `STRUCTURE_TITLE_REFUSED` (23) | `call`, `check` (one of the four title codes of part 4), `section` (the section's 1-based number, as in `sK` and its Contents row) | Each model title not used |
| `STRUCTURE_MAP_ACCEPTED` (22) | `sections`, `levels`, `titled_model`, `titles_copied`, `titled_line`, `titled_lead`, `hint_kept`, `hint_dropped`, `hint_added`, `median_chars`, `largest_chars`, `outcome` (`mapped`, `flat`) | Accepted model map |
| `STRUCTURE_FALLBACK` (18) | `reason` (the last check code, or `transport`, `budget`), `map` (`headings`, `size`), `sections` | Model map not used |

- **The hint counts.** `hint_kept` is the number of heading-line units that start a section of the
  accepted map. `hint_dropped` is the number of heading-line units that start none. `hint_added` is
  the number of sections whose start unit is not a heading line. Section 1 counts as added when its
  unit is not a heading line. So `hint_kept + hint_dropped = hint_headings` and
  `hint_kept + hint_added = sections`.
- **`levels`** is `STRUCTURE_DEPTH` comma-joined counts of sections at levels 1, 2, …, such as
  `levels=3,10`.
- **Changes to existing lines.**
  - `HARNESS_LONG_SOURCE_PREPARED` and `HARNESS_HANDOFF_VERIFIED` add `section_starts` and `map`
    (`model`, `headings`, `size`).
  - `HARNESS_FRAGMENT_STARTS` adds `starts_dropped` (part 4). Its other keys keep their meaning.
  - The structure calls' requests and outcomes are logged as `HARNESS_MODEL_REQUEST` and
    `HARNESS_MODEL_OUTCOME` with `role=structure` and `harness_attempt=0`.
  - `CONVERT_ROUTE_FINISHED`, which `door_steps.convert` writes (line 304), adds
    `table_cell_items` on a Docling route.
  - `HARNESS_SHAPE_TOLERATED` gains the form value `evidence_bare_pair`.
- **New keys.** These are added to `tests/fixtures/host_vocabulary.json` and to the server's
  relay in `apps/server/src/PipelineProcess.ts`:
  - `hint`, `map`: code;
  - `hint_headings`, `hint_kept`, `hint_dropped`, `hint_added`, `titled_model`, `titles_copied`,
    `section`,
    `titled_line`, `titled_lead`,
    `median_chars`, `largest_chars`, `section_starts`, `table_cell_items`, `starts_dropped`:
    counter;
  - `levels`: the fixture's `counter_list` form; on the server a `keyForms` entry in the
    `counter_list` pattern, as `window_edges` is, not a member of a key set.

  The keys `units`, `sections`, `check`, `call`, `outcome`, `reason`, `role`, `harness_reason`,
  `harness_attempt`, `cost_usd`, `request_bytes`, `input_tokens`, `output_tokens`, `duration_ms`,
  `eligible_bytes`, `kind` and `reader` exist. No reserved key is used: no `timestamp`,
  `importance`, `function`, `block`, `source` or `child_timestamp`.
- **Results.** No new result reason is added. The structure step ends a unit only through today's
  stops (part 3), with today's results, so the server's `serviceReasons` and the web app's words do
  not change.
- **What the logs must show.** From the logs alone a Verifier can tell, for an epoch:
  - whether the call ran or why not;
  - how many calls ran and what they cost;
  - which check refused, if any, and why a call failed;
  - which map the note used;
  - how many sections and fragments there are, and how many agent starts were dropped;
  - how many table-cell items the conversion skipped.

### 9 · Spend and deadline per file

- **Per call.** Each structure call reserves `STRUCTURE_LIMIT = USD 0.02` inside the carrier, with
  at most 4,000 output tokens. With no `listed_prices` the broker reserves at the ceiling price
  (USD 0.30 input and 1.20 output per million tokens, at 2 bytes a token, plus 4,096 bytes). A
  prompt of 90,000 bytes plus the request's wrapper (about 300 bytes; the Verifier counted 297)
  reserves about ((90,300 + 4,096) / 2) × 0.30 + 4,000 × 1.20 = 14,159 + 4,800 micro-dollars,
  about USD 0.019, under the limit. The largest payload under USD 0.02 is about 97,200 bytes, so the
  re-ask line fits too. So a request within part 1's bound is never refused for its size.
- **Per note.** There are at most 2 calls per epoch, so the step reserves at most USD 0.04. Its
  settled cost `s` (the sum of the structure calls' `HARNESS_MODEL_OUTCOME` `cost_usd`) is the
  starting value of the epoch's `settled` (`harness_enrich.run`, line 1139), which today starts at 0
  and grows only in the attempts' `event()`. So the note's USD 0.20 holds: the first attempt's limit
  stays `min(0.10, 0.20 − s − 0.025)` = 0.10, since `s` is at most 0.04, and later attempts lose
  `s`. No pre-call check against the note is needed: the step runs before any attempt, and its own
  two reservations are its bound.
- **Process ceiling.** The structure calls reserve through `_reserve`, so they count toward the
  process ceiling (`MEMORY_OS_DSH_PILOT_CAP_USD`), and under amendment 11's `owner` profile toward
  its day's total.
- **Estimate.** At the stand's listed prices (input USD 0.19–0.21, output 0.63–0.65 per million
  tokens):
  - the owner's file: 175 units, a request of about 13,500 characters (22,100 bytes), at most about
    11,000 input tokens and 1,000 output tokens (about 13 sections with titles), about USD 0.003 a
    call;
  - the largest request (90,000 bytes, about 45,000 tokens, and 4,000 output tokens): about
    USD 0.012.

  So the typical cost is under USD 0.005 per file, and the ceiling is USD 0.04.
- **Titles within the bound.** The titles add output only: the request, its 90,000-byte bound, the
  4,000 output tokens and the reservation do not change. A section's reply object is about 25
  tokens without its title, and a title of at most 60 characters is at most about 30 tokens, so 64
  sections take at most about 3,500 tokens, under the 4,000 cap. A reply cut at the cap ends
  `review_incomplete`, which falls back (part 3).
- **Deadline.** Each call has 120 s (`MAX_STRUCTURE_SECONDS`, within describe's deadline). With
  the re-ask the step takes at most 240 s. It is skipped when less than 600 s of describe's deadline
  remains. The time is taken from describe's existing deadline, which does not grow.

### 10 · Alignment with SPEC-081 amendment 11

Amendment 11 (the Harness on the deployed instance) is `ready` and is built first, in the main copy.
This specification is built second, on top of it. This build does the following:

- **The verified endpoint.** `structure()` does what amendment 11, part 4 makes `generate` and
  `review` do. When no Docker endpoint is verified in the process, it raises
  `harness_runtime_unavailable` before any `docker` call. Otherwise its `docker` children run with
  the pinned environment: `os.environ` without `DOCKER_CONTEXT`, plus `DOCKER_HOST=E`. Under part 3
  that failure falls back, and the Harness then meets the same fault.
- **The frozen flags.** Amendment 11's frozen-flags test captures the arguments of `generate` and
  `review` only. This build adds `structure()`'s arguments to that test, with the trusted mounts, as
  for review. `_trusted`'s flags do not change.
- **Order.** The structure step runs in `run`, so after `authorize` and after `preflight`, which
  checks the ceiling and then the container. Every refusal of amendment 11, part 2 therefore still
  ends the item before the step, and nothing is sent.
- **What leaves.** Text now also leaves through the structure carrier, before any attempt. The
  evidence of what was sent therefore also includes `STRUCTURE_CALL_FINISHED` and
  `HARNESS_MODEL_REQUEST role=structure`. This build adds a line saying so to amendment 11, part 4,
  after "An attempt that started no worker … leave only through the worker's broker".
- **The ceiling.** This build changes amendment 11, part 5's sentence "Generation and review of the
  Harness only" to "Generation, review and the structure calls of the Harness" (part 9).
- **Logs.** `HARNESS_HANDOFF_VERIFIED` already carries amendment 11's `layer`. This build adds
  `section_starts` and `map` beside it.
- **Unchanged.** Amendment 11 sends media to the Harness under `owner`, and the structure step still
  skips media. `authorize`'s profile-and-layer check is amendment 11's, and the step only follows its
  answer. Amendment 11 changes no prompt and no header key, so the prompt sentence and the header
  keys here need no rebase.

## Acceptance criteria

The unit and replay tests use invented sources and recorded replies, with no model. The live
checks run on a local stand with the stand's models file. Their spend is estimated before the run.
The criteria are written for `STRUCTURE_DEPTH = 2`, the owner's answer, and for model-written
titles.
Every test that runs `run` or `_describe_harness` uses one shared test fixture that stubs
`structure()` as a fallback (`structure_upstream`) unless the test asks otherwise, as amendment 11's
fixture answers its container check. So no such test reaches Docker, and a heading source gets the
headings map.
AC-10 and AC-11 also depend on the model leaving the sub-heads out at depth 2. A sub-head returned at
level 2 passes every code check. If that happens, the report says so; it is not a host defect.

### AC-1 · The step runs for every non-media Harness input, and its skips are logged

- **Verified by:** unit tests of `_describe_harness` and `run` with a stub broker, one per kind
  (text, Markdown, docx, pptx, xlsx, csv, html, epub, image, pdf), and one each for a 1,500-character
  text, a body of 1,600 one-line units, a body of under 1,500 units whose prompt would pass
  90,000 bytes, a deadline with 500 s left, a digest `authorize` refuses and a media base.
- **Passes when:** each base of 2,000 or more eligible characters makes exactly one call, or two
  after a refused reply. The 1,500-character text, the two large bodies and the 500-s deadline
  make no call and log `STRUCTURE_SKIPPED` with `source_short`, `units_many`, `units_many` and
  `no_time`. The refused digest makes no structure call and no Harness call, and logs no
  `STRUCTURE_*` line. The media base logs no
  `STRUCTURE_*` line, and its required starts are today's.
- **Trace:** `STRUCTURE_STARTED`, then `STRUCTURE_CALL_FINISHED` or `STRUCTURE_SKIPPED`.

### AC-2 · The request holds only unit indexes, marks, counts and cut eligible text, and the reply changes no byte

- **Verified by:** a unit test that captures the request for an invented Markdown source with
  front matter, a masked picture link, a table and two `##` headings.
- **Passes when:**
  - the units are numbered from 0 in body order;
  - the headings are marked `h2`, and the table is marked `table`;
  - no unit text is longer than 160 characters plus `…`;
  - the masked link's bytes and the front matter are absent, and a fully masked unit reads
    `[not shown]`;
  - the request, as UTF-8 with JSON escapes, is within 90,000 bytes;
  - after an accepted map, the view digest and the published note's recovered source equal the
    base's bytes.

### AC-3 · Every check refuses its fault, one re-ask is told the code, and each failure falls back or stops as part 3 says

- **Verified by:** recorded replies, one per row of the check table in part 3, plus a valid map, a
  one-section map and two failing replies in a row. For the failure table: a stub worker that
  raises each class in turn: `structure_budget`, `structure_upstream`, `structure_review_incomplete`,
  the call's own 120 s, `harness_runtime_unavailable`, `structure_failed`, an error code no row
  names, `_reserve`'s `harness_budget` and `harness_budget_config`, cancellation and describe's
  deadline.
- **Passes when:**
  - each faulty reply is refused with its code;
  - the second call's request ends with `Your previous reply failed: <code>.`;
  - a valid second reply is used;
  - two failed replies, `structure_budget`, the carrier failures and the call's own 120 s each give
    `STRUCTURE_FALLBACK` with `reason` the check code, `budget` or `transport`. On a source with
    `##` headings that fallback uses `map=headings`, and on one without headings it uses `map=size`
    with today's required starts byte for byte. The epoch goes on to the Harness and can publish;
  - `harness_runtime_unavailable`, `structure_failed` and the unnamed code each fall back with
    `outcome=transport` and the code in `harness_reason`;
  - the process-ceiling refusals, cancellation and describe's deadline end the epoch with today's
    result for that code, and no Harness attempt starts;
  - the one-section map logs `outcome=flat`;
  - on a long source with `#`, `##` and `###` headings, the headings map makes every heading a
    section and a required start, the `###` ones clipped to level 2, so the required starts include
    every start amendment 5, part 2 requires today.
- **Trace:** `STRUCTURE_MAP_REFUSED call=1 check=…`, `STRUCTURE_CALL_FINISHED call=2`,
  `STRUCTURE_MAP_ACCEPTED` or `STRUCTURE_FALLBACK`.

### AC-4 · An accepted map gives each section a fragment, a header row and a Contents row, and windows follow sections

- **Verified by:** `prepare`, `build` and `read_note` on an invented 30,000-character source with a
  recorded map of 3 parts at level 1 and 9 sections at level 2, one of them 12,000 characters long,
  and a recorded proposal whose `fragment_starts` holds 5 allowed starts that are not section
  starts.
- **Passes when:**
  - every section start is a required start, and section 1 is at 0;
  - every window start is a section start, except one cut inside the 12,000-character section;
  - the fragments are exactly the required starts, and `HARNESS_FRAGMENT_STARTS` logs
    `starts_dropped=5`;
  - `INDEX.md` and `parts` show the section titles;
  - the note's `sections` has 12 rows with the anchor of each section's first fragment and the
    right levels. The recorded map's 12 titles include one holding `[`: 11 rows have the recorded
    title with `title_from: model`, and that one has its copied line with `title_from: line` and
    its `title_range`;
  - the Contents section rows hold the same titles as the header;
  - a copied title holding U+0085 and one holding U+007F are written escaped in the header, and
    `read_note` returns them equal to their ranges;
  - the guide holds 3 unindented and 9 indented section rows, the indent before the dash, then the
    topic rows;
  - `read_note` and the `scenarios/` twin return the sections;
  - a short source (one window) with a map of 3 sections publishes exactly 3 fragments.
- **And refuses:** each of these mutations of the published note is refused by `read_note`:
  - a copied title one byte off its range;
  - a model title holding `[`, a model title of 121 characters, a model title with a space at its
    end, and a model title with a `title_range`;
  - an unknown `title_from`;
  - a range outside its section;
  - an anchor that is not a fragment;
  - anchors out of order;
  - a level jump of 2, or a level over 4;
  - `sections` without `section_map`;
  - a section row missing from the guide;
  - a topic row placed before a section row.

  Each is refused with `harness_sections` or `harness_guide_topics`. A base whose header holds
  `section_map` or `sections` is refused by `prepare` with `harness_envelope`.

### AC-5 · Titles are written by the model and checked, and a failed title is copied from the source

- **Verified by:** an invented Russian-language Markdown source on the synthetic persona's layer, of
  about 15,000 characters, with at least 30 units with eligible text, so that 15 sections pass
  `structure_too_many` (ceil(U / 2)), and 15 sections: 3 at level 1 and 12 at level 2. Some sections have a
  `##` title line, and some a font-only title line. A recorded reply gives the 15 titles. Titles
  1 to 5 should pass:
  1. a title built from the section's words;
  2. a title that retells the section in other words, sharing one 4-letter word start with it;
  3. a title that matches only through `ё` read as `е`;
  4. a 4-letter title word whose first 3 letters equal those of a pool word, and whose fourth
     letter differs, as when a 4-letter singular noun appears in the title in the plural;
  5. a level-1 title grounded only in its level-2 children's text, not in its own title line.

  Titles 6 to 15 should fail. Each is paired with a title unit, so that each copy rule is reached:
  6. 61 characters; its title unit is a `## Title` line;
  7. white space only; its title unit is a 150-character line;
  8. a line break inside; its title unit is a line holding an HTML comment marker;
  9. a number instead of a string; its title unit is `null`;
  10. holding `[`; its title unit is a unit whose text is only an empty HTML comment;
  11. starting `1. `; a plain title line;
  12. holding an HTML comment marker; a plain title line;
  13. holding `mdfy-`; a plain title line;
  14. Latin letters over a Cyrillic section; a plain title line;
  15. Cyrillic, sharing no word start with its pool; a plain title line.

  One more recorded map has a 300-character paragraph as a title unit.
- **Passes when:**
  - titles 1 to 5 are used as written, with `title_from: model` and no `title_range`, in the
    header and in Contents, and the header shows them as Cyrillic characters, not `\u` escapes;
  - titles 6 to 9 are refused `structure_title_shape`, 10 to 13 `structure_title_markup`, 14
    `structure_title_language` and 15 `structure_title_ungrounded`. Each logs one
    `STRUCTURE_TITLE_REFUSED` with its code and its `section`, and `STRUCTURE_MAP_ACCEPTED` shows
    `titled_model=5` and `titles_copied=10`;
  - the map is accepted with no re-ask, and each refused title is replaced by its copied line:
    - for 6, the `##` and trailing marks are removed;
    - for 7, the line is cut to 120 characters;
    - for 8, the line is cut before the comment marker;
    - for 9, the title is `title_from: lead` with at most 60 characters;
    - for 10, the title is `§K` with `title_from: none`;
    - for 11 to 15, the title is the plain line with `title_from: line`;
    - every copied title with a range equals `source[title_range]`;
  - the 300-character paragraph as a title unit is refused `structure_title_unit` (a map check, as
    before);
  - no log line holds a title.

### AC-6 · Docling headings are a hint: the model can keep, drop or add them

- **Verified by:** an invented Markdown source with 6 `##` headings. Two of the 6 are one running
  header repeated, and the source begins with one of the 4 others. The source also has 2 font-only
  title lines. A recorded map keeps the 4 headings, drops the 2 repeats and adds the 2 title lines.
- **Passes when:** `STRUCTURE_MAP_ACCEPTED` shows `sections=6`, `hint_headings=6`, `hint_kept=4`,
  `hint_dropped=2` and `hint_added=2`. The dropped headings start no section and no fragment.

### AC-7 · The graph and search read the new notes with their code unchanged, and an earlier note reads as before

- **Verified by:** the graph module's `_harness_note` and search's harness reader, both loading
  `scenarios/harness_note_reader.py`, over a note from AC-4 and over a note published before this
  build; and the amendment 8 and 9 tests that compare the twin with `src`.
- **Passes when:** both read both notes, and their code has no diff. The twin is byte-identical to
  `src/memory_os/harness_note_reader.py`. The earlier note's `read_note` result equals today's, with
  `sections` `None`. The server's note verifier accepts the new note (digest, kind, model), and the
  server has no change beyond the relay keys of part 8.

### AC-8 · A Word table with bold cells is written once

- **Verified by:** the Docling child, through the default route on an isolated instance, with an
  invented docx. It holds a 4×11 table whose header row and one column are bold, plus a caption
  paragraph. Also an invented html with a table whose cells hold `<b>` and two paragraphs, and an
  invented docx whose table cell holds a picture.
- **Passes when:**
  - the docx receipt has the table item and no paragraph item between the table and the caption
    that repeats a cell's text;
  - `metrics.table_cell_items` is 14 for the docx;
  - the caption stays;
  - the cell picture stays as its own item, as today;
  - the html table is written once, and its `table_cell_items` is above 0;
  - a docx with a plain table converts byte for byte as before.
- **Trace:** `CONVERT_ROUTE_FINISHED … table_cell_items=14`.

### AC-9 · A bare evidence pair is read as one range

- **Verified by:** `resolve_text_proposal` over the owner's case reproduced on invented text: a
  topic and a summary point with `"evidence": [a, b]`, a claim with `[a, b, c]`, and one with
  `[a, [b, c]]`.
- **Passes when:** the first two bind as `[[a, b]]` and log `form=evidence_bare_pair` once each. The
  other two are refused `harness_evidence_shape` as now.

### AC-10 · Live: an invented Word file with font-only headings, two parts and ten sections

- **Verified by:** a fixture generator, `scenarios/fixtures_structure_docx.py`, which writes raw
  WordprocessingML with no new dependency. It makes an invented handbook on the synthetic persona's
  layer, of about 18,000 characters. It holds:
  - a title line and an introduction;
  - two part lines, set bold;
  - ten sections, five in each part, whose headings are "NN  Name" lines set bold and at 16 pt in
    the Normal style, each with two sub-heads in bold capitals;
  - a summary table with a bold header row and a bold name column.

  The generated file is placed in a local stand's watched folder, and its note is read over MCP and in
  the Note panel.
- **Passes when:**
  - Docling's receipt has 0 heading items and `table_cell_items` of 14;
  - `STRUCTURE_MAP_ACCEPTED` shows each of the ten headings as a section start, and the two parts
    as sections with a smaller level number;
  - each of the ten sections has a title with `title_from: model`, or a copied title and a
    `STRUCTURE_TITLE_REFUSED` line naming why;
  - each of the ten sections has its own anchor, and no fragment boundary and no window start falls
    inside any of them; their sub-heads start no section;
  - Contents lists the ten sections with their anchors and the header's titles;
  - the table's cells appear once in the body;
  - the note is published.

  The report gives the counts: units, `hint`, sections by level, titles by `title_from` and
  refused titles by check, fragments, `starts_dropped`, windows, Contents section and topic rows,
  and the epoch's spend. It may quote the invented titles.

### AC-11 · Live: the owner's file again on a local stand

- **Verified by:** "again" (a full epoch) on a test docx (`425baeea…`) on a local stand,
  after the build. The note is read over MCP.
- **Passes when:**
  - the receipt has no repeated cell paragraph. It is expected to hold 161 items (174 − 14
    paragraphs, plus 1 table), if Docling's output is otherwise the same;
  - the structure step runs with `hint=none`, and its map is accepted, at most after one re-ask;
  - each of principles 01 to 10 is a section start with its own anchor, a title, and a Contents
    row. The title is the model's (`title_from: model`), or a copied line with a
    `STRUCTURE_TITLE_REFUSED` line naming why;
  - the two parts are sections with a smaller level number (higher in the tree) than the
    principles;
  - no fragment boundary and no window start falls inside a principle;
  - Contents is not empty even if every topic is dropped.

  The report gives the counts and byte offsets only: items, units, `hint_headings`, sections by
  level (the Verifier's reading expects about 13: the title, 2 parts and 10 principles), titles by
  `title_from` and refused titles by check, each
  principle's start byte and length, fragments, `starts_dropped`, windows, Contents rows (sections
  and topics), dropped items by reason, `table_cell_items`, the receipt's status, and the epoch's
  spend split into structure, generation and review. No text of the file, and no title, is copied
  into the report. The owner reads the titles himself in the Note panel.

### AC-12 · Nothing else regresses, within the spend

- **Verified by:** the module's whole suite, the server's relay and vocabulary tests, and on a local stand one invented Markdown file with headings that was accepted earlier.
- **Passes when:**
  - every suite passes;
  - the earlier Markdown file publishes with `section_map=model`, and its sections include its
    `##` headings within `STRUCTURE_DEPTH`, unless the log shows them dropped (`hint_dropped`);
  - the live checks of AC-10, AC-11 and AC-12 together spend under USD 1.00, the stand's pilot cap,
    estimated before the run at about USD 0.60 (three notes, each at most the USD 0.20 ceiling).

## Scope of change

**May change (in `apps/mdfy-pipeline` unless named):**

- `src/memory_os/harness_sections.py` (new): units, the request and its byte bound, the checks of
  part 3, the headings map, the title checks and the title cut, and `STRUCTURE_DEPTH`;
- `src/memory_os/harness_validation.py`: in `prepare`, the map, required starts and window packing
  by sections, and the envelope check of the two keys; `Plan`; `text_starts` (dropping the agent's
  other starts with a map); `generation_input` (`sections`); `parts_table`; `_render` (header keys
  and section rows); `resolve_text_proposal` (part 6);
- `src/memory_os/harness_note_reader.py` and its byte-identical twin
  `scenarios/harness_note_reader.py`: the optional keys and the guide check;
- `src/memory_os/harness_enrich.py`: the step in `run`, `settled` starting at the step's cost, the
  failure mapping of part 3, the prompt sentence, `INDEX.md` paths, the log lines, and the
  epoch-level diagnostics folder in `Keeper`;
- `src/memory_os/harness_worker.py`: `structure()` beside `review()`, with
  `MAX_STRUCTURE_SECONDS`, `_reserve(STRUCTURE_LIMIT)`, the `structure_<reason>` errors, and amendment
  11's verified endpoint (`harness_runtime_unavailable`, the pinned `DOCKER_HOST`);
- `src/memory_os/harness_broker.py`: `STRUCTURE_LIMIT`, `STRUCTURE_OUTPUT`, `_structure`, and the
  `structure` mode of `_bootstrap`;
- `src/memory_os/door_steps.py`: `_describe_harness` passes the receipt item starts, and `convert`
  carries `table_cell_items` to `CONVERT_ROUTE_FINISHED`;
- `src/memory_os/converters/docling_structured_child.py`: `render_items` and `metrics`;
- `src/memory_os/converters/docling_comparison.py` and `docling_office_trial.py`: no edit expected.
  Both store the child's `metrics` whole, so `table_cell_items` reaches the receipt as soon as the
  child writes it;
- `tests/` (new and changed tests), `tests/fixtures/host_vocabulary.json`, and:
  - a shared fixture that stubs `structure()` as a fallback (see "Acceptance criteria");
  - amendment 11's frozen-flags test, which gains `structure()`'s arguments;
  - the expectations of `test_harness_long_source.py`, `test_harness_amendment5.py` and
    `test_harness_amendment10_kinds.py` on heading sources (see "Must keep working");
- `scenarios/fixtures_structure_docx.py` and a scenario record for AC-10 to AC-12;
- `docs/architecture/MAP.md` and `AGENTS.md` (one paragraph on the step and its log);
- `apps/server/src/PipelineProcess.ts`: the relay keys only;
- `docs/specs/SPEC-081-…md`, amendment 11 only: the sentence of part 5 and the added line of part 4
  that part 10 names.

**Must not change:**

- `enrich_format_version`, and the fragment framing and its readers' rules for notes without
  `sections`;
- the graph and search code, and the web app;
- the models-file schema and the stand's models file;
- the Docling pin;
- the Harness image, its pin, its overlay, `_trusted`'s flags, and the generation and review
  limits;
- the note ceiling (USD 0.20) and the attempt budgets;
- media's route;
- `harness_item_map`.

**Must keep working:** every SPEC-081 acceptance replay, and notes published before this build,
with one stated change. On a source with Markdown headings the headings map now applies when the
call is skipped or falls back, as it does in every test through the shared stub. Then:
- every heading line is a required start on every source size, as amendment 5, part 2 already
  requires on a long source; deeper headings are clipped, not dropped, so no start it requires
  disappears;
- the windows are packed by sections;
- the agent's other starts are dropped and counted in `starts_dropped`;
- the note gains `section_map: headings`, `sections` and the section rows in Contents, and
  `HARNESS_LONG_SOURCE_PREPARED` gains `section_starts` and `map`.

This build updates the expectations of `test_harness_long_source.py`, `test_harness_amendment5.py`
and `test_harness_amendment10_kinds.py` to match. Nothing else in them changes.

**Size.** About 560 lines of code (the new module about 290, with the title checks; `prepare`, windows, starts and render
about 100, the reader about 50, the worker and broker mode about 50, wiring, failure mapping and
logs about 50, the child fix about 20) and about 560 lines of tests and fixtures. That is one
implementer session of medium size, plus a live check of three notes.

## Open questions

None: the owner's answers are below.

## The owner's answers

The owner answered the four questions of the earlier drafts on 2026-12-08. The answers are recorded
in product decision 369, last section:
- **Depth:** anchors on levels 1–2, so each principle is one fragment. `STRUCTURE_DEPTH = 2`.
- **Contents:** section rows first, then the topic rows.
- **Titles:** written by the model, not copied. Code checks each title (part 4), and a failed
  title is replaced by the copied line. This differs from the earlier default of copying.
- **Model:** the same `harness_generate` job, with no separate stage on the Models page.

## Verifier reading 2026-12-08

Read: against the code (`apps/`), which runs on a local stand. The files read were
`harness_enrich.py`, `harness_validation.py` (`_boundaries`, `prepare`, `reading_windows`, `parts_table`,
`resolve_text_proposal`, `_front`, `_render`, `build`), `harness_structured.py`, `harness_broker.py`,
`harness_worker.py` (`review`, `_reserve`, `_trusted`), `door_steps.py` (`convert`, `_describe_harness`,
`describe`), `harness_note_reader.py` and its copy in `scenarios/`, `converters/docling_structured_child.py`
(`render_items`, `table_rows`), `converters/docling_office_trial.py`, `converters/docling_comparison.py`,
`tests/fixtures/host_vocabulary.json`, the server's `PipelineProcess.ts` and `PipelineResult.ts`, search's
`readers.py` and `cut.py`, the graph's `extraction/note.py`, the web app's `noteContents.ts`, and Docling 2.99
(`msword_backend`, `html_backend`) with docling-core 2.82. The case was checked against the receipt and the
attempt-2 diagnostics, by counts and byte offsets only. No model, server or code was run.

**Confirmed.**

- **The case.** The receipt has 175 items: 174 `paragraph` and 1 `table`. None has headings. `chunks` is
  null, and the status is `failed / comparison_chunk_coverage_invalid`, which `load_receipt` accepts
  (`CHUNK_FAILURES`). The body is 26,017 bytes and 14,973 characters, and it has no Markdown heading line.
  BOUNDARIES of attempt 2 holds 175 allowed starts (one per item), `required_starts` [0, 17517] and
  two reading windows. The proposal's `fragment_starts` is [0, 12686], and the note has 3 fragments.
  Byte 12686 is the start of the second part's line. Byte 17517 lies between the starts of the eighth
  principle (16655) and the ninth (18528), so the cut is inside the eighth principle.
- **The empty Contents.** The drop table has 24 drops: 19 summary points and 5 topics, all
  `harness_evidence_shape`, decided by `format`. Every topic title, description, keyword and every
  point statement wrote its evidence as a bare pair. The summary and `doc_type` used the list form.
- **The repeated cells.** The table is item 143 (11 rows × 4 columns). Items 144–157 are 14 paragraphs.
  Each equals one cell's text: the 4 header cells and the 10 cells of the third column. Item 158 is not
  a cell. Docling 2.99 makes a `RichTableCell` for a cell with formatted runs (`_is_rich_table_cell`).
  `_group_cell_elements` moves the cell's paragraphs into a group whose parent is the table.
  docling-core 2.82 `_iterate_items_with_stack` skips only a picture's children. `table_rows` writes
  `cell.text`. The office route's `_unchecked_reconcile` keeps the items, and the checked Word path holds
  any table. The HTML backend groups rich cells the same way (`process_rich_table_cells`). AC-11's
  expected 161 items is right.
- **Today's anchors.** The parts of "What the Harness does with anchors today" match the code, except the
  points in blocking items 6 and 9 below.
- **Egress.** `authorize` admits both jobs before any text leaves. The structure call can use
  `keys[0]` (`harness_generate`), the same provider allowlist and the same model. So it sends a subset
  of the same text to the same recipient under the same rule. On a refused digest, nothing is sent.
- **Bytes and boundaries.** The reply holds unit indexes and levels only. Titles are cut from the source
  by range, and `read_note` recovers the body and checks its digest. So no byte can change. Units are
  allowed starts, which on a Docling base are item starts, so each boundary falls between paragraphs.
  The checks of part 3 cover order and coverage. This meets product decision 369's three checks.
- **Windows.** Packing whole sections keeps `WINDOW_MAX_CHARS`. A section over the limit is cut by
  today's packing. Each window start stays a required start.
- **Model failures do not stop the step.** On the owner's file, a simulated map has 43 sections: the
  title, 2 parts, 10 principles and 30 sub-heads. That passes the size checks. The limit is
  ceil(175 / 2) = 88, and the median section is 248 characters, above 120. The request is about
  13,500 characters (22,100 bytes), so the ceiling reservation is about USD 0.009, under USD 0.02.
  The listed prices match the stand's models file.
- **Relay.** The six block names are 17–23 characters. Every code value named is at most 30 characters
  and has the code form. No reserved key is used. The keys said to exist are in the server's sets:
  `units`, `sections`, `call`, `request_bytes`, `input_tokens`, `output_tokens`, `duration_ms` and
  `eligible_bytes` as counters; `check`, `outcome`, `reason`, `kind` and `reader` as codes; and
  `cost_usd` as a form. The new keys are in neither the fixture nor the server.
- **SPEC-081 Amendment 11** (the other copy) has no part on the bare pair. Its own Verifier reading says so.
  So part 6 stays. Its last sentence and the fifth open question are now settled (fix 11).
- **Readers.** The graph and search ignore unknown header keys: `linked_entries` reads only the four
  item lists. The server's `verifyNote` reads the YAML and checks `kind` and `sha256`. The web app's
  `noteContents` does not parse a v3 Harness guide, because its pattern needs a blank line after the
  guide marker.

**Blocking.**

1. **The structure call cannot be sent at the size part 1 allows.** The review carrier
   (`harness_broker._review`, line 482) sends no `listed_prices`. So `Budget.reserve` reserves at the
   ceiling price: USD 0.30 input, 1.20 output, at 2 bytes a token. With `STRUCTURE_LIMIT` USD 0.02 and
   4,000 output tokens, the request payload must be at most about 97,000 bytes. 120,000 characters is
   about 124,000 bytes of ASCII and about 240,000 bytes of Cyrillic. Either is refused before it is sent.
   The refusal comes back as `harness_budget` (worker line 1156), which is in `STOPS` and would end the
   epoch.
   - **Fix:** bound the request in UTF-8 bytes. `units_many` applies when the user message would pass
     90,000 bytes, which keeps the payload under the ceiling reservation. Restate part 9's largest
     request as 90,000 bytes, about 45,000 tokens, about USD 0.012 at listed prices. Alternatively, pass
     the job's `listed_prices` to the structure carrier and recompute.
2. **`harness_worker.py` must change, but the scope does not list it.** `review()` is fixed to
   role `review`, `REVIEW_LIMIT`, `MAX_REVIEW_SECONDS = 90` (not part 9's 120 s) and the carrier mode
   `review`. `_bootstrap` also has no `structure` mode.
   - **Fix:** add `harness_worker.py` to the scope (a `structure` call beside `review`). Name the carrier
     mode `structure`, with role `structure`, `REVIEW`-like single call, `STRUCTURE_LIMIT`, 4,000 output
     tokens and 120 s.
   - Say that it runs a carrier container of the pinned Harness image with the broker bind-mounted, as
     review does. Say that it reserves against the process ceiling through `_reserve`.
3. **The search and graph readers are not the file the spec changes.** Search (`readers.py`,
   lines 15–24) and the graph (`extraction/note.py`, line 28) both load
   `apps/mdfy-pipeline/scenarios/harness_note_reader.py`. Tests (`test_harness_amendment8.py`, line 398;
   `test_harness_amendment9.py`, line 827) require that file to be byte-identical to
   `src/memory_os/harness_note_reader.py`. If only `src` changes, the graph and search refuse every
   note with a section row (`harness_guide_topics`), and AC-7 fails.
   - **Fix:** add `scenarios/harness_note_reader.py`, kept byte-identical, to "May change".
   - In part 4 and AC-7, say that the graph and search read through that copy. Their own code does not
     change.
4. **The Contents indentation breaks the Markdown.** The row
   `- {two spaces × (level − 1)}{title} …` puts the spaces after the marker. In CommonMark, a marker
   followed by 5 or more spaces opens an indented code block. So level-3 and level-4 rows render as
   code, and level 2 is not nested.
   - **Fix:** `{two spaces × (level − 1)}- {title} [§K](#mdfy-v3-N-fK) <!--mdfy-v3-N-sI-->`. This
     is the nesting form SPEC-076 already uses (`noteContents.ts`, line 695: `^(  )?- `).
5. **The link text is `§K`, not `§fK`.** `_render` (line 1074) and `_guide_matches` (line 154) write
   `[§{anchor[len(prefix)+1:]}]`. That is `[§1](#mdfy-v3-0-f1)`.
   - **Fix:** correct the topic-row description under "What the Harness does with anchors today".
   - Write the section rows with `[§K]`, as `§K` is already the `title_from: none` title.
6. **When the structure step fails, is it a fallback or a stop?** Part 3 says a transport failure and
   `budget` fall back. But the worker reports every carrier failure as `RuntimeError("harness_<reason>")`.
   `harness_budget`, `harness_timeout`, `harness_deadline` and `harness_cancelled` are in `STOPS`.
   - **Fix:** give the mapping.
     - Fallback: `upstream`, `provider`, `review_incomplete` and `review_shape` (the reply was cut or is
       not text), and the per-call reservation refusal. Log these as `outcome=transport` or `budget`.
     - Stop, as today: the process ceiling (`_reserve` raising `harness_budget` or `harness_budget_config`),
       cancellation and describe's deadline.
   - AC-3 then tests each class.
7. **The agent's own starts can still cut a principle, so AC-10 and AC-11 cannot be met by the host.**
   Part 4 keeps joining the agent's allowed `fragment_starts` (`text_starts`). The agent can propose any
   item start, as it proposed 12686 on the owner's file. Then "no fragment boundary falls inside a
   principle, except at its sub-section starts" depends on the model.
   - **Fix:** choose one of these.
     - (a) With a map, `text_starts` keeps only section starts and window starts, drops the rest, and
       logs the drop count on `HARNESS_FRAGMENT_STARTS` (`dropped`, an existing counter).
     - (b) Restate AC-10 and AC-11 for required starts only, and report the agent's extra starts as a
       count.
   - (a) fits the owner's words, which ask for one tag for each principle.
8. **Settled spend must start with the structure calls.** `settled` is created at line 1139 and is
   increased only by the attempt's `event()`. The structure step runs before `prepare`, so outside
   that loop.
   - **Fix:** say that `settled` starts at the structure calls' settled cost. Then the per-note
     USD 0.20 holds: the first attempt's limit stays `min(0.10, 0.20 − s − 0.025)` = 0.10 for
     s ≤ USD 0.04, and later attempts lose s.
   - Part 9's pre-call skip ("settled + 0.02 + review reserve > 0.20") can never fire at that point.
     Drop it or keep it as a guard, but do not cite it as the budget path.
9. **The claim that the code is byte-identical is wrong for `door_steps.py`.** The main copy differs from
   this copy in the route choice (`model_config.describe_routes`, line 838, and `_harness_media`,
   line 691). `_describe_harness` is the same.
   - **Fix:** say so. "Every Harness input" then means every item that `describe_routes` sends to the
     Harness.
10. **`CONVERT_ROUTE_FINISHED` is logged in `door_steps.convert` (line 304), not in the converters.**
    - **Fix:** in the scope, `door_steps.py` also carries `table_cell_items` from the receipt's
      `metrics` to that line.
11. **Amendment 11.**
    - **Fix:** strike part 6's last sentence and the fifth open question. Amendment 11 has no such part.
    - In part 7, replace "a layer other than `synthetic` (which `authorize` refuses today)". Say that the
      step sends only where `authorize` admits the Harness: `synthetic` today, and `owner` once
      amendment 11 is built, under product decisions 352 and 368, which name Flash for Enrich there.
      The diagnostics stay synthetic-only.
    - Whichever of the two is built second rebases the prompt and header changes on the other.
12. **The owner's file's text is quoted.** "The case" and AC-11 quote three of its heading lines. Part 7
    says only counts enter the records.
    - **Fix:** describe those lines, for example "the line of part I", "the line of principle 01" and
      "a capitalised sub-head". In AC-11, name the principles by number only.

**Non-blocking, to fix while answering.**

- Define `hint_kept`, `hint_dropped` and `hint_added`, and say whether section 1 at the first unit counts
  as added. AC-6's source should begin with one of its `##` headings, so that 4/2/2 is exact.
- `levels` is four comma-joined counts, such as `levels=2,10,30,0`. On the server it is a `keyForms` entry
  in the `counter_list` pattern, not a set member.
- `prepare`'s envelope check (line 707) should also refuse `section_map` and `sections` in a base header.
- Headings map: "raised to at most the previous level plus 1" should read "lowered to". The first
  section's level is 1.
- The reader: "inside the section's range" means the flat range, from its anchor's fragment start to
  the next section's.
- The structure files need an epoch-level place in `Keeper`, which today writes only `a<N>/`. Name it,
  for example `<epoch>/structure/`.
- AC-11: "at a lower level than the principles" should read "with a smaller level number (higher in the
  tree)".
- AC-8 html: Docling 2.99 groups an HTML rich cell under the table. So the criterion can be definite:
  written once, and `table_cell_items` > 0.
- Depth, open question 4: say plainly that with 4 levels no pair of tags encloses a whole principle. Each
  principle's own pair holds only its lead lines, before its first sub-head. Anchoring levels 1–2 gives
  one fragment per principle on the owner's file: 13 sections, the largest 6,073 bytes, under the window.
  The owner's words favour that. His choice is needed, but it does not block the build.
- The fallback to Docling's headings before the size cut differs from the letter of product decision
  369 ("keeps the size-based cut"). It follows his clarification, and on a file without headings it
  is the same. Note this in the text.

The status stays `draft`.

## Verifier check of the answer 2026-12-08

Read: the revised body against the code (`apps/mdfy-pipeline/`), and SPEC-081 amendment
11, now `ready`, as it is in the other copy. The owner has said amendment 11 is built first, so this specification is built
second. No model, server or code was run.

**Confirmed.** The 12 blocking points of the first reading are applied in the body.
- The code named in "The case" is byte-identical to the main copy's in the files listed. `door_steps.py` differs only
  in the route choice.
- No text of the owner's file is quoted.
- The new `starts_dropped` is right. The first reading named `dropped` as an existing counter, and that was
  wrong: neither the fixture nor the server has it.
- The request bound holds. The broker wraps the prompt in about 297 bytes, not about 150. A 90,000-byte prompt
  reserves about USD 0.0190 at the ceiling price. The largest payload under USD 0.02 is about 97,200 bytes, so
  the re-ask line also fits.
- `STRUCTURE_DEPTH = 2`, the AC-10 fixture and the hint counts are consistent:
  - on the owner's file a depth-2 map has 13 sections, and the median is a principle's length;
  - AC-6 gives 4 + 2 = 6 sections.
- The fallback-or-stop table matches the worker. `_guard` raises `harness_timeout` and `harness_cancelled`, and
  `_reserve` raises `harness_budget`.

**The two open points of the answer.**
- **`docling_comparison.py` and `docling_office_trial.py` need no edit.** The office path stores
  `reply["metrics"] | {…}` (`docling_comparison.py` near line 1080), and the web path stores
  `{**reply["metrics"], …}` (near line 827). So `table_cell_items` reaches the receipt as soon as the child
  writes it. Take the two files out of "May change", or keep them as "no edit expected". Only `door_steps.convert`
  reads the count for the log line.
- **`MAX_WINDOW` bounds the whole body.** `harness_enrich.source_view` (line 298) refuses a text-route body over
  64 KiB with `section_map_limit`. `prepare` requires the same bound.

**Blocking.**

1. **Rebase on amendment 11. That amendment is now built first, so part 10 must say what this build does, not
   "whichever is built second".**
   - (a) **The worker.** Amendment 11, part 4 makes `generate` and `review` raise `harness_runtime_unavailable`
     before any `docker` call when no endpoint is verified in the process. `structure()` must do the same.
   - (b) **The frozen flags.** Amendment 11's frozen-flags test captures the arguments of `generate` and
     `review` only. Part 10's "so that test covers it" is not true. This build adds `structure`'s arguments to
     that test, with the trusted mounts, as for review.
   - (c) **Order.** Say that the structure step runs after `preflight`, which checks the ceiling and then the
     container. So every refusal in amendment 11, part 2 still sends nothing.
   - (d) **What leaves.** Amendment 11, part 4 says an attempt that started no worker sent nothing, "because
     generation requests leave only through the worker's broker". After this build, text also leaves through
     the structure carrier, before any attempt. Say that the evidence of what was sent now also includes
     `STRUCTURE_CALL_FINISHED` and `HARNESS_MODEL_REQUEST role=structure`. This build adds one line saying
     so to amendment 11's part 4.
   - (e) **The ceiling.** Amendment 11, part 5 says "Generation and review of the Harness only". This
     specification changes that sentence itself, to "Generation, review and the structure calls of the Harness".
     Add the SPEC-081 file to "May change": that sentence and the line of (d), plus a changelog line there.
   - (f) **Logs.** `HARNESS_HANDOFF_VERIFIED` already carries amendment 11's `layer`. This build adds
     `section_starts` and `map` beside it.
2. **Unclassified failures of `structure()`.** The table names some reasons but not all.
   - It does not name `harness_runtime_unavailable`, which `_docker()` raises when `docker` is missing, and which
     (1a) raises without a verified endpoint.
   - It does not name a carrier exit with no reason (`review()` writes `review_failed`), `key`, `mode`, or the
     worker's own input limit.
   - **Fix:** every other failure of `structure()` falls back. It is logged `outcome=transport`, with the code in
     `harness_reason`. Then the Harness meets the same fault as today.
3. **The headings map changes SPEC-081 behaviour, but the scope says every replay keeps working.** On a source
   with Markdown headings, the headings map now applies when the call is skipped or fails. That changes three
   things:
   - it packs windows by sections;
   - it drops the agent's other starts;
   - at depth 2 it drops headings below the second level from the required starts. Amendment 5, part 2 requires
     a fragment at every heading of a long source.

   Tests through `run` check `HARNESS_LONG_SOURCE_PREPARED` and the starts on heading sources:
   `test_harness_long_source.py`, `test_harness_amendment5.py` and `test_harness_amendment10_kinds.py`. They also
   need a stub for `structure()`, or they reach Docker.
   - **Fix (a):** a shared test fixture stubs `structure()` as a fallback unless a test asks otherwise, as
     amendment 11 does for its container check.
   - **Fix (b):** in the headings map, every heading line that is a unit start begins a section. A level deeper
     than `STRUCTURE_DEPTH` is clipped to `STRUCTURE_DEPTH`, not dropped. Then no start that amendment 5
     requires today disappears. Only the model's map leaves out deeper headings.
   - **Fix (c):** "Must keep working" names what changes on heading sources: the windows, the dropped agent
     starts and the new header keys. This build updates the expectations of those tests to match. Put the
     change in "What changes, in short".
4. **The reader's level bound must be the format's, not the producer's setting.** The reader, and the
   `scenarios/` twin through which the graph and search read, check levels 1–`STRUCTURE_DEPTH`. If the setting
   is ever lowered, published notes become unreadable.
   - **Fix:** the reader accepts levels 1–4, the format's bound. The producer's check (`structure_level`) stays
     at `STRUCTURE_DEPTH`.
   - In AC-4, the mutation "a level over `STRUCTURE_DEPTH`" becomes "a level over 4".

**Non-blocking.**
- Part 9: the wrapper is about 300 bytes. The sum is still about USD 0.019.
- Part 1: `not_authorized` can never be logged, because `authorize` refuses inside `_describe_harness` before
  `run`. Drop it from `STRUCTURE_SKIPPED`'s reasons, or say that it is not logged.
- AC-10 and AC-11 depend on the model leaving the sub-heads out at depth 2. A sub-head returned at level 2 passes
  every code check. That is acceptable for live criteria. If it happens, the report says so; it is not a
  host defect.

The status stays `draft`. After the four blocking fixes, a closing check can set it `ready` without another full
reading.

## Verifier closing check 2026-12-08

Read only, against the code while amendment 11 is being built there. The four blocking fixes hold:

1. **Amendment 11.** Part 10 matches the main copy: `harness_enrich.preflight` calls `harness_worker.sandbox_checked`,
   the worker pins `DOCKER_HOST` to the verified endpoint and raises `harness_runtime_unavailable` without it.
   `structure()` follows the same guard, the frozen-flags test gains it, and the step runs after `preflight`.
   In SPEC-081, part 4's added line names `STRUCTURE_CALL_FINISHED` and `HARNESS_MODEL_REQUEST role=structure`,
   and part 5's "What the ceiling counts" counts the structure calls. Both agree with part 10.
2. **Failure classes.** The fallback table's last row sends every other failure, `harness_runtime_unavailable`
   and `structure_failed` included, to the fallback with the code in `harness_reason`; AC-3 covers them.
3. **Headings map.** Deeper levels are clipped, not dropped. A shared fixture stubs `structure()` as
   `structure_upstream`. "What changes", "Must keep working" and the scope name the three test files.
4. **Reader.** The reader accepts levels 1–4; AC-4 rejects a level over 4; the producer keeps `STRUCTURE_DEPTH`.

The two non-blocking points hold: the wrapper is about 300 bytes, and part 1 says no `STRUCTURE_*` line is
written when authorize or `preflight` refuses.

One non-blocking note. The SPEC-081 sentences are already changed in the text. The build checks that they are
still there after amendment 11 lands, and does not write them again.

Status set to `ready`. One form edit in AC text: two mentions of a bare comment opener are now written in words,
because `gm.py` read the second one as an open comment that hid "Scope of change" and "Open questions".

## Verifier check of the title change 2026-12-08

Read only, against the code: `harness_broker._base_request` and `_review`,
`harness_validation._front` and `_render`, `tests/fixtures/host_vocabulary.json` and the server's
`PipelineProcess.ts`. Only the title change was checked.

**What holds.**
- **Reply shape.** `title` is a fourth key of each section, the list holds 1–64 sections, and `title`
  is checked per section, so a bad title never refuses the map.
- **Codes and lines.** The four title codes are 21–26 characters and match the code form.
  `STRUCTURE_TITLE_REFUSED` is 23 characters. `call` and `check` exist in the vocabulary, and
  `titled_model` and `titles_copied` are added as counters. No reserved key is used, and no line
  carries a title.
- **Fallback.** A failed title takes the copied line (`line`, `lead` or `none`) without a re-ask.
  `STRUCTURE_MAP_ACCEPTED` counts the titles: `titled_model + titles_copied` equals `sections`.
- **Reader.** `model` has no `title_range`. Shape and markup are checked at 120 characters. The
  language and grounding checks stay the producer's.
- **Output tokens.** `_base_request` sends `thinking: disabled`, so the 4,000 tokens are reply text
  only. About 25 tokens of keys and about 30 for a 60-character Cyrillic title give about 3,500 at 64
  sections. A cut reply fails `stop_reason != end_turn` as `review_incomplete` and falls back (part 3).
- **AC-4 and AC-5** test the new rules, and AC-5's counts (2 model titles, 10 copied) agree with its
  list.

**Blocking.**

1. **Grounding and language are under-specified, and as written they refuse good Russian titles.**
   They depend on undefined "letter", "word" and "script". In Russian they also miss three common
   cases:
   - `ё` and `е` are used interchangeably;
   - short stems change in inflection, so `цель`/`цели`/`целях`, `путь`/`пути` and `люди`/`людей`
     share only 3 letters;
   - a level-1 section's flat range is often only its own title line, because its level-2 children
     begin at the next unit. So a part's title is checked against a few words.

   One word per title must match, so most titles built from the title line still pass. The case that
   fails is the one the owner asked for: a title written by the model rather than copied. Replace the
   last two rows' text, and the sentence after the table, with this rule:
   - **Normalising.** Text is NFC, case-folded, with `ё` read as `е`.
   - **Letters and words.** A letter is a character whose Unicode category starts with `L`. A word is
     a maximal run of letters, so a hyphen or an apostrophe splits words.
   - **Script.** A letter's script is the first word of its `unicodedata.name`, such as `LATIN` or
     `CYRILLIC`. Kazakh letters are `CYRILLIC`.
   - **Pool.** The section's text for both checks is its tree range: from its start to the next
     section of the same or a smaller level number, or the body's end. Only its eligible bytes count.
     The flat range stays for the size checks and the copy rules.
   - **Language** (`structure_title_language`). The title has at least one letter. When the pool has
     letters, at least half of the title's letters are in the pool's most frequent script. When the
     pool has no letter, the check passes.
   - **Grounding** (`structure_title_ungrounded`). A title word `w` of 4 or more letters matches a
     pool word `v` of 4 or more letters when their first `n` letters are equal, where
     `n = min(4, len(w) − 1, len(v) − 1)`, so `n` is 3 or 4. The title passes when at least one of
     its words of 4 or more letters matches. A title with no such word passes only when every word of
     it is a word of the pool.

   Add three titles to AC-5's recorded reply, each used with `title_from: model`:
   - one that matches only through `ё`/`е`;
   - one that matches only through a 3-letter stem, such as `Цели` over a section with `цель`;
   - a level-1 title grounded only in its level-2 children's text.

   AC-5's counts change to `titled_model=5` and `titles_copied=10`.
2. **"Open questions" is gone, and `gm.py` requires it for `ready`.** `check_specs` runs
   `check_sections` on a `ready` spec with "What we build", "Acceptance criteria", "Scope of change"
   and "Open questions". Keep an `## Open questions` section that reads "None: the owner's answers
   are below.", before "The owner's answers".

**Non-blocking.**
- `STRUCTURE_TITLE_REFUSED` does not say which section was refused. Add `section`, a 1-based counter
  that is new to the vocabulary and the relay, so a Verifier can match a refusal to a Contents row.
- In part 2's instruction, say that titles are written as plain UTF-8 characters, not `\u` escapes.
  An escaped Cyrillic title costs about 6 times the tokens and would break the 3,500 estimate.
- Say how `sections` is written in the header. Written like `eligible_runs` (`json.dumps` in `_front`),
  a Cyrillic title becomes `\u` escapes. Those still read back equal, but the header becomes
  unreadable. Use `ensure_ascii=False`, or `yaml.safe_dump` with `allow_unicode=True`.
- `structure_too_many`'s "at most 64" can no longer fire, because the shape check already bounds the
  list at 64. Keep only `ceil(U / 2)` there.
- AC-5 lists 5 kinds of title unit for titles 3–12. Say which title has which unit, or write "among
  them".
- The reader should also refuse a `model` title with white space at either end, since the producer
  writes it trimmed.

Status `draft`. After the two blocking fixes, a closing check can set it `ready`.

## Verifier closing check of the title change 2026-12-08

Read only. Both blocking fixes and all six non-blocking points are in the body:
- the exact language and grounding rule, in part 4;
- AC-5's 15 titles, with 3 new passing cases and `titled_model=5`;
- `## Open questions`, now "None";
- `section` on `STRUCTURE_TITLE_REFUSED` and in the new keys;
- the UTF-8 sentence in the instruction;
- the header's `ensure_ascii=False`;
- the 64 bound left only to the shape check;
- AC-5's title units paired one by one;
- the reader's refusal of a model title with white space at either end.

The check order makes each of AC-5's failing titles reach its own code.

**Blocking: one new fault, from the header point.**

`ensure_ascii=False` writes a title's characters unescaped. `json.dumps` still escapes U+0000–U+001F,
but not U+007F–U+009F. PyYAML does not accept those characters back unchanged. Checked with the
the main copy's PyYAML on invented strings:
- U+007F and U+009B make `safe_load` fail with `ReaderError`;
- U+0085 is read back as a space;
- Cyrillic, `ё`, U+200B, U+FEFF and U+2028 read back unchanged.

A model title cannot hold these characters: `structure_title_shape` refuses control characters. A
copied title is source bytes, and no rule keeps them out. A note whose copied title holds one would
have a header that `read_note` cannot read, or whose title differs from its Contents row. That note
is refused at publication.

- **Fix, part 4, "Header":** after "with `ensure_ascii=False`", add: "and then every character from
  U+007F to U+009F is written as a `\u00XX` escape, so the header stays YAML that reads back
  unchanged."
- **Fix, AC-4, "Passes when":** add "a copied title holding U+0085 and one holding U+007F are written
  escaped in the header, and `read_note` returns them equal to their ranges."

**Non-blocking.**
- **AC-5, title 4.** A plural over a singular often shares 4 letters, so it passes under the old rule
  too. Pin it with this wording: "a 4-letter title word whose first 3 letters equal those of a pool
  word, and whose fourth letter differs, as when a 4-letter singular noun appears in the title in
  the plural".
- **AC-5's source.** It needs at least 30 units with eligible text, so that 15 sections pass
  `structure_too_many` (ceil(U / 2)). Say so.

Status `draft`. After the one blocking fix, a closing check can set it `ready` without another reading.

## Verifier final check 2026-12-08

Read only. The one blocking fix holds: part 4's header escapes U+007F–U+009F after `ensure_ascii=False`,
and AC-4 tests U+0085 and U+007F. On invented strings, with the PyYAML of the main copy, titles holding U+007F,
U+0085, U+009F and Cyrillic read back unchanged after that escape. Both non-blocking points hold: AC-5's
title 4 is pinned to the 3-letter case, and its source has at least 30 units.

Status set to `ready`.

## Changelog

- 2026-12-08 · Architect answer to the Verifier reading of 2026-12-08: all 12 blocking fixes applied in the body (the request bound of 90,000 bytes; `harness_worker.structure` and the broker's `structure` mode in scope; the `scenarios/` reader twin; the Contents indent before the dash; `[§K]`; the fallback-or-stop table; with a map the host keeps only section and window starts and counts the rest in `starts_dropped`; `settled` starts at the structure spend; the `door_steps.py` route difference; `CONVERT_ROUTE_FINISHED` in `door_steps.convert`; part 10 on amendment 11, part 6's last sentence and the fifth open question struck; no line of the owner's file quoted). The ten non-blocking points applied. `STRUCTURE_DEPTH` is 2 by default, and the depth is the owner's first open question. `dropped` is not an existing key, so the new counter is `starts_dropped`. Status stays `draft` for the Verifier's check.
- 2026-12-08 · Architect answer to the Verifier check of the answer: the four blocking fixes applied. Part 10 now says what this build does on top of amendment 11 (the verified endpoint and `harness_runtime_unavailable`, the frozen-flags test, the order after `preflight`, what leaves, the part 5 sentence and the part 4 line in SPEC-081, `layer` beside the new keys). Every unnamed failure of `structure()` falls back with `outcome=transport`. The headings map clips deeper headings instead of dropping them; a shared fixture stubs `structure()`; "What changes" and "Must keep working" name the change on heading sources and the three test files. The reader accepts levels 1–4; `structure_level` stays at `STRUCTURE_DEPTH`. Non-blocking: the wrapper is about 300 bytes; `not_authorized` is dropped; the two Docling converter files need no edit; the sub-head caveat of AC-10 and AC-11 is stated. Status stays `draft`.
- 2026-12-08 · Verifier closing check: the four fixes and the two SPEC-081 sentences hold against the code. Status `ready`.
- 2026-12-08 · Architect change after the owner's answers (product decision 369, last section): section titles are written by the model in the structure reply (`title`, at most 60 characters), checked per section by four codes (`structure_title_shape`, `structure_title_markup`, `structure_title_language`, `structure_title_ungrounded`); a failed title is replaced by the copied line, logged `STRUCTURE_TITLE_REFUSED` and counted in `titles_copied`, without refusing the map or re-asking. `title_from: model` has no `title_range`; the reader checks shape and markup at the format bound of 120 characters. At most 64 sections, so the reply fits the unchanged 4,000 output tokens and the request bound is unchanged. AC-4, AC-5, AC-10 and AC-11 test the titles. The open questions are replaced by "The owner's answers". Status back to `draft` for the Verifier's check of this change only.
- 2026-12-08 · Verifier check of the title change: the reply shape, codes, logs, fallback, reader and token estimate hold. Two blocking fixes: an exact grounding and language rule for Russian, and the "Open questions" section that `gm.py` requires for `ready`. Status stays `draft`.
- 2026-12-08 · Architect answer to the Verifier check of the title change: the language and grounding rules are defined exactly (NFC, case-fold, `ё` as `е`, letters of category `L*`, script from `unicodedata.name`, the pool as the section's tree range over eligible bytes, the prefix length `min(4, len(w) − 1, len(v) − 1)`); AC-5 gains three passing titles (`titled_model=5`, `titles_copied=10`) and maps each failing title to its title unit; `## Open questions` is kept ("None: the owner's answers are below."). Non-blocking: `section` on `STRUCTURE_TITLE_REFUSED`, plain UTF-8 titles in the reply, `sections` written with `ensure_ascii=False`, `structure_too_many` keeps only `ceil(U / 2)`, the reader refuses white space at either end of a model title. Status stays `draft`.
- 2026-12-08 · Verifier closing check of the title change: both blocking fixes and the six non-blocking points hold. One new blocking fix: characters U+007F–U+009F of a copied title must be escaped in the header, because PyYAML does not read them back. Status stays `draft`.
- 2026-12-08 · Architect answer to the Verifier closing check of the title change: the header escapes every character from U+007F to U+009F as `\u00XX` after `ensure_ascii=False`, and AC-4 tests a copied title holding U+0085 and one holding U+007F. Non-blocking: AC-5 title 4 pins a 3-letter prefix with a differing fourth letter, and AC-5's source has at least 30 units with eligible text. Status stays `draft`.
- 2026-12-08 · Verifier final check: the header escape and the AC-4 and AC-5 changes hold. Status `ready`.

**Amendment 2026-12-08 (draft, for a Verifier to read).** The live measurement of SPEC-095 on a file with no headings showed the map refused twice with `structure_title_unit`: every unit there is a long paragraph, the model named one as `title_unit`, and the retry said only "Your previous reply failed: structure_title_unit", so the model repeated itself. The check stays as written (a `title_unit` over 200 characters is refused; the 300-character case in AC-5 holds). What changes is the retry: the second request now adds one short fix for each check code (`RETRY_HINTS` in `harness_sections.py`); for `structure_title_unit` it says to set `title_unit` to null and keep the model's own title, which part 4 already allows and the owner's product decision on files without headings (2026-12-08) intends. The first request and every check are unchanged.

## Amendment 2026-12-09 (on SPEC-095's passes route the Harness places the sections, and no structure call runs)

Status: ready — accepted 2026-12-09 after reading 2, C1 taken as stated, Q14 answered by the owner. Readings 1 and 2 found
nothing of their own here; SPEC-095's findings were closed there. Written by the
module's Architect on `DEC-373` as refined on 2026-12-09 (product level): the owner folded the separate section-placing call into the
Harness's task, and dropped the fixed body bound this specification's request bound relied on. Nothing was run.

Revised after reading 1 (2026-12-09): only this status line. The rules S13–S18 this amendment points to are unchanged by
SPEC-095's revision, except that S17 now says the host trims a title before checking it (N9), and S15's Docling units now
reach the passes route through `harness_enrich.run` (N14).

Revised after reading 2 (2026-12-09): only this status line. Reading 2 found this amendment ready; SPEC-095's C1 and its
open question 14 concern the money cap, not the sections.

- **Where it applies.** Only where `MEMORY_OS_DSH_ENRICH_ROUTE` is `passes` (SPEC-095). With the variable absent, every part of
  this specification stays as written, byte for byte: the structure call, its prompt and checks, its fallback, part 1's skips,
  and part 1's request bound, which relies on `MAX_WINDOW` (64 KiB) as the Verifier's answer of 2026-12-08 states.
- **No structure call on that route.** `structure_step` is not called; no `STRUCTURE_*` line is written and no `structure`
  carrier starts. The section map comes from the Harness's answer: its `sections` rows, checked by SPEC-095's rules S13–S18
  (amendment of 2026-12-09, part C) instead of this specification's part 3 and part 4 checks. The map is written as part 4
  writes a model's map (`section_map: model`, `title_from: model`, or `none` for a title the note reader would refuse), so the
  header, the Contents and the fragment rules of part 4 hold unchanged, and so do the readers (part 7, AC-7).
- **The fallback stays, by code alone.** When the Harness keeps no section, part 3's fallback applies without its call: the
  headings map, and without a heading line the size cut. Part 3's "Fallback or stop" table has no call to judge on this route.
- **Units.** S15 places a section at the start of the unit holding its quote, with this specification's units (part 1),
  including its rule that on a Docling base only receipt item starts begin a unit. SPEC-095's amendment, part E, adds line
  starts inside a block over 10,000 characters on a text base, on that route only.
- **What no longer applies on that route:** part 1 (when the step runs, `source_short`, `units_many`, `no_time` and the
  90,000-byte request bound), part 2 (the call), part 3's checks of a reply, part 4's title checks of language and grounding
  (meaning checks, which product decision 370 gives to the review passes), part 9's spend and deadline of the step, and the
  checks AC-1 to AC-3 and AC-5 make of the call. AC-4, AC-7, AC-8 and AC-9 keep their meaning where they speak of the note.
- **Why fold, not keep the call.** The owner's word (`DEC-373`). Besides: the call saw each unit's first 160 characters and
  could not run past 90,000 bytes of prompt; the Harness sees the whole file, and its sections are checked by the same code
  rules as its other claims. The cost of the call (under USD 0.005 a file) and its up to 240 s move into the passes.
- **Scope.** No file of this specification's own changes for this amendment: `harness_sections.py` is reused as it is
  (`units_of`, `headings_map`), and the code changes are listed in SPEC-095's amendment.
