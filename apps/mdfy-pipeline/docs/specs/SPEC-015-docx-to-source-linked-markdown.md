---
id: SPEC-015
title: Read a DOCX into source-linked Markdown with its pictures read by the page model
roadmap: R-06
status: ready
created: 2026-11-23
updated: 2026-11-23
---

## What we build

A Word document (`.docx`) placed in a watched folder becomes one Markdown note: the document's text in reading order as Markdown, each embedded picture read by the page model and placed beside the text, a header that counts what the body leaves out, and, with a text role, the Brief, Contents and Outcomes of the compact note in the version the shared writer writes ([SPEC-009](SPEC-009-compact-source-linked-markdown.md) defines version 3). *Clarified 2026-11-23:* "v3" in this specification means that shared compact-note version, whichever number the shared writer writes; DOCX pins none. It is a format under [SPEC-013](SPEC-013-one-registration-per-format.md). The library choice and its measurements are in [DEC-015](../decisions/DEC-015-docx-read-by-mammoth-rendered-by-the-module.md). Comments, headers and footers stay out of the body and are counted, no author name is stored, and tracked changes show as accepted text, as the owner answered in [Q-022](../../OWNER.md). The code was read as it stood on 2026-11-23; lines not cited were not checked.

**Stages.** SPEC-013's slices are not built, so:
- **Stage A1, now:** the converter core as new files only, driven directly by `scenarios/read_host_docx.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify SAVED_JSON]`. Standard output is one JSON object (`operation_id`, `sha256`, `outcome` `done`/`unsupported`/`failed`, `reason`, `markdown`, `counts`, `pictures`, `spans`, `provenance`); the trace goes to standard error; a failure exits 1. Fictional fixtures. Pictures go through a stub of SPEC-014's picture input that refuses every reading with `model_not_configured`. Accepted by AC-1, AC-3 (first, third and fourth runs), AC-5, AC-6 and AC-7 (local runs).
- **Stage A2, once SPEC-014's `visual_input.py` and its decoder dependency are available to the DOCX code:** real page-model readings. Accepted by AC-2, AC-3 (second run), AC-4 and AC-7 (reading runs).
- **Stage B, after SPEC-013 slices 2–4 (and 5 if the host maintainer agrees), as SPEC-013's `ready` text states them** (*clarified 2026-11-23*; this replaces the two amendments first recorded here): (a) the shared `fragments` writer and offline reader accept any registered kind's spans, and shared packaging writes `eligible_runs: [[start_byte, end_byte], …]` into every non-text compact note's header from the verified spans; the shared offline reader uses that key for any kind; (b) the record fields `unsupported` (the reasons recorded as `unsupported` rather than `failed`) and `summary` (the conversion summary in `stages.convert`). DOCX changes none of the shared files. AC-8 to AC-11 are accepted only after those slices are built.

**Depends on** the shared picture input of [SPEC-014](SPEC-014-standalone-pictures-and-scans.md) ([DEC-014](../decisions/DEC-014-pictures-decoded-locally-and-read-by-the-page-model.md)), `memory_os/visual_input.py`, as stated there on 2026-11-23: `inspect_picture` (headers only, with width and height), `VisualSession.admit(unit, ordinal, mode)` (a check before any decoding), `normalize_picture` (decode one unit to a PNG within the visual limits, or a stable refusal; PNG only until SPEC-013 slice 4), `open_visual_session(roles, digest)` (one conversion's budget — 16 requests, 600 s, 256,000 added characters — and egress checks) and `read_visual(unit, ordinal, picture, native_text, session, trace, *, mode)` (one reading with its validated evidence, or a refusal reason) over the existing `page` role. Only `normalize_picture`'s output is passed to `read_visual`, never an embedded picture's raw bytes. All decoding runs in SPEC-014's child process `visual_child.py`, which brings the decoder dependency; the DOCX code never imports it.

### Registration (SPEC-013 record)

| Field | DOCX |
|---|---|
| `kind`, `media_type` | `docx`, `application/vnd.openxmlformats-officedocument.wordprocessingml.document` |
| `signatures` | none (container format) |
| `hint`, host suffixes | `docx`; `.docx` only |
| `inspect` | the admission rules below, on the verified bytes |
| `promote` | none |
| `lane` | `document` (50 MiB source, hashed at submit) |
| `converter` | `mammoth 1.13.0; mdfy-docx 1` — the library version from its installed metadata and the renderer version, raised on any change to the rendering rules |
| `binding`, mismatch reason | `rederive`, `docx_note_invalid` |
| `span_keys` | none |
| `adapter` | `fragments` |
| `describe_always`, `failure_names_model` | yes, no (as text) |
| `egress_unit` | `picture` |
| `unsupported` | `empty_source`, `not_docx`, `docx_variant_unsupported`, `docx_encrypted`, `docx_legacy_binary`; every other reason is `failed` |
| dependency | `mammoth==1.13.0` (with `cobble`) in `pyproject.toml`; no external program |

### Admission

The checks run in this order on the verified in-memory bytes; the first that fails decides the reason. No model is called and no note is produced on any refusal.

1. Empty source: `empty_source`.
2. Compound File Binary signature (`D0 CF 11 E0 A1 B1 1A E1`): if the UTF-16LE name `EncryptedPackage` occurs in the bytes, `docx_encrypted` (a password-protected Word file); else if `WordDocument` occurs, `docx_legacy_binary` (an old `.doc`); else `not_docx`. The directory is not parsed; a crafted file can only swap these two reasons.
3. Not a ZIP (no `PK\x03\x04` at the start): `not_docx`. A ZIP that cannot be read (truncated, a bad central directory, encrypted entries, or any entry compressed other than stored or deflated, although Python 3.14's `zipfile` also opens bzip2, LZMA and Zstandard): `docx_malformed` (check `zip` or `compression`).
4. **Archive guard**, from the central directory before any entry is decompressed: more than 2,000 entries, more than 256 MiB declared uncompressed in total, any entry over 64 MiB uncompressed, or any entry whose declared uncompressed size is over 1 MiB at a ratio over 200:1 gives `docx_archive_limit`. Reading never returns more than an entry's declared size (Python's `zipfile` stops there) and a CRC mismatch is `docx_malformed` (check `zip`).
5. **Package:** `[Content_Types].xml` and `_rels/.rels` exist; the `officeDocument` relationship names an existing part. Missing: `not_docx`. The part's content type is `application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml`; the macro-enabled document, template and macro-enabled template types, and the Strict namespace `http://purl.oclc.org/ooxml/wordprocessingml/main`, give `docx_variant_unsupported`; any other type (a spreadsheet, a presentation) gives `not_docx`.
6. **XML guard and census.** The guarded set is every part that mammoth or the module will parse, found by name **and** by relationship, whatever its extension:
   - `[Content_Types].xml` and every entry whose name ends in `.rels`;
   - every entry whose name ends in `.xml` or whose content type in `[Content_Types].xml` ends in `xml`, except a **picture part**: a part whose content type starts with `image/` (an SVG is `image/svg+xml`) or that only image relationships target. Picture parts are never parsed as XML and do not count against the XML limits; their bytes go to SPEC-014's input, which refuses an SVG as `picture_unsupported`;
   - every part mammoth resolves, by mammoth's own rule mirrored here (`mammoth/docx/__init__.py`, `_find_part_paths`): the main part; then, relative to it, for each of `comments`, `endnotes`, `footnotes`, `numbering` and `styles`, the first existing target of that relationship type of the main part, else `word/<name>.xml` if it exists; and the relationships part of each;
   - the header, footer and settings parts the main part's relationships name, and `docProps/core.xml`, which the census reads.

   A streaming pass with the standard parser reads each guarded part once:
   - a part over 16 MiB, or the guarded parts over 24 MiB in all, gives `docx_xml_limit` (check `size`);
   - an element nested deeper than 100 gives `docx_xml_limit` (check `depth`). Mammoth converts the tree recursively and raised `RecursionError` at depth 170 (nested tables; measured, 155 passed);
   - a document type declaration gives `docx_malformed` (check `dtd`), detected when the declaration starts, before any entity is declared or expanded;
   - ill-formed XML gives `docx_malformed` (check `xml`).

   The same pass takes the census counts (see the header).
7. **Reader:** any exception raised out of mammoth (measured: `KeyError` for a hyperlink whose relationship is missing, `IOError` for a missing part, `RecursionError`) gives `docx_malformed` (check `reader`), with the exception's class in the trace. An exception from the module's own renderer is a defect and gives `unexpected_error`.

Old `.doc`, `.docm`, `.dotx` and `.dotm` are not registered; their suffixes stay `not_pdf` on the host. Under `.docx` they get the reasons above.

### Native layer

**Before mammoth.** Each `w:fldSimple` in the main, footnotes and endnotes parts (as resolved above) is unwrapped: its start and end tags are removed from an in-memory copy of the part, at the byte offsets the guard's parse reports, so its cached result runs stay in the sentence (mammoth drops the element with its result: "Figure 7 caption" became " caption", measured by the Verifier). The copy is packed, stored, into an in-memory ZIP with the other entries unchanged. A self-closing `w:fldSimple` has no result and is removed whole. An unwrapped field's `w:fldData` child stays in the paragraph, where mammoth warns about it, so it adds to `converter_warnings`. A package without `w:fldSimple` is passed as it is. *Clarified 2026-11-23:* an XML part encoded in UTF-16 is transcoded to UTF-8, with its XML declaration's encoding updated, before fields are unwrapped, so a UTF-16 document converts exactly as its UTF-8 twin.

Mammoth converts the verified bytes from memory, never the path, with external file access off, to HTML. Its style map is fixed: `Title` maps to heading level 1; a paragraph style whose `w:outlineLvl` is 0–5, on the style itself or on the nearest style it is based on (`w:basedOn`, at most 10 steps, a cycle ends the walk), maps to that level plus one; Word's built-in heading names map as mammoth does by default (*clarified 2026-11-23:* a style named `heading N` is a level-N heading whatever outline level it inherits through `w:basedOn`, so the built-in name wins and the outline-level rule applies only to other style names); comment references are not mapped. Only style names matching `[A-Za-z0-9 _.-]{1,100}` enter the style map, so no untrusted name is quoted into mammoth's style syntax; other styles stay paragraphs. An outline level set on a paragraph rather than on its style is not read. Mammoth's picture callback receives each picture with its alt text in document order and opens its bytes. When opening fails, the callback catches the error and returns a marker that the renderer drops, so the picture has no placement, and the conversion goes on. Measured on mammoth 1.13.0: `a:blip r:link` raises `ExternalFileAccessIsDisabledError`, a VML `v:imagedata` with an external relationship raises `KeyError`, and an `a:blip r:embed` naming a missing part raises `KeyError`. Such pictures are counted in `pictures_remote` or `pictures_missing`. Mammoth's warnings are counted, never logged as text.

The module renders that HTML to the body. The target renderer is Obsidian, which reads CommonMark with GitHub tables and footnotes and its own syntax. White space below means only U+0009, U+000A, U+000D and U+0020; other Unicode spaces are text.
- Blocks are separated by one empty line; the body ends with exactly one LF; there is no CR.
- A heading is `#` repeated by its level, one space and its inline text. A paragraph is its inline text. A line break inside a paragraph is `\` and LF. A tab becomes one space; white space at the start and end of a line is dropped.
- Inline: bold `**…**`, italic `*…*`; white space at the edges of a bold or italic run is moved outside its markers, and an empty run is dropped. When a run's last character is punctuation and the next character is a letter or digit, or its first character is punctuation and the previous character is a letter or digit, its markers are dropped and its text is kept plain, because CommonMark would not close them ("**Note:**text"). Other formatting is dropped. A link with an `http`, `https` or `mailto` target is `[text](target)` with space, `<`, `>`, `(` and `)` percent-encoded; any other target (an internal bookmark, `file:`) leaves the text only. A link whose text contains a picture is reduced to its text, and the placement follows it. Links are never opened.
- Authored text renders literally: ASCII `\` `` ` `` `*` `_` `[` `]` `<` `>` `|` `~` `&` `$` `#` are backslash-escaped everywhere; `=` and `%` are escaped when the next character is the same; a line-initial `+`, `-`, `=` or a number followed by `.` or `)` is escaped. Authored text therefore never forms HTML, an entity, a comment, a compact-note marker, a tag, a highlight, a formula or an Obsidian comment.
- Lists: `- ` for bullets, `1. `, `2. `, … for numbers, counted from 1 in each list; a nested list and a continuation paragraph are indented by the width of the parent marker; single-paragraph items are tight. A list item with no text of its own (mammoth wraps a deeper level this way) gets no marker; its nested list is written at the item's own indentation.
- **Numbering is a stated limit.** Mammoth gives only "ordered or not" and the level, not the label Word shows. So a numbered heading loses its number ("4." disappears), clause labels such as "4.1" and "4.2" are written as `1.` and `2.`, and a paragraph that interrupts a list restarts the next item at `1.`. The census counts the paragraphs this concerns (`numbered_paragraphs`), and AC-1 tests the exact output.
- Tables become GitHub pipe tables: the column count is the widest row counted with its column spans; a merged cell's text is in its first slot and the slots it covers are empty; the first row is the header row; a cell's paragraphs are joined by `<br>`, list items in a cell start with `• `, and a nested table is flattened row by row the same way.
- Footnotes are `[^N]` and endnotes `[^eN]` in order of first reference; their definitions follow the last block, footnotes first, a later paragraph of one note indented by four spaces.
- A picture placement is `[Picture N]`, or `[Picture N: ALT]` with the alt text's white space collapsed, cut at 500 characters, then escaped. `N` numbers the distinct pictures (by SHA-256 of the part bytes) in order of first placement. *Amended after real files, 2026-11-23:* the first real-file run showed that alt text Word generates automatically fills placement lines and repeats the model reading. The published Open Specifications define no marker for generated alt text on `wp:docPr` or in its extensions. Searched on 2026-11-23: the DrawingML extension schemas of MS-ODRAWXML, including the 2010 `a14` and the 2017 `adec` decorative schema; no Word-saved sample was available to inspect. So the alt text stays as it is, and the converter matches no language-specific string. This is no loss for the text role, because placements are not eligible. If Word is found to write such a marker, dropping marked alt text and counting it as `alt_text_generated` is a one-rule change to this specification. A remote-linked or missing picture has no placement; it is counted.
- Logical character order is kept; right-to-left marks (`w:bidi`, `w:rtl`) are dropped, as mammoth drops them.

This rendering with no model is the **native layer**. It is deterministic for the same bytes and the locked versions of mammoth, the renderer and PyYAML.

### Pictures

One visual session serves the conversion. Pictures are numbered from 1 in source order (order of first placement); a distinct picture is one set of part bytes (by SHA-256), so a part placed twice, or two parts with the same bytes, keep one number. A refused picture keeps its number, so numbers come from the source alone and stay the same under `rederive`. Each picture is handled once, in number order, and stops at the first refusal:
1. `session.admit("picture", N, "mixed")`, before anything is decoded: `model_not_configured` without a page role, `source_not_authorized`, `visual_unit_not_authorized` in restricted mode, `model_budget` after 16 requests or 600 s. Without a page role nothing is inspected or decoded.
2. At most 64 pictures are inspected per conversion, and inspection stops after 120 s in all. A later picture is unread with `picture_budget`.
3. `inspect_picture` (headers only, in SPEC-014's child process): its refusals (`picture_unsupported`, `picture_limit`, `picture_malformed`). This covers EMF, WMF and their compressed forms, which no allowed decoder renders; LibreOffice is not used. An SVG is read through the PNG fallback Word stores beside it; an SVG without one is `picture_unsupported`. An embedded picture with several units is read as its first unit.
4. Both displayed edges at most 48 px: `picture_decorative` (icons, bullets; not decoded, no request).
5. `normalize_picture` of the first unit, in the child process: its refusals (`picture_limit`, `picture_malformed`, `visual_image_limit`). A picture that breaks while decoding is an unread picture with that reason, never a failed conversion.
6. One `read_visual("picture", N, picture, native_text, session, trace, mode="mixed")`: its refusals (`model_unreachable`, `model_timeout`, `model_budget`, `model_output_limit`, `model_answer_invalid`, `invalid_page_answer`, `model_abstained`, `native_text_repeated`, and the step-1 reasons, which the request path enforces again).

The DOCX code never imports the picture decoder; SPEC-014's child process does all decoding. The native text is the rendered Markdown of the top-level block that holds the picture's first placement and of the next top-level block, with placements removed, cut at 2,000 characters; the reading thus describes the picture without repeating the document's prose. A picture of text is therefore described, not transcribed.

A **top-level block** is a heading, a paragraph, a whole outermost list, a whole table, or one footnote or endnote definition. A text box's paragraphs are blocks where mammoth places them. A read picture's reading block follows the top-level block that holds its first placement, in placement order:

```
**Picture N · model reading**

READING

**End of picture N**
```

`READING` is the answer as returned (trimmed, CR folded to LF), as PDF places its visual answers. Later placements of the same picture get no block.

**Eligibility.** Not eligible for the text role: each reading block, from the empty line before its first line through the LF after its last line, and each placement `[Picture N]` or `[Picture N: ALT]` (Word writes alt text automatically, so it is not treated as the author's text). Every other body byte is eligible. Spans have only `start_byte`, `end_byte` and `eligible`; they are maximal runs of equal eligibility (adjacent blocks merge, as in PDF's `assemble_body`), contiguous, in order, on UTF-8 boundaries, and they cover the body. `picture_readings` in the header lists each reading block on its own.

A conversion whose body holds no native text beyond placements and white space fails with `visual_unread` if no picture was read, and is unsupported `empty_source` if it has no pictures. A conversion with readings but no eligible text is `done`, and its description is skipped with the existing `no_eligible_text` (`door_steps.py:272`), so no text-model request is made.

### Header

The note is `---`, the YAML header, `---`, an empty line and the body, laid out as `notes.render_note` lays it out. DOCX's own header writer, in its own file, writes it, because `render_note` writes `application/pdf` for every kind except text. It uses `yaml.dump` with `SafeDumper`, `allow_unicode=True`, unbounded width and `sort_keys=False`, so a Kazakh title stays readable on one line. Keys in order: `kind`, `media_type`, `sha256`, `size_bytes`, `converter`, then:
- `docx_properties` with whichever of `title`, `created`, `modified` are valid in `docProps/core.xml`: a title is kept with white space collapsed, at most 240 characters, without control characters; a time must be W3CDTF and is written as UTC `YYYY-MM-DDTHH:MM:SSZ`. Invalid values are omitted. The author and last editor are never written (Q-022); printed credits come from the body through description;
- `docx_census`, every key written, zero included. "Body parts" are the main, footnotes and endnotes parts as resolved above. Each count follows one rule:

| Key | Counting rule |
|---|---|
| `pictures` | distinct embedded pictures placed (the highest `N`) |
| `pictures_read`, `pictures_unread` | of those, with and without a placed reading |
| `pictures_remote` | in body parts, `a:blip` elements with `r:link` and no `r:embed`, `a:blip` elements whose `r:embed` names an external relationship (*clarified 2026-11-23*), and `v:imagedata` elements whose `r:id` names an external relationship |
| `pictures_missing` | in body parts, `a:blip r:embed` and `v:imagedata r:id` that name no relationship, or an internal one whose target part does not exist |
| `comments_omitted` | `w:comment` elements in the comments part |
| `tracked_insertions` | `w:ins` and `w:moveTo` elements in body parts, each element once wherever it sits (around runs, on a paragraph mark, around a `w:del`). Their text is in the body |
| `tracked_deletions` | `w:del` and `w:moveFrom` elements in body parts, counted the same way. Their text is not in the body |
| `header_footer_parts_omitted` | distinct parts named by the main part's header and footer relationships that hold a `w:t` with a character other than white space |
| `hidden_runs` | `w:r` elements in body parts whose own `w:rPr` holds `w:vanish` with no `w:val` or a value other than `0`, `false` or `off`. Hiding through styles, `w:specVanish` and `w:webHidden` is not counted. Hidden text stays in the body, as mammoth keeps it |
| `embedded_objects_omitted` | `w:object` elements in body parts (a preview picture mammoth places is also a picture) |
| `alt_chunks_omitted` | `w:altChunk` elements in body parts |
| `charts_omitted` | `a:graphicData` elements in body parts whose `uri` is the DrawingML chart or chartex namespace |
| `diagrams_omitted` | `a:graphicData` elements in body parts whose `uri` is the DrawingML diagram (SmartArt) namespace |
| `equations_omitted` | `m:oMath` elements in body parts not inside another `m:oMath` |
| `numbered_paragraphs` | `w:p` elements in body parts whose numbering is ordered, their labels not reproduced. A paragraph's numbering is its direct `w:numPr`, else the `w:numPr` of its paragraph style (`w:pStyle`, following `w:basedOn` at most 10 steps). It counts when `w:numId` is not `0` and the level (`w:ilvl`, default 0) of that numbering, after any `w:lvlOverride`, has a `w:numFmt` other than `bullet` or `none`. Bullets are written as `- ` and are not counted |
| `external_relationships` | relationships with `TargetMode="External"` in every `.rels` entry; none is followed |
| `converter_warnings` | mammoth's messages of type warning; an element mammoth does not know shows here |

- `picture_readings`: `[[N, start_byte, end_byte], …]` in the unmarked body, present only when a reading was placed. *Clarified 2026-11-23:* it stays published for a reader of the base note, but the shared offline reader of a compact note takes the eligible runs from `eligible_runs` (SPEC-013) and does not use it.

The whole note is at most 16 MiB (`markdown_limit`). A PyYAML or mammoth upgrade can change the bytes; stored notes then fail re-derivation with `docx_note_invalid` until `again`.

### Re-derivation and description

Conversion saves `provenance`: `epoch`, `note_sha256`, `spans` and `visual_answers` by ordinal. The readings' claims and credits are not saved and not published; the compact-note index carries native evidence only. `reverify` checks the source digest and identity. It then runs the admission and the native layer again with no model. It checks that each saved ordinal is a distinct picture of this layer and that its answer is a non-empty trimmed string without CR. It re-places the answers and rebuilds the header. The rebuilt note and spans must equal the stored ones byte for byte, including `converter`; otherwise the result is `docx_note_invalid`. It returns the body, the spans, the reading and placement ranges and the source identity. Shared describe then applies SPEC-013's span checks and the `fragments` adapter.

In restricted mode, `MEMORY_OS_ALLOWED_PAGES` lists the picture ordinals allowed to the page model (SPEC-013).

### Source reading and trace

The DOCX reader follows `reader._read_source`'s sequence step by step in its own file (`reader.py:129-152`): validate, open with `O_NOFOLLOW`, compare the named and opened identities, bounded read, digest, confirm before and after conversion. It imports, as `door_steps.py:16` already does for `_identity`, the names `SourceError`, `MAX_SOURCE_BYTES`, `_identity`, `_confirm_source`, `_regular_file` and `check_source_identity`. When SPEC-013 provides a shared opener, the copy is replaced.

Function `read_host_docx` (and `reverify_docx`), with `operation_id` and `sha256` on every event:
- source and route: `STARTED`, `VALIDATED`, `SOURCE_OPENED`, `SOURCE_READ`, `IDENTITY_VERIFIED`, `ROUTE_SELECTED kind=docx`;
- admission: `ARCHIVE_CHECKED entries uncompressed_bytes`, `PACKAGE_INSPECTED`, `XML_GUARDED parts xml_bytes max_depth`, `CENSUS_COUNTED` (the 14 census keys known at admission), `FIELDS_UNWRAPPED fields`;
- native layer: `NATIVE_LAYER_RENDERED blocks body_bytes warnings pictures placements`;
- *Clarified 2026-11-23:* the four census keys known only after mammoth and the pictures run are reported where they become known: `pictures` and `converter_warnings` as `pictures` and `warnings` in `NATIVE_LAYER_RENDERED`, and `pictures_read` and `pictures_unread` in `NOTE_RENDERED`. All 18 are in the header and the JSON `counts`.
- per picture: `PICTURE_FOUND picture media_type bytes placements`; the shared input's `PICTURE_NORMALIZED`, `PAGE_MODEL_*` and `PAGE_EVIDENCE_VALIDATED` events with `picture=N`; `PICTURE_UNREAD picture reason` for every unread picture; `PICTURE_PLACED picture start_byte end_byte`;
- end: `NOTE_RENDERED markdown_bytes spans pictures_read pictures_unread`, `SOURCE_CONFIRMED`, and `FINISHED outcome` with `success` or `failed`, as `reader.py` writes it. The JSON `outcome` is the stage outcome `done`, `unsupported` or `failed`.

Re-derivation adds `READINGS_REPLACED readings` and `REVERIFIED`. A failure emits `FAILED stage reason error_class` once, with `check` for `docx_malformed`, `docx_xml_limit` and `docx_note_invalid`. No event carries document text, titles, alt text, link targets, names or paths.

Every block and key is in `tests/fixtures/trace_samples/docx.txt`. Until SPEC-013 slice 1 delivers that folder's comparison test, the DOCX copy brings its own comparison test, `tests/test_docx_trace_sample.py`.

## Acceptance criteria

Stage A1: AC-1, AC-3 (runs 1, 3, 4), AC-5, AC-6, AC-7 (local). Stage A2: AC-2, AC-3 (run 2), AC-4, AC-7 (readings). Stage B: AC-8 to AC-11.

### AC-1 · A fictional DOCX gives the specified Markdown, the same in two processes

- **Verified by:** `scenarios/docx_fixtures.py NEW_DIR` writes the fixtures with the standard library. Beside each it writes the expected body and census, written by hand from this specification and never produced by the converter. `read_host_docx.py` runs on the structure fixture twice, in two processes, with no model role.
- **Passes when:**
  - Outcome `done`, and the body equals the expected bytes.
  - The structure fixture covers:
    - title and two heading levels, and a custom style whose outline level comes through `w:basedOn`;
    - nested bullets and a numbered list;
    - a heading "4." numbered through its style, with clauses "4.1" and "4.2" numbered directly, and an interrupting paragraph, written as the numbering limit states;
    - a table with one row and one column merge (covered slots empty), and a cell with two paragraphs;
    - a footnote and an endnote;
    - an `https` link kept and a `file:` link reduced to text;
    - a text box, once;
    - an inserted word present and a deleted word absent;
    - a simple field whose cached text "Figure 7" stays in its sentence;
    - authored `*`, `<b>`, `&copy;`, `$x$`, `==x==`, `%%x%%`, a mid-line `#tag`, a line-initial `# ` and a cell `|`, all rendered literally;
    - a bold run with a leading space;
    - a Kazakh paragraph and a Hebrew paragraph, in logical order.
  - Spans fall on UTF-8 boundaries.
  - The header has the five source keys, and `docx_properties` holds the fixture's Kazakh title on one line and two times. No author or editor value appears anywhere in the note.
  - `docx_census` equals the expected counts, each following its rule:
    - comments 1, insertions 1, deletions 1, header and footer parts 1, hidden runs 1;
    - one chart, one equation and one `w:altChunk`;
    - numbered paragraphs 5: the numbered list's two items, the heading and the two clauses (bullets are not counted);
    - external relationships 3: the two links and a remote template.
  - Both runs give the same Markdown SHA-256.
- **Trace:** `ROUTE_SELECTED kind=docx`, `ARCHIVE_CHECKED`, `PACKAGE_INSPECTED`, `XML_GUARDED`, `CENSUS_COUNTED`, `FIELDS_UNWRAPPED fields=1`, `NATIVE_LAYER_RENDERED`, `FINISHED outcome=success`.

### AC-2 · Embedded pictures are read once by the real page model and placed as non-eligible blocks

- **Verified by:** the pictures fixture holds, in this order:
  - a PNG bar chart whose bar is labelled with a number that exists only in its pixels, placed twice;
  - a JPEG;
  - an SVG with a document type declaration and its PNG fallback;
  - a 32×32 PNG icon;
  - an EMF;
  - a picture linked to a loopback listener;
  - a VML picture whose relationship is external, to the same listener;
  - an `a:blip r:embed` naming a missing part.

  `read_host_docx.py` runs with the page role set to the real model and an outgoing-request observer.
- **Passes when:**
  - Exactly 3 page requests: the PNG, the JPEG and the SVG fallback.
  - The reading block of picture 1 contains the number and follows its first placement only.
  - The icon is unread `picture_decorative`; the EMF is unread `picture_unsupported`.
  - Outcome `done`, with no `docx_malformed`: the SVG part is not parsed as XML.
  - `pictures_remote` is 2 and `pictures_missing` is 1; these three pictures have no placement; the listener counts 0 connections.
  - Spans cover the body contiguously.
  - Every reading range in `picture_readings` and every placement lies inside a non-eligible span.
  - The number and the alt texts occur in no eligible span.
- **Trace:** `PICTURE_FOUND` for 5 pictures, `PAGE_MODEL_STARTED picture=N mode=mixed` 3 times, `PICTURE_UNREAD` twice, `PICTURE_PLACED` 3 times.

### AC-3 · Without a page role, or with an unreachable model, the note is still produced locally

- **Verified by:** four runs:
  1. the pictures fixture with the page role unset;
  2. the same fixture with the page endpoint on a loopback port that refuses connections;
  3. a pictures-only fixture with no role;
  4. a fixture with neither text nor pictures.
- **Passes when:**
  - Runs 1 and 2 give outcome `done`, with placements and no reading blocks. In run 1 every picture is unread with `model_not_configured`, with 0 requests and no decoder child started. In run 2 every readable picture is unread with the unreachable reason.
  - Run 3 fails with `visual_unread`.
  - Run 4 is unsupported `empty_source`.
  - No run raises past the entry point.
- **Trace:** `PICTURE_UNREAD reason=model_not_configured` once per picture, `FINISHED outcome=success`; `FAILED stage=render reason=visual_unread`.

### AC-4 · The native layer re-derives the stored note exactly

- **Verified by:** `read_host_docx.py PATH SHA --reverify SAVED.json` with the AC-2 output. Then the same command with each of these changes:
  - one saved reading changed;
  - an ordinal that is not a picture;
  - a census count changed in the stored note;
  - a different `converter` value;
  - the source bytes changed after saving.
- **Passes when:**
  - The unchanged case reports re-derived, with reading ranges equal to `picture_readings`, and makes 0 model requests.
  - The four tamperings give `docx_note_invalid` with their `check`.
  - Changed bytes give `source_changed`.
  - None of the runs makes a request.
- **Trace:** `READINGS_REPLACED readings=3`, `REVERIFIED`; `FAILED reason=docx_note_invalid check=…`.

### AC-5 · A file that is not a readable DOCX is refused with a stable reason

- **Verified by:** one fixture for each admission rule:
  1. an empty file;
  2. random bytes;
  3. a plain ZIP;
  4. a spreadsheet-typed package;
  5. a macro-enabled main type;
  6. a template main type;
  7. a Strict-namespace document;
  8. a Compound File holding the name `EncryptedPackage`;
  9. a Compound File holding the name `WordDocument`;
  10. a truncated ZIP;
  11. a package without its main part;
  12. an ill-formed `document.xml`;
  13. an entry compressed with LZMA;
  14. a hyperlink whose relationship ID is missing.

  Fixtures 8 and 9 are fictional minimal files: no real encrypted Word file is generated.
- **Passes when:**
  - The reasons, in fixture order, are: `empty_source`, `not_docx`, `not_docx`, `not_docx`, `docx_variant_unsupported` (fixtures 5–7), `docx_encrypted`, `docx_legacy_binary`, `docx_malformed`, `not_docx`, `docx_malformed` (check `xml`), `docx_malformed` (check `compression`), `docx_malformed` (check `reader`).
  - The stage outcome is as in the registration table: `unsupported` for `empty_source`, `not_docx`, `docx_variant_unsupported`, `docx_encrypted` and `docx_legacy_binary`; `failed` for the rest.
  - No markdown, 0 requests, and no `unexpected_error`.
- **Trace:** `FAILED stage=inspect|render reason=… error_class=…` once each.

### AC-6 · A hostile package is bounded and nothing outside the file is read

- **Verified by:** these fixtures, with peak memory read by `/usr/bin/time -l`:
  1. an entry declaring 1 GiB uncompressed;
  2. 2,001 entries;
  3. a `document.xml` of 16 MiB plus one byte;
  4. guarded parts of 24 MiB plus one byte in all;
  5. a worst case at the limits: guarded parts of 24 MiB in all, every guarded part included, with a 16 MiB `document.xml` and `footnotes.xml` filling the rest;
  6. an element at depth 101, and nested tables whose deepest element is at depth 100 (31 tables; 32 reach 101, measured by the Verifier);
  7. a billion-laughs DTD;
  8. a billion-laughs DTD in a main part named `word/main.bin`, reached through the `officeDocument` relationship with its content type overridden to the main type;
  9. an external entity naming a sentinel file in the scratch directory;
  10. external template, hyperlink and picture relationships pointing at a loopback listener.
- **Passes when:**
  - Fixtures 1 and 2 give `docx_archive_limit`; fixture 1 does so within 1 s and under 200 MB peak.
  - Fixtures 3 and 4 give `docx_xml_limit check=size`.
  - Fixture 5 converts within 60 s and under 1.5 GB peak. Measured reference: 17.8 s and 0.92 GB for mammoth alone (DEC-015).
  - Fixture 6: depth 101 gives `docx_xml_limit check=depth`; the tables reaching depth 100 convert.
  - Fixtures 7, 8 and 9 give `docx_malformed check=dtd` under 200 MB peak, and the sentinel's content is in no output.
  - The listener counts 0 connections in all runs.
- **Trace:** `FAILED stage=inspect reason=docx_archive_limit|docx_xml_limit|docx_malformed check=…`.

### AC-7 · The trace tells the story without document content

- **Verified by:** the runs of AC-1 to AC-6 with standard error kept, `tests/test_docx_trace_sample.py`, and a search of standard error for the fixtures' sentinel strings: title, alt text, author, link targets, body words.
- **Passes when:**
  - Every event's keys equal its sample line.
  - From the logs alone, a Verifier reconstructs, for one success and one failure, the stages reached, the pictures' outcomes and the last boundary before failure, and the account matches the JSON.
  - 0 sentinel occurrences.
- **Trace:** the sample file.

### AC-8 · A watched `.docx` becomes the same note through Knowledge OS

Requires SPEC-013 slices 2–4 with the record field `unsupported`.

- **Verified by:** `scenarios/check_watched_docx.py NEW_DIR` places these in an isolated host's watched folder: the AC-1 and AC-2 fixtures, a plain ZIP named `.docx`, an encrypted-name fixture named `.docx`, and the structure fixture named `.txt`. If SPEC-013's slice 5 is dropped, they go through the HTTP `format` hint `docx`. Then `git diff --stat` against the contract commit.
- **Passes when:**
  - The two notes equal the stage-A Markdown for the same bytes and roles.
  - The ZIP gets `not_docx` and the encrypted-name fixture gets `docx_encrypted`, both with outcome `unsupported`.
  - The `.txt` keeps the text reason.
  - The diff holds new files, one line in each registration list, `pyproject.toml` and the regenerated `uv.lock`.
  - SPEC-013's AC-1 and AC-2 still pass.
- **Trace:** `CANDIDATE_SELECTED kind=docx`, `RECEIPT_COMMITTED kind=docx`, `RESULT_COMMITTED step=convert outcome=done|unsupported`.

### AC-9 · Description publishes a compact note from native text only

Requires SPEC-013 slices 2–4 with the shared `fragments` writer, reader and `eligible_runs`.

- **Verified by:** AC-8's structure and pictures fixtures and the pictures-only fixture, with the real text and page roles and an observer of outgoing text-role requests; the offline reader on the exported notes.
- **Passes when:**
  - The structure and pictures notes carry the `section_map_version` the shared writer writes (clarified 2026-11-23), with Brief and Contents.
  - No text request carries any byte of a reading block, a placement, `docx_properties` or `docx_census`.
  - Every evidence range lies in an eligible run.
  - The offline reader recovers the unmarked body with the header's digest, and the eligible runs from `eligible_runs` (*clarified 2026-11-23*); every reading block and placement lies outside them.
  - The pictures-only note's description is `skipped` `no_eligible_text`, with 0 text requests.
  - With the text role unset, describe is `skipped` `model_not_configured` and the base note stays.
- **Trace:** `PROVENANCE_VERIFIED`, `TEXT_NOTE_PACKAGED`, `RESULT_COMMITTED step=describe outcome=done`; `DESCRIPTION_SKIPPED reason=no_eligible_text`.

### AC-10 · Description refuses a note it cannot re-derive and keeps the base note

Requires SPEC-013 slices 2–4.

- **Verified by:** two runs: source bytes replaced between conversion and description; stored `provenance` with a changed reading.
- **Passes when:** the reasons are `source_changed` and `docx_note_invalid`, with 0 text requests, and the base note is still served.
- **Trace:** `DESCRIPTION_FAILED` or `READER_RETURNED outcome=failed` with the reason.

### AC-11 · Restricted mode lets only listed pictures reach the page model

Requires SPEC-013 slices 2–4.

- **Verified by:** a restricted run on the pictures fixture's digest with allowed ordinals `1`.
- **Passes when:** picture 1 is read; pictures 2 and 3 are unread `visual_unit_not_authorized`, with 0 requests for them.
- **Trace:** `PAGE_MODEL_REFUSED reason=visual_unit_not_authorized picture=2`.

## Scope of change

**Stage A (new files only):**
- `src/memory_os/converters/docx.py`: admission, guard, census, field unwrapping, native layer, pictures, header, re-derivation and source reading. Split into `docx_archive.py` and `docx_render.py` if it grows.
- `scenarios/read_host_docx.py` and `scenarios/docx_fixtures.py`.
- `tests/test_docx_*.py`, including `tests/test_docx_trace_sample.py`, and `tests/fixtures/trace_samples/docx.txt`.
- The merge points `pyproject.toml` (one dependency line) and the regenerated `uv.lock`.

DOCX imports, and does not edit, the names listed above from `reader.py`, `notes.MAX_MARKDOWN_BYTES` and SPEC-014's `visual_input.py`.

**Stage B:**
- The module record and host entry where SPEC-013 places them, with one line in each list.
- `scenarios/check_watched_docx.py` with its record.
- DOCX's MAP rows in their own block.

The shared writer, reader, `eligible_runs` and the record fields `unsupported` and `summary` are SPEC-013's work, not DOCX's.

**Must not change:** `door*.py`, `routes.py`, `reader.py`, `notes.py`, `model_roles.py`, `section_*.py`, `text_*.py`, `compact_*.py`, `scenarios/compact_note_reader.py`, `speech/*`, `../server/*`, and `MAP.md` in stage A. Existing regressions and watched-folder scenarios keep passing.

## Open questions

- [non-blocking] **For SPEC-014's Architect.** SPEC-013 says a format with an `egress_unit` needs the allowed list for its text role. Under that rule, a DOCX without pictures has no valid restricted text-only run. Recommendation: an empty list is valid for the text role when the source has no readable picture.
- [non-blocking] **For the owner.** Numbered headings and clause labels such as "4.1" are not reproduced: lists are renumbered from 1, and the count `numbered_paragraphs` shows how many paragraphs are affected. Mammoth does not expose the labels Word shows. Recommendation: accept this for the first release and measure on real documents. Exact numbering needs the module's own reader of `numbering.xml`, which would write each label into the text before mammoth runs, under its own specification.
- [non-blocking] **For the owner.** An embedded picture gets one description request (`mixed`), so a pasted scan of a letter is described rather than transcribed. Transcribing as well would cost a second request per picture and halve the number of pictures read within the 16-call budget. Recommendation: one request for the first release.
- [non-blocking] **For the owner.** `.docm`, `.dotx` and `.dotm` are refused. Recommendation: register them later only if they appear in the owner's material; the change is one admission rule and the suffixes.
- Read 2026-11-23 by a Verifier (Opus), against the code as it stood on 2026-11-23, with mammoth 1.13.0 measured on invented packages in scratch. The reading raised 19 findings (7 blocking), and its confirmation found 5 more (3 blocking), from the corrections: SVG picture parts caught by the XML guard, failed picture opens ending the conversion, and the count of numbered paragraphs. All 24 (10 blocking) were answered in the text and in DEC-015, and the answers were checked against the code, mammoth's source and the measurements. Stage B waits for the two SPEC-013 amendments under "Stages", as the Orchestrator ruled. Status set to `ready`.
