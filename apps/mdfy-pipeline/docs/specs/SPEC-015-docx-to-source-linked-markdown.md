---
id: SPEC-015
title: Read a DOCX into source-linked Markdown with its pictures read by the page model
roadmap: R-06
status: ready
created: 2026-11-23
updated: 2026-11-24
---

## What we build

A Word document (`.docx`) placed in a watched folder becomes one Markdown note: the document's text in reading order as Markdown, each embedded picture read by the page model and placed beside the text, a header that counts what the body leaves out, and, with a text role, the Brief, Contents and Outcomes of the compact note in the version the shared writer writes ([SPEC-009](SPEC-009-compact-source-linked-markdown.md) defines version 3). *Clarified 2026-11-23:* "v3" in this specification means that shared compact-note version, whichever number the shared writer writes; DOCX pins none. It is a format under [SPEC-013](SPEC-013-one-registration-per-format.md). The library choice and its measurements are in [DEC-015](../decisions/DEC-015-docx-read-by-mammoth-rendered-by-the-module.md). Comments, headers and footers stay out of the body and are counted, no author name is stored, and tracked changes show as accepted text, as the owner answered in [Q-022](../archive/OWNER.md). The code was read as it stood on 2026-11-23; lines not cited were not checked.

**Stages.** SPEC-013's slices are not built, so:
- **Stage A1, now:** the converter core as new files only, driven directly by `scenarios/read_host_docx.py ABSOLUTE_PATH EXPECTED_SHA256 [--reverify SAVED_JSON]`. Standard output is one JSON object (`operation_id`, `sha256`, `outcome` `done`/`unsupported`/`failed`, `reason`, `markdown`, `counts`, `pictures`, `spans`, `provenance`); the trace goes to standard error; a failure exits 1. Fictional fixtures. Pictures go through a stub of SPEC-014's picture input that refuses every reading with `model_not_configured`. Accepted by AC-1, AC-3 (first, third and fourth runs), AC-5, AC-6, AC-7 (local runs), AC-12, AC-13, AC-14 and AC-15.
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
| `converter` | `mammoth 1.13.0; mdfy-docx 2` — the library version from its installed metadata and the renderer version, raised on any change to the rendering rules (*amended 2026-11-24:* 2 since the move to the shared escaping; see "Escaping". The rendering corrections of the pre-merge review, the same day, are part of version 2: no version-2 note has reached a host, because the host registers DOCX only in Stage B. Saved output of earlier stage-A runs therefore fails `--reverify` with `docx_note_invalid` (check `note`), because version 2's bytes changed) |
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
   - ill-formed XML gives `docx_malformed` (check `xml`);
   - *amended 2026-11-24 (pre-merge review):* more than 10,000 **picture references** in body parts gives `docx_xml_limit` (check `pictures`). A picture reference is an `a:blip` element or a `v:imagedata` element, whatever it names (embedded, remote or missing). Every placement mammoth makes comes from one of them, so the number of placements can never pass this cap. The cap is checked once the guard pass and the census are complete. So `XML_GUARDED` and `CENSUS_COUNTED` precede the refusal, and `FIELDS_UNWRAPPED` and mammoth do not run.

   The same pass takes the census counts (see the header).
7. **Reader:** any exception raised out of mammoth (measured: `KeyError` for a hyperlink whose relationship is missing, `IOError` for a missing part, `RecursionError`) gives `docx_malformed` (check `reader`), with the exception's class in the trace. An exception from the module's own renderer is a defect and gives `unexpected_error`.

Old `.doc`, `.docm`, `.dotx` and `.dotm` are not registered; their suffixes stay `not_pdf` on the host. Under `.docx` they get the reasons above.

### Native layer

**Before mammoth.** Each `w:fldSimple` in the main, footnotes and endnotes parts (as resolved above) is unwrapped: its start and end tags are removed from an in-memory copy of the part, at the byte offsets the guard's parse reports, so its cached result runs stay in the sentence (mammoth drops the element with its result: "Figure 7 caption" became " caption", measured by the Verifier). The copy is packed, stored, into an in-memory ZIP with the other entries unchanged. A self-closing `w:fldSimple` has no result and is removed whole. *Amended 2026-11-24 (pre-merge review):* a field is self-closing when its own start tag ends in `/>`. This is read from that tag, never from the bytes that follow it. Before the amendment, the code judged a field by whether `</` followed it. So a self-closing field that was the last child of its paragraph lost the paragraph's end tag, and the conversion failed with `docx_malformed` (check `reader`). Measured: `Before` followed by `<w:fldSimple w:instr=" PAGE "/>` and `</w:p>`. An unwrapped field's `w:fldData` child stays in the paragraph, where mammoth warns about it, so it adds to `converter_warnings`. A package without `w:fldSimple` is passed as it is. *Clarified 2026-11-23:* an XML part encoded in UTF-16 is transcoded to UTF-8, with its XML declaration's encoding updated, before fields are unwrapped, so a UTF-16 document converts exactly as its UTF-8 twin.

Mammoth converts the verified bytes from memory, never the path, with external file access off, to HTML. Its style map is fixed: `Title` maps to heading level 1; a paragraph style whose `w:outlineLvl` is 0–5, on the style itself or on the nearest style it is based on (`w:basedOn`, at most 10 steps, a cycle ends the walk), maps to that level plus one; Word's built-in heading names map as mammoth does by default (*clarified 2026-11-23:* a style named `heading N` is a level-N heading whatever outline level it inherits through `w:basedOn`, so the built-in name wins and the outline-level rule applies only to other style names); comment references are not mapped. Only style names matching `[A-Za-z0-9 _.-]{1,100}` enter the style map, so no untrusted name is quoted into mammoth's style syntax; other styles stay paragraphs. An outline level set on a paragraph rather than on its style is not read. Mammoth's picture callback receives each picture with its alt text in document order and opens its bytes. When opening fails, the callback catches the error and returns a marker that the renderer drops, so the picture has no placement, and the conversion goes on. Measured on mammoth 1.13.0: `a:blip r:link` raises `ExternalFileAccessIsDisabledError`, a VML `v:imagedata` with an external relationship raises `KeyError`, and an `a:blip r:embed` naming a missing part raises `KeyError`. Such pictures are counted in `pictures_remote` or `pictures_missing`. Mammoth's warnings are counted, never logged as text.

*Amended 2026-11-24 (pre-merge review).* **Each picture part is read from the archive at most once per conversion.**
- The callback keys what it has read by the part's archive entry name. A later placement of the same part reuses the bytes and the SHA-256 already taken, without reading the part again.
- Mammoth 1.13.0 opens an embedded picture with `zipfile.ZipFile.open`, and the opened file object carries the entry name (`name`). This was measured: the callback learns the name before reading anything.
- An entry whose open or read failed is remembered by name as failed. A later placement of it is dropped without reading, so it has no placement, as the first one had none. For example, a part whose CRC does not match is decompressed in full before the check fails. Measured by the Verifier: such a part placed 10,000 times took 32 s when every placement read it again.
- Two different parts with the same bytes are each read once and keep one picture number, as "Pictures" states.
- What all distinct parts hold together is bounded by the archive guard (256 MiB declared uncompressed).
- Measured on one invented 20 MiB part placed 10,000 times: 84.3 s when every placement read the part, 0.94 s and 330 MB peak when it is read once. At 20,000 placements, read once: 3.8 s and 527 MB, most of it mammoth.

The 64-picture and 120-second inspection budget of "Pictures" is unchanged.

The module renders that HTML to the body. The target renderer is Obsidian, which reads CommonMark with GitHub tables and footnotes and its own syntax. White space below means only U+0009, U+000A, U+000D and U+0020; other Unicode spaces are text.
- Blocks are separated by one empty line; the body ends with exactly one LF; there is no CR.
- A heading is `#` repeated by its level, one space and its inline text. A paragraph is its inline text. A line break inside a paragraph is `\` and LF. A tab becomes one space; white space at the start and end of a line is dropped.
- Inline: bold `**…**`, italic `*…*`; white space at the edges of a bold or italic run is moved outside its markers, and an empty run is dropped. When a run's last character is punctuation and the next character is a letter or digit, or its first character is punctuation and the previous character is a letter or digit, its markers are dropped and its text is kept plain, because CommonMark would not close them ("**Note:**text"). Other formatting is dropped. A link with an `http`, `https` or `mailto` target is `[text](target)`, its target encoded as "Link targets" below states (*amended 2026-11-24, pre-merge review*; this replaces the rule that encoded only space, `<`, `>`, `(` and `)`). Any other target (an internal bookmark, `file:`) leaves the text only. A link whose text contains a picture is reduced to its text, and the placement follows it. *Amended 2026-11-24:* a line break inside a link's text becomes one space of the line's source, as a tab does. So it is escaped in context: in `a<br>#tag` the `#` follows white space and is escaped. A link's text is inline in every place it can stand: a paragraph, a heading and a table cell. Before the amendment, the break was dropped and the words on either side were joined (`[onetwo](…)`). Links are never opened.
- **Link targets** (*amended 2026-11-24, pre-merge review*). The target is written so that it stays one link destination and adds no structure, in a paragraph and inside a table cell. A valid URL keeps its meaning in practice; the one exception is the rare `;` case under step 3. The target is not escaped: a backslash in a destination would be read as an escape, and a reader's unescaping would remove it. Instead these steps run in order, each writing `%` and two uppercase hexadecimal digits of the character's code:
  1. A `%` that is not followed by two hexadecimal digits becomes `%25`. A valid escape such as `%20` stays, and no `%%` can remain.
  2. These characters are always encoded: U+0000 to U+0020 (controls and space), U+007F, `<`, `>`, `(`, `)`, `[`, `]`, `{`, `}`, `\`, `|`, `` ` ``, `^`, `"`, `'`, `*`, `_`, `~` and `$`. A raw one is not allowed in a URL (RFC 3986), or is an unreserved or sub-delimiter character whose encoded form means the same in practice. One exception: the brackets of an IPv6 host stay. These are a `[` right after `scheme://`, followed by hexadecimal digits, `:` and `.` only, up to its `]`, as in `http://[::1]/p`.
  3. A `&` that would start a character reference becomes `%26`. That is `&` followed by a letter and up to 31 letters or digits, or by `#` and 1–7 digits, or by `#x` or `#X` and 1–6 hexadecimal digits, then `;`. CommonMark would otherwise decode `&amp;` or `&#X7C;` in the destination (markdown-it decodes both). Any other `&`, such as the query separator in `?a=1&b=2`, stays. A query whose parameter name is followed by `;` is caught too: `?a&b;c` becomes `?a%26b;c`. That changes its meaning, and such queries are rare.
  4. Each `=` of a run of two or more becomes `%3D`, so an Obsidian highlight cannot form. A single `=`, as in `?a=1` or a base64 value's one padding `=`, stays.

  Unchanged: letters, digits, characters outside ASCII, `#` (so a fragment works), and `!`, `+`, `,`, `-`, `.`, `/`, `:`, `;`, `?` and `@`. The encoded target is generated text ("Escaping").

  Why these steps: markdown-it (AC-12's parser) was run on `[l](target)` in a paragraph and in a table cell. Under the rule before the amendment:
  - a `|` in the target split the cell, and the link was lost;
  - a trailing `\` escaped the closing `)`, and the link was lost;
  - U+007F ended the link;
  - `%%` and `==` stayed in the destination as Obsidian comment and highlight markers.

  With the four steps, every one of these targets gives exactly one link, and the token types equal those of the plain target `https://example.invalid/x`: `https://example.invalid/a|b`, `…/a\`, `…/%%c%%`, `…/?t==m==`, `` …/a`b ``, `…/?a=1&amp;b=2`, `…/a b(c)<d>`, `…/[[w]]`, `…/^id*e*_u_~~s~~$x$"q"'r'`, `…/<!-- x`, `…/a` U+007F `b` and `…/?a=1&#X41;b`. These targets stay byte for byte: `https://example.invalid/p?q=a%20b&lang=en#sec-2`, `mailto:a@example.invalid?subject=x%2Fy`, `http://[::1]/p`, `https://example.invalid/?a=1&b=2;c=3` and `https://example.invalid/?t=abc=`. A valid target with `~` and `_` is encoded to an equivalent form: `https://example.invalid/~user/a_b` becomes `https://example.invalid/%7Euser/a%5Fb`.
- Authored text is escaped with the module's shared escaping, one rendered line at a time, as "Escaping" below states (*amended 2026-11-24*; this replaces the renderer's own escaping rule). Authored text therefore never forms HTML, an entity, a comment, a compact-note marker, a tag, a block id, a highlight, a formula or an Obsidian comment.
- Lists: `- ` for bullets, `1. `, `2. `, … for numbers, counted from 1 in each list; a nested list and a continuation paragraph are indented by the width of the parent marker; single-paragraph items are tight. A list item with no text of its own (mammoth wraps a deeper level this way) gets no marker. *Amended 2026-11-24 (pre-merge review):* its nested list becomes the nested list of the nearest earlier item of the same list that has a marker, so it is indented by that item's marker width and its items stay one level deeper than that item. When no earlier item of the list has a marker, its nested list is written at the item's own indentation. That is the case for the list's first item, and for every textless item that follows only textless items. So `<ul><li><ul><li>a</li></ul></li><li><ul><li>b</li></ul></li></ul>` gives `- a` and `- b`. Before the amendment the nested list was always written at the item's own indentation. So `<ol><li>x</li><li><ul><li>p</li></ul></li><li>y</li></ol>` gave `1. x`, `- p`, `2. y`, three lists in CommonMark. It now gives `1. x`, `   - p`, `2. y`, one top-level list (both measured with markdown-it). Mammoth 1.13.0 writes no `start` attribute on `ol` (checked in its source), so the renderer reads none. Two adjacent lists of the same kind are read by CommonMark as one list; this is part of the numbering limit below.
- **Numbering is a stated limit.** Mammoth gives only "ordered or not" and the level, not the label Word shows. So a numbered heading loses its number ("4." disappears), clause labels such as "4.1" and "4.2" are written as `1.` and `2.`, and a paragraph that interrupts a list restarts the next item at `1.`. The census counts the paragraphs this concerns (`numbered_paragraphs`), and AC-1 tests the exact output.
- Tables become GitHub pipe tables: the column count is the widest row, counted with the column spans of the cells that start in it and of the cells that cover it from a row above; a merged cell's text is in its first slot and the slots it covers are empty; the first row is the header row; a cell's paragraphs are joined by `<br>`, list items in a cell start with `• `, and a nested table is flattened row by row the same way. Cell text gets `escape_inline`, which escapes `|` and `\` (*amended 2026-11-24*).
- **Table limits** (*amended 2026-11-24, pre-merge review*). A table's **slots** are its rows times its column count, covered slots included. The rules:
  - A column span that is not a whole number from 1 to 1,000 counts as 1. A row span that is not a whole number of at least 1 counts as 1. A row span has no cap of its own: it is clipped so that it never reaches past the table's last row, which bounds it. A cap of 1,000 on row spans would shift later rows: the Verifier measured this on a real merge over more than 1,000 rows.
  - Before any cell of a table is rendered, the table's shape is computed in one pass over its rows. The pass keeps one count per column of the rows a span above still covers, so each row costs its own width, not a search of every earlier slot.
  - The slots of all gridded tables in one conversion together may be at most 1,000,000. That includes tables inside list items and inside footnote and endnote definitions. A nested table, flattened into cell lines, has no grid and is not counted.
  - The pass stops at the first row that takes the conversion past 1,000,000 slots, or at a single row wider than what remains. The conversion then fails with `docx_xml_limit` (check `table`, stage `render`), and nothing of the table is rendered.

  Measured on invented packages, with the shape pass prototyped in scratch:
  - 1,000 rows of one cell spanning 1,000 columns (1,000,000 slots, a 1.6 KB file): 0.31 s and 113 MB peak. Under the rule before the amendment, 1,001 such rows took 35.7 s, because its occupied-slot search grew with every row.
  - 5,000 such rows (3 KB): refused in 0.46 s at 93 MB.
  - The largest realistic table measured, Word's maximum of 63 columns by 2,000 rows of short text (126,000 slots), converts in 8.3 s and 0.69 GB, nearly all of it mammoth.
  - A 16 MiB part of the smallest realistic cells (about 50 bytes each) holds about 335,000 cells. So the cap is reached only by span or padding inflation, never by cells a document actually holds.
- **The body stops at the note limit** (*amended 2026-11-24, pre-merge review*). The renderer counts the UTF-8 bytes of each top-level block as it adds it. As soon as the body passes 16 MiB (`notes.MAX_MARKDOWN_BYTES`), rendering stops and the conversion fails with `markdown_limit` (stage `render`), before `NATIVE_LAYER_RENDERED` and before any picture is handled. A body that fits is still checked with its header against the same limit, as "Header" states. The body is assembled once per conversion, when the note is written. `body_bytes` in `NATIVE_LAYER_RENDERED` is that count of the blocks and their separators, taken without assembling the body.
- Footnotes are `[^N]` and endnotes `[^eN]`; their definitions follow the last block, footnotes first, a later paragraph of one note indented by four spaces. *Amended 2026-11-24 (pre-merge review):*
  - **Labels.** Each kind is numbered from 1 and written as a worklist, footnotes first, then endnotes:
    1. The notes the body references are numbered in order of first reference. Each is put on the worklist in that order.
    2. Definitions are written from the front of the worklist. A definition that names a note of the same kind not yet numbered gives that note the next number, and puts it at the end of the worklist. A note of the other kind that it names is numbered the same way within that kind's sequence.
    3. When the worklist is empty, the first unnumbered note of the kind in source order gets the next number and is written at once. A note named only by such a definition takes the next number then, and is written next. Then the next unnumbered note follows.

    So definitions are written in label order, every note has exactly one number, and no two definitions share a label. Every footnote is numbered and written before the endnotes, so a footnote that only an endnote's definition names already has its number. Before the amendment, a note first referenced inside another definition took a label already given to an unreferenced note (two `[^2]:` were measured). 
  - **Lists and tables in a definition** are rendered as in the body and indented by four spaces, each separated from its neighbours by an empty line. Their lines are escaped as list item and table cell lines are. A definition whose first block is a list or a table is written as its label alone (`[^1]:`), an empty line, then the indented block. Before the amendment they were flattened into one line with no separators (`i1i2`).
- A picture placement is `[Picture N]`, or `[Picture N: ALT]` with the alt text's white space collapsed, cut at 500 characters, then escaped with `escape_inline` (*amended 2026-11-24*). `N` numbers the distinct pictures (by SHA-256 of the part bytes) in order of first placement. *Amended after real files, 2026-11-23:* the first real-file run showed that alt text Word generates automatically fills placement lines and repeats the model reading. The published Open Specifications define no marker for generated alt text on `wp:docPr` or in its extensions. Searched on 2026-11-23: the DrawingML extension schemas of MS-ODRAWXML, including the 2010 `a14` and the 2017 `adec` decorative schema; no Word-saved sample was available to inspect. So the alt text stays as it is, and the converter matches no language-specific string. This is no loss for the text role, because placements are not eligible. If Word is found to write such a marker, dropping marked alt text and counting it as `alt_text_generated` is a one-rule change to this specification. A remote-linked or missing picture has no placement; it is counted.
- Logical character order is kept; right-to-left marks (`w:bidi`, `w:rtl`) are dropped, as mammoth drops them.

This rendering with no model is the **native layer**. It is deterministic for the same bytes and the locked versions of mammoth, the renderer and PyYAML.

### Escaping

*Amended 2026-11-24, at the owner's word to move DOCX onto the shared escaping.* Authored text, and the picture readings placed in the note (see "Pictures"), are escaped with the module's shared `memory_os/markdown_escape.py` (`escape_inline`, `escape_block`). PPTX native text, XLSX and CSV cell and text values, and the page model's readings in image notes already go through it. Its rules are stated in [SPEC-014](SPEC-014-standalone-pictures-and-scans.md): "Amended 2026-11-23: model text is placed inert", and "Amended 2026-11-24: two more shared rules", which this amendment adds. SPEC-016 states the same rule for PPTX. Its behaviour is pinned by `tests/test_markdown_escape.py`. DOCX defines no escaping of its own: the renderer's own escape function is removed. So DOCX, PPTX, the spreadsheets and the picture readings escape the same text to the same bytes.

**The unit is one rendered line.** Escaping runs after mammoth's runs are flattened, white space is normalized (a tab and a line break inside a run become a space, and so does a break inside link text, *amended 2026-11-24*) and the white space at the edges of the line is dropped. It runs before any generated text is added. A rendered line is:
- a paragraph line between hard breaks;
- a heading line, before heading lines are joined by a space;
- a line of a list item's paragraph;
- a line of a footnote or endnote definition;
- a cell line between `<br>`.

The line's **source** is the text of its runs in order: plain, bold and italic alike, with white space moved outside emphasis markers included.
- **Stand-ins.** A **generated item** stands in the source as one U+FFFC OBJECT REPLACEMENT CHARACTER. Generated items are a picture placement, a footnote or endnote reference, and a link written as `[text](target)`.
- **Text-only links.** A link reduced to its text (a target other than `http`, `https` or `mailto`, or a link around a picture) is not a generated item. Its runs are part of the line like any others.
- **Escaping and cutting.** The source is escaped once, with `with_map=True`. A run whose source range is `[a, b)` renders as `escaped[map[a]:map[b]]`.
- **Dropping stand-ins.** Each stand-in is dropped by its position, the offset where the renderer put it, and the generated item is written there. Nothing searches for U+FFFC. So a U+FFFC that the author typed stays text: it is a run character like any other, written as it is.

Context therefore crosses runs. For example, a paragraph starting with a plain `1`, then a bold `.` (its markers drop, "Inline" above) and ` x` renders as `1\. x`. The rule before this amendment judged line-start numbers within one run, so it wrote `1. x`, an ordered-list marker.

U+FFFC is neither white space nor escaped, so a `#`, `^`, `%` or `=` right after a generated item is judged as following text. That matches the note as it renders (`]#tag`, `)%`). The shared rules added on 2026-11-24 (SPEC-014) also escape:
- the characters that would join a generated `[…]` to the author's text: `!` and `^` right before a stand-in;
- `(` and `:` right after one.

So `x!` before a link does not make an image (`x\![l](…)`). `x ^` before a placement does not make an Obsidian inline note (`x \^[Picture 1]`). `(http://example.invalid)` after a placement does not make a link (`[Picture 1]\(http://example.invalid)`). `: http://example.invalid` after a placement or a footnote reference at a line start does not make a link or footnote definition. An author-typed U+FFFC gets the same backslashes beside it, which only adds a backslash.

| Place | Function |
|---|---|
| Paragraph lines, including text-box paragraphs and field results | `escape_block` |
| Heading lines | `escape_block` |
| List item paragraphs, first and continuation, at every level, in the body and in definitions | `escape_block` |
| Footnote and endnote definition lines | `escape_block` |
| Table cell lines, including cell list items and flattened nested tables, in the body and in definitions | `escape_inline` |
| Link text | `escape_inline` over the link's own runs, cut per run the same way |
| Picture alt text | `escape_inline`, after collapsing and the 500-character cut |
| A picture reading | `escape_block` over the whole answer, after trimming and folding CR to LF ("Pictures") |

Why each function:
- **Block:** a paragraph line, a list item's text and a definition's text can each start a block. A heading text that is only `#` would otherwise make `# #`, an empty heading.
- **Inline in cells:** a GitHub table cell holds inline content only, so line-start markers there are plain text. Both functions escape `|`.
- **Inline for links and alt text:** they never start a line, because `[` precedes them.

**Generated text is never escaped** and never passed to the escaper:
- heading `#`s and their space;
- list markers, and the indentation of nested lists and continuation paragraphs;
- the four-space indentation of later definition paragraphs, and of lists and tables inside a definition;
- `\` and LF hard breaks, `<br>`, `• `;
- table pipes and the delimiter row;
- emphasis markers;
- link brackets and the target, encoded as "Link targets" states;
- the labels `[^N]`, `[^eN]` and `[^N]:`;
- a placement's brackets and `Picture N`;
- a reading block's two code-written lines, `**Picture N · model reading**` and `**End of picture N**` (the reading between them is escaped, as the table says).

**List indentation.** Indentation is added after escaping, so `escape_block`'s removal of leading spaces and tabs never touches it. On a line source the removal finds nothing: the source starts with a stand-in or a character other than white space, because DOCX drops a line's leading white space first.

**What changes in the bytes,** compared with renderer version 1:
- `>` is escaped only at a line start (block), no longer mid-line. Mid-line, CommonMark reads it as text, and `<` stays escaped everywhere.
- `#` is escaped:
  - at a line start (block);
  - where it would open an Obsidian tag: at the start of the text or after white space, and followed by a character other than white space or `#`;
  - the first `#` of a run of `#` that starts the text or follows white space and ends the line, apart from trailing spaces or tabs (shared rule of 2026-11-24). This is the run CommonMark would take as a heading's closing sequence. `Plan #` renders as `Plan \#`, and as a heading it keeps its `#`.

  `a#b`, a mid-line `# x` and a mid-line `## y` stay unescaped.
- `!` and `^` right before a generated item, and `(` and `:` right after one, are newly escaped (shared rule of 2026-11-24, above).
- `^` is newly escaped where it would open an Obsidian block id: at the start of the text or after white space, followed by a letter, a digit or `-` (`^id`, `a ^b-1`). `2^3` stays.
- `%` and `=`: every character of a run of two or more is escaped (`%%c%%` gives `\%\%c\%\%`). Version 1 escaped all but the last. A single `%` or `=` stays, so `50%` is unchanged.
- A leading number counts as a list marker only up to nine digits, CommonMark's limit. So `1234567890.` keeps its `.` unescaped.
- Context crosses runs within the line, in both directions (above).
- Before a `#` or `^`, the shared rules count any Unicode white space as white space. So a `#tag` after a no-break space is escaped too, which only adds a backslash. Elsewhere this specification's "white space" still means the four ASCII characters.
- Unchanged: `` \ ` * _ [ ] < | ~ & $ `` everywhere, and at a line start `-`, `+`, `=` and a leading number's `.` or `)`.

**Why the result stays inert.** `tests/test_markdown_escape.py` escapes each hostile string with either function, alone, mid-line and after a line, and checks four things:
- markdown-it (CommonMark with tables) parses the result to no HTML, fence, code block, quote, rule, heading, list, link, image, emphasis, strikethrough or code span;
- the Obsidian comment, highlight, tag and block-id markers do not form;
- unescaping gives back the source;
- the map places every source character.

With the rules of 2026-11-24 it also checks a heading's closing run and the neighbours of a stand-in, using the cases SPEC-014 lists. AC-12 checks the same on the rendered DOCX note.

**Two gaps closed in the shared module.** Two gaps found in the shared rules are closed there, in `markdown_escape.py`, by SPEC-014's "Amended 2026-11-24: two more shared rules". DOCX adds no rule of its own.
- **A heading's trailing `#` was lost.** With markdown-it, `# Plan #` gave the heading text `Plan`. Version 1 kept the `#`, because it escaped every `#`.
- **Text next to a generated item could join it.** Measured with markdown-it on the shared rules before the fix:
  - `x![l](https://e.invalid)` parsed as an image;
  - `[Picture 1](http://example.invalid)` parsed as a link;
  - `[Picture 1]: http://example.invalid` parsed as a link reference definition.

**What this means for the note** (as SPEC-014 and SPEC-016 state for the shared escaping):
- **Ranges refer to the escaped body.** Spans, `picture_readings`, placement ranges and every evidence range that description writes all refer to the escaped body as published. That includes the escaped readings. The text model's eligible stream is that escaped text, and so is the native text sent beside a picture. A quote that drops a backslash does not match and is omitted, as before. DOCX publishes no source offsets (`span_keys` none), so the offset map only cuts runs and is not stored.
- **Eligibility is unchanged.** Escaping a placement's alt text changes the placement's bytes, not its eligibility.
- **Unescaping.** A consumer removes each backslash that precedes an ASCII punctuation character, left to right. That gives back a line's source text with the generated text removed. The source is taken after DOCX's own white-space rules: tabs as spaces, line edges dropped, alt text collapsed and cut.
- **Criteria.** A criterion that says a fixture value appears in the note compares it with the unescaped note text. AC-1's expected body is written by hand for renderer version 2.

**Identity.** The renderer version rises to 2, so `converter` reads `mammoth 1.13.0; mdfy-docx 2`. A note written by version 1 fails re-derivation with `docx_note_invalid` (check `converter`). Description then refuses it and the base note stays, until `again` converts the source anew. Such notes come only from stage-A runs, because the host does not register DOCX before Stage B.

### Pictures

One visual session serves the conversion. Pictures are numbered from 1 in source order (order of first placement); a distinct picture is one set of part bytes (by SHA-256), so a part placed twice, or two parts with the same bytes, keep one number. A refused picture keeps its number, so numbers come from the source alone and stay the same under `rederive`. Each picture is handled once, in number order, and stops at the first refusal:
1. `session.admit("picture", N, "mixed")`, before anything is decoded: `model_not_configured` without a page role, `source_not_authorized`, `visual_unit_not_authorized` in restricted mode, `model_budget` after 16 requests or 600 s. Without a page role nothing is inspected or decoded.
2. At most 64 pictures are inspected per conversion, and inspection stops after 120 s in all. A later picture is unread with `picture_budget`. *Amended 2026-11-24 (pre-merge review):* `picture_budget` is a per-picture outcome, in `PICTURE_UNREAD` and the JSON `pictures[].reason`, and it never ends the conversion. So it is listed under `trace_only_reasons` in `tests/fixtures/host_vocabulary.json`, not under `reasons` (AC-14). This follows the contract round's ruling for `visual_unit_not_authorized`.
3. `inspect_picture` (headers only, in SPEC-014's child process): its refusals (`picture_unsupported`, `picture_limit`, `picture_malformed`). This covers EMF, WMF and their compressed forms, which no allowed decoder renders; LibreOffice is not used. An SVG is read through the PNG fallback Word stores beside it; an SVG without one is `picture_unsupported`. An embedded picture with several units is read as its first unit.
4. Both displayed edges at most 48 px: `picture_decorative` (icons, bullets; not decoded, no request).
5. `normalize_picture` of the first unit, in the child process: its refusals (`picture_limit`, `picture_malformed`, `visual_image_limit`). A picture that breaks while decoding is an unread picture with that reason, never a failed conversion.
6. One `read_visual("picture", N, picture, native_text, session, trace, mode="mixed", language=language)`, with the conversion's one code ("Language of the picture readings" below, amended 2026-11-24): its refusals (`model_unreachable`, `model_timeout`, `model_budget`, `model_output_limit`, `model_answer_invalid`, `invalid_page_answer`, `model_abstained`, `native_text_repeated`, and the step-1 reasons, which the request path enforces again).

7. *Amended 2026-11-25, the owner's decision: keep the text of a scan placed inside a document.* When step 6 ends in the refusal `model_abstained` (the mixed reading found no legible figure in the picture), the same picture is read once more, `read_visual(..., mode="scan", language=language)`, with no native text (a scan has none beside it), inside the same session and so the same budget of 16 requests, 16 decodes and 600 seconds. That second request is the only extra one, and only for a picture whose mixed reading returned nothing: a picture the mixed reading reads is asked once, and the trace shows the two requests as
   `PAGE_MODEL_STARTED picture=N mode=mixed` and `PAGE_MODEL_STARTED picture=N mode=scan`, with the same language code; no new event and no new key.
   - If the scan answers text, that is the picture's reading, placed as any reading (below), and the census counts the picture in `pictures_read`. Its language is the conversion's one code, as for every reading.
   - If the scan ends `model_abstained` too, or answers with nothing but white space, the picture is unread with `model_abstained` and the note says so at its marker (below).
   - Any other refusal of the scan, such as `model_timeout` or `model_unreachable`, is the picture's reason as it is: the fact is kept, never replaced by `model_abstained`.
   Pictures whose first placement shares a block with another picture keep one reading each, as before.

The DOCX code never imports the picture decoder; SPEC-014's child process does all decoding. The native text is the rendered Markdown of the top-level block that holds the picture's first placement and of the next top-level block, with placements removed, cut at 2,000 characters; the reading thus describes the picture without repeating the document's prose. A picture of text is therefore described, not transcribed, unless the mixed reading finds no figure in it at all: then step 7 asks once more for a transcription.

A **top-level block** is a heading, a paragraph, a whole outermost list, a whole table, or one footnote or endnote definition. A text box's paragraphs are blocks where mammoth places them. A read picture's reading block follows the top-level block that holds its first placement, in placement order:

```
**Picture N · model reading**

READING

**End of picture N**
```

`READING` is the answer as returned, trimmed and with CR folded to LF, then escaped with `escape_block` (*amended 2026-11-24*, renderer version 2). This is how SPEC-014 ("model text is placed inert") requires every converter to place model text.
- `escape_block` works line by line. It removes each line's leading spaces and tabs and escapes line-start markers, so a reading that holds `<!-- x`, `# h` or `**End of picture 1**` stays text inside its block.
- The stored answer, `provenance.visual_answers`, stays as returned: unescaped, trimmed, without CR.
- `picture_readings` and the spans cover the escaped bytes.
- `reverify` escapes the saved answers again when it re-places them, and must reproduce the body.

Later placements of the same picture get no block.

A picture that is unread with `model_abstained` (both readings found nothing readable) writes one code-written line where its reading block would stand, after the block holding its first placement:

```
**Picture N · not read: the model found no readable content.**
```

The sentence is code-written, so nothing in it is escaped. `picture_readings` holds no range for it, it is not eligible for the text role (below), and `provenance.not_read` lists its number so that `reverify` places it again from the stored result with no model call. `docx_census.pictures_unread` counts the picture, as for every unread one. A note stored before this amendment holds no such line, and no `not_read` in its provenance: it re-derives exactly as before.

**Eligibility.** Not eligible for the text role: each reading block, the line of a picture both readings found nothing in, from the empty line before its first line through its LF, and each placement `[Picture N]` or `[Picture N: ALT]` (Word writes alt text automatically, so it is not treated as the author's text). Every other body byte is eligible. Spans have only `start_byte`, `end_byte` and `eligible`; they are maximal runs of equal eligibility (adjacent blocks merge, as in PDF's `assemble_body`), contiguous, in order, on UTF-8 boundaries, and they cover the body. `picture_readings` in the header lists each reading block on its own.

A conversion whose body holds no native text beyond placements and white space fails with `visual_unread` if no picture was read, and is unsupported `empty_source` if it has no pictures. A conversion with readings but no authored text is `done`, and its description is skipped with `no_eligible_text`, so no text-model request is made. Generated Markdown delimiters, such as the borders of a table whose cells only hold pictures, do not count as authored text.

**Language of the picture readings (amended 2026-11-24).** This rule is stated in the same words in SPEC-015 (DOCX), SPEC-016 (PPTX) and SPEC-019 (XLSX); only the bullet "Which text" differs. A Verifier found the defect on the real page model: a Russian DOCX with a wordless figure got an English reading, and its trace said `PAGE_MODEL_STARTED … language=none`. The reader passed no `language`, so the request carried nothing of the document's language. PPTX and XLSX passed none either. SPEC-013 ("Language hint for visual reading") asks every format other than PDF to compute the hint from its native layer, and SPEC-014's `read_visual` forwards it.
- **One code per conversion, computed by code.** The conversion calls `hint = language_hint(text)` (`memory_os/language.py`) once, over the text that "Which text" names, when its first picture reaches `session.reuse` or `read_visual`. It is never a model call. A conversion in which no picture gets that far makes no call. The text itself may be gathered earlier, while the native layer is built; "Which text" says when.
- **Which text.** DOCX reads the eligible text of the native layer's top-level blocks ("Pictures"), in block order, as rendered before any reading is placed: headings, paragraphs, list items, table cells and footnote and endnote definitions. A link contributes its text, not its target. Note labels (`[^N]`, `[^eN]`) are not read. Placements are not eligible ("Eligibility"), so neither their word `Picture` nor their alt text is read. A part is one top-level block. A table cell's paragraphs, which the native layer joins by `<br>` (`docx_render.py`), are read joined by a space: `<br>` holds the letters `b` and `r`, and a table of 30 two-paragraph cells adds 60 of them, enough to take a Russian page under the 90% share (measured under the criterion). The other markers and escapes the native layer writes (`#`, `-`, `1.`, `**`, `*`, `|`, `---`, `\`, the blank line before an indented definition) hold no letter. The native layer is complete before the first picture is handled, so the whole document is available.
- **What every format leaves out.** Words that code writes (headings, labels, markers, disclosure lines, picture placements), link targets, alt text and picture readings are never read. A reading is model text. Alt text is often written by the application, in its own interface language. Generated words and link targets add Latin letters to a document in any language, and they can push a Cyrillic text under the 90% share that `language_hint` requires; the criterion below measures such a case.
- **Joins.** The parts that "Which text" names are joined by a blank line, as PDF joins the text of its pages. A join holds no letter. Markdown markers, escapes and pipes hold none either; a marker that holds letters is read as "Which text" says.
- **The cut and the minimum.** The text is cut at its first 16,000 characters, PDF's cap on the eligible text it hints from (`pdf_text.MAX_ELIGIBLE_CHARACTERS`). The minimum is `language_hint`'s own: at least 200 letters, at least 90% of them in one script, and exactly one row of its table passing. Below it there is no hint: no hint rather than a wrong hint (SPEC-013).
- **The code sent.** `language = hint or session.roles.visual_language`. `session.roles` are the roles the conversion's visual session holds: the converter's `roles`, or empty `ModelRoles()` when that argument is none, so the code is then none (SPEC-014). `visual_language` is the instance setting `MEMORY_OS_VISUAL_LANGUAGE` as `ModelRoles.from_env` reads it; the converter never reads the process environment. This is how the shared reading applies the setting when a caller passes no code, and how SPEC-014's image converter passes it. The same `language` goes to every `read_visual(…, language=language)` of the conversion and to every `session.reuse(…, language=language)` the format makes (PPTX and XLSX make them; DOCX keeps one number per distinct picture and makes none). The reuse key holds the code (SPEC-014), so a reuse asked without it would never find a reading stored with it. With neither a hint nor a setting, `language` is none, and each request is byte-identical to the one sent before this amendment.
- **Trace.** No new event and no new key. The shared emitter writes `PAGE_MODEL_STARTED picture=N mode=mixed language=<code|none> transcription=none` for each request, with the code actually sent, or `none`. `picture=` carries the format's ordinal: the picture number in DOCX, the slide ordinal in PPTX, the sheet ordinal in XLSX.
- **Egress.** Only the code leaves: `ru`, `kk` or `en`, which the reader checks against its list before the request. No document text is added to any request.
- **Re-derivation.** The code is not stored, and `--reverify` does not re-check it. Re-derivation places the stored readings again with no model call, so the code cannot change its result. A note made before this amendment, whose readings are in another language, still re-derives as before; its readings change only when the item is converted again. The note, its header, its spans and its provenance gain no field, so the note of a document without pictures is byte-identical to the one made before this amendment.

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

Conversion saves `provenance` with `epoch`, `note_sha256`, `spans` and `visual_answers` by ordinal. It adds `not_read` only when at least one picture gets the unread marker. The compact-note index carries native evidence only. `reverify` checks the source digest and identity, then runs admission and builds the native layer again with no model. It checks that each saved ordinal is a distinct picture of this layer and that each answer is a non-empty trimmed string without CR. An unread ordinal must be an integer and must have no saved answer. Re-derivation places the answers and unread markers as described in "Pictures" and rebuilds the header. The rebuilt note and spans must equal the stored ones byte for byte, including `converter`. A mismatch returns `docx_note_invalid`. Re-derivation returns the body, the spans, the reading and placement ranges and the source identity. Shared describe then applies SPEC-013's span checks and the `fragments` adapter.

In restricted mode, `MEMORY_OS_ALLOWED_PAGES` lists the picture ordinals allowed to the page model (SPEC-013).

### Source reading and trace

The DOCX reader follows `reader._read_source`'s sequence step by step in its own file (`reader.py:129-152`): validate, open with `O_NOFOLLOW`, compare the named and opened identities, bounded read, digest, confirm before and after conversion. It imports, as `door_steps.py:16` already does for `_identity`, the names `SourceError`, `MAX_SOURCE_BYTES`, `_identity`, `_confirm_source`, `_regular_file` and `check_source_identity`. When SPEC-013 provides a shared opener, the copy is replaced.

Function `read_host_docx` (and `reverify_docx`), with `operation_id` and `sha256` on every event:
- source and route: `STARTED`, `VALIDATED`, `SOURCE_OPENED`, `SOURCE_READ`, `IDENTITY_VERIFIED`, `ROUTE_SELECTED kind=docx`;
- admission: `ARCHIVE_CHECKED entries uncompressed_bytes`, `PACKAGE_INSPECTED`, `XML_GUARDED parts xml_bytes max_depth`, `CENSUS_COUNTED` (the 14 census keys known at admission), `FIELDS_UNWRAPPED fields`;
- native layer: `NATIVE_LAYER_RENDERED blocks body_bytes warnings pictures placements`;
- *Clarified 2026-11-23:* the four census keys known only after mammoth and the pictures run are reported where they become known: `pictures` and `converter_warnings` as `pictures` and `warnings` in `NATIVE_LAYER_RENDERED`, and `pictures_read` and `pictures_unread` in `NOTE_RENDERED`. All 18 are in the header and the JSON `counts`.
- per picture: `PICTURE_FOUND picture media_type bytes placements` (*amended 2026-11-24, pre-merge review:* `media_type` is the part's content type lower-cased when it then matches `[a-z0-9][a-z0-9.+-]{0,60}/[a-z0-9][a-z0-9.+-]{0,60}`, else `other`; the JSON `pictures[].media_type` carries the same value, never the raw content type; the host vocabulary gives the key its own form, AC-14); the shared input's `PICTURE_NORMALIZED`, `PAGE_MODEL_*` and `PAGE_EVIDENCE_VALIDATED` events with `picture=N`; `PICTURE_UNREAD picture reason` for every unread picture; `PICTURE_PLACED picture start_byte end_byte`;
- end: `NOTE_RENDERED markdown_bytes spans pictures_read pictures_unread`, `SOURCE_CONFIRMED`, and `FINISHED outcome` with `success` or `failed`, as `reader.py` writes it. The JSON `outcome` is the stage outcome `done`, `unsupported` or `failed`.

Re-derivation adds `READINGS_REPLACED readings` and `REVERIFIED`. A failure emits `FAILED stage reason error_class` once, with `check` for `docx_malformed`, `docx_xml_limit` and `docx_note_invalid`. *Amended 2026-11-24 (pre-merge review):* `docx_xml_limit` has two new checks, `pictures` (stage `inspect`, after `CENSUS_COUNTED` and before `FIELDS_UNWRAPPED`) and `table` (stage `render`, before `NATIVE_LAYER_RENDERED`). A `markdown_limit` found while rendering is also reported at stage `render` before `NATIVE_LAYER_RENDERED`. No event carries document text, titles, alt text, link targets, names or paths.

Every block and key is in `tests/fixtures/trace_samples/docx.txt`. Until SPEC-013 slice 1 delivers that folder's comparison test, the DOCX copy brings its own comparison test, `tests/test_docx_trace_sample.py`.

## Acceptance criteria

Stage A1: AC-1, AC-3 (runs 1, 3, 4), AC-5, AC-6, AC-7 (local), AC-12, AC-13, AC-14, AC-15. Stage A2: AC-2, AC-3 (run 2), AC-4, AC-7 (readings), AC-16. Stage B: AC-8 to AC-11.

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
    - authored `*`, `<b>`, `&copy;`, `$x$`, `==x==`, `%%x%%`, a mid-line `#tag`, a line-initial `# ` and a cell `|`, all escaped as "Escaping" states (*amended 2026-11-24:* the expected body is written for renderer version 2. The fixture's line `Stars * and <b>bold</b> &copy; $x$ ==x== %%x%% tag #tag end.` is expected as `Stars \* and \<b>bold\</b> \&copy; \$x\$ \=\=x\=\= \%\%x\%\% tag \#tag end.`, measured as `escape_block` of that line);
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
  - a JPEG whose pixels show two lines of text, `<!-- x` and `# h` (*amended 2026-11-24*);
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
  - *Amended 2026-11-24:* the readings are placed inert. The body is parsed as in AC-12:
    - no `html_block`, `html_inline` or `heading_open` token starts on a line inside a reading range, other than the code-written lines;
    - every block after the JPEG's reading is present;
    - in each reading range, the text between the empty line after `**Picture N · model reading**` and the empty line before `**End of picture N**` equals `escape_block` of `provenance.visual_answers[N]`.

    Whether the model repeats the JPEG's lines is the model's choice, so the module tests also place a stub answer that holds every AC-12 string on its own line, and the same three checks hold for it.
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

### AC-12 · Authored text cannot add Markdown or Obsidian structure to the note

Added 2026-11-24 with the move to the shared escaping. Stage A1, no model.

- **Verified by:** `scenarios/docx_fixtures.py NEW_DIR` also writes a hostile fixture and its twin. `read_host_docx.py` runs on both with no model role.
  - **Places.** The hostile fixture puts each string below, as one run, in each of these places:
    - a paragraph, and a paragraph line after a hard break;
    - a heading (style `heading 2`);
    - a bullet item, a numbered item's continuation paragraph, and a nested item;
    - a table cell: in the header row, in a body row, as a cell's second paragraph, and as a cell list item;
    - a footnote and an endnote;
    - a text box and a simple field's cached result;
    - the text of an `https` link, and a bold run alone in its paragraph;
    - the alt text of one embedded PNG, placed once per string.
  - **Strings:** `<!-- x`, `<div>`, ```` ``` ````, `~~~`, `> q`, `# h`, `---`, `===`, `1. x`, `2) x`, `- x`, `+ x`, `[l](http://example.invalid)`, `[[w]]`, `![i](http://example.invalid/i.png)`, `$x$`, `*e*`, `a | b`, `&amp;`, `\`, `%%c%%`, `==m==`, `a #tag`, `#tag`, `^id`, `a ^b-1`, `50%` and `x]`.
  - **Two more paragraphs:** one of a plain `1`, a bold `.` and a plain ` x`; and a heading whose text is `Plan #`.
  - **Generated-item paragraphs** (*added 2026-11-24*, the Verifier's cases), each a plain run beside one generated item:
    - `x!` and `x ^`, each right before an `https` link and right before a picture placement (four paragraphs);
    - `(http://example.invalid)` and `: http://example.invalid`, each right after a picture placement and right after a footnote reference. Each of these comes twice: with the item at the line start, and mid-line after `a ` (eight paragraphs).
  - **Hostile link targets** (*added 2026-11-24, pre-merge review*). Each of these is the target of an external hyperlink relationship. Each is used twice: an `https` link with text `l` alone in a paragraph, and the same link in the first cell of a two-column table body row whose second cell is `z`.
    - Hostile: `https://example.invalid/a|b`, `https://example.invalid/a\`, `https://example.invalid/%%c%%`, `https://example.invalid/?t==m==`, `` https://example.invalid/a`b ``, `https://example.invalid/?a=1&amp;b=2`, `https://example.invalid/a b(c)<d>`, `https://example.invalid/[[w]]`, `https://example.invalid/^id*e*_u_~~s~~$x$"q"'r'`, `https://example.invalid/<!-- x`, `https://example.invalid/a` U+007F `b` and `https://example.invalid/?a=1&#X41;b`. The `&amp;` and the `&#X41;` are literal text in the target, written `&amp;amp;` and `&amp;#X41;` in the relationship's XML.
    - Valid: `https://example.invalid/p?q=a%20b&lang=en#sec-2`, `mailto:a@example.invalid?subject=x%2Fy`, `http://[::1]/p`, `https://example.invalid/?a=1&b=2;c=3`, `https://example.invalid/?t=abc=` and `https://example.invalid/~user/a_b`.
  - **The twin** is the same document with each character of each hostile string, and of the plain runs of the generated-item paragraphs, other than a space, replaced by a letter. Every link target, hostile or valid, is `https://example.invalid/x` in the twin. The twin keeps the two extra paragraphs (`1` `.` ` x` and `Plan #`) byte for byte, because letters there would change which emphasis markers drop.
- **Passes when:**
  - Both outcomes are `done`, and `converter` is `mammoth 1.13.0; mdfy-docx 2`.
  - Each place's rendered text, between the generated text around it, equals the place's function from the table in "Escaping" applied to the string: `escape_block(string)` or `escape_inline(string)`, byte for byte. In the bold run that text lies inside the markers. The three-run paragraph renders as `1\. x`.
  - The body is parsed with markdown-it-py as `MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")`. That is `section_windows.markdown_blocks`'s parser, with link reference definitions emitted as `definition` tokens. Its sequence of token types, inline children included and `text`, `text_special` and `softbreak` ignored, equals the twin's. So the hostile text adds none of these, and every block after the `<!-- x` paragraph is present:
    - HTML, a fence, a code block, a quote, a rule, a heading, a list or a table cell;
    - a link, an image or a link reference definition;
    - emphasis or a code span.
  - Every `!` or `^` of author text right before a generated item, and every `(` or `:` right after one, is preceded by a backslash. Examples: `x\![l](https://…)`, `x \^[Picture 1]`, `[Picture 1]\(http://example.invalid)`, `[^1]\: http://example.invalid`.
  - No Obsidian marker forms. In the rendered text of every place, each of these is preceded by a backslash:
    - every `%` and `=` of a run of two or more;
    - every `#` that starts the place's text or follows white space, and precedes a character other than white space or `#`;
    - every `^` that starts the place's text or follows white space, and precedes a letter, a digit or `-`.

    `50%` renders as `50%`.
  - Unescaping each place's rendered text gives back its string, the alt text inside each placement included.
  - Every cell of the hostile table is in its own column: each row has as many unescaped `|` as the twin's.
  - Spans cover the body contiguously, on UTF-8 boundaries, and every placement lies inside a non-eligible span.
  - The heading `Plan #` renders as `## Plan \#`, and its heading text unescapes to `Plan #`.
  - *Added 2026-11-24 (pre-merge review).* Each hostile and valid link, in its paragraph and in its cell, parses to exactly one `link_open`. Its written destination equals the target encoded by the four steps of "Link targets", byte for byte. For example, `https://example.invalid/a%7Cb`, `https://example.invalid/a%5C`, `https://example.invalid/%25%25c%25%25`, `https://example.invalid/?t%3D%3Dm%3D%3D`, `https://example.invalid/?a=1%26amp;b=2` and `https://example.invalid/?a=1%26#X41;b`. Each valid target is written unchanged, except `https://example.invalid/~user/a_b`, which is written `https://example.invalid/%7Euser/a%5Fb`. No written destination contains `%%`, `==`, `\`, `|` or `` ` ``. The token-type check above covers these paragraphs and rows too, and so does the pipe count of each row. Under the rule before this amendment, the `|`, `\`, U+007F, `%%` and `==` targets fail.
- **Trace:** as AC-1; no new event.

### AC-13 · Tables, repeated pictures and oversized bodies are bounded before the work multiplies

Added 2026-11-24 after the pre-merge review. Stage A1, no model.

- **Verified by:** `scenarios/docx_fixtures.py NEW_DIR` also writes these invented fixtures with their expected outcomes. `read_host_docx.py` runs on each with no model role, with time and peak memory read by `/usr/bin/time -l`:
  1. **span table over the limit:** 5,000 rows, each one cell with `w:gridSpan` 1,000 (5,000,000 slots; about 3 KB);
  2. **span table at the limit:** 1,000 such rows (exactly 1,000,000 slots);
  3. **padding table over the limit:** one row of 1,000 empty cells, then 1,000 rows of one cell (1,001,000 slots);
  4. **three tables over the limit together:** each of 500 rows of one cell spanning 1,000 columns (500,000 slots each);
  5. **a wide merge covering later rows:** a first-row cell spanning 1,000 columns with `w:vMerge` restart, then 998 rows whose first cell continues the merge with span 1 and whose second cell holds `b`;
  6. **one picture part placed many times:** a text paragraph `Invented pictures`, then one invented 20 MiB picture part (a small PNG followed by incompressible bytes), placed 10,000 times through one relationship, 50 placements per paragraph;
  7. **one picture reference too many:** the same with 10,001 placements;
  8. **a body over the note limit:** paragraphs of escapable characters (`*`, `_`, `[`, `]`, `` ` ``, `\`, `$`, `~`, `|` in random order, so the archive ratio guard passes), about 15 MiB of text, whose escaped body passes 16 MiB;
  9. **a broken picture part placed many times:** fixture 6 with the part's CRC-32 in the archive changed, so reading it fails after the part is decompressed.

  A module test of the native layer counts the opens and reads of each picture part on fixtures 6 and 9. Mammoth computes row spans from the rows that exist, so no package reaches past the last row. A module test of the renderer therefore exercises clipping: a `rowspan="5"` cell in the first row of a two-row table gives a table of two rows, the second row's first slot empty, and counts 2 rows of slots.
- **Passes when:**
  - Fixtures 1, 3 and 4 give `docx_xml_limit` with check `table` at stage `render`, each within 2 s and under 200 MB peak, with no markdown. Before the amendment, fixture 1 ran for many minutes: 1,001 rows alone took 35.7 s.
  - Fixture 2 is `done` within 5 s and under 400 MB peak. Its table has 1,000 columns and 1,000 rows, with the cell text in the first slot of each row. Before the amendment it took over 30 s.
  - Fixture 5 is `done`. Each later row renders the covered first 1,000 slots empty and `b` in column 1,001. The table has 1,001 columns and 999 rows, within the slot limit.
  - Fixture 6 is `done` within 5 s and under 600 MB peak, with one picture of 10,000 placements, and the part is read from the archive exactly once. Before the amendment: 84.3 s.
  - Fixture 7 gives `docx_xml_limit` with check `pictures` at stage `inspect`, after `CENSUS_COUNTED` and before mammoth runs, within 2 s.
  - Fixture 9 is `done` within 5 s, with the text paragraph and no placement and no picture. The part is opened and read once. Before the amendment the failed read was not remembered: 10,000 placements took 32 s, measured by the Verifier.
  - Fixture 8 gives `markdown_limit` at stage `render`, under 1.5 GB peak. The bound is an estimate, to be measured at acceptance: before the amendment a 15 MiB version peaked at 280 MB. No `NATIVE_LAYER_RENDERED` event precedes the `FAILED` event. Before the amendment the whole body was built, `NATIVE_LAYER_RENDERED` was emitted and the limit was found only when the note was written.
  - AC-1's body is unchanged, and AC-6's fixture 5 still meets its bounds.
- **Trace:** `FAILED stage=render reason=docx_xml_limit error_class=DocxRefusal check=table`; `FAILED stage=inspect reason=docx_xml_limit error_class=DocxRefusal check=pictures` right after `CENSUS_COUNTED`, with no `FIELDS_UNWRAPPED` before it; `FAILED stage=render reason=markdown_limit` with no `NATIVE_LAYER_RENDERED` before it; `PICTURE_FOUND picture=1 … placements=10000`.

### AC-14 · Every DOCX trace key, value and reason is known to the host vocabulary

Added 2026-11-24 after the pre-merge review. Stage A1, no model.

- **Verified by:**
  - `tests/test_host_vocabulary.py`'s static scan. Its name sets are extended so that it also reads DOCX's trace calls, `event(…)` with a block name, and DOCX's reasons: the first argument of `DocxRefusal(…)` and of the picture loop's `refuse(…)`. That scan is test code shared by every format; the extension is made once there, and the other formats keep their own names.
  - The session-wide runtime collector in `tests/conftest.py`, over every DOCX test.
  - Three runs through `read_host_docx`:
    1. a fixture whose `a:blip r:embed` names an `.svg` part directly, with no PNG fallback;
    2. a fixture of 65 distinct small pictures, with a test double of the picture input that admits each one and inspects it as 10×10;
    3. a fixture whose picture parts carry the content types `IMAGE/PNG` and `image/png; x=1`, and one 70-character subtype. It also holds a text paragraph `Invented pictures`, so it ends `done`.
- **Passes when:**
  - `tests/fixtures/host_vocabulary.json` has a form `media_type` with the pattern `(?:[a-z0-9][a-z0-9.+-]{0,60}/[a-z0-9][a-z0-9.+-]{0,60}|other)` and the sample `image/svg+xml`. The key `media_type` uses that form. It is the pattern of `docx.py`'s check, plus `other`.
  - Run 1 emits `PICTURE_FOUND … media_type=image/svg+xml`, and the collector accepts the line. Under the `model` form before the amendment, `+` fails it. With no page role the picture is unread `model_not_configured`.
  - Run 2: picture 65 is unread `picture_budget`, and the outcome is `done`. `picture_budget` is listed in `trace_only_reasons` and not in `reasons`. A second test with the inspection clock moved past 120 s finds the next picture unread `picture_budget` as well.
  - Run 3: `media_type` is `image/png` for the first part and `other` for the other two, in the trace and in the JSON `pictures[].media_type` alike.
  - The extended static scan finds only listed keys and reasons. It sees DOCX's names: among them the keys `placements` and `fields`, and the reasons `picture_budget` and `docx_xml_limit`.
- **Trace:** `PICTURE_FOUND picture=1 media_type=image/svg+xml bytes=… placements=1`; `PICTURE_UNREAD picture=65 reason=picture_budget`.

### AC-15 · Breaks in link text, footnotes, nested lists and self-closing fields render as stated

Added 2026-11-24 after the pre-merge review. Stage A1, no model.

- **Verified by:** the renderer's module tests on HTML of mammoth's shape, each with the exact expected body below, written by hand. Two fixtures also run through `read_host_docx`: the field fixture, and one footnote fixture that holds the collision case.
- **Passes when:**
  - `<p><a href="https://e.invalid/">one<br />two</a> after</p>` gives `[one two](https://e.invalid/) after`. With `a<br />#tag` as the link text, the text is `a \#tag`.
  - **Footnote labels.** The body references footnote 1 only. Footnote 1's definition references footnote 3, and footnote 2 is referenced by nothing. The body is `a[^1]`, then the definitions `[^1]: n1[^2]`, `[^2]: n3` and `[^3]: unref`, each separated by an empty line. No label is defined twice. Before the amendment `[^2]:` was defined twice.
  - **A definition with a paragraph, a two-item bullet list and a one-row table** gives `[^1]: n`, an empty line, `    - i1` and `    - i2`, an empty line, then `    | c1 | c2 |` and `    | --- | --- |`. Before the amendment: `    i1i2` and `    c1c2`. A definition holding only that list gives `[^1]:`, an empty line, `    - i1` and `    - i2`.
  - **Worklist order.** The body references only footnote 2. Footnote 1 is unreferenced, and its definition references footnote 3, which nothing else names. The labels are footnote 2 → `[^1]`, footnote 1 → `[^2]`, footnote 3 → `[^3]`. The definitions are written in that order, and footnote 1's is `[^2]: …[^3]`.
  - `<ol><li>x</li><li><ul><li>p</li></ul></li><li>y</li></ol>` gives `1. x`, `   - p`, `2. y`. `<ul><li><ul><li>p</li></ul></li><li>y</li></ul>` still gives `- p`, `- y`. `<ul><li><ul><li>a</li></ul></li><li><ul><li>b</li></ul></li></ul>` gives `- a`, `- b`: no earlier item has a marker. The module test that expected `- a`, `- b` for `<ul><li>a</li><li><ul><li>b</li></ul></li></ul>` now expects `- a`, `  - b`.
  - **The field fixture**, a paragraph of `Before` and a self-closing `w:fldSimple` as its last child, then a paragraph `After`, is `done` with the body `Before`, an empty line and `After`. Before the amendment: `docx_malformed` check `reader`.
  - The body of a conversion is assembled once. A module test counts the calls to the assembly per conversion: one for `read_host_docx` and one for `reverify_docx`. `body_bytes` in `NATIVE_LAYER_RENDERED` still equals the byte length of the body without readings.
  - AC-1's expected body is unchanged.
- **Trace:** as AC-1; no new event.

### AC-16 · A picture is read in the document's language, from one code computed from its text

- **Verified by:**
  - `scenarios/docx_fixtures.py NEW_DIR` also writes these invented DOCX files. Each embeds the wordless figure of SPEC-014 AC-14: an invented PNG drawing that holds only the letters `a`–`h`, `S`, `K` and `V`.
    1. **Russian:** three paragraphs of 367 letters, all Cyrillic (measured: `language_hint` gives `ru`).
    2. **English:** three paragraphs of 381 letters (measured: `en`).
    3. **Too little text:** one Russian paragraph of 125 letters (measured: no hint).
    4. **Left out, links and labels:** fixture 1's paragraphs; then a paragraph of 10 links, each with its number (1 to 10) as its text and the target `https://example.invalid/docs/report-N`; then the paragraph `Смотри`, ending in references to 3 endnotes whose texts are `1`, `2` and `3`. Read as "Which text" states, the text has 373 Cyrillic letters and gives `ru`. Read as the native layer writes it, with the link targets and the labels `[^e1]` to `[^e3]`, it has 373 Cyrillic and 296 Latin letters and gives no hint. The labels alone add 6 Latin `e`, too few to change the hint, so the module test also checks that the text read holds no note label.
    5. **Left out, table cells:** fixture 1's paragraphs and a one-column table of 30 rows; each cell holds two paragraphs, `Пункт N` and `N.1`. Read as "Which text" states, the text has 517 Cyrillic letters and gives `ru`. With each `<br>` read as written, it has 517 Cyrillic and 60 Latin letters and gives no hint.
    6. **Two pictures:** fixture 1 with a second, different wordless drawing.
    7. **No picture:** fixture 1's paragraphs alone.

    The writer computes `language_hint` over the texts it writes, joined as "Which text" reads them, and, for fixtures 4 and 5, over the same texts with the left-out parts as the native layer writes them. It refuses to write a fixture whose results differ from the ones stated here.
  - A module test runs the reader with a stub page reader that records the `language` of each request, and a spy that counts the calls of `language_hint`. It runs fixtures 1 to 7 with no setting, and fixture 3 again with roles carrying `visual_language="kk"`.
  - `read_host_docx.py` with the real page model (`gpt-6.1-terra`), twice each on fixtures 1 and 2, then `--reverify` on each saved result.
  - With no setting, an observer of the transport on fixture 3. Fixture 7 and AC-1's fixtures with no page role. Both are compared with the reference copy: the code before this amendment, whose source-tree digest the task records.
- **Passes when:**
  - The stub records `ru` for fixture 1, `en` for 2, none for 3 with no setting and `kk` with the setting, `ru` for 4 and 5, and `ru` for both requests of 6.
  - `language_hint` is called once per conversion on fixtures 1 to 6, and not at all on fixture 7 or with no page role.
  - In both real runs of fixture 1, the accepted reading has more Cyrillic than Latin letters, the letters `a`–`h`, `S`, `K` and `V` aside. In both real runs of fixture 2, it has no Cyrillic letter. A run ending `model_unreachable` is not counted and is run again; after 3 such runs the criterion is reported pending.
  - Each `--reverify` reproduces the saved note, with no request.
  - Fixture 3's request body with no setting is byte-identical to the reference copy's on the same file.
  - The notes, spans and provenance of fixture 7 and of AC-1's fixtures with no page role are byte-identical to the reference copy's, and their traces have no `PAGE_MODEL_*` line.
- **Trace:** `PAGE_MODEL_STARTED picture=1 mode=mixed language=ru transcription=none` for fixture 1, `language=en` for fixture 2, `language=none` for fixture 3 with no setting and `language=kk` with it.

## Scope of change

**Stage A (new files only):**
- `src/memory_os/converters/docx.py`: admission, guard, census, field unwrapping, native layer, pictures, header, re-derivation and source reading. Split into `docx_archive.py` and `docx_render.py` if it grows.
- `scenarios/read_host_docx.py` and `scenarios/docx_fixtures.py`.
- `tests/test_docx_*.py`, including `tests/test_docx_trace_sample.py`, and `tests/fixtures/trace_samples/docx.txt`.
- The merge points `pyproject.toml` (one dependency line) and the regenerated `uv.lock`.
- *Amended 2026-11-24:*
  - `docx_render.py` imports `escape_inline` and `escape_block`, drops its own `escape`, escapes per rendered line as "Escaping" states, escapes each placed reading with `escape_block`, and sets the renderer version to 2;
  - `docx.py`'s `reverify` re-places the saved answers through the same placement, so they are escaped again;
  - `scenarios/docx_fixtures.py` also writes the AC-12 hostile fixture and its twin, the AC-2 JPEG, and AC-1's expected body for version 2;
  - the DOCX tests and the trace sample follow;
  - the shared module's two rules of 2026-11-24, in `src/memory_os/markdown_escape.py`, `tests/markdown_escape_reference.py` and `tests/test_markdown_escape.py`, as SPEC-014's "Amended 2026-11-24: two more shared rules" states. The module is the same file, byte for byte, in every format that carries it.
- *Amended 2026-11-24 (pre-merge review):*
  - `docx_render.py`: the link-target encoding, a break inside link text as a space, the table shape pass with the slot limit, the body-size stop, the footnote labels, lists and tables inside definitions, and the attachment of a textless item's nested list;
  - `docx.py`: each picture part read once, the sanitized `media_type` in the trace and the JSON, and the body assembled once;
  - `docx_archive.py`: the picture-reference cap in the guard pass, and the self-closing field judged by its own tag;
  - `scenarios/docx_fixtures.py`: the AC-12 link targets, the AC-13 fixtures and the AC-14 and AC-15 fixtures;
  - `tests/fixtures/host_vocabulary.json`: the form `media_type`, the key `media_type` moved to it, and `picture_budget` under `trace_only_reasons`. The host's own sets learn them in the deferred host step that every format shares;
  - `tests/test_host_vocabulary.py`: the static scan's name sets. This is shared test code, extended once for every format (AC-14);
  - the test double `docx_picture_stub.py` moves from `src/memory_os/` to `tests/`, because only tests use it;
  - the DOCX tests and the trace sample follow.
- *Amended 2026-11-24 (language of the picture readings):* `docx.py` computes the conversion's one code and passes it to `read_visual`; `docx_render.py` gives the text the hint reads, if the blocks cannot give it as they stand; `scenarios/docx_fixtures.py` writes AC-16's fixtures; the DOCX tests follow.

DOCX imports, and does not edit, the names listed above from `reader.py`, `notes.MAX_MARKDOWN_BYTES` and SPEC-014's `visual_input.py`, and `language_hint` from `memory_os/language.py`.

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
- Amended 2026-11-24 by the Architect, at the owner's word to move DOCX onto the shared escaping. Changed: "Escaping" (new), the native-layer escaping bullet, cell and alt-text escaping, the `converter` identity (`mdfy-docx 2`), AC-1's expected escaped strings, the new AC-12, "Scope of change", and one open question for the shared module. Wording that described a local copy of the code was replaced by the general fact. Status set back to `draft` until one Verifier reading of what changed.
- The amendment was read on 2026-11-24 by a Verifier, once. It raised 2 blocking and 6 non-blocking findings, and the Architect answered all 8 in the text on the same day, with the Orchestrator's rulings. The shared module's gaps are fixed in that module now. They are not left open, because the module belongs to the format work.
  - **B1** (text beside a generated item could join it): answered by the shared rule of 2026-11-24 in SPEC-014. It escapes `!` and `^` before U+FFFC, and `(` and `:` after it. "Escaping" states it, and AC-12 adds the Verifier's twelve paragraphs with a byte check. Measured on the shared module patched in scratch: `x![l](…)` was an image, and `[Picture 1](http://example.invalid)` and `[Picture 1]: http://example.invalid` were a link and a definition; none forms after the fix.
  - **B2** (readings were placed unescaped): readings go through `escape_block` under renderer version 2, as SPEC-014 requires. `provenance.visual_answers` stays raw, ranges cover the escaped bytes and `reverify` escapes again ("Pictures", "Re-derivation"). AC-2 adds the JPEG with `<!-- x` and `# h` and a stub-answer module check.
  - **N1:** the opening of "Escaping" names who uses the module and where its rule is stated.
  - **N2:** AC-1 states the whole v2 line, measured, including `\</b>` and `\%\%x\%\%`.
  - **N3:** `Plan #` stays in AC-12, ungated, because the shared fix is part of this work (`## Plan \#`, measured).
  - **N4:** the twin keeps the `1` `.` ` x` paragraph and the `Plan #` heading byte for byte, and replaces the generated-item paragraphs' plain runs by letters.
  - **N5:** stand-ins are placed and dropped by position, so an author's U+FFFC stays text. A link reduced to its text contributes runs, not a stand-in.
  - **N6:** AC-12's parser has `inline_definitions: True`, so a definition shows as a token.

  Measured in scratch: all 28 strings in 7 simulated places give the twin's token types under the patched module. Status stays `draft` until one reading of what changed.
- Confirmation read 2026-11-24 by the same Verifier (Opus), of the changed lines only, against `docx_render.py`, `docx.py` and `markdown_escape.py` with SPEC-014's two shared rules applied in scratch. All 8 answers hold. Measured: `Plan #` gives `## Plan \#` and its heading text decodes to `Plan #`; `C#`, `a # b` and a mid-line `## y` are unchanged; the twelve generated-item paragraphs parse to no image, definition or extra link; a reading holding `<!-- x`, `# h` and `**End of picture 1**`, placed with `escape_block`, leaves every later block in place; AC-1's version-2 line is unchanged by the new rules. AC-2's and AC-12's new checks fail on the version-1 placement. No new finding. Status set to `ready`.
- [non-blocking] **For the owner.** A document past the table limit (1,000,000 slots) or the picture-reference limit (10,000) is refused whole, not partly converted. Both limits lie far above the measured realistic cases, a 63-column by 2,000-row table and a heavily illustrated manual. The second is an assumption, not measured on owner material. Recommendation: refuse for the first release, and revisit only if a real document hits a limit. Partial conversion would need a census count for what was left out.
- **Amended 2026-11-24 (pre-merge review)** by the Architect, after a two-reviewer review of the built code and the Orchestrator's decisions on its findings. Status set back to `draft` until one Verifier reading of what changed. The numbers were measured on invented packages, with the shape pass, the read-once callback and the link encoding prototyped in scratch.
  - **B1, table limits.**
    - Changed: spans 1–1,000 and row spans within the table; a one-pass shape with per-column counts; at most 1,000,000 slots per conversion, refused as `docx_xml_limit` check `table` at stage `render`; rendering stops when the body passes 16 MiB, with `markdown_limit` before `NATIVE_LAYER_RENDERED`.
    - Criterion: new AC-13, fixtures 1–5 and 8.
  - **B2, repeated pictures.**
    - Changed: each picture part is read once, keyed by its entry name; more than 10,000 picture references in body parts are refused at admission as `docx_xml_limit` check `pictures`; the 64-picture and 120-second budget is unchanged.
    - Criterion: AC-13, fixtures 6 and 7.
  - **B3, link targets.**
    - Changed: the four encoding steps under "Link targets" replace the old encoding of five characters, and the Inline rule refers to them.
    - Criterion: AC-12 gains hostile and valid targets in a paragraph and in a table cell.
    - Departure from the review: the review asked to percent-encode `&`, `%` and `=` always. That would break valid URLs: a query's `&` and `=`, and every `%20`. So `%` is encoded only when it starts no valid escape, `&` only before a character-reference shape, and `=` only in runs of two or more. Each was checked with markdown-it. The brackets of an IPv6 host stay.
  - **B4, `media_type`.**
    - Changed: its own vocabulary form, the pattern of `docx.py`'s check plus `other`; the content type is lower-cased before the check; the JSON carries the same value.
    - Criterion: AC-14.
  - **Non-blocking items, answered in the text.**
    - `picture_budget` listed and tested (AC-14), and the static vocabulary scan reads DOCX's names, a shared extension (AC-14).
    - A break in link text becomes a space of the source (AC-15).
    - Footnote labels can no longer collide (AC-15).
    - Lists and tables inside a definition (AC-15).
    - A textless item's nested list attaches to the previous item (AC-15).
    - `ol start`: mammoth writes none, so there is nothing to read; adjacent same-kind lists merging is part of the numbering limit.
    - The stub moves to `tests/`.
    - The body is assembled once (AC-15).
    - `pictures[].media_type` is sanitized (AC-14).
  - **The self-closing field was a bug, not only a wrong comment.** The review listed it as a wrong code comment. Measured, it is a defect: a self-closing `w:fldSimple` as its paragraph's last child removed the paragraph's end tag and failed the conversion with `docx_malformed` (check `reader`). The text now states the rule, and AC-15 tests it.
  - The renderer version stays 2, as the registration table explains.
- **The pre-merge amendment was read on 2026-11-24 by a Verifier,** once. It raised 2 blocking and 11 non-blocking findings. The Architect answered all 13 in the text on the same day. Status stays `draft` until the confirmation.
  - **B-a:** step 3 of "Link targets" now also covers `#X`, and markdown-it decodes `&#X7C;` too. AC-12 gains the hostile target `https://example.invalid/?a=1&#X41;b`, written `…?a=1%26#X41;b`. Checked with markdown-it.
  - **B-b:** a failed open or read is remembered by entry name, and later placements are dropped without reading. AC-13 gains fixture 9: the part's CRC is broken, and the run must be `done`, the part read once, within 5 s.
  - **N1:** "keeps its meaning in practice", with the `?a&b;c` → `?a%26b;c` exception stated. AC-12 gains the valid target `https://example.invalid/~user/a_b`, written `https://example.invalid/%7Euser/a%5Fb`.
  - **N2:** footnote numbering is stated as a worklist. Unreferenced notes are numbered in source order, each written when it is numbered. A note named only by such a definition takes the next number then. AC-15 gains the case.
  - **N3:** a definition whose first block is a list or a table is written as its label alone, an empty line and the indented block. Tested in AC-15.
  - **N4:** a textless item attaches to the nearest earlier item of its list that has a marker. If there is none, it is written at its own indentation. Tested in AC-15.
  - **N5:** row spans lose the 1,000 cap and are only clipped to the table. The column-span cap stays.
  - **N6:** AC-13 fixture 6 and AC-14 run 3 hold the text paragraph `Invented pictures`, so they end `done`.
  - **N7:** AC-13 fixture 5 is renamed "a wide merge covering later rows". Mammoth cannot produce a span past the last row, so a renderer module test exercises clipping.
  - **N8:** the `pictures` cap is checked after `CENSUS_COUNTED`. `XML_GUARDED` and `CENSUS_COUNTED` precede the refusal, and `FIELDS_UNWRAPPED` does not.
  - **N9:** `picture_budget` never ends a conversion, so it goes under `trace_only_reasons`, as `visual_unit_not_authorized` does by the contract round's ruling.
  - **N10:** the registration table states that saved output of earlier stage-A runs fails `--reverify` with `docx_note_invalid` (check `note`).
  - **N11:** AC-13 fixture 8's 1.5 GB bound is marked as an estimate, to be measured at acceptance.
- Confirmation read 2026-11-24 by the same Verifier (Opus), of the corrected lines only. Both blocking answers hold: step 3 covers `#X`, and `?a=1&#X41;b` encodes to `?a=1%26#X41;b`; a failed open or read is remembered by entry name, and AC-13 fixture 9 tests it. All 11 non-blocking answers hold, and the worklist examples in AC-15 follow the three numbered steps. The pre-merge amendment was corrected by 13 findings (2 blocking). One editorial fix is left for an in-place correction: the "Before the amendment…" sentence under **Labels** appears twice. Status set to `ready`.
- Amended 2026-11-24 by the Architect (Opus): the new "Language of the picture readings" under "Pictures", the `language=` argument in step 6 of "Pictures", AC-16 in the stage A2 list, and the new AC-16. A Verifier found on the real page model that a Russian DOCX with a wordless figure got an English reading (`PAGE_MODEL_STARTED … language=none`): the DOCX, PPTX and XLSX readers passed no `language`, although SPEC-013 asks every format other than PDF to compute the hint from its native layer. The rule is stated in the same words in SPEC-015, SPEC-016 and SPEC-019; only the text the hint reads differs by format; DOCX makes no `session.reuse` call, so only `read_visual` takes the code. The letter counts and hints in AC-16 were measured in scratch with the module's `language_hint` on the invented texts. Status set to `draft` until one Verifier reading of the new section, the edited call lines and AC-16.
- The language amendment was read on 2026-11-24 by a Verifier, once. It raised 1 blocking and 5 non-blocking findings, and the Architect (Opus) answered all 6 in the text on the same day, with the Verifier's measurements rerun in scratch on the built renderer.
  - **B1:** a table cell's paragraphs are joined by `<br>`, whose letters `b` and `r` took a Russian text with a 30-row table under the 90% share (517 Cyrillic, 60 Latin: no hint). "Which text" now reads `<br>` as a space and states that the other markers and escapes hold no letter; AC-16 gains fixture 5, that table.
  - **N1:** fixture 4 states its endnotes' text and position, drops the alt text (DOCX alt text is never eligible, so it tested nothing), and its counts are remeasured: 373 Cyrillic, and 296 Latin as written.
  - **N2:** the joins are stated: a blank line between parts, as PDF joins pages (a shared bullet in all three specifications).
  - **N3:** the code sent is `hint or session.roles.visual_language`, as SPEC-014 reads the setting.
  - **N4:** the fixture writer asserts each stated hint.
  - **N5:** "Scope of change" names `language.py` and the files this amendment touches.

  The shared bullets were changed in SPEC-016 and SPEC-019 in the same words. Status stays `draft` until the Verifier reads the corrected lines.
- Confirmation of the corrected lines of the language amendment, 2026-11-24, by the same Verifier (Opus), once. The blocking finding is answered: "Which text" reads a table cell's `<br>` as a space, and fixture 5 measures it (re-measured on a DOCX read by `native_layer`: 517 Cyrillic and 60 Latin letters as written, no hint; `ru` as read). Fixture 4 re-measured the same way: 373 Cyrillic and 296 Latin as written, no hint; `ru` as read. The 5 non-blocking answers hold, and the shared bullets are the same words in the three specifications. One note for the Implementer, needing no change of the rule: the native layer also writes `<br>` for a hard line break inside a cell's paragraph (`inline(…, "cell")`); it is read as a space too, like every `<br>` of a cell. The amendment was corrected by 6 findings (1 blocking). Status set to `ready`.
