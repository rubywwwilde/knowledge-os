---
id: SPEC-016
title: Read a PPTX deck into one Markdown part per slide from its XML, with embedded pictures read by the page model
roadmap: R-06
status: ready
created: 2026-11-23
updated: 2026-11-24
---

> **Amended 2026-11-24 (pre-merge review).** Two reviewers read the built change before merging. Six blocking findings change this specification, and each was reproduced in scratch on invented decks before the text was written:
> - chart values are single-line places ("Single-line places", AC-11);
> - a chart's cost, series and table are bounded before any row is built ("Charts", AC-12);
> - SmartArt nesting is capped and its text is charged while it is built ("SmartArt", AC-12);
> - multi-level categories are filled in one sorted pass, and each chart part is read once per deck ("Charts", AC-12);
> - the anchor prefix is chosen in one pass ("Layout", AC-13);
> - picture readings are placed through `escape_block`, as SPEC-014 places model text ("Escaping", "Pictures", AC-14).
>
> Smaller corrections are written in the same places: numbered-list nesting, empty tables, `mc:AlternateContent` with ordinary shapes, SmartArt with missing parts, the master placeholder lookup, the memory bound of AC-7 on every platform, the trace of a failed `--reverify`, the `reader` key, and the runtime dependencies (AC-2, AC-7, AC-15, "Scope of change"). Each changed passage is marked "Amended 2026-11-24". The status is `draft` until a Verifier reads the amended passages and criteria.

## What we build

A `.pptx` deck becomes a Markdown note with one part per slide, in slide order. Each part holds:
- the slide title and its text in reading order;
- tables as Markdown tables, chart data and box-and-arrow relations;
- SmartArt text, picture alternative text and speaker notes;
- the page model's reading of each embedded picture.

What could not be read is disclosed. Speaker notes and hidden slides are eligible for the text model with the rest of the deck: the owner decided this in [Q-021](../archive/OWNER.md).

The choice not to render slides, with its measurements and the rejected options, is [DEC-016](../decisions/DEC-016-read-pptx-from-its-xml-without-rendering-slides.md). This specification fits the converter contract of [SPEC-013](SPEC-013-one-registration-per-format.md) and uses the picture input of [SPEC-014](SPEC-014-standalone-pictures-and-scans.md). The code was read as of 2026-11-23. The donor has no PPTX converter.

**Two stages.**
- **Stage A, now:** new files only. The format is built on top of the images converter once SPEC-014's stage A core exists. The native criteria (AC-1, AC-2, AC-6–AC-8, AC-11–AC-13, AC-15) can be accepted before that. The picture criteria (AC-3–AC-5, AC-14) run after it.
- **Stage B, after SPEC-013's slices:** the registration, description through the `fragments` adapter, and watched-folder acceptance. Its criteria apply once SPEC-013 holds the record field `summary`, under which a format's conversion summary travels (here `slides`, not PDF's `pages`).

  **Clarified 2026-11-23 (SPEC-013 amendments).** The contract's Architect declined a declared set of fragment-start candidates as unnecessary: every Markdown block start is already a candidate (`section_windows.py`). Slide headings start blocks and are eligible from the line start, as measured under "Spans". So stage B no longer waits for it, and slide starts need no declaration. The format's own summary key was taken as the record field `summary`.

  **Clarified 2026-11-23 (offline eligible runs).** SPEC-013 settled the last amendment. Every compact note of a kind other than `text` carries `eligible_runs: [[start_byte, end_byte], …]` in its header, written by the shared packaging step from the verified spans. PPTX's converter writes nothing for it. The shared `scenarios/compact_note_reader.py` recovers the body, guide and evidence of a PPTX note through that key, with no PPTX code. Because every reading lies outside the eligible runs, it also refuses evidence inside a reading. For a deck the key holds about two runs per slide, since the anchor and the separators are gaps. Nothing else changes in what PPTX publishes. The open note that stood here is closed.

**The stage A scenario.** Usage: `scenarios/read_host_pptx.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify SAVED_RESULT_JSON]`.
- **Roles:** built with `ModelRoles.from_env()`, as the service builds them. With the page pair set, one visual session is opened per conversion. Unset, no session is opened, `visual_input` is not imported, and every qualifying picture is unread with `model_not_configured`. An invalid configuration gives `reason: invalid_model_config`.
- **stdout:** one JSON object with `operation_id`, `sha256`, `reader`, `markdown`, `reason`, `slides` (the summary), `spans`, `provenance` and `model`. `model` is the page model's name when at least one reading was accepted, otherwise null.
- **stderr** carries the trace. The exit code is 1 on any refusal or failure.
- **`--reverify`** takes a saved stdout object of an earlier run on the same path and digest. It re-derives the note from freshly verified bytes and that object's `provenance`, with no model call. It prints the same object, or `reason: pptx_note_invalid`.

  **Amended 2026-11-24 (trace of a failed re-derivation).** A saved file that cannot be read, is not JSON, or lacks a well-formed `provenance` gives `reason: pptx_note_invalid` like any other mismatch. Every re-derivation that reaches the deck's slides ends with exactly one `PPTX_REVERIFIED` line: `outcome=match`, or `outcome=mismatch` with `spans=0` when no body could be rebuilt. Before this, an unreadable saved file failed with no `PPTX_REVERIFIED` line. A failure before that point (a changed source, a refused deck) has its own `FAILED` line and no `PPTX_REVERIFIED`.

**Registration (stage B), per SPEC-013:**

| Field | PPTX |
|---|---|
| `kind`, `hint` | `pptx`, `pptx`; host suffix `.pptx` only |
| `signatures` | none (container format) |
| `inspect` | "Admission" below |
| `lane` | `document` (50 MiB, hashed at submit) |
| `media_type`, `converter` | `application/vnd.openxmlformats-officedocument.presentationml.presentation`, `pptx-ooxml/1` |
| `binding`, mismatch reason | `rederive`, `pptx_note_invalid` |
| `span_keys` | `slide` (one-based ordinal, on every span) |
| `adapter` | `fragments`; slide headings are ordinary block-start candidates |
| `describe_always`, `failure_names_model` | as text: yes, no |
| `egress_unit` | `slide` |
| `summary` | `slides` |
| external binaries | none |

PPTX writes its header in its own file, with the same safe YAML keys as `render_note` (`kind`, `media_type`, `sha256`, `size_bytes`, `converter`). `notes.render_note` writes `application/pdf` for every kind except text, and it is not edited.

### Admission and refusals

The source is verified as `reader.py` does it: an absolute path; a regular file, not a symlink; at most 50 MiB; SHA-256 equal to the expected digest; identity unchanged at the end. `reader.py`'s helpers are imported. The open, read and confirm sequence, which is inline in `_read_source`, is rewritten in the new file.

| Input | Outcome |
|---|---|
| Empty file | `empty_source` |
| A CFB container (`d0cf11e0a1b11ae1`) in which the UTF-16LE names `EncryptionInfo` and `EncryptedPackage` both occur | `pptx_encrypted` |
| Any other CFB container, for example a binary `.ppt` renamed `.pptx` | `pptx_legacy_binary` |
| Neither CFB nor a ZIP local-file signature | `pptx_not_presentation` |
| A ZIP signature but no readable central directory, or duplicate member names (compared case-insensitively) | `pptx_malformed` |
| A ZIP whose `[Content_Types].xml` has no `Override` with a PresentationML main type, or whose package `officeDocument` relationship does not point to that part. Examples: a DOCX, an XLSX, a Keynote file | `pptx_not_presentation` |
| The package relationship or the main part in the Strict namespaces (`http://purl.oclc.org/ooxml/…`) | `pptx_strict_unsupported` |
| A presentation with no slides (no `p:sldIdLst`, or an empty one) | `empty_source` |
| Broken XML, an XML part that is not UTF-8, a document type declaration, or an internal relationship target that is missing or outside the package | `pptx_malformed`, with `check=` in the trace |
| Over a limit | `pptx_limit`, with `limit_kind=` in the trace |
| A note over 16 MiB | `markdown_limit` (existing) |

- **CFB detection** is a search for the two UTF-16LE names. No CFB library is needed. The fixture writer builds a minimal CFB itself.
- **PresentationML main types:** presentation, slideshow and template, each with or without macros, are accepted under the `.pptx` hint. A macro part is never read or run.
- **Relationship targets** may be relative or absolute, are percent-decoded, and are matched to member names case-insensitively, since OPC part names are case-insensitive.
- **Booleans** (`show`, `hMerge`, `vMerge`) follow `xsd:boolean`: `0` and `false` are false.
- Only `.pptx` is registered on the host. A `.ppt`, `.pptm`, `.ppsx`, `.potx` or `.key` placement keeps today's unclaimed outcome there, `not_pdf`. A refusal makes no model request.

### The native layer

The deck is read with `zipfile` and `xml.etree.ElementTree` only, adding no dependency. Only one parsed part is held at a time.

**Slides** come in the order of the presentation's slide list. A hidden slide is kept and marked hidden. Only the slide's own shapes are read. Layout and master content is skipped, including prompt text such as "Click to add title"; a layout's title holds only prompt text, so no title is lost. Date, footer and slide-number placeholders on the slide are skipped and counted as `boilerplate`.

**Reading order** inside a slide is the document order of the shape tree: the order PowerPoint's reading-order pane and screen readers use, and one the author controls. Group children follow in their own document order, to at most 16 group levels. The relation list, if any, follows the slide's shapes. Speaker notes come last.

**`mc:AlternateContent`** is decided by what its `mc:Choice` holds, never by reading `mc:Fallback` blindly:

| `mc:Choice` holds | Read |
|---|---|
| a text shape with `a14:m` equations (`Requires="a14"`) | the Choice shape's text. Each equation is counted under `equations`, and the block is followed by `*Equation (slide K) — not read*`. The Fallback picture is never sent |
| a `cx` chart (`http://schemas.microsoft.com/office/drawing/2014/chartex`: waterfall, histogram, treemap, sunburst, funnel, box and whisker, map) | nothing. `*Chart (slide K) — not read*`, counted under `charts_unread`. The Fallback's "not available in your version" text is never read |
| ink (`aink`, `contentPart`) | nothing, counted under `ink` |
| media (`p14:media`) | nothing. `*Video (slide K) — not read*` or `*Audio (slide K) — not read*`, counted under `media` |
| an embedded object (`p:oleObj`, typically `Requires="v"`) | nothing. `*Embedded object (slide K) — not read*`, counted under `objects`; its preview picture is never sent |
| anything else | nothing. `*Content (slide K) — not read*`, counted under `other_unread` |

**Amended 2026-11-24 (ordinary shapes in `mc:Choice`; corrected after the Verifier's reading).** PowerPoint wraps ordinary shapes in `mc:AlternateContent` when they use a newer feature (for example `Requires="p14"` or `a14`), and the Fallback then holds an older copy of the same shapes. Before this, such text was disclosed as `*Content … — not read*` and lost. The table above is therefore applied to each direct child of the Choice, not to the Choice as a whole. The children are decided one by one, in document order, and the Fallback is never read:
- a `p:sp` whose own `p:txBody` holds `a14:m`: the equation row;
- a `p:graphicFrame` whose own `a:graphic/a:graphicData` has the `cx` chart URI: the `cx` chart row; one that holds `p:oleObj` or has the OLE URI: the embedded-object row;
- a `p:contentPart`, or an element in the ink namespace: the ink row;
- any other `p:sp`, `p:pic`, `p:graphicFrame`, `p:grpSp` or `p:cxnSp`, and a nested `mc:AlternateContent`: walked as a shape of the slide's own tree, by the rules for its kind. A `p:pic` that carries media (its `nvPr` holds `a:videoFile`, `a:audioFile`, `a:quickTimeFile` or `p14:media`) is thus disclosed as media by the picture rules, as before;
- any other element, a bare `p14:media` outside a `p:pic` included: no text, and one `*Content (slide K) — not read*` line for the Choice, counted once under `other_unread`, however many such children it has.

A Choice with no direct child is "anything else". Each decision looks only at the child itself and the fixed paths named above (its own text body, its own graphic data, its own `nvPr` for media); it never searches the subtree below a group or a nested `mc:AlternateContent`.

**A walked Choice is a group level (amended 2026-11-24, after the Verifier's reading).** The children of a Choice are walked one group level below the `mc:AlternateContent`, with the scale of its container, and count toward the 16 group levels exactly as a `p:grpSp` does. A deck whose group and Choice levels together pass 16 is refused with `pptx_limit` and `limit_kind=depth`. The Verifier measured why, on the first amendment's rule patched in scratch: a Choice holding a text box and another `mc:AlternateContent`, nested 450 times, took 6.3 s, since each level searched its whole subtree to classify it; nested deeper, it ended in a `RecursionError` and `unexpected_error`. Without the walk (the built code) such a Choice is "anything else", so the built code is not exposed.

**Clarified 2026-11-23 (media in `mc:Choice`).** Media found in a Choice is disclosed exactly as media outside one: a `*Video (slide K) — not read*` or `*Audio (slide K) — not read*` line, counted under `media`. That is the built behaviour; no criterion changes.

**Title.** The first title or centred-title placeholder that carries text goes on the heading line. It is not repeated in the body.

**Single-line places** are the title, table cells, chart titles, names and categories, chart values, SmartArt nodes, alternative text, and the shape text inside a relation. There, paragraphs are joined, and every `a:br`, LF, CR and tab becomes one space. Runs of spaces collapse to one and the result is trimmed.

**Amended 2026-11-24 (chart values).** Chart values are single-line places too: every value of a category chart (each `c:v` of `c:val`), every x and y value of a scatter or bubble chart, and each level's label of a category before the levels are joined. A value is made single-line before it is escaped and before an `(x, y)` pair is formed. Before this, a value holding a line break (a line feed, or a carriage return written `&#13;`, since the XML parser turns a literal one into a line feed) ended its table row, and the next line could become a heading, a list or a quote. Measured on the built code: a value `7`, LF, `# head`, LF, `- item` gave a heading and a list in the note.

**Elsewhere**, CR LF and CR become LF, and `a:br` becomes LF. A text shape is one block of its non-empty paragraphs, each rendered by its bullet:
- **a bullet** (`a:buChar` or `a:buBlip`): an item `- `, indented two spaces per paragraph level;
- **automatic numbering** (`a:buAutoNum`): an item `N. `, indented the same way;
- **no bullet** (`a:buNone`, or nothing found): a plain paragraph, never indented, separated from the next by a blank line.

Numbering is handled per paragraph level:
- N starts at the paragraph's `startAt` (default 1) and counts consecutive numbered paragraphs at that level. A `startAt` below 1 or above 32,767, the schema's range, is clamped into it (amended 2026-11-24).
- A deeper paragraph does not interrupt the count. A shallower paragraph, or a paragraph at that level that is not numbered, restarts it.
- The scheme (letters, Roman numerals, parentheses) is not reproduced: items are always numbered `1.`, `2.`, ….

**Indentation (amended 2026-11-24).** The earlier rule, two spaces per level, does not nest under a numbered item: CommonMark makes a line a child of an item only when it is indented to the item's content, which is three columns after `4. ` and four after `10. `. Measured on the built code: AC-1's numbered box rendered `4. Second step`, then `  - a detail`, then `5. Third step`, and markdown-it read three separate lists, with `5.` restarting the count. The rule is now:
- Consecutive list items form a run. A plain paragraph ends the run, and so does the end of the text shape.
- An item is indented to the content column of the nearest earlier item in the same run whose level is lower than its own. That column is that item's indentation plus its marker's width: 2 for `- `, and the digits plus 2 for `N. `.
- An item with no such earlier item is not indented, whatever its level. Before this, a level-3 item after a plain paragraph was indented six spaces and became an indented code block.
- An item's continuation lines (from `a:br`) are indented to its own content column, as before.
- **A nested numbered list that does not start at 1 (amended 2026-11-24, after the Verifier's reading).** CommonMark lets an ordered list interrupt a paragraph only when it starts at 1. An indented numbered item that opens a nested list — no earlier item of the run has its level since the last item at a lower level — and whose number is not 1 is therefore preceded by a blank line. Measured with markdown-it: `- a`, then `  3. b` is read as the text of item `a`; with a blank line between them, it is an ordered list starting at 3 inside item `a`. The blank line makes the enclosing list loose, which changes only its spacing. It does not end the run. An unindented numbered item needs no blank line: after `- a`, the line `3. b` starts its own list (measured).

For bullets under bullets whose levels follow one another (0, 1, 2) this gives the same two spaces per level as before. A skipped level (0, then 2) now indents to the level-0 item's content, two spaces, not four.

**Amended after real files, 2026-11-23.** The earlier rule, "several paragraphs are a Markdown list", showed bullets that a slide does not have. An owner-supplied deck (Q-023) has a text box whose paragraphs all carry `a:buNone`, and it became a list. A paragraph is now a list item only when its bullet says so.

The bullet is resolved deterministically. The first `a:buNone`, `a:buChar`, `a:buBlip` or `a:buAutoNum` found wins, looking in this fixed order at the paragraph's level `L` (the `lvl` attribute, default 0, read in the `lvl{L+1}pPr` of each list style):
1. the paragraph's own `a:pPr`;
2. the shape's own `a:lstStyle`;
3. for a placeholder:
   1. the layout's matching placeholder's `a:lstStyle`;
   2. then the master's matching placeholder's `a:lstStyle`;
   3. then the master's `p:txStyles`: `p:titleStyle` for title and centred title, `p:bodyStyle` for body, subtitle and untyped placeholders, `p:otherStyle` for the rest.

   Placeholders are matched as for picture sizes: by `idx`, else by type.

   **Amended 2026-11-24 (master placeholder lookup).** On the layout, a placeholder is matched by `idx`, else by type. On the master, it is matched by type alone, using the layout placeholder's type when one matched and the slide placeholder's otherwise. A master holds title, body, date, footer and slide-number placeholders, so the type is mapped first: `ctrTitle` to `title`; `obj` (the type of a placeholder with no `type`), `subTitle` and `body` to `body`; `dt`, `ftr`, `sldNum` and `title` to themselves. Any other type finds no master placeholder. Before this, an untyped content placeholder looked for an `obj` placeholder on the master, found none, and skipped the master's `body` list style and size. The same lookup serves step 3.2 here and step 2 of a picture's displayed size.
4. for any other shape, text boxes included: the presentation's `p:defaultTextStyle`.

Theme object defaults are not read. When nothing is found there is no bullet.

Measured on python-pptx's default template, in scratch:
- the master's `p:bodyStyle` gives `a:buChar` at levels 1–3, so body placeholder text is a list;
- the title-slide layout's subtitle has `a:buNone`, so the subtitle is plain;
- `p:defaultTextStyle` has no bullet, so text boxes are plain.

This changes AC-1 and the python-pptx test expectations.

Runs and fields are concatenated. Hyperlinked text is read; its target is not.

**Escaping (amended 2026-11-23).** The earlier rule wrote native text literally, as PDF text is. A chart title or text box holding `<!--` then swallowed the rest of the note (measured with markdown-it). Native text is now escaped in every place it appears: slide and notes text, list items, the heading title, chart titles and axis titles, table and chart cells, relation ends, SmartArt nodes and alt text.
- **Where it lives:** `escape_inline` and `escape_block` live in the shared module `memory_os/markdown_escape.py`, with the semantics stated here and in SPEC-014 ("Amended 2026-11-23: model text is placed inert"). PPTX moves its own two functions there, and pictures and spreadsheets use the same module. Clarified 2026-11-23.
- **Inline escape:** a backslash before each of `` \ ` * _ [ ] < $ ~ | & ``. This closes emphasis, code, links and wikilinks, HTML, math, strikethrough, table cells and entities. Four Obsidian rules, adopted from SPEC-014:
  - a backslash before every `%` in a run of two or more, so no `%%` comment forms; `50%` stays as written;
  - a backslash before every `=` in a run of two or more, so no `==` highlight forms;
  - a backslash before a `#` that starts the text or follows whitespace, and is followed by a character other than whitespace or `#`, so no `#tag` forms. A heading `#` at a line start falls under the block escape.
  - a backslash before a `^` at a line start or after whitespace when followed by a letter, a digit or `-`, so no block id `^id` forms.
- **Block escape,** wherever native text can start a line (paragraphs, list item text, notes, relation start, SmartArt nodes, chart and axis titles):
  - the inline escape;
  - a backslash before a heading, quote, list, setext or rule marker (`#`, `>`, `-`, `+`, `=`) after at most three leading spaces;
  - a backslash before the `.` or `)` of a leading number of up to nine digits;
  - leading spaces and tabs of each native line removed, so that no indented code block can arise. The current build does not yet do this.
- **Not escaped:** generated markers (list markers, numbers, table pipes, arrows, headings, labels, anchors, the picture delimiters and disclosure lines).
- **Later shared rules (amended 2026-11-24, after the Verifier's reading).** Because the module is shared, PPTX's native text also follows SPEC-014's later amendments to it:
  - "Amended 2026-11-24: two more shared rules": a backslash before a heading's closing `#` run, and before the neighbours of a U+FFFC stand-in. PPTX writes no stand-in, but native text can hold U+FFFC itself. So these rules change PPTX's output only for text whose line ends in ` #`, or that holds U+FFFC beside `!`, `^`, `(` or `:`.
  - "Line endings", in SPEC-014's "Amended 2026-11-24 (pre-merge review)": a line starts after every LF and every CR, so CR and CR LF start lines for the block escape.
  
  The converter ID stays `pptx-ooxml/1`. No PPTX note was published before these rules, so no note of that ID exists in another form.
- **Picture readings (amended 2026-11-24)** are model text and are placed through `escape_block`, as SPEC-014 places every reading ("Amended 2026-11-23: model text is placed inert", and its later amendments on line ends). The earlier line here listed readings as not escaped, which contradicted SPEC-014. See "Placing a reading" under "Pictures".

What this means for the note:
- **Byte ranges.** The note's text is the escaped form. Spans, model-reading ranges and evidence byte ranges all refer to the escaped body as published, and the text model's eligible stream is that escaped text. A quote that drops a backslash does not match and is omitted (counted), so text dense in these characters may keep fewer evidence quotes.
- **Unescaping.** A consumer recovers the source text of a range by removing each backslash that precedes an ASCII punctuation character, reading left to right. That is exact, because every source backslash is itself escaped. The one exception is leading whitespace removed at a line start.
- **Criteria.** Where a criterion says a value from the fixture appears in the note (AC-1 tables, charts and text; AC-3 alt text), it compares the source value with the unescaped note text. Sentinels (AC-9) use only letters and digits, which escaping leaves unchanged.

**Tables** are Markdown tables with the first row as header. Merged cells are written once, and the cells they cover are left empty. Cell text gets the inline escape ("Escaping" above), which covers `\` and `|`.

**Amended 2026-11-24 (a table with no cells).** A table whose rows hold no `a:tc`, or that has no rows, gives no block and is not counted under `tables`. It holds nothing to read, so no disclosure line is written. Before this, rows with no cells gave a width of 0 and the lines `| |` and `|`, which are not a table.

**Charts** are numbered across the deck. A chart block is a label line `**Chart N** · <plot types>`, then the chart title and axis titles on one line each when present, then a table.

**Plot type names (amended 2026-11-23, as SPEC-019).** A plot type is named by its plot element's local name without `Chart`: `line`, `pie`, `area`, `scatter`, `doughnut`, …. The exception is bar charts. `c:barChart` and `c:bar3DChart` are named `column` and `column3D` when `c:barDir` is `col` or absent, since `col` is the schema default. They are named `bar` and `bar3D` only when `c:barDir` is `bar`. Before this, every `c:barChart` was named `bar`, so a column chart read "bar". This changes AC-1: its column chart's label line reads `· column`.
- Data comes from the chart part's caches (`c:strCache`, `c:numCache`) or literals (`c:strLit`, `c:numLit`). The embedded workbook is never opened.
- Points are aligned by `c:pt/@idx` up to `c:ptCount`. Missing points are empty cells.
- Categories come from the first series that has them. Multi-level categories are each written as their levels from outer to inner, joined by ` / `.

  **Clarified 2026-11-23 (multi-level categories).** The cache stores an outer label only at the first point of its group. Each level is therefore forward-filled: a point's label on a level is the label of that level's `c:pt` with the greatest `idx` not above the point's own. So the second quarter reads `2025 / Q2`, not `Q2`. A level with no `c:pt` at or before a point gives an empty label there. This changes AC-1: its column chart gains a two-level category axis, and the expected table shows the outer level on every column.
- Values are the cached strings as written, made single-line (amended 2026-11-24). `formatCode` is not applied, so dates appear as serial numbers and percentages as fractions.
- A category chart, combination charts included, gives one row per series in plot then series order, and one column per category. A scatter or bubble chart gives one row per series with its `(x, y)` pairs.
- A chart with no caches, of another type, or over its limits (below) is disclosed as not read.

**What a chart may cost (amended 2026-11-24).** The earlier rule counted the points each cache declared and checked the total after the rows were built. An empty `<c:ser/>` cost nothing and still gave a row as wide as the categories. Measured on the built code: one chart part of 240 KB (a 4.7 KB deck) with 30,000 empty series and 2,000 categories ran 23.5 s and peaked at 578 MiB before the deck was refused on its character limit; with 19,000 series, 14.9 s and 381 MiB. A chart is now decided in this order, and no row, joined label or table text is built before every check has passed:
1. **Series.** At most 255 `c:ser` elements in the chart, counted over all its plots, empty ones included. This is the per-chart series limit of PowerPoint and Excel. More makes the chart not read, before any series is read.
2. **Cost.** The chart has a budget of 2,000. Each cache is charged as it is read, and the chart is not read as soon as the total exceeds the budget; no later cache is read.
   - Each series costs at least 1. A category chart's series costs the larger of 1, its `c:val` count and the number of `c:pt` elements in that cache. A scatter or bubble series costs the larger of 1, its `c:xVal` count plus its `c:yVal` count, and the number of their `c:pt` elements.
   - The category cache, taken once from the first series that has one, costs the larger of its count and the number of its `c:pt` elements. For a multi-level cache, the elements of all its levels are counted.
   - A cache's count is its `c:ptCount`, or one more than its highest `idx` when that is absent, as before.
3. **Levels.** A multi-level category cache has at most 16 `c:lvl` levels; more makes the chart not read.
4. **Empty series.** A series with no point whose `idx` is below its count gives no row. For a scatter or bubble series, that means no x and no y point below its count, so it has no pair. It is not disclosed, since it holds nothing. When no series gives a row, the chart is not read, as before.
5. **Table size.** A category chart's table holds at most 2,000 value cells: the series rows times the category columns, without the header row and the name column. More makes the chart not read. A chart that fits the cost budget with full series always fits, since each of its series is charged one per column.
6. **Label text (amended 2026-11-24, after the Verifier's reading).** The forward fill repeats a level's label on every category until the next one, so one long outer label is written once per category. The Verifier measured it: an outer label of 50,000 letters over 1,999 categories, a 41 KB deck, ran 5.2 s and peaked at 674 MiB; in scratch, a 9.9 KB deck of that shape ran 6.4 s and peaked at 675 MiB before the deck was refused on its character limit. So the length of the category labels is computed in the fill pass, from integers, before any label is joined:
   - each level's labels are made single-line once per `c:pt`, not once per category, and their lengths are taken;
   - a category's label length is the sum of its non-empty level labels' lengths, plus 3 for each ` / ` between them;
   - the chart's label length is the sum over its categories.
   
   When that sum exceeds the characters left in the deck's native-character budget (2,000,000 less what the deck has spent so far), the chart is not read. The deck is still read, as for the other checks here.

A chart that is not read is disclosed (`*Chart (slide K) — not read*`, `charts_unread`) and takes no chart number; the deck is still read.

**Filling multi-level categories (amended 2026-11-24).** The forward fill of the clarification above is done in one pass per level. A level's points whose `idx` is below the count are sorted by `idx` once, and a cursor walks them alongside the categories `0 … count − 1`, so the work is the points plus the categories, per level. The earlier code searched every point of a level for every category. Measured on the built code: a 7 MB chart part with two levels of 80,000 points, placed in 14 frames, took 33.9 s. The cost check above runs before the fill, so such a part is now not read without being expanded. Points that come out of `idx` order in the XML give the same labels as sorted ones.

**Each chart part is read once per deck (amended 2026-11-24).** A chart part, and likewise a SmartArt data part, is inflated and parsed at most once per deck, however many frames point to it. The outcome is kept by its resolved part name and placed again for every later frame. For a chart it is the plot type names of the label line, the title lines and the table, or "not read"; the label line is written per placement from the kept names and that placement's number. For SmartArt it is the list, or "not read". Each placement still takes its own chart number, is counted under `charts` or `charts_unread` (or `smartart`), and is charged to the native-character budget. A later placement is charged its full text at once, since its lines are not built again; the deck is refused with `limit_kind=characters` when that passes the budget. The XML byte budget is charged once per part. Measured on the built code: the 7 MB chart part above, placed in 20 frames, was parsed once per frame, used up the 128 MiB XML budget, and the deck was refused with `limit_kind=xml_bytes` after 45.8 s.

**Relations.** A connector whose `stCxn` and `endCxn` both name shapes that carry text gives one item `A → B` in the slide's relation list. `a:tailEnd` is the arrowhead at the end shape and `a:headEnd` the one at the start shape. So an arrowhead only at the end gives `→`, only at the start `←`, at both `↔`, and none `—`. Only the connector's own `a:ln` is read: arrowheads from a theme style are not resolved and give `—`. A connector is counted under `connectors_unattached`, and gives no item, when:
- an end is missing;
- an end names a picture, a table or a shape without text;
- an end names an `id` that two shapes on the slide share.

**SmartArt** gives the text of its data part's points of type `node`, which is the default type, as a nested list. The nesting follows the connections of type `parOf` (also the default), with siblings ordered by `cxn/@srcOrd`. When those connections do not form a tree, the list is flat in `srcOrd` order. The drawing part (`dsp:`) is not read.

**Amended 2026-11-24 (SmartArt bounds).** Nesting was unbounded, and a line at depth `d` carries `2d` spaces, so a chain of `parOf` connections gave text quadratic in its length. Measured on the built code: a chain of 40,000 nodes, a 6.5 MB data part in a 426 KB deck, peaked at 3,363 MiB before the character limit refused the deck; 20,000 nodes, 905 MiB. Now:
- **Depth.** The nested list has at most 16 levels, the group limit. When the tree is deeper, the list is flat in `srcOrd` order, as for connections that do not form a tree. Every node's text is still written once; only the nesting is lost. The depth, like the tree test, is found in a first pass over the connections, before any line is built, so no nested line is built for a list that ends up flat.
- **Characters.** Each line of the list, its indentation and marker included, is charged to the deck's native-character budget as it is built, and the finished list is not charged again. A data part whose list would exceed the budget refuses the deck with `limit_kind=characters` as soon as the line that crosses it is built, never after the whole list.
- **Missing parts.** A SmartArt frame with no `dgm:relIds`, no `r:dm`, an `r:dm` that names no relationship of the slide, or an external one, gives `*SmartArt (slide K) — not read*` and is counted under `other_unread`. Before this it was counted with no line, so the reader could not see that something was skipped. An internal target that is missing from the package still refuses the deck (`pptx_malformed`, `check=target`), as every relationship does.
- A data part is read once per deck, as charts are ("Charts" above).

**Alternative text.** A picture's `p:cNvPr/@descr` is written under the picture as `Alt text: …`, whether or not the picture is read. Other shapes' alternative text and section names are not read.

**Speaker notes** are the body placeholder of the slide's notes part, after the label line `**Speaker notes**`.

**Not read, counted:**
- drawn shapes without text (`drawn_unread`);
- other graphic frames (`other_unread`);
- comments (`comments`);
- picture fills on shapes, slide backgrounds and table cells (`fills`), which are never sent.

Video, audio and embedded objects are never opened or executed. A relationship with `TargetMode="External"` is never fetched.

**Determinism.** The native layer is a pure function of the source bytes, the converter ID and the Python minor version. No clock, locale, directory listing or hash-randomized order is involved.

### Pictures

**Unit and ordinal.** PPTX passes the unit `slide` and the slide's ordinal to `admit` and `read_visual`, not SPEC-014's default of `picture` with the picture number. This is its declared `egress_unit` under SPEC-013. In restricted mode `MEMORY_OS_ALLOWED_PAGES` therefore names slides, and the owner's approval of a private PPTX run names slides. The service's `PAGE_MODEL_*` events carry that slide ordinal under the key the service uses: `picture=` under SPEC-014's stage A trace, or `slide=` as SPEC-013 states. `PPTX_PICTURE_DECIDED` carries both `slide` and `picture`. SPEC-014's reuse of a reading needs byte-identical normalized pictures in the same mode, and `admit` passes for each slide ordinal, so it holds across slides.

**Numbering.** A `p:pic` with an embedded image is a picture, unless its `nvPr` carries `a:videoFile`, `a:audioFile`, `a:quickTimeFile` or `p14:media`. Such a `p:pic` is video or audio (`media`): its poster frame is never sent, and it gets a disclosure line. Pictures are numbered from 1 in source order: slide order, then reading order. Every picture keeps its number whether it is read, refused, decorative or a repeat, so the numbers come from the source alone. A picture with an external target is counted as `linked` and is never fetched.

**Qualifying.** A picture qualifies for reading when its displayed shorter side is at least 24 pt and it covers at least 1% of the slide area (`p:sldSz`). These are PDF's raster thresholds. A smaller picture is `decorative`: it gets no picture line, only its alt text if any.

The displayed size is found in this order:
1. the picture's own `a:xfrm/a:ext`;
2. for a picture in a placeholder with an empty `p:spPr`, the layout placeholder of the same `idx` (or type), then the master's, found by the mapped type (amended 2026-11-24, see the master placeholder lookup under "The native layer");
3. inside groups, scaled by each enclosing group's `a:ext` against its `a:chExt`.

If no size can be found, the picture qualifies.

**Repeats.** A picture whose resolved media part is the same as that of an earlier picture with an accepted reading is a `duplicate`. It gets `*Picture N (slide K) — same picture as Picture M (slide J)*` and costs no request, on the same slide too. Otherwise it is tried on its own: for example when the earlier use was decorative, on an unlisted slide, or unread. Byte-identical pictures stored in different parts are handled by the session's own reuse, asked with the conversion's language code (amended 2026-11-24).

**For each qualifying picture that is not a repeat, in numbering order:**
1. Check the media part's declared size (at most 50 MiB) and ratio (below). Otherwise it is unread with `picture_limit`, with no decoding. A part whose declared content type is EMF, WMF or SVG, with no raster fallback, is unread with `picture_unsupported`, also with no decoding.
2. Call `session.admit("slide", slide_ordinal, "mixed")`. A refusal leaves the picture unread with that reason, with no decoding: `model_not_configured`, `source_not_authorized`, `visual_unit_not_authorized` or `model_budget`.
3. Inflate the part, the only picture held, and call `normalize_picture(data, declared_media_type)`. The service decodes in its child process `visual_child.py` and never imports Pillow. A refusal leaves the picture unread with it: `picture_unsupported` (a format the declared type did not reveal), `picture_limit`, `picture_malformed`, `visual_image_limit`, or `model_budget` when the session has already decoded 16 pictures. For a picture with an SVG body and a raster fallback, the raster fallback is the picture.
4. Emit `PPTX_PICTURE_DECIDED`, then call `read_visual("slide", slide_ordinal, picture, slide_text, session, trace, mode="mixed", language=language)`, where `slide_text` is the slide's eligible text and `language` is the conversion's one code ("Language of the picture readings" below, amended 2026-11-24). The service's `PAGE_MODEL_*` events follow in the same order, so a picture's events are found by order. A refusal or failure leaves the picture unread with its reason: `model_timeout`, `model_unreachable`, `model_answer_invalid`, `model_abstained`, `native_text_repeated`, `model_budget` or `model_output_limit`.

**Placing a reading (amended 2026-11-24).** A reading is untrusted model text: a picture can carry text crafted so that its reading opens a fence, a comment or a heading. Before this it was placed as returned. Measured on the built code: a reading of ```` ``` ````, `# x` and an HTML comment opener on three lines turned the rest of the note into code, and markdown-it found one slide heading of three. Now:
- **Stored as accepted.** The accepted reading is kept unescaped, in `provenance.readings`, as SPEC-014 keeps its stored reading.
- **Placed escaped.** The body holds `escape_block(reading)` between the picture's delimiters. Line ends and line starts are SPEC-014's: `escape_block` treats CR and CR LF as SPEC-014 decides for it, and removes leading spaces and tabs of each line.
- **Dependency.** That CR handling is SPEC-014's "Line endings", part of its "Amended 2026-11-24 (pre-merge review)", which is a draft under reading. Until it lands in `markdown_escape.py`, a reading with a bare CR is not covered here; readings that come from the model are already LF-only, since `validate_visual_answer` normalizes `mixed` answers. AC-14's CR case is accepted only after that change lands.
- **Ranges.** A reading's model-reading range covers its escaped bytes, from the byte after the opening delimiter's line end to the line end before the closing delimiter, as before.
- **Re-derivation.** `reverify` escapes the saved readings again and requires the same body and spans. A saved reading that was altered no longer gives the stored body, so the result is `pptx_note_invalid`; whatever a saved reading holds, it is placed inert.
- **Decoding.** A consumer recovers a reading from its range by the rule under "Escaping"; the leading whitespace of its lines does not come back.

**Budget.** Each picture costs one request, in `mixed` mode: describe the figure, including legible labels, and exclude the slide's text. SPEC-014's transcription pass, which costs a second request per picture, is not used, so 16 pictures per deck fit the session's budget. That budget is 16 requests, 600 s, 90 s per call and 256,000 added characters. After the first `model_budget` or `model_output_limit`, no later picture is admitted or normalized: each is unread with that reason. The rule is SPEC-014's alone. A picture refused in step 1 or 2 spends nothing. Every decoding in step 3 counts against the session's 16, whether it succeeds or not, so a failed decode spends that picture's share of the budget. A deck with many pictures that pass step 1 and then fail to decode can therefore leave later readable pictures unread with `model_budget`. Step 1's content-type check keeps the common EMF and WMF pastes out of that count. A reader of a 40-picture deck finds the first pictures that could be sent read, and every later one marked *not read* in place.

The claims and credits a reading returns are counted in the trace and not published, because the shared compact index has no record for model-read evidence.

**Language of the picture readings (amended 2026-11-24).** This rule is stated in the same words in SPEC-015 (DOCX), SPEC-016 (PPTX) and SPEC-019 (XLSX); only the bullet "Which text" differs. A Verifier found the defect on the real page model: a Russian DOCX with a wordless figure got an English reading, and its trace said `PAGE_MODEL_STARTED … language=none`. The reader passed no `language`, so the request carried nothing of the document's language. PPTX and XLSX passed none either. SPEC-013 ("Language hint for visual reading") asks every format other than PDF to compute the hint from its native layer, and SPEC-014's `read_visual` forwards it.
- **One code per conversion, computed by code.** The conversion calls `hint = language_hint(text)` (`memory_os/language.py`) once, over the text that "Which text" names, when its first picture reaches `session.reuse` or `read_visual`. It is never a model call. A conversion in which no picture gets that far makes no call. The text itself may be gathered earlier, while the native layer is built; "Which text" says when.
- **Which text.** PPTX reads, for each slide in slide order, hidden slides included: its title; then the text the native layer reads from its shapes, in reading order (text-frame paragraphs, table cells, the shape texts of the relation list, SmartArt text); then its speaker-notes text, without the `**Speaker notes**` label. Hidden slides and notes are read because they are eligible ([Q-021](../archive/OWNER.md)). Not read: the slide heading's own words (`Slide N`, `(hidden)`), chart blocks (their first line, `**Chart N** · …`, is code's, and their values are mostly numbers), alt-text lines, disclosure lines and picture lines. A part is the slide's title, one of its text items, or its notes text. A table cell's paragraphs are joined by a space already (`single_line`), so PPTX writes no `<br>`. Arrows hold no letter. The native layer is complete before the first picture is handled, so the whole deck is available.
- **What every format leaves out.** Words that code writes (headings, labels, markers, disclosure lines, picture placements), link targets, alt text and picture readings are never read. A reading is model text. Alt text is often written by the application, in its own interface language. Generated words and link targets add Latin letters to a document in any language, and they can push a Cyrillic text under the 90% share that `language_hint` requires; the criterion below measures such a case.
- **Joins.** The parts that "Which text" names are joined by a blank line, as PDF joins the text of its pages. A join holds no letter. Markdown markers, escapes and pipes hold none either; a marker that holds letters is read as "Which text" says.
- **The cut and the minimum.** The text is cut at its first 16,000 characters, PDF's cap on the eligible text it hints from (`pdf_text.MAX_ELIGIBLE_CHARACTERS`). The minimum is `language_hint`'s own: at least 200 letters, at least 90% of them in one script, and exactly one row of its table passing. Below it there is no hint: no hint rather than a wrong hint (SPEC-013).
- **The code sent.** `language = hint or session.roles.visual_language`. `session.roles` are the roles the conversion's visual session holds: the converter's `roles`, or empty `ModelRoles()` when that argument is none, so the code is then none (SPEC-014). `visual_language` is the instance setting `MEMORY_OS_VISUAL_LANGUAGE` as `ModelRoles.from_env` reads it; the converter never reads the process environment. This is how the shared reading applies the setting when a caller passes no code, and how SPEC-014's image converter passes it. The same `language` goes to every `read_visual(…, language=language)` of the conversion and to every `session.reuse(…, language=language)` the format makes (PPTX and XLSX make them; DOCX keeps one number per distinct picture and makes none). The reuse key holds the code (SPEC-014), so a reuse asked without it would never find a reading stored with it. With neither a hint nor a setting, `language` is none, and each request is byte-identical to the one sent before this amendment.
- **Trace.** No new event and no new key. The shared emitter writes `PAGE_MODEL_STARTED picture=N mode=mixed language=<code|none> transcription=none` for each request, with the code actually sent, or `none`. `picture=` carries the format's ordinal: the picture number in DOCX, the slide ordinal in PPTX, the sheet ordinal in XLSX.
- **Egress.** Only the code leaves: `ru`, `kk` or `en`, which the reader checks against its list before the request. No document text is added to any request.
- **Re-derivation.** The code is not stored, and `--reverify` does not re-check it. Re-derivation places the stored readings again with no model call, so the code cannot change its result. A note made before this amendment, whose readings are in another language, still re-derives as before; its readings change only when the item is converted again. The note, its header, its spans and its provenance gain no field, so the note of a document without pictures is byte-identical to the one made before this amendment.

**Clarified 2026-11-23 (interim reason `visual_input_unavailable`).** While the PPTX code lacks SPEC-014's `visual_input.py`, a configured page role gives every qualifying picture `visual_input_unavailable`. This reason is not part of this specification. It is removed, with its line in the trace sample, when the images core is merged. AC-3 to AC-5 are accepted only after that removal. AC-2, AC-6 and AC-8, accepted earlier, ran with no page role and never emitted the reason. Because the trace sample changes at the removal, AC-8 is run again then.

### The note

```markdown
## Slide 4 · Visits per month <a id="mdfy-pptx-0-s4"></a>

**Chart 2** · column
Visits by pier

| Series | Mar | Apr | May |
| --- | --- | --- | --- |
| North pier | 14 | 22 | 31 |

### Picture 3 (slide 4)

<!--mdfy-pptx-0-picture-3-->
…the page model's reading…
<!--mdfy-pptx-0-picture-3-end-->

Alt text: Tide gauge at the north pier

*Video (slide 4) — not read*

**Speaker notes**

Mention the south pier.
```

**Layout.**
- Slide parts are separated by one blank line.
- The heading is `## Slide N`, then ` (hidden)` for a hidden slide, then ` · ` and the title when there is one, then the anchor.
- The prefix `mdfy-pptx-n-` uses the smallest `n` that occurs in none of the rendered native strings and none of the accepted readings. It is checked after runs are joined and cells escaped, once all readings are known, and re-derived the same way.

  **Amended 2026-11-24 (one pass).** The earlier code tried `n = 0, 1, 2, …` and searched every string for each, so text holding `mdfy-pptx-0-` to `mdfy-pptx-K-` cost K searches of the whole deck. Measured on the built code: 900,000 characters holding K = 53,595 such tokens took 8.6 s, against 0.25 s for 1,840,000 plain characters; the review measured 37 s at 1,840,000 characters. Now every string is scanned once for `mdfy-pptx-` followed by ASCII digits and `-`, and the digit strings found are collected. `n` is the smallest number whose decimal form, with no leading zero, is not among them. This is the same `n` as before: `mdfy-pptx-n-` occurs in a string exactly when the scan finds the digit string of `n` there, because the token can only start at an `m`, so no two matches overlap. Escaping never adds or removes a token, since it puts no backslash inside one, so the readings may be scanned in either form.
- The anchor gives each slide a link target. The comment pair delimits each reading, so an offline reader can find slides and readings without trusting the visible text.

**Disclosure lines.**
- `*Picture N (slide K) — not read*`: a qualifying picture left unread.
- The repeat line above.
- `*Linked picture (slide K) — not fetched*`.
- `*Chart (slide K) — not read*`, `*Equation (slide K) — not read*`, `*Content (slide K) — not read*`.
- `*Video (slide K) — not read*`, `*Audio (slide K) — not read*`, `*Embedded object (slide K) — not read*`.
- `*SmartArt (slide K) — not read*` (amended 2026-11-24, see "SmartArt").

A disclosure line holds no reason: the reason is in the summary and the trace.

**Spans** partition the body from byte 0 to the end. They are contiguous, lie on UTF-8 boundaries, and each carries `slide`.
- **Eligible:** everything code derives from the source. That is each slide heading line up to the anchor (slide number, hidden mark and title), and every rendered block of source data. This includes the markers code adds: text, list markers, table and chart tables with their pipes, chart labels and titles, the relation list with its arrows, SmartArt lists, alt-text lines, and the `**Speaker notes**` label with the notes.
- **Not eligible:** the anchors, the separators between blocks, disclosure lines, and each picture heading with its delimiters and reading.

Two consequences:
- Every slide part begins with an eligible byte at the start of its heading line. Measured with a copy of `SectionSource` in scratch, every heading line, a title-only slide's included, is then a fragment-start candidate under today's rule.
- The text model can tell notes, hidden slides and slide boundaries from slide text (Q-021).

A title is source text. Only when no slide has a title or any other eligible block are the headings not eligible either; description then skips with `no_eligible_text`. A deck of titles only keeps its headings eligible.

**Provenance** saved at conversion holds `epoch`, `note_sha256`, `spans`, the accepted readings keyed by picture number, and the unread pictures with their reasons. `reverify` reads the native layer again from freshly verified bytes. It re-places the saved readings, rebuilds the body and spans, and requires both to equal the stored ones; otherwise it returns `pptx_note_invalid`. It returns the readings' byte ranges as model-reading ranges for SPEC-013's span checks.

**Summary `slides`** (counts):
- `slides`, `hidden`, `notes`;
- `tables`, `charts`, `charts_unread`;
- `relations`, `connectors_unattached`, `smartart`, `equations`, `ink`;
- `pictures` (all numbered pictures), `model_read`, `visual_unread` (qualifying, not repeated, no reading), `decorative`, `duplicate`;
- `linked` (external pictures and media), `media`, `objects`, `fills`;
- `drawn_unread`, `other_unread`, `boilerplate`, `comments`.

### Limits (untrusted input)

**From the ZIP central directory, before inflating:**
- at most 10,000 members;
- an XML part that will be read is at most 8 MiB declared, and over 1 MiB at most 200 times its compressed size. Otherwise the deck is refused, because the part is needed;
- all XML read is at most 128 MiB;
- no encrypted member.

**Clarified 2026-11-23 (encrypted ZIP member).** A ZIP member with the encryption flag set refuses the deck with `pptx_encrypted` and `check=member`, not `pptx_limit`: the deck is protected, not too large. That is the built behaviour; no criterion changes, since none exercises it.

Media parts are checked only when a picture is about to be inflated. Over 50 MiB, or over 1 MiB at more than 200:1, the picture is unread with `picture_limit` and the deck is still read. Members that are never read (video, embedded objects, macros, the workbook) are not inflated and not checked.

**While reading:**
- every read stops at the declared size plus one byte;
- an XML part containing a NUL byte, a UTF-16 or UTF-32 byte-order mark, or an encoding declaration whose name is not UTF-8, compared case-insensitively (`UTF-8`, `utf-8`, `utf8`), is refused (`check=encoding`). This makes the byte search for `<!DOCTYPE` complete (`check=doctype`), so no entity is ever expanded. Measured: Python 3.14's parser expands a UTF-16 part's internal entity, and this rule refuses UTF-16 and UTF-32 parts, with or without a byte-order mark, and any non-UTF-8 declaration;
- at most 2,000 slides, 10,000 shapes on a slide, 16 group levels, each walked `mc:Choice` counting as one (amended 2026-11-24);
- at most 100,000 table cells in the deck;
- at most 2,000,000 native characters, SmartArt node text charged as it is read (amended 2026-11-24).

These refuse the deck. Two further bounds only leave one block unread, with its disclosure line (amended 2026-11-24): a chart over 255 series, its cost budget of 2,000, 16 category levels, 2,000 value cells, or category label text longer than the characters the deck has left ("What a chart may cost"); and SmartArt deeper than 16 levels, which is written flat ("SmartArt"). Each chart part and SmartArt data part is read at most once per deck.

Nothing is written to disk.

### Stage B

These items hold once SPEC-013's slices and its `summary` field are in place.
**Clarified 2026-11-23 (compact-note version).** SPEC-020 moves the shared compact-note writer from `section_map_version: 3` to 4, and readers keep reading 3. PPTX writes none of these fields itself. Where this specification spoke of a "v3" note, index or marker, it now means the version the shared writer writes. This is wording only, with no behaviour change.

- **Description** is the `fragments` adapter over the eligible spans, giving a compact note, in the version the shared writer writes, with Brief, Contents and Outcomes. Every slide heading is a fragment-start candidate, as any Markdown block start is. Fragments may also start inside a slide at a Markdown block boundary, and may span slides. The text model receives only eligible spans: never readings, anchors, disclosure lines, file names or layout text.
- **The adapter today** accepts only text's span shape (`text_guide.py:118-126`), and `compact_note_reader.py` only `kind: text`. SPEC-013 slice 3 generalizes the first.
- **Transcript cues.** The shared adapter's cue detection may read a one-paragraph shape such as `Goal: reduce cost` as a speaker label. Decks keep that behaviour of the shared adapter; it is not changed here.
- **Raw HTML in a reading.** Native text cannot open HTML, since `<` is escaped (amended 2026-11-23), and neither can a picture reading, which is placed through `escape_block` (amended 2026-11-24). The earlier text here said a reading could still swallow a compact-note fragment marker; that case is closed.
- **Offline reading.** Guide and evidence are recovered by the shared `scenarios/compact_note_reader.py` through the header's `eligible_runs` (SPEC-013), like any non-text kind. It refuses evidence outside the runs, and so inside a reading.
- **Slide structure** is kept in a small new file, `scenarios/pptx_note_reader.py`, used only for that. It calls the shared reader first and adds what that reader does not know:
  - it checks that `mdfy-pptx-n-` is minimal, as the shared reader does for its own fragment-marker prefix;
  - it maps each fragment, guide link and evidence span to its slide or slides by the anchors;
  - it maps each picture reading to its slide by its delimiters.

  It is kept rather than dropped because AC-9 and later consumers (chunking by slide under R-07) need the slide of a range, and the shared reader has no slide notion.
- **Restricted mode.** Until `egress_unit` lands, `authorized_text_role` refuses non-PDF kinds while a slide list is set, so a restricted PPTX run cannot use the text role. After it lands, the text role follows SPEC-013's rule for formats with an `egress_unit`.
- **Host:** one file and one table line under SPEC-013 slice 5, with the reasons, trace keys and `summary` field of this specification.

## Acceptance criteria

The fixtures are invented decks written by `scenarios/pptx_fixtures.py` with the standard library and fixed ZIP timestamps.

**Clarified 2026-11-23 (an independent producer).** The stage-A tests also include decks written by python-pptx, so the converter and the fixtures cannot share one misreading of the format. One such misreading was the table URI, which is `http://schemas.openxmlformats.org/drawingml/2006/table`.
- python-pptx is a dev-only dependency in the module's `dev` group, with Pillow, lxml and XlsxWriter.
- These decks cover title and body placeholders, nested bullets, a table with a merged cell, category and scatter charts, connectors between shapes, groups, a picture in a picture placeholder, notes and a hidden slide.
- Their expected notes are derived from the values passed to python-pptx, not from the converter's walker. By the bullet rule (amended after real files, 2026-11-23):
  - body placeholder paragraphs are `- ` items, from the master's body style;
  - the title-slide subtitle is plain;
  - text boxes from `add_textbox` are plain paragraphs.
- SmartArt, equations, `cx` charts and the hostile cases stay hand-written, because python-pptx cannot produce them.

This changes AC-1, which also runs on the python-pptx decks. It also changes "Scope of change": `pyproject.toml`'s `dev` group and `uv.lock` change, under SPEC-013's merge rule, while the runtime dependencies do not.
 A picture's expected value exists only in its pixels, drawn from a built-in bitmap digit font. The main fixture carries Russian and Kazakh letters (ә, ғ, қ, ң, ө, ұ, ү, һ, і) in a title, a table cell, a chart category and the notes. There are no real names, user paths or machine addresses.

### AC-1 · A fictional deck gives one part per slide with everything code can read

- **Verified by:** `read_host_pptx.py`, with no model role, on the main fixture of 10 slides. It holds:
  - a title and subtitle, the title on two lines (`a:br`);
  - nested bullets inherited from the master's body style, and a text box after the body;
  - a text box whose two paragraphs carry `a:buNone`, the first in bold;
  - a text box of three `a:buAutoNum` paragraphs with `startAt="3"`, and a nested paragraph between the second and third;
  - a table with a merged cell, a `|` and a line break in cells;
  - a column chart with a title and a sparse cache, and a scatter chart;
  - three boxes joined by two connectors, one with `a:tailEnd` and one with no arrowhead;
  - a SmartArt part whose `srcOrd` differs from its point order;
  - a text box with an inline equation, and a `cx` waterfall chart;
  - speaker notes on two slides and one hidden slide (`show="false"`);
  - layout prompt text and a footer placeholder.
- **Passes when:**
  - The note has 10 slide parts in order, with the hidden slide marked, and each title on one heading line.
  - Text follows shape-tree order.
  - The inherited bullets are `- ` items.
  - The `a:buNone` box is two plain paragraphs with no list marker.
  - The numbered box reads `3.`, `4.`, its nested item, then `5.`. Parsed with markdown-it (`commonmark`), it is one ordered list of three items, and the nested item is a list inside item `4.` (amended 2026-11-24).
  - Tables and chart values equal the fixture's after unescaping, with empty cells for the missing points. The column chart's label line names it `column`, not `bar`.
  - The relations read `Report → Inspect` and `Inspect — Fix`. The SmartArt list follows `srcOrd`.
  - The equation box keeps its text and gets an equation line. The waterfall chart is disclosed, and its fallback notice is absent.
  - The notes are labelled. The prompt and footer text are absent, and `boilerplate` is 1.
  - The `slides` counts equal the fixture's, and zero model requests are made.
- **Trace:** `ROUTE_SELECTED kind=pptx`, `PPTX_INSPECTED main_type=… slides=10` (`main_type` is `presentation` or `presentation_macro`), one `PPTX_SLIDE_READ` per slide with its counts, `NOTE_RENDERED`, `FINISHED outcome=success`.
  - **The `reader` key (amended 2026-11-24).** Every line carries `reader`. It is `-` on every line before `ROUTE_SELECTED` (`STARTED` to `IDENTITY_VERIFIED`), the `FAILED` and `FINISHED` lines included when the run stops there: for example a changed source, an empty file, a CFB container, or a file that does not start with a ZIP signature. From `ROUTE_SELECTED` on it is `pptx`. The JSON result's `reader` is null in the first case and `pptx-ooxml/1` from the route on, and the note header's `converter` stays `pptx-ooxml/1`. The earlier text said every line carries `reader=pptx`, which the built code never did; the code is kept, because `-` correctly says that no route was chosen yet.

### AC-2 · The same bytes give the same note, and re-derivation binds it to the source

- **Verified by:** the scenario twice on each fixture, then `--reverify` on the saved result: once unchanged, once with one saved reading altered, and once with a saved result of a fixture differing in one slide text, against that fixture's bytes.
- **Passes when:**
  - Both runs give byte-identical `markdown`, `spans` and `slides`.
  - The spans partition the body on UTF-8 boundaries, Cyrillic and Kazakh included.
  - No eligible span contains a byte of an anchor, a separator, a disclosure line, a picture heading, a delimiter or a reading, and every heading line starts with an eligible byte.
  - The unchanged re-derivation reproduces `markdown` and `spans`. The other two give `pptx_note_invalid`.
  - Amended 2026-11-24: `--reverify` with a saved file that does not exist, one that is not JSON, and one whose JSON lacks `provenance`, each against the main fixture's bytes, gives `pptx_note_invalid`, exit 1, and exactly one `PPTX_REVERIFIED outcome=mismatch spans=0` line before `FAILED`.
- **Trace:** `PPTX_REVERIFIED outcome=match|mismatch spans=N`, exactly once in every re-derivation that reaches the slides.

### AC-3 · Embedded pictures are read by the real page model, labelled, and kept out of eligible text

- **Verified by:** the scenario on the picture fixture, with the real `page` role. The fixture holds:
  - a qualifying picture whose number exists only in pixels;
  - a picture in a picture placeholder with an empty `p:spPr` (qualifying by its layout size), with another number in pixels;
  - a decorative icon, and a picture made small by group scaling;
  - the first picture used again on a later slide;
  - an EMF picture, a linked picture, and a video with a poster frame;
  - a shape with a picture fill, and alt text on the first picture.
- **Passes when:**
  - Exactly two requests are sent, for the two qualifying pictures. Each reading contains its number and sits between its delimiters under its picture heading, in a span that is not eligible.
  - The repeat gets its "same picture" line. The EMF and linked pictures and the video get their disclosure lines. The alt text is an eligible line.
  - The counts are `model_read=2`, `decorative=2`, `duplicate=1`, `linked=1`, `media=1`, `fills=1`, `visual_unread=1` (EMF, `picture_unsupported` in the trace).
  - A loopback listener named as the linked target receives no connection.
- **Trace:** `PPTX_PICTURE_DECIDED slide=K picture=N decision=read|decorative|duplicate|linked|unread reason=…`, followed in order by the service's `PAGE_MODEL_*` events and `PAGE_EVIDENCE_VALIDATED`.

### AC-4 · Without a role, or in restricted mode, no picture leaves that should not

- **Verified by:** the picture fixture, first with both roles unset. Then in restricted mode with the real model: `MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, `MEMORY_OS_ALLOWED_SHA256` set to the fixture's digest, `MEMORY_OS_ALLOWED_MODEL` set to the page model, and `MEMORY_OS_ALLOWED_PAGES` listing a slide that has no qualifying picture. Then again with the first qualifying picture's slide listed.
- **Passes when:**
  - Without a role, the note holds all native content, and every qualifying picture, the EMF included, is unread with `model_not_configured`. Zero requests are made, and `visual_input` is not imported.
  - With the unrelated slide listed, both qualifying pictures are refused with `visual_unit_not_authorized`, with no decoding and zero requests.
  - With the picture's slide listed, exactly one request is made.
- **Trace:** `PPTX_PICTURE_DECIDED decision=unread reason=model_not_configured|visual_unit_not_authorized`; no `PAGE_MODEL_*` request event for a refused picture.

### AC-5 · A failing model leaves the native note intact

- **Verified by:** the picture fixture against a loopback endpoint that refuses connections, then against one that never answers. Then a fixture with 18 qualifying pictures against a loopback stub that always answers validly.
- **Passes when:**
  - Each run returns `reason: null`, and a note whose native part equals AC-4's no-role output.
  - Unread pictures have disclosure lines, with `model_unreachable` and `model_timeout` in the trace.
  - The 18-picture deck sends 16 requests, and leaves pictures 17 and 18 unread with `model_budget` and no decoding.
- **Trace:** the service's failure events per call, `PPTX_PICTURE_DECIDED reason=model_budget`, `FINISHED outcome=success`.

### AC-6 · Files that are not readable decks are refused with stable reasons

- **Verified by:** the scenario on each of these files:
  - a generated DOCX and a plain ZIP;
  - a CFB with `EncryptionInfo` and `EncryptedPackage`, and a CFB without them;
  - a file that starts with `PK` and has no central directory;
  - a ZIP with two members named `ppt/slides/slide1.xml` and `PPT/slides/slide1.xml`;
  - a Strict OOXML deck;
  - a deck with no slides;
  - a slide part cut off mid-element;
  - a slide relationship pointing outside the package;
  - an empty file;
  - a wrong expected digest.
- **Passes when:** they give, in that order:
  - `pptx_not_presentation` twice;
  - `pptx_encrypted`, `pptx_legacy_binary`;
  - `pptx_malformed` twice;
  - `pptx_strict_unsupported`;
  - `empty_source`;
  - `pptx_malformed` twice;
  - `empty_source`, `source_changed`.

  Each exits 1, with no Markdown and zero requests.
- **Trace:** one `FAILED stage=… reason=… error_class=…` with `check=` or `limit_kind=` where defined, then `FINISHED outcome=failed`. No document text and no path appear.

### AC-7 · Hostile structure is refused or disclosed within bounds

- **Verified by:** each run in a child process, on these decks. Peak resident memory is read from the child's `ru_maxrss`, converted to bytes: the value is in bytes on macOS and in KiB on Linux. Amended 2026-11-24: the earlier "under `/usr/bin/time -l`" was a macOS-only command, and the module test that stood for it divided the Linux value by 1024 instead of multiplying, so on Linux it compared about a millionth of the peak with the bound and could not fail. The bounds below are now asserted by a module test for every deck in the list, on every platform the tests run on.
  1. a slide XML part declaring 512 MiB in under 1 MiB;
  2. a 2 MiB slide part compressed more than 200:1;
  3. 10,001 members;
  4. 17 slide parts of just under 8 MiB each, each passing the ratio, 136 MiB in all;
  5. 2,001 slides;
  6. 17 nested groups;
  7. 100,001 table cells;
  8. a UTF-8 part with a DTD and an entity;
  9. a UTF-16 part with a DTD;
  10. a dense slide part just under 8 MiB, with random attribute values so that it passes the ratio;
  11. a qualifying picture whose media part compresses at 1,024:1;
  12. external picture and video links;
  13. a macro-enabled main type with a macro part.
- **Passes when:**
  - Decks 1–7 give `pptx_limit`, with `limit_kind=` `declared_size`, `ratio`, `members`, `xml_bytes`, `slides`, `depth` and `table_cells` respectively.
  - Decks 8 and 9 give `pptx_malformed`, with `check=doctype` and `check=encoding`, and no entity is expanded.
  - Deck 10 is read.
  - Deck 11 is read, and its picture is unread with `picture_limit` and not inflated.
  - The external links are counted and never fetched.
  - The macro deck is read, and its macro part is never inflated.
  - Every run finishes in under 5 s, with peak resident memory under 400 MiB.
  - Every measured peak is above 16 MiB, so a peak read in the wrong unit fails the test instead of passing it. Any real run exceeds it: the smallest peak measured in scratch for a converted deck was 41 MiB on macOS.
- **Trace:** `FAILED stage=inspect|read reason=pptx_limit limit_kind=…` or `reason=pptx_malformed check=…`.

### AC-8 · The log tells the story and matches its sample

- **Verified by:** `tests/fixtures/trace_samples/pptx.txt` has one line for every block the converter can emit, with every key that block can carry. A module test compares with it the events of the no-role runs and the loopback-stub runs of AC-1 to AC-7. A Verifier compares the real-model runs of AC-3 and AC-4 from their stderr. The Verifier then reconstructs one successful and one failed run from stderr alone.
- **Passes when:**
  - Every emitted event matches its sample line, except keys the sample marks optional.
  - The Verifier's account of the stages, the route, the outcome and the last good boundary agrees with the JSON result.
  - No line holds slide text, a file name or a path.
- **Trace:** as sampled.

### AC-11 · Native text cannot add Markdown structure to the note

Added 2026-11-23 with the escaping rule. Amended 2026-11-24: chart values are places, and line breaks are hostile strings.

- **Verified by:** the scenario, with no role, on a fixture that places each hostile string below in each native place. Those places are a plain paragraph, a list item, notes, the title, a table cell, a chart title, an axis title, a chart category and a series name, a value of a category chart, the x and the y value of a scatter chart, both relation ends, a SmartArt node and alt text. The strings are `<!-- open`, `<div>`, ```` ``` ````, `~~~`, `> quote`, `# head`, `---`, `===`, `1. item`, `2) item`, `- item`, `+ item`, four spaces then text, a tab then text, `[link](http://example.invalid)`, `[[wiki]]`, `![x](http://example.invalid/x.png)`, `$x$`, `*em*`, `a | b`, `&amp;`, `\`, `%%hidden%%`, `==mark==`, `a #tag`, `#tag`, `^id`, `a ^block-1` and `50%`. Added 2026-11-24, four strings that break a line, written in the XML as character references so that the parser keeps them: `7&#10;# head&#10;- item`, `7&#13;&#10;> quote`, `7&#13;1. item` and `7&#9;b`. The output is parsed with markdown-it (`commonmark` with `table`, as `section_windows.markdown_blocks` does), and `SectionSource` is built over the body and spans.
- **Passes when:**
  - Every slide after the `<!--` slide is present, with its heading.
  - No `html_block`, `html_inline`, `fence`, `code_block`, `blockquote`, `hr`, `heading` other than the slide and picture headings, `link` or `image` token has its source inside native text.
  - Each slide's block structure equals that of the same deck with every hostile string replaced by plain letters.
  - No `%%` comment, `==` highlight, `#tag` or `^id` block id forms: in the rendered text, every `%` and `=` of a run of two or more, and every such `#` and `^`, is preceded by a backslash, while `50%` is unchanged.
  - Unescaping each place's rendered text gives back its source string, except leading whitespace at a line start. In a single-line place it gives the source string made single-line: each LF, CR and tab one space, runs of spaces collapsed, trimmed. Elsewhere CR LF and CR compare as LF.
  - In every single-line place, chart values included, the rendered text holds no LF, CR or tab, so each table row and each heading stays on one line. Every chart table has as many rows as the same chart with plain letters. On the built code the value `7&#10;# head&#10;- item` fails this: it adds a heading and a list (measured).
  - `SectionSource` raises no `SectionMapError`.
- **Trace:** as AC-1; nothing new.

### AC-12 · Charts and SmartArt are bounded before they are built

Added 2026-11-24 (pre-merge review). The "before" figures were measured in scratch on the built code with invented decks of exactly these shapes.

- **Verified by:** the scenario with no role, each run in a child process measured as in AC-7, on these decks:
  1. one chart part of 240 KB: one series with one point, then 30,000 empty `<c:ser/>`, and 2,000 categories (before: 23.5 s, 578 MiB, deck refused with `limit_kind=characters`);
  2. a chart of 255 series with one point each and 7 categories; the same chart with 256 series;
  3. a chart whose second of three series has a `c:val` cache with no `c:pt`;
  4. a chart of 60 series with one point each (`ptCount` 1) and 100 categories: cost 160, 6,000 value cells (before: read, a table of 6,000 cells, most of them empty);
  5. one chart part of about 7 MB with two category levels of 80,000 points each and `ptCount` 1,999, placed in 20 frames on one slide (before: refused with `limit_kind=xml_bytes` after 45.8 s; with 14 frames, read in 33.9 s);
  6. a multi-level category cache with 17 `c:lvl`; the same with 16;
  7. AC-1's column chart with its levels' `c:pt` written in descending `idx` order;
  8. AC-1's column chart part placed in three frames on two slides;
  9. a SmartArt data part of 6.5 MB, a chain of 40,000 `parOf` connections each to a node with text `x`, in a 426 KB deck (before: peak 3,363 MiB, deck refused with `limit_kind=characters`);
  10. SmartArt chains of 16 and of 17 nodes;
  11. a SmartArt data part under 8 MiB whose node texts total 2,000,001 characters;
  12. added after the Verifier's reading: a multi-level category cache with `ptCount` 1,999 and two levels of one `c:pt` each at `idx` 0: the outer a label of 50,000 letters, the inner `q`; one series with one point (`ptCount` 1). It passes rules 1 to 5: 1 series; cost 1,999 for the category cache (the larger of its count, 1,999, and its 2 `c:pt`) plus 1 for the series, 2,000, within the budget; 2 levels; a series with a point; 1 × 1,999 value cells. Only check 6 stops it: its labels come to 1,999 × 50,004 characters. Before: 5.2 s and 674 MiB on the built code (measured in scratch, as the Verifier measured), then the deck refused with `limit_kind=characters`;
  13. added after the Verifier's reading: a text box wrapped in 16 nested `mc:AlternateContent`, each `mc:Choice` holding a text box and the next wrapper; the same with 17.
- **Passes when:**
  - Deck 1 is read. Its chart is disclosed as not read, `charts_unread` is 1 and `charts` 0.
  - Deck 2's 255-series chart is read with 255 rows. The 256-series chart is not read.
  - Deck 3's chart has two rows, for the first and third series.
  - Deck 4's chart is not read.
  - Deck 5 is read, with 20 chart disclosure lines and `charts_unread` 20.
  - Deck 6's 17-level chart is not read, and its 16-level chart is read.
  - Deck 7's table equals AC-1's.
  - Deck 8 has three chart blocks numbered in order, with identical title lines and tables, and `charts` 3.
  - Deck 9 is read. Its SmartArt is a flat list of 40,000 lines `- x`, none indented.
  - Deck 10's 16-node chain is a nested list whose deepest line is indented 30 spaces. The 17-node chain is a flat list.
  - Deck 11 gives `pptx_limit` with `limit_kind=characters`.
  - Deck 12 is read. Its chart is disclosed as not read by check 6, and no category label of it is joined. A build without check 6 fails this line.
  - Deck 13's 16 wrappers are read, with all 17 text boxes in document order. Its 17 wrappers give `pptx_limit` with `limit_kind=depth`.
  - Every run finishes in under 5 s, with peak resident memory under 400 MiB and above 16 MiB.
  - On the built code decks 1 to 5, 9 and 10 fail these lines (measured: the 256-series chart is read, the empty series gives a third row, deck 4 gives 6,000 value cells, the 17-node chain is indented 32 spaces), and so does deck 6 (by reading the code: it has no level cap). Deck 12 fails them too (measured). Decks 7, 8 and 11 guard behaviour that already holds. Deck 13 guards the walk of `mc:Choice` added by this amendment; the built code reads none of its text boxes.
- **Trace:** as AC-1 for a read deck, with `charts=` in `PPTX_SLIDE_READ` counting read charts only; `FAILED stage=read reason=pptx_limit limit_kind=characters` for deck 11 and `limit_kind=depth` for deck 13's 17 wrappers. Nothing new.

### AC-13 · The anchor prefix is chosen in one pass over the text

Added 2026-11-24 (pre-merge review).

- **Verified by:** the scenario with no role on two decks:
  1. one text box of whole tokens `mdfy-pptx-0- mdfy-pptx-1- … mdfy-pptx-K-`, 1,840,000 characters in all;
  2. one slide whose text holds `xmdfy-pptx-0-`, `mdfy-pptx-01-` and `mdfy-pptx-2-`.
- **Passes when:**
  - Deck 1's anchors use `mdfy-pptx-(K+1)-`. The run finishes in under 2 s, with peak resident memory under 400 MiB. On the built code it is quadratic: 8.6 s at 900,000 characters (measured), and 37 s at 1,840,000 by the review.
  - Deck 2's anchors use `mdfy-pptx-1-`: `0` and `2` are taken, and `01` is not `1`. The earlier rule, which searched for each `n` in turn, gives the same prefix on this deck.
  - AC-2's re-derivation reproduces both notes.
- **Trace:** as AC-1; nothing new.

### AC-14 · Hostile picture readings stay inert text in the note

Added 2026-11-24 (pre-merge review), mirroring SPEC-014's AC-21 for PPTX.

- **Verified by:**
  - the scenario on the picture fixture against a loopback stub page endpoint, as in AC-5. For the first qualifying picture the stub answers a reading made of SPEC-014 AC-21's hostile lines: a comment opener (`<!` then `--`) followed by ` x`, a comment closer, `<script>`, `&lt;`, ```` ``` ````, `~~~`, `# H`, `#tag`, `> [!note]`, `- item`, `1. item`, `---`, `===`, `[a](http://e.example)`, `![i](http://e.example/x.png)`, `[[Wiki]]`, `[^1]: n`, `$$x$$`, `%%c%%`, `==hi==`, `^block` and `| a | b |`. Some lines are indented by four spaces and some by a tab. One line is a forged closing delimiter, the comment opener, `mdfy-pptx-0-picture-1-end`, then the comment closer. For the second it answers `Ящик 7, вес 50%.`;
  - `--reverify` on the saved result unchanged, and with the first stored reading replaced by another hostile text;
  - a module test that renders the fixture's native layer with readings whose lines end in CR and in CR LF, each followed by `# H`, `- item` and `> q`.
- **Passes when:**
  - Parsed with markdown-it (`commonmark` with `table`), the headings are exactly the slide headings and the picture headings. Every slide heading of the fixture is present, in order.
  - No `fence`, `code_block`, `html_inline`, `blockquote`, `bullet_list`, `ordered_list`, `hr`, `link` or `image` token has its source inside a reading range. The only `html_block` tokens are the picture delimiters, each on its own line.
  - Within each reading range, no `%%`, `==` or `[[` is unescaped, no `#` that would make a tag and no `^` that would make a block id, as in SPEC-014's AC-21.
  - Each reading range decodes to its stored reading in `provenance.readings`, with line-start spaces and tabs removed from the comparison text. The second reading is placed byte for byte.
  - The anchors use `mdfy-pptx-1-`, because the first reading holds `mdfy-pptx-0-`.
  - Reading ranges hold no eligible byte (AC-2).
  - The unchanged `--reverify` reproduces `markdown` and `spans`. The altered one gives `pptx_note_invalid` with `PPTX_REVERIFIED outcome=mismatch`.
  - In the module test, no CR or CR LF line end lets a following line start a heading, a list or a quote. This line depends on SPEC-014's "Line endings" and is accepted only after that change lands in `markdown_escape.py`; the other lines of this criterion do not wait for it.
  - On the built code the fence line turns the rest of the note into code, and markdown-it finds one slide heading where the fixture has more (measured).
- **Trace:** as AC-3 and AC-5; nothing new.

### AC-15 · Lists, empty tables, wrapped shapes, SmartArt and inherited placeholders are read as written

Added 2026-11-24 (pre-merge review), for the non-blocking corrections. One hand-written fixture of the fixture writer holds every case.

- **Verified by:** the scenario with no role on a deck that holds:
  1. a text box of `a:buAutoNum` paragraphs with `startAt="9"`: `Nine`, a level-1 bulleted child, `Ten`, a level-1 bulleted child, `Eleven`;
  2. a text box with a plain paragraph, then a level-3 bulleted paragraph;
  3. a table frame whose `a:tbl` has two `a:tr` with no `a:tc`;
  4. an `mc:AlternateContent` whose `mc:Choice Requires="p14"` holds a text box `Choice words`, a second text box `More words` and two elements of a namespace the converter does not know, and whose `mc:Fallback` holds a text box `Fallback words`;
  5. a SmartArt frame whose `dgm:relIds` has no `r:dm`;
  6. a layout whose untyped placeholder `idx="1"` has no `a:xfrm` and no list style, over a master whose `body` placeholder has an `a:xfrm` of 20 × 20 pt and an `a:buChar` in the `a:lvl1pPr` of its `a:lstStyle`, while the `a:lvl1pPr` of the master's `p:bodyStyle` gives `a:buNone`. On one slide a picture fills that placeholder (`p:ph idx="1"`) with an empty `p:spPr`. On another slide a paragraph fills it.
  7. added after the Verifier's reading: a text box with a bulleted level-0 paragraph `Lead`, then two level-1 `a:buAutoNum` paragraphs with `startAt="3"`, `Third` and `Fourth`;
  8. added after the Verifier's reading: two text boxes of one `a:buAutoNum` paragraph each, one with `startAt="0"`, one with `startAt="1000000000000"`;
- **Passes when:**
  - Case 1 parses, with markdown-it (`commonmark`), as one ordered list starting at 9 with three items, and items 9 and 10 each hold a nested bullet list.
  - Case 2 parses as a paragraph, then a bullet list, with no `code_block`. On the built code it is a code block (measured).
  - Case 3 gives no line starting with `|` on its slide, and `tables` is 0.
  - Case 4's note holds `Choice words`, then `More words`, and not `Fallback words`, and exactly one `*Content (slide K) — not read*` line on its slide.
  - Case 5 gives `*SmartArt (slide K) — not read*`. `other_unread` is 2: one for case 4's Choice and one for case 5.
  - In case 6 the picture is `decorative`, by the master body's size, and the paragraph is a `- ` item, by the master body's list style. On the built code the picture qualifies and the paragraph is plain.
  - Case 7 parses, with markdown-it (`commonmark`), as a bullet list whose item `Lead` holds an ordered list starting at 3 with two items. Without the blank line the amendment adds, `Third` and `Fourth` would be text of `Lead` (measured).
  - Case 8 reads `1.` and `32767.`.
  - AC-1 still passes.
- **Trace:** as AC-1, with `PPTX_PICTURE_DECIDED decision=decorative` for case 6's picture; nothing new.

### AC-16 · A picture is read in the deck's language, from one code computed from its text

- **Verified by:**
  - `scenarios/pptx_fixtures.py NEW_DIR` also writes these invented decks. Each holds, on slide 1, the wordless figure of SPEC-014 AC-14: an invented PNG drawing that holds only the letters `a`–`h`, `S`, `K` and `V`, placed so that it qualifies.
    1. **Russian:** three slides whose titles and text frames hold 367 letters, all Cyrillic (measured: `language_hint` gives `ru`).
    2. **English:** three slides of 381 letters (measured: `en`).
    3. **Too little text:** one slide of 125 Russian letters (measured: no hint).
    4. **Left out:** 12 slides, each with a short Russian title and the speaker notes `Заметка докладчика.`; slide 2 also holds AC-1's column chart (`column_chart_xml`: English titles and series names, Kazakh categories); the figure has the alt text `A picture containing diagram`. Read as "Which text" states, the text has 460 Cyrillic letters and gives `ru`. Read as `slide_text` holds it, with the 12 `**Speaker notes**` labels and the chart block, it has 482 Cyrillic and 202 Latin letters and gives no hint. Each alone also gives no hint: the labels add 144 Latin letters, the chart block 58 Latin and 22 Cyrillic.
    5. **Two pictures and a copy:** fixture 1 with a second, different wordless drawing on slide 3, and the first drawing's bytes stored again in another media part on slide 3.
    6. **No picture:** fixture 1's slides alone.

    The writer computes `language_hint` over the texts it writes, joined as "Which text" reads them, and, for fixture 4, over the same texts with the labels and the chart block as `slide_text` holds them. It refuses to write a fixture whose results differ from the ones stated here.
  - A module test runs the reader with a stub page reader that records the `language` of each request, and a spy that counts the calls of `language_hint`. It runs fixtures 1 to 6 with no setting, and fixture 3 again with roles carrying `visual_language="kk"`.
  - `read_host_pptx.py` with the real page model (`gpt-6.1-terra`), twice each on fixtures 1 and 2, then `--reverify` on each saved result.
  - With no setting, an observer of the transport on fixture 3. Fixture 6 and AC-1's fixtures with no page role. Both are compared with the reference copy: the code before this amendment, whose source-tree digest the task records.
- **Passes when:**
  - The stub records `ru` for fixture 1, `en` for 2, none for 3 with no setting and `kk` with the setting, and `ru` for 4.
  - Fixture 5 makes two requests, both `ru`, and the copy is reused with no request (`PAGE_MODEL_ACCEPTED … reused=1`).
  - `language_hint` is called once per conversion on fixtures 1 to 5, and not at all on fixture 6 or with no page role.
  - In both real runs of fixture 1, the accepted reading has more Cyrillic than Latin letters, the letters `a`–`h`, `S`, `K` and `V` aside. In both real runs of fixture 2, it has no Cyrillic letter. A run ending `model_unreachable` is not counted and is run again; after 3 such runs the criterion is reported pending.
  - Each `--reverify` reproduces the saved note, with no request.
  - Fixture 3's request body with no setting is byte-identical to the reference copy's on the same file.
  - The notes, spans and provenance of fixture 6 and of AC-1's fixtures with no page role are byte-identical to the reference copy's, and their traces have no `PAGE_MODEL_*` line.
- **Trace:** `PAGE_MODEL_STARTED picture=1 mode=mixed language=ru transcription=none` for fixture 1 (`picture=` is the slide ordinal), `language=en` for fixture 2, `language=none` for fixture 3 with no setting and `language=kk` with it.

### AC-9 · Stage B: a watched deck is published and described through the host

Applies once SPEC-013's slices and its `summary` field are in place.

- **Verified by:** `scenarios/check_watched_pptx.py` places the main and picture fixtures in a watched Knowledge OS folder, with the real page and text roles. The fixtures carry distinct sentinels in slide text, speaker notes, a hidden slide, a picture's pixels, the file name and the layout prompt. The driver reads each note through the service API and through the offline reader.
- **Passes when:**
  - Each item is final with convert `done` and describe `described`, and its note is a compact note, in the version the shared writer writes, with Brief and Contents.
  - The text request contains the slide, notes and hidden-slide sentinels, and none of the picture, file-name and layout sentinels.
  - Every fragment that begins at a slide start opens on that slide's heading line.
  - The shared offline reader accepts the note through `eligible_runs`, and no evidence falls inside a reading. `pptx_note_reader.py` places every guide link and evidence span on its slide by the anchors.
  - Host, HTTP, SQLite and the export agree on the note's SHA-256.
  - A DOCX named `.pptx` gives `pptx_not_presentation`. A `.pptm` placement gives `not_pdf`, unless the owner has had that suffix registered.
- **Trace:** `CANDIDATE_SELECTED kind=pptx`, `RECEIPT_COMMITTED kind=pptx`, `PROVENANCE_VERIFIED`, `RESULT_COMMITTED step=describe outcome=done`. The host drops no line.

### AC-10 · Stage B: changed bytes never reach the text model, and other formats are unchanged

- **Verified by:** a watched deck whose bytes are replaced between conversion and description. Then SPEC-013's AC-1 to AC-3 replay on the merged code.
- **Passes when:** description fails with `pptx_note_invalid` or `source_changed`, the base note stays, and zero text requests are sent. PDF, text and speech keep their goldens.
- **Trace:** `DESCRIPTION_FAILED reason=pptx_note_invalid|source_changed phase=provenance`.

## Scope of change

**Stage A, new files only:**
- `src/memory_os/converters/pptx_package.py`: the guarded ZIP and XML access;
- `src/memory_os/converters/pptx.py`: the native layer, note, spans and re-derivation;
- `src/memory_os/pptx_reader.py`: `read_host_pptx` and its picture calls;
- `scenarios/read_host_pptx.py`, `scenarios/pptx_fixtures.py` and the scenario record;
- `tests/test_pptx_*.py` and `tests/fixtures/trace_samples/pptx.txt`.

Nothing else is edited: `door*.py`, `routes.py`, `reader.py`, `notes.py`, `model_roles.py`, `section_*.py`, `text_*.py`, `visual_input.py`, `speech/*`, `../server/*`, `pyproject.toml` (except its `dev` group, see the independent-producer clarification) and `uv.lock` (regenerated only for that `dev` group) stay as they are.

**Runtime dependencies (amended 2026-11-24).** The earlier sentence "No runtime dependency is added" was true of PPTX's own diff but not of what it runs with. PPTX adds no runtime dependency of its own: its native layer uses the standard library's `zipfile` and `xml.etree`, the existing PyYAML for the note header, and `markdown_escape.py`, the project's shared module, which uses only the standard library. It is built on the images change (SPEC-014), whose runtime dependencies add Pillow and pillow-heif. These are imported only by SPEC-014's decoding child, `visual_child.py`; the PPTX code never imports them, and with no page role it never loads the picture input at all. So the PPTX change needs the runtime set of the images change, and adds nothing to it. The lock file covering both is the owner's to allow, under the dependency rule of `AGENTS.md`.

**The map (amended 2026-11-24).** `MAP.md` was removed from the list above. The built change added rows for the PPTX tests only. `converters/pptx.py`, `converters/pptx_package.py`, `pptx_reader.py`, `scenarios/read_host_pptx.py` and `scenarios/pptx_fixtures.py` have no row that names them or PPTX; the general `src/memory_os/` row speaks of PDF. Every PPTX file, source, scenario and test, is to be found from the map, by its own row or by a row for its group. Those rows are written in one rewrite of the map made once for all the format changes.

**Pre-merge amendment (2026-11-24).** The fixes of the amended passages touch only the stage-A files above, together with the trace sample if a key changes (none is added) and the shared `markdown_escape.py` through SPEC-014 (PPTX only calls it). No reason, trace key or summary key is added, so the host vocabulary does not change. The one new note text is the disclosure line `*SmartArt (slide K) — not read*`.

**Stage B:** the format record file and its list line; the host file and its table line; `scenarios/check_watched_pptx.py`, `scenarios/pptx_note_reader.py` and MAP rows — under SPEC-013's merge rule.

**Must keep working:** every existing regression and watched-folder scenario. In stage B also SPEC-013's goldens.

**Reused, not rebuilt:**
- source verification helpers (`reader.py`);
- the picture input and visual reading (SPEC-014): prompts, schema, validation, budgets, egress and the decoding child;
- description: the `fragments` adapter, discovery, synthesis and the compact-note wire, about 3,200 lines in `text_*.py`, `section_*.py` and `compact_*.py`;
- the worker, store, HTTP service and host, about 1,900 lines in `door*.py`.

New code is the guarded package reader, the OOXML walker and renderer, the fixture writer and the reader scenario. Estimate: 900 to 1,200 lines with tests.

**What a reader loses on a typical deck:**
- position, colour, size and grouping as carriers of meaning;
- shapes drawn without text, autoshape arrows, and SmartArt layout (its text is kept);
- arrowheads set only by a theme style;
- equations, ink, `cx` charts and number formats of chart values;
- EMF, WMF and SVG-only pictures, pictures beyond the budget, pictures under the decorative thresholds, and picture fills;
- the inside of video, audio and embedded objects;
- linked content, hyperlink targets, master and layout content, section names and comments;
- the page model's claims about pictures;
- Strict OOXML decks;
- decks over 50 MiB, usually those with video, refused with `source_limit` by the document lane.

The `slides` summary counts each of these that it can see.

## Open questions

- [non-blocking] **Dependency, not owner.** Picture reading follows SPEC-014's `visual_input.py` as of its reading on 2026-11-23: `admit` before decoding, a decoding child, numbering from 1 in source order, reuse of byte-identical readings. A later change there is checked against "Pictures" here. Per the Orchestrator, PPTX is built on top of the images converter once SPEC-014's stage A core exists. AC-3 to AC-5 run after that; the native criteria do not wait.
- [non-blocking] **For the owner: render slides later?** Slides whose meaning is drawn arrive as text with disclosure lines. Rendering them needs a renderer on the server, such as LibreOffice, and more page-model calls than the 16 per deck allow today. Recommendation: not now. Measure `drawn_unread` per slide on a few of his own decks first, then decide.
- **Closed by the owner (Q-021, 2026-11-23):** speaker notes and hidden slides go to the text model with the slide text. Written into "Spans".
- [non-blocking] **For the owner: decks over 50 MiB.** The document lane refuses them with `source_limit` before PPTX code runs, and decks with video often exceed it. Recommendation: keep the limit for the first release. A later specification can admit large decks without inflating their media.
- [non-blocking] **For the owner: register `.pptm`, `.ppsx` and `.potx` too?** `inspect` already accepts their main types, and macros are never run, so each would be one host-table line. Recommendation: yes, in stage B.
- [non-blocking] **For the owner: a private run on one of his real decks.** It would use restricted mode, an approved digest and slide list, after stage A. The fixtures are hand-written, while real decks from PowerPoint, Keynote or Google Slides carry features the fixtures may lack. Recommendation: yes, with his consent for that deck and recipient.

- [non-blocking] **Wording, for the Implementer.** Step 1 refuses a declared EMF, WMF or SVG part with `picture_unsupported`, while "The stage A scenario" and AC-4 give every qualifying picture, EMF included, `model_not_configured` when the page role is unset. The specific no-role rule takes precedence: without a role no picture reaches step 1. In "Unit and ordinal", SPEC-014's reuse key is the SHA-256 of the raw encoded part bytes, taken before decoding, not of the normalized picture; the behaviour is SPEC-014's, and nothing here changes with it.
- Read 2026-11-23 by a Verifier (Opus), against the code of that day and SPEC-014 as `ready`, with invented decks and the real `SectionSource` measured in scratch. The reading raised 23 findings (9 blocking) and its confirmation 4 more (1 blocking: a cap of 48 normalizations that contradicted SPEC-014's 16). All 27 (10 blocking) were answered in the text, and the answers were checked against the code, SPEC-014 and the measurements. Status set to `ready`.
- Amended 2026-11-24 by the Architect (Opus) after the two-reviewer pre-merge review of the built change. Six blocking findings: chart values not single-lined; empty series costing nothing; SmartArt nesting unbounded; multi-level categories quadratic and chart parts re-read per frame; the anchor prefix chosen in quadratic time; picture readings placed raw, against SPEC-014. Each was reproduced in scratch on invented decks with the built code before the text was written, and the figures quoted in the amended passages come from those runs unless they say "by the review". The non-blocking corrections are numbered-list indentation, tables with no cells, ordinary shapes in `mc:Choice`, SmartArt with missing parts, the master placeholder type mapping, AC-7's memory unit, the trace of a failed `--reverify`, the `reader` key, the runtime dependencies and the map. Changed: the header note; "The stage A scenario" (`--reverify`); the `mc:AlternateContent` table; "Single-line places"; numbering ("Indentation"); the master lookup; "Escaping" ("Not escaped", picture readings); "Tables"; "Charts"; "SmartArt"; "Placing a reading" under "Pictures"; "Layout" (the prefix); "Disclosure lines"; "Limits"; stage B "Raw HTML in a reading"; AC-1 (numbered box, `reader`), AC-2, AC-7, AC-11; new AC-12 to AC-15; "Scope of change". Status set to `draft` until one Verifier reading of these passages and criteria.
- Amendment read 2026-11-24 by a Verifier: 2 blocking and 9 non-blocking findings. All were answered in the text the same day by the Architect (Opus), with the Orchestrator's rulings on the two blocking ones, and re-measured in scratch where the built code allows:
  - **Blocking, label text:** a long outer category label was repeated on every category past every check. Added check 6 "Label text" under "What a chart may cost": label lengths are summed from integers in the fill pass, and a chart whose labels would exceed the characters the deck has left is not read, while the deck goes on. This is AC-12 deck 12 (before: 6.4 s and 675 MiB, measured).
  - **Blocking, walked `mc:Choice`:** a walked Choice now counts as one group level toward the 16, and each decision looks only at direct children and fixed paths in them. This is AC-12 deck 13 (16 wrappers read; 17 refused with `limit_kind=depth`).
  - **Choice children:** the Choice table is applied child by child, ordinary children walked by their kind, and one "Content" line for anything unknown (AC-15 case 4).
  - **Numbered lists:** an indented numbered list that does not start at 1 gets a blank line before it (AC-15 case 7, measured with markdown-it), and `startAt` is clamped to 1–32,767 (AC-15 case 8).
  - **Read once:** the kept chart outcome names its plot types, and later placements are charged their full text, SmartArt included.
  - **SmartArt depth:** decided in a first pass, before any line is built.
  - **Empty series:** rule 4 now also covers scatter and bubble series.
  - **Shared escaping:** SPEC-014's "two more shared rules" and "Line endings" are named under "Escaping", and `pptx-ooxml/1` is kept because no PPTX note was published before them.
  - **CR dependency:** the dependency of "Placing a reading" and AC-14's CR line on SPEC-014's "Line endings" is stated; that line is accepted after the change lands in `markdown_escape.py`.
  - **Scope:** `MAP.md` was removed from "Nothing else is edited", with "one rewrite of the map made once for all the format changes"; `markdown_escape.py` is named as the project's shared module that uses only the standard library.
  
  Status stays `draft` until the Verifier looks at the corrected lines.
- Confirmation reading 2026-11-24 by a Verifier: one blocking line and two non-blocking lines, answered the same day by the Architect (Opus). AC-12 deck 12 had a cost of 2,001 (a 1,999-point inner level), so rule 2 stopped it before check 6 and a build without check 6 would pass. It is now an inner level of one `c:pt`, cost 2,000, and the criterion states how it passes rules 1 to 5 (measured before: 5.2 s, 674 MiB). The Choice media child is named by its `nvPr` markers, and a bare `p14:media` is "any other element". The shared-rules line now names U+FFFC beside `!`, `^`, `(` or `:` as the second case. Status stays `draft` until the Verifier confirms.
- Amendment of 2026-11-24 read once by a Verifier (Opus), with its confirmation, against the built code, SPEC-014 (the newest copy, and its "Line endings" draft) and SPEC-013, measured in scratch on invented decks and with markdown-it. The amendment was corrected by 14 findings, 3 of them blocking: label text repeated by the multi-level fill, unbounded nesting of a walked `mc:Choice`, and AC-12 deck 12 stopped by the cost budget before check 6. Deck 12 now costs 2,000, passes rules 1 to 5 and is stopped only by check 6 (1,999 × 50,004 label characters); its "before" figure matches the Verifier's run of the same shape (5.2 s, 674 MiB). Status set to `ready`.
- Amended 2026-11-24 by the Architect (Opus): the new "Language of the picture readings" under "Pictures", the `language=` argument in step 4 and in the reuse sentence of "Repeats", and the new AC-16. A Verifier found on the real page model that a Russian DOCX with a wordless figure got an English reading (`PAGE_MODEL_STARTED … language=none`): the DOCX, PPTX and XLSX readers passed no `language`, although SPEC-013 asks every format other than PDF to compute the hint from its native layer. The rule is stated in the same words in SPEC-015, SPEC-016 and SPEC-019; only the text the hint reads differs by format; PPTX's `slide_text`, the native text beside a picture, is unchanged, and the hint reads the whole deck's source text instead. The letter counts and hints in AC-16 were measured in scratch with the module's `language_hint` on the invented texts. Status set to `draft` until one Verifier reading of the new section, the edited call lines and AC-16.
- Language amendment of 2026-11-24 read once by a Verifier (Opus), against the code (`language.py`, `pdf_text.py`, `image.py`, `visual_input.py`, `visual_evidence.read_picture`, `model_roles.page_reader`, `pptx.py`, `pptx_reader.py`), SPEC-013's language hint and SPEC-014 AC-14. The shared bullets are the same words in SPEC-015, SPEC-016 and SPEC-019. Measured in scratch on fixture 4 built with the scenario's deck builder and read by `read_native`: today's `slide_text` of every slide gives 460 Cyrillic and 144 Latin letters and no hint; the text "Which text" names gives `ru`. The only code-written words among PPTX text items are chart blocks and the notes label, as stated. No blocking finding. Non-blocking, for an in-place correction: fixture 4's "before" figure (204 Latin) counts `Slide N`, which no code path puts into the text; the build it guards against reads `slide_text` (144 Latin), so that figure is the one to state. The chart-block exclusion is exercised by no fixture. The text's joins are not stated; a line feed between parts and a blank line between slides keep words apart for `en`. "The code sent" can name `session.roles.visual_language`, as SPEC-014's image converter reads it. Each fixture text's hint is asserted by the fixture writer, because a Russian text can miss `ru` (an invented 222-letter text measured no hint: `ы э` under 0.5%). Status set to `ready`.
- Corrected in place on 2026-11-24 by the Architect (Opus), at the Verifier's non-blocking notes on the language amendment; the Verifier found the section ready, and nothing built has to change for these: AC-16 fixture 4's "as written" figure is measured on `slide_text` (144 Latin letters from the labels, not 204, which counted heading words `slide_text` does not hold); fixture 4 gains AC-1's column chart, so the chart exclusion is exercised (58 Latin letters alone, no hint); the joins and `session.roles.visual_language` are stated in the shared bullets, in the same words as SPEC-015 and SPEC-019; the fixture writer asserts each stated hint. Status stays `ready`.
- 2026-11-25 · The owner's decision on a scan placed inside a document, built for DOCX only: `SPEC-015`, "Pictures" step 7, reads the same picture once more with `mode="scan"` when the mixed reading finds no figure in it, and writes "not read: the model found no readable content" when both readings find nothing. Here the same gap stays open: an embedded picture is read once, `mode="mixed"`, so a scan of a page with text is refused as `model_abstained` and its text is not in the note. Nothing of this format changed; the same rule needs its own build, its tests against the PPTX fixtures and a live run, and it is recorded in `docs/STATE.md`.
