---
id: SPEC-019
title: Read an XLSX workbook or a CSV file into Markdown tables addressed by row and column, with a stated rule for large sheets
roadmap: R-06
status: ready
created: 2026-11-23
updated: 2026-11-26
---

## What we build

An Excel workbook (`.xlsx`, and its macro-enabled and template forms) or a CSV file becomes one Markdown note. A workbook gives one part per sheet in workbook order. Each part holds:
- the sheet's cells as Markdown tables, headed by column letters, each row led by its row number;
- its charts' data, the text of its text boxes, and the page model's reading of its embedded pictures.

A CSV gives the same tables for its one table. Each cell shows a canonical value: dates and times as ISO dates and times, percentages with `%`, literal unit text such as a currency symbol kept, and numbers to Excel's 15 significant digits. Formulas are never evaluated and never shown. A sheet too large to send whole to the text model gets a shape line, a column profile and its first and last rows for the model, then every other row kept in the note but not sent, as the owner chose ([Q-026](../archive/OWNER.md), option C). What is left out is counted, and where a reader would miss it, disclosed.

The owner asked for this in [Q-025](../archive/OWNER.md) (task T-025). The choices of library, cell values, header and dialect, with their measurements and rejected options, are [DEC-020](../decisions/DEC-020-read-spreadsheets-as-addressed-tables-with-the-standard-library.md). The specification fits the converter contract of [SPEC-013](SPEC-013-one-registration-per-format.md). It reuses PPTX's guarded package and chart reading ([SPEC-016](SPEC-016-read-pptx-slides-from-their-xml.md)) by import, and the shared picture input of [SPEC-014](SPEC-014-standalone-pictures-and-scans.md). The code was read as of 2026-11-23: this repository's code, and the built PPTX converter with its committed fixes. The donor's `csv_table.py` was read as evidence about the donor only: it sniffs the delimiter with `csv.Sniffer`, takes the first row as the header, cuts longer rows and titles the note with the file name. None of that is kept.

**Amended 2026-11-24 (pre-merge review).** Two reviewers read the built converter before it was merged. Their findings change these rules, each marked "(amended 2026-11-24)" where it stands:
- a sheet's `state` is one of four values before it is used or written to the trace ("The workbook and the order of work");
- number-format codes have caps, past which a number is shown by `General`; a shown text has a length cap; no arithmetic failure ends a conversion ("Number formats");
- `General` writes a whole number of up to 15 digits with all its digits, as the owner chose (Q-034); other numbers keep the `General` rules ("`General`");
- a cell with an empty `v` is empty, `t="s"` included; an empty text is never passed through a text section; values shown as written lose their control characters; a cell's reference must name its own row ("Cells");
- a date-only format shows the next day only for a value within half a millisecond of midnight ("Dates and times");
- merged ranges that overlap are refused, a covered cell touches no counter but `merged_hidden_values`, and coverage is found per row in logarithmic time; hidden columns are one map of 16,384 flags ("Merged cells", "Not shown, counted");
- elements of the streamed parts and entries of the styles part are budgeted; `numFmt` is read only under `numFmts` ("Limits");
- a picture's native text is collected from at most 64 rows of its anchor ("Pictures");
- the CSV delimiter rule sets aside the comma when another candidate's fields hold decimal-comma numbers in at least half of its records, and breaks a full tie in favour of the semicolon; a UTF-32 byte-order mark is refused; `records=` counts records ("CSV");
- the trace values of `state` and `encoding` have their own vocabulary forms ("Trace").

New criteria AC-14 to AC-17 fail on the code as reviewed and pass once these rules are built. No note of either converter has been published yet, so the converter IDs stay `xlsx-ooxml/2` and `csv-rfc4180/1`.

### Two kinds, two stages

There are two kinds, `xlsx` and `csv`, with one shared renderer.

- **Stage A, now:** new files only, built on top of the PPTX converter with its committed fixes. That code holds SPEC-014's `visual_input.py` and PPTX's package and chart code, which XLSX imports. XLSX therefore merges after PPTX. It also takes PPTX's fix of the escaping in `chart_block` (see "Charts") before AC-1 and AC-2 are accepted. Stage A is accepted through the direct reader scenario below: AC-1 to AC-11, and AC-14 to AC-17 (amended 2026-11-24).
- **Stage B, after SPEC-013's slices** (and slice 5 if the host maintainer agrees): the two registrations, description through the `fragments` adapter, and watched-folder acceptance: AC-12 and AC-13.

**The stage A scenario** is one script for both kinds. Usage: `scenarios/read_host_sheet.py ABSOLUTE_PATH EXPECTED_SHA256 --kind xlsx|csv [--reverify SAVED_RESULT_JSON]`. `--kind` stands for the host's hint; the module never infers a kind from the file name.
- **Roles:** built with `ModelRoles.from_env()`, as the service builds them. With the page pair set, one visual session is opened per conversion. Unset, no session is opened, `visual_input` is not imported, and every qualifying picture is unread with `model_not_configured`. An invalid configuration gives `reason: invalid_model_config`.
- **stdout:** one JSON object with `operation_id`, `sha256`, `reader`, `outcome` (`done`, `unsupported` or `failed`), `reason`, `markdown`, the summary (`sheets` for XLSX, `table` for CSV), `spans`, `provenance` and `model`. `model` is the page model's name when at least one reading was accepted, otherwise null.
- **stderr** carries the trace. The exit code is 1 on any refusal or failure.
- **`--reverify`** takes a saved stdout object of an earlier run on the same path and digest. It re-derives the note from freshly verified bytes and that object's `provenance`, with no model call. It prints the same object, or `reason: xlsx_note_invalid` (`csv_note_invalid`).

### Registration (stage B), per SPEC-013

| Field | XLSX | CSV |
|---|---|---|
| `kind`, `hint` | `xlsx`, `xlsx` | `csv`, `csv` |
| host suffixes | `.xlsx`, `.xlsm`, `.xltx`, `.xltm`, and `.xls` so that an old binary workbook gets its own reason instead of `not_pdf` | `.csv`, `.tsv` |
| `signatures` | none (container format) | none |
| `inspect` | "XLSX admission" below | "CSV admission" below |
| `promote` | none | none |
| `lane` | `document` (50 MiB, hashed at submit) | `document` |
| `media_type` | by the main part's type: `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`, `application/vnd.ms-excel.sheet.macroEnabled.12`, `application/vnd.openxmlformats-officedocument.spreadsheetml.template`, `application/vnd.ms-excel.template.macroEnabled.12` | `text/csv` |
| `converter` | `xlsx-ooxml/2` (raised by the Q-027 amendment) | `csv-rfc4180/1` |
| `binding`, mismatch reason | `rederive`, `xlsx_note_invalid` | `rederive`, `csv_note_invalid` |
| `span_keys` | `sheet` (one-based sheet ordinal, on every span) | none |
| `adapter` | `fragments` | `fragments` |
| `describe_always`, `failure_names_model` | yes, no (as text) | yes, no |
| `egress_unit` | `sheet` | none |
| `unsupported` | the shared `unsupported_format` and `empty_source`, plus `xlsx_not_workbook`, `xlsx_encrypted`, `xlsx_legacy_binary`, `xlsx_binary_unsupported`, `xlsx_strict_unsupported` | the shared `unsupported_format` and `empty_source`, plus `csv_not_text`, `csv_encoding_unsupported` |
| `summary` | `sheets` | `table` |
| external binaries | none | none |

`unsupported_format` stays in both lists because SPEC-013 gives it to every kind; these converters never emit it. Every other reason is `failed`. Each kind writes its header in its own code, because `notes.render_note` writes `application/pdf` for every kind except text and is not edited.

### Source reading

The source is verified as `reader.py` does it and as PPTX's reader repeats it: an absolute path; a regular file, not a symlink; at most 50 MiB; SHA-256 equal to the expected digest; identity unchanged at the end. `reader.py`'s helpers (`SourceError`, `MAX_SOURCE_BYTES`, `_identity`, `_confirm_source`, `_regular_file`) are imported, and the open, read and confirm sequence is written again in the new reader file, as PPTX did. Nothing is written to disk.

## XLSX

### Admission and refusals

The checks run in this order on the verified bytes; the first that fails decides the reason. A refusal makes no model request and produces no note.

| # | Input | Outcome |
|---|---|---|
| 1 | Empty file | `empty_source` |
| 2 | A CFB container (`d0cf11e0a1b11ae1`) in which the UTF-16LE names `EncryptionInfo` and `EncryptedPackage` both occur: a password-protected workbook | `xlsx_encrypted` |
| 3 | Any other CFB container, for example a binary `.xls` | `xlsx_legacy_binary` |
| 4 | Neither CFB nor a ZIP local-file signature, for example HTML or SpreadsheetML 2003 saved as `.xls` | `xlsx_not_workbook` |
| 5 | A ZIP with no readable central directory, or duplicate member names (compared case-insensitively) | `xlsx_malformed` (`check=zip` or `duplicate`) |
| 6 | A ZIP member with the encryption flag set | `xlsx_encrypted` (`check=member`) |
| 7 | No `[Content_Types].xml`, or no package relationship whose `kind` is `officeDocument` | `xlsx_not_workbook` |
| 8 | That relationship's type, or the main part's root element, in the Strict namespaces (`http://purl.oclc.org/ooxml/…`), detected as PPTX's `inspect` detects it | `xlsx_strict_unsupported` |
| 9 | The main part's content type, taken from its `Override` or else the `Default` of its extension, is `application/vnd.ms-excel.sheet.binary.macroEnabled.main` (`.xlsb`) | `xlsx_binary_unsupported` |
| 10 | That content type is not one of the four accepted main types below. Examples: a DOCX, a PPTX, an add-in (`.xlam`) | `xlsx_not_workbook` |
| 11 | A workbook with no sheet, or whose sheets hold no cell value, chart, text box or picture | `empty_source` |
| 12 | Broken XML, an XML part that is not UTF-8, a document type declaration, an internal relationship target that is missing or outside the package, a cell reference outside `A1:XFD1048576`, rows or cells out of ascending order or a cell whose reference names another row than its row's (`check=order`), a shared-string index out of range, or two merged ranges of one sheet that share a cell (`check=merge`; amended 2026-11-24) | `xlsx_malformed`, with `check=` in the trace |
| 13 | Over a limit | `xlsx_limit`, with `limit_kind=` in the trace |
| 14 | A note over 16 MiB | `markdown_limit` (existing; the budgets below keep it out of reach) |

**Main types accepted:** the workbook, macro-enabled workbook, template and macro-enabled template (`…spreadsheetml.sheet.main+xml`, `application/vnd.ms-excel.sheet.macroEnabled.main+xml`, `…spreadsheetml.template.main+xml`, `application/vnd.ms-excel.template.macroEnabled.main+xml`). A macro part (`vbaProject.bin`) is never inflated and never run; its presence is counted as `macros: 1`. Excel 4.0 macro sheets and dialog sheets are never read (below).

### Package access: imported from PPTX, plus a streaming reader

**Imported as is from `converters/pptx_package.py`:** `classify_container`, `Package` and `PptxError`. `Package` gives the central-directory checks (at most 10,000 members, duplicate names, encrypted members), case-insensitive member lookup, relationship resolution, content types (Overrides and Defaults), `media_check` and `read_media` for pictures, and `xml(name)` for small parts: at most 8 MiB declared, at most 200:1 above 1 MiB, at most 128 MiB through `Package` in all, with PPTX's encoding and document-type refusals. XLSX uses `Package.xml` only for the content types, relationships, workbook, drawings, charts and chart sheets. A `PptxError` is translated at the call, keeping its `check` or `limit`:

| PPTX reason | XLSX reason |
|---|---|
| `pptx_malformed` | `xlsx_malformed` |
| `pptx_limit` | `xlsx_limit` |
| `pptx_encrypted` | `xlsx_encrypted` |
| `pptx_not_presentation` | `xlsx_not_workbook` |

Any other `PptxError` reason is a defect and gives `unexpected_error`.

**New, `converters/xlsx_package.py`: the streaming reader** for the parts that can be large: worksheets, the shared strings, the styles, and the comments and threaded-comments parts. It opens its own `zipfile.ZipFile` over the same verified bytes, after `Package` has checked the central directory. A part is fed to an expat parser in chunks of 64 KiB and is never held whole. Every chunk is checked as PPTX checks a whole part:
- the first chunk: no UTF-16 or UTF-32 byte-order mark, and an encoding declaration, if any, names UTF-8 (`check=encoding`);
- every chunk: no NUL byte (`check=encoding`);
- no `<!DOCTYPE` anywhere, searched with an overlap of 8 bytes across chunk boundaries (`check=doctype`). The parser's start-of-doctype handler also refuses, so no entity is ever declared or expanded;
- element depth at most 64 (`limit_kind=depth`); ill-formed XML gives `check=xml`.

### Limits (untrusted input)

**From the central directory, before anything is inflated:**
- the `Package` limits above; its total is reported as `limit_kind=xml_bytes`, as in PPTX;
- a worksheet part at most 256 MiB declared; the shared strings, styles, and each comments or threaded-comments part at most 64 MiB; each over 1 MiB at most 200 times its compressed size (`limit_kind=declared_size` or `ratio`);
- the sum of the declared sizes of every part that will be streamed, counted once per pass, at most 1 GiB (`limit_kind=stream_bytes`), checked before the first one is read. Each worksheet is streamed twice (below), so this allows 512 MiB of streamed parts.

**While reading:**
- every read stops at the declared size plus one byte;
- at most 1,000 sheets of any type (`limit_kind=sheets`);
- at most 5,000,000 cell elements in the workbook, counted in the first pass whether or not they hold a value (`limit_kind=cells`);
- at most 2,000,000 shared strings (`limit_kind=shared_strings`);
- at most 100,000 merged ranges and 100,000 hyperlinks in a sheet (`limit_kind=merges`, `limit_kind=hyperlinks`);
- at most 20,000 drawing objects (every anchor of every drawing, linked pictures and unread content included; `limit_kind=drawing_objects`), 10,000 numbered pictures (`limit_kind=pictures`) and 1,000 charts (`limit_kind=charts`) in the workbook, and PPTX's 2,000 values per chart, beyond which a chart is disclosed as not read;
- at most 16 group levels in a drawing (`limit_kind=depth`);
- (amended 2026-11-24) at most 30,000,000 elements in all the streamed parts of the workbook, each counted once at its start tag: every worksheet in its first pass, inside and outside `sheetData` alike (rows, cells and their children, `col`, `mergeCell`, unknown elements), the shared strings, the styles, and the comments and threaded-comments parts (`limit_kind=elements`). A worksheet's second pass reads the same elements again and is bounded by its first. A refusal comes before any worksheet's second pass. Without this budget, a part of small elements outside `sheetData` is bounded only by its bytes: measured, 10,000,000 elements outside `sheetData` (one sheet, 44 MB of file) took 7.6 s for both passes, and a 256 MiB part of 4-byte elements holds about 67,000,000. A real workbook at the cells limit, 5,000,000 cells with a formula and a value each in 500,000 rows, has about 15,500,000;
- (amended 2026-11-24) at most 4,096 `numFmt` entries under `styleSheet/numFmts` and 65,536 `xf` entries under `styleSheet/cellXfs` (`limit_kind=styles`). Microsoft's "Excel specifications and limits" (read 2026-11-24) gives 65,490 unique cell formats and between 200 and 250 number formats in a workbook, so both caps leave room above what Excel writes.

Media parts are checked only when a picture is about to be inflated (below). Members that are never read (macros, embedded objects, the parts of external links, connections, pivot caches, printer settings) are not inflated and not checked.

Measured for these numbers (DEC-020): a 50,001 × 10 sheet streamed in 0.67 s at 25 MiB; 5,000,000 cells in 5.0 s at 51 MiB; 2,000,000 short Python strings take 156 MiB.

### The workbook and the order of work

**Date system:** `workbookPr/@date1904` true (`xsd:boolean`: `1` or `true`) selects the 1904 system; otherwise 1900.

**Sheets** come in the order of the workbook's `sheets` list. Each is one part. Its type comes from its relationship's target content type:
- a **worksheet** is read as below;
- a **chart sheet** gives its drawing's chart;
- a **dialog sheet** or an Excel 4.0 **macro sheet** (`…macrosheet+xml`, `…intlmacrosheet+xml`) is never parsed. Its part holds its heading and the line `*Macro sheet — not read*` or `*Dialog sheet — not read*`, counted under `macro_sheets` or `dialog_sheets`.

`state="hidden"` and `state="veryHidden"` mark the sheet and are counted. Hidden sheets are read and eligible like the others, as PPTX's hidden slides are ([Q-021](../archive/OWNER.md)).

**The sheet's state (amended 2026-11-24).** The `state` attribute is mapped, as soon as it is read and before any other use, to one of four values: absent or exactly `visible` gives `visible`; exactly `hidden` gives `hidden`; exactly `veryHidden` gives `veryHidden`; any other text (another case, spaces, any other value) gives `other`. Only the mapped value is kept, written to the trace or used for a heading. An `other` sheet is read as a visible one: no mark, not counted under `hidden_sheets` or `very_hidden_sheets`. As built before this amendment the raw attribute was written into the trace, so `state="x y=1"` added a forged key `y=1` to `XLSX_SHEET_READ`.

**Workbook parts not read, counted:** defined names, Excel tables (`tables`; their cells are read as cells), pivot tables (`pivot_tables`; their output is in the cells, their caches are never read), external links (`external_links`, never fetched), data connections and query tables (`connections`, never run), and `macros`.

**Order of work.** A worksheet part puts `mergeCells`, `hyperlinks`, `dataValidations`, `conditionalFormatting`, `headerFooter` and `drawing` after `sheetData` (ECMA-376 `CT_Worksheet`), and a table header needs every shown column before its first row. So the reader works in these steps, and each step's memory is bounded as stated:
1. **Structure:** the workbook, its relationships, the styles (streamed: only the `numFmt` children of `styleSheet/numFmts` and the `numFmtId` of each `xf` child of `styleSheet/cellXfs` are kept; a `numFmt` anywhere else, such as inside `dxfs/dxf` for conditional formats, is ignored; amended 2026-11-24), and the shared strings (streamed into memory, each cut as "Text limit" says, at most 2,000,000 entries from at most 64 MiB). Each drawing part is parsed once, through `Package.xml`, to record its charts' targets, its pictures' anchors and media targets, and its counts; each chart part is parsed once to record its fill references and to apply the chart pre-check ("Charts"). No text of a drawing or chart is kept.
2. **First pass over each worksheet:** count its cell elements and all its elements; record its shown columns (a set of at most 16,384 column numbers), its merged ranges, hyperlinks, hidden rows, its hidden columns as one map of 16,384 flags (each `col` element sets its range in the map as it is read; no list of entries is kept), and the counts of the elements after `sheetData`. Nothing of the cells' text is kept. At the end of the pass the merged ranges are checked for overlap ("Merged cells"). (Amended 2026-11-24.)
3. **Second pass over each worksheet:** render its rows, compute its profile, keep the cells that chart fills and picture anchors reference (at most 2,000 per chart and 2,000 characters per picture), and decide its form from its **cells part** alone ("Large sheets"). Memory holds at most the sheet's full-form text (250,000 bytes), its first 50 and last 5 rows, its profile counters, and kept candidates up to 11 MiB for the whole workbook; candidates past that are counted, not kept.
4. **Assembly**, after every sheet is read:
   1. each drawing part is parsed again, one at a time, and its blocks are rendered: chart blocks (each chart part parsed again and filled), text boxes and alt-text lines. They are placed in note order against the drawing budget ("Large sheets"). `Package`'s 128 MiB covers both reads of drawings and charts;
   2. N, P and the kept budget K are computed, and kept units are placed;
   3. pictures are read;
   4. the note is written.

Each sheet's cell elements are counted once, against `limit_kind=cells`, in the first pass, so a refusal comes before any rendering.

### Cells

**Shared strings.** An item's text is its direct `t` element plus the `t` of each run `r`, concatenated. Phonetic runs (`rPh`) are left out. Formatting is dropped.

**Rows and cells** are streamed in document order. A `row` without `r` follows the previous row; a `c` without `r` follows the previous cell in its row. A row or cell not strictly after its predecessor is `xlsx_malformed` with `check=order`. A reference outside `A1:XFD1048576` is `check=cell_ref`. The sheet's `dimension` is never used.

**A cell's row (amended 2026-11-24).** A cell's `r`, when present, must name the row it stands in: the row's `r`, or for a row without `r` the number that row follows. `<row r="2"><c r="A5">` is `xlsx_malformed` with `check=order`, in the first pass. As built before this amendment only the column of a cell's `r` was read, so that cell was shown in row 2.

**A cell's value** by its type `t`:

| `t` | Shown |
|---|---|
| `s` | the shared string with that index (`check=shared_string` if out of range) |
| `inlineStr` | the text of its `is`, as for a shared string |
| `str` | the `v` text (a formula's string result) |
| `b` | `TRUE` for `1`, `FALSE` for `0` |
| `e` | the `v` text as stored, for example `#DIV/0!` or `#N/A` |
| `d` | the `v` text as stored (an ISO 8601 date written by the producer) |
| `n` or absent | the number, by its number format (below) |

- **Text limit.** Every single source text is cut to its first 32,767 characters (Excel's own limit for a cell) as it is read and before anything else is done with it: each shared string, inline string, `str`, `d` and `e` value, CSV field, text-box body and alt text. Streaming stops appending to a text at that length, so no longer text is ever held. A cut text gets ` …` at its end where it is shown, and is counted under `texts_cut`. (Amended 2026-11-24.) The same cap holds for a cell's display through its number format: the text a format produces, for a number or through a text section, is at most 32,767 characters; a longer display is built only up to that length, gets ` …` and is counted under `texts_cut`, once per cell. Without it, a text section of 255 `@` on one inline string of 32,767 characters produced an 8,357,012-byte note from one cell (measured). Sheet names (200 characters), hyperlink targets (2,000) and chart text (the chart pre-check) have their own, lower limits. So the shared escaping never receives more than 32,767 characters at a time, outside the 50,000 characters of one chart: with the current `markdown_escape.py` (measured by the Verifier: 10,000,000 characters escaped in 1.3 s at 855 MiB, about 90 bytes a character), that is at most about 4.5 MB at a time. AC-8's memory criterion is re-measured once the module's memory-efficient version lands; it does not depend on it.
- **Strings** (`s`, `inlineStr`, `str`): each `_xHHHH_` escape (four hexadecimal digits, either case) becomes that character, so `_x005F_x0041_` gives the literal `_x0041_`. Then C0 and C1 control characters other than tab, LF and CR, and any lone surrogate, are removed and counted under `controls_removed`.
- **A formula** (`f`) is never evaluated and its text is never shown. A formula cell shows its cached `v` by its type. Formula cells are counted under `formulas`. One without a cached value shows nothing and is counted under `formulas_without_value`.
- **A `v` that does not fit its type** is shown as written and counted under `values_invalid`. A number fits when it matches xsd:double's lexical form in ASCII, `[+-]?([0-9]+(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?`, and its magnitude lies within IEEE double range (at most about `1.8E308`, zero included); a boolean fits when it is `0` or `1`. Underscores, spaces, other digits, `INF` and `NaN` do not fit.
- **A cell with the attribute `vm`** (a picture placed in a cell, or a linked data type) shows its cached value, which is often `#VALUE!`. It is counted under `rich_values`; such a picture is not read in this release.
- **A cell with no value** (no `v`, no `is`) is empty, whatever its style.
- **(Amended 2026-11-24) An empty `v` is no value.** A `v` that is empty or holds only white space (U+0009, U+000A, U+000D, U+0020), in a cell with no `is`, makes the cell empty for every `t`. For `t="s"` no shared-string index is looked up, so `<c t="s"/>`, `<c t="s"><v></v></c>` and `<c t="s"><v> </v></c>` are empty cells and never `check=shared_string`. As built before this amendment, `<c t="s"/>` refused the whole workbook.
- **(Amended 2026-11-24) An empty text is an empty cell.** A string (`s`, `inlineStr`, `str`) that is empty after the clean-up above is an empty cell. A text section of its format is not applied to it: `"Code: "@` on an empty shared string shows nothing, as on a cell with no value. So whether a cell shows something never depends on its format's text section, and a column marked shown by the first pass is the only one a text can appear in. As built before this amendment, `Code:` appeared in that cell when another cell showed its column, and the cell was dropped otherwise.
- **(Amended 2026-11-24) Values shown as written are cleaned like strings.** An `e` value, a `d` value, and any `v` shown as written because it does not fit its type (`values_invalid`) take the same steps as strings: each `_xHHHH_` escape is decoded, then C0 and C1 control characters other than tab, LF and CR, and lone surrogates, are removed and counted under `controls_removed`. As built before this amendment, `#N/A` followed by U+0085 reached the note raw, and U+0085 ends a line for many readers.

**Canonical number.** The `v` text is read as an exact decimal and rounded to 15 significant digits, half away from zero (Excel keeps 15). This 15-digit value is what every display below starts from. Written out as the **canonical form**, it is used only where the exact value is kept: the profile's ranges and the values filled into chart caches ("Where the exact value stays"). The canonical form drops trailing zeros and a trailing point, and writes `-0` as `0`. The canonical form is plain notation when its magnitude is from `1E-9` up to, but not including, `1E15`, or zero; otherwise in scientific notation `ME±N`, the mantissa with one digit before its point and its trailing zeros dropped (`1.5E+20`, `2E-12`). The range is judged after rounding, so `999999999999999.9` gives `1E+15`.

**Number formats.** The cell's style index `s` (default 0) selects an `xf` of `cellXfs`, and its `numFmtId` selects the code. A `numFmt` under `styleSheet/numFmts` overrides a built-in of the same id; a `numFmt` elsewhere (inside `dxfs`) is never read (amended 2026-11-24: as built before, a conditional format's `numFmt` of the same id replaced the cell's code, so `0.5` showed `50.00%`). An unknown style index or format id gives `General`.

**Caps on a code (amended 2026-11-24).** A code is applied only within these caps; past any of them, every number under it is shown by the `General` rule and counted under `formats_unsupported`, and a text cell under it shows its text as it is:
- the code is at most 255 characters, as read from `formatCode` after XML decoding (255 is the limit the reviewers gave for Excel's custom-format dialog; it was not checked in Excel for this amendment, and ECMA-376 sets none). A longer code is not parsed and not kept;
- in each section, at most 32 digit placeholders: every `0`, `#` and `?` before or after the decimal point, the `0`s of an exponent, and in a date or time code the `0`s after `s.`. Excel's Format Cells dialog offers at most 30 decimal places;
- in each section, at most 4 `%` signs (each multiplies by 100);
- at most 4 sections, as now: a fifth section and later ones are ignored.

So a number's display is at most about 1,000 characters (309 integer digits of the largest double, 8 more from four `%`, their U+202F groups, 32 decimals and at most 255 characters of literals), and no exact-decimal step needs more than a few hundred digits. **Displaying a number never fails the conversion:** should any step of a display still raise an arithmetic error, the cell is shown by the `General` rule and counted under `formats_unsupported`. As built before this amendment, a code of 70,000 decimal places on `1E300` raised `decimal.InvalidOperation` and gave `unexpected_error` for the whole workbook (measured).

**Parsed codes are kept per conversion (amended 2026-11-24).** A code is parsed at most once per conversion, on the first cell that uses it, and the parsed codes are dropped with the workbook. With the styles caps (4,096 `numFmt`, 255 characters each), this holds at most about one million tokens. As built before this amendment, parsed codes were kept in a module-level table that grew across conversions without bound.

**Measured cost of a display:** about 0.5 µs a cell under `General`, 6 to 9 µs under `#,##0.00`, and 14 to 45 µs under a code at every cap, the larger figures for values near the double range's edge. End to end, 1,000,000 cells convert in 12.0 s under `#,##0.00` and in 31.6 to 35.1 s under a code at every cap, at most 340 MiB; 5,000,000 cells under `General` in 18.1 s at 233 MiB.

The code's **first section** is the text before the first `;` that is outside quotes, brackets and backslash escapes. Its **tokens** are found after removing quoted text, backslash-escaped characters, `_x` and `*x` pairs, and every bracket group except the elapsed tokens `[h]`, `[hh]`, `[m]`, `[mm]`, `[s]` and `[ss]`; letters are compared case-insensitively. A token is a maximal run of one of the letters `y`, `m`, `d`, `h`, `s`; an elapsed token; or `AM/PM` or `A/P`.
- An `m` run is **minutes** when the nearest `y`, `m`, `d`, `h` or `s` run before it is an `h` run, or the nearest after it is an `s` run; otherwise it is the **month**.
- **Elapsed** when an elapsed token is present.
- **Date** when a `y` or `d` run or a month `m` is present; **time** when an `h` or `s` run, a minutes `m` or `AM/PM`/`A/P` is present.
- Otherwise **percent** when `%` is present (outside quotes and escapes), and otherwise **number** (`General`, `@` and every other code).

So `dd.mm.yyyy hh:mm` is date and time, `h:mm` and `mm:ss` and `ss.000` and `[$-F400]h:mm:ss AM/PM` are time, `mmm yyyy` is date, and `[h]:mm:ss` is elapsed.

**Built-in ids** (ECMA-376 Part 1, §18.8.30): 14–17 date; 18–21 time; 22 date and time; 45 and 47 time; 46 elapsed; 9 and 10 percent; and of the East Asian ids, which §18.8.30 defines per locale (zh-tw, zh-cn, ja-jp, ko-kr) while the file does not say which locale wrote it: 27–31, 36, 50, 51, 54, 57 and 58 are date in all four, and 32 and 33 time in all four. 34, 35, 55 and 56 are time in zh-tw and zh-cn but date in ja-jp and ko-kr, and 52 and 53 are time in zh-tw only. These six are not guessed: a value under one of them is shown by the `General` rule and counted under `formats_ambiguous`. The other built-in ids are numbers, displayed by their §18.8.30 codes: 1 `0`, 2 `0.00`, 3 `#,##0`, 4 `#,##0.00`, 9 `0%`, 10 `0.00%`, 11 `0.00E+00`, 37 `#,##0 ;(#,##0)`, 38 `#,##0 ;[Red](#,##0)`, 39 `#,##0.00;(#,##0.00)`, 40 `#,##0.00;[Red](#,##0.00)`, 48 `##0.0E+0`, 49 `@`. Ids 12 and 13 are fractions ("Not supported" below). Ids 5–8 and 41–44 carry the viewer's currency, which the file does not record. They are displayed by their §18.8.30 sections with only the currency symbol removed: 5 `#,##0_);(#,##0)`, 6 `#,##0_);[Red](#,##0)`, 7 `#,##0.00_);(#,##0.00)`, 8 `#,##0.00_);[Red](#,##0.00)`, 41 and 42 `_(* #,##0_);_(* (#,##0);_(* "-"_);_(@_)`, 43 and 44 `_(* #,##0.00_);_(* (#,##0.00);_(* "-"??_);_(@_)`. Negative values keep their parentheses and the accounting zero its `-`. Id 0 and unknown ids are `General`.

**Amended after the owner's choice Q-027, 2026-11-23.** A number is shown as Excel displays it through its number format, not at full stored precision ([Q-027](../archive/OWNER.md), translated: "Yes, as displayed"). The rules below replace the earlier rule that showed the canonical number with only the format's dates, percent and literal text applied.

**Separators are fixed, not taken from a locale.** In a format code, `.` and `,` stand for the viewer's decimal and grouping separators, which the file does not record: the same cell shows `1,234.50` in one locale and `1 234,50` in another. The note always writes `.` as the decimal point and U+202F (narrow no-break space) as the thousands separator. That is the grouping of ISO 80000-1, which readers in either convention read without mistaking a group for a decimal part, and which never breaks a number across lines. The `,` of a format code is never written as a comma.

**Rounding.** A value is first taken to its 15-digit value (above), then rounded to the number of decimals the format shows, half away from zero, on that decimal value, never on a binary float. So `2.675` under `0.00` shows `2.68`, as Excel shows it.

**Sections.** A code has up to four sections separated by `;` outside quotes, brackets and escapes: positive, negative, zero and text.
- With one section, it serves every number; a negative value gets `-` before the whole result, prefix literals included (`"$"#,##0.00` on `-1234.5` shows `-$1 234.50`).
- With two, the second serves negative values, shown as their absolute value with no sign of their own; its literals, parentheses and `-` included, are written as given (`0;(0)` on `-5` shows `(5)`). Zero uses the first.
- With three, the third serves zero (`0;-0;"–"` on `0` shows `–`).
- The fourth serves text cells: its `@` is replaced by the text and its literals are kept. A code whose only section holds `@` (`"Code: "@`) serves text cells the same way, as Excel does. Otherwise text shows as it is.
- An empty section shows nothing for its values: `;;;` hides every value, and such a cell is empty in the note.
- **`values_hidden`** counts the cells whose non-zero value is shown without any of its digits: under an empty section, or under a section with neither a digit placeholder nor `General` (`Yes` for `3`). A zero shown as a word, a dash or nothing (`No`, `"zero"`, the accounting `-`) is not counted: it hides nothing a reader would miss. This is the counter's only definition.
- The sign is judged on the 15-digit value, before rounding, as Excel does: a negative value whose displayed digits are all zero keeps its minus (`-0.001` under `0.00` shows `-0.00`, `-0.4` under `0` shows `-0`).

**A number section**, read left to right after removing colour brackets (`[Red]`, `[Color10]`), `[$-LCID]` brackets and `*x` fills:
- **`General` in a section.** The keyword `General` (any case) in a section is replaced by the `General` rule's text for the value (its absolute value in a negative section), and the section's literals stay around it: `[Blue]General` on `5` shows `5`, `General" kg"` shows `5 kg`, `General;-General` on `-5` shows `-5`.
- **Digit placeholders** are `0` (a digit, zero-padded), `#` (a digit, not padded) and `?` (a digit, padded with a space). Those before the decimal point are the integer placeholders, those after it the decimals. The value is rounded to as many decimals as there are decimal placeholders. Among the decimals, a trailing zero under `#` is dropped and one under `?` becomes a space, back to the last `0` placeholder, as Excel shows them. The decimal point is written whenever the section has one, so `#.##` on `5` shows `5.`, as in Excel.
- The integer digits fill the integer placeholders from the right. Any further digits go before the leftmost one. Literals between placeholders stay in place, so `000-0000` on `5551234` shows `555-1234`.
- **Grouping:** a `,` between integer placeholders groups the integer part in threes with U+202F.
- **Scaling:** the value is divided by 1,000 for each `,` directly after the last digit placeholder of the number, integer or decimal, and for each `,` directly before the decimal point. So `#,##0,` on `1234567` shows `1 235`, `0.0,,"M"` shows `1.2M`, `#,##0.0,," M"` shows `1.2 M`, `#,##0,.00` shows `1 234.57`, and `0,.0` on `12345` shows `12.3`. A `,` in any other position is ignored, counted nowhere, as Excel ignores it.
- **Percent:** each `%` multiplies the value by 100 before rounding and is written where it stands.
- **Scientific:** `E+`, `E-`, `e+` or `e-` after placeholders gives a mantissa with the integer placeholders' digit count and the decimals' rounding, and an exponent with at least as many digits as the `0`s after the sign. `E+` writes the sign of a positive exponent and `E-` only a negative one: `0.00E+00` on `12345` shows `1.23E+04`. When the integer part has more than one placeholder and begins with `#` (built-in 48, `##0.0E+0`), the exponent is a multiple of the integer placeholders' count, as Excel's engineering display: `12345` shows `12.3E+3`. In every scientific format, custom or built-in, a mantissa that rounding takes to the next power of the base (10, or 10 to the engineering step) is carried into the exponent: `0.00E+00` on `9.999` shows `1.00E+01`, and `##0.0E+0` on `999999` shows `1.0E+6`.
- **Literal text:** quoted strings, backslash-escaped characters, the SYM of `[$SYM-…]` or `[$SYM]`, the bare characters `$ - + / ( ) : ! ^ & ' ~ { } < > =`, spaces, and the currency signs `€ £ ¥ ₽ ₸ ₴ ₹ ₩ ₺ ¢`, written where they stand. Any other bare character, letters included, is also written where it stands, so nothing in a code is silently dropped except colours, `[$-LCID]`, `*x` fills and the ignored commas. `_x` writes one space. The result is trimmed of ASCII spaces at both ends. A section with neither a digit placeholder nor `General` shows only its literals, as Excel does (`"Yes";"Yes";"No"` shows `Yes` for a positive value and `No` for zero); see `values_hidden` under "Sections".
- **Not supported, shown by the `General` rule and counted under `formats_unsupported`:** a section with a condition (`[>100]`), and a fraction (`?/?`, `# ??/??`, `0/8`). A `@` section used for a number shows the number by the `General` rule.

**`General`**, and every number with no format (a whole number below `1E15` is written in full; see the last item):
- When the 15-digit value is 0, or its magnitude is at least `1E-4` and below `1E11`, it is shown in plain notation, rounded half away from zero to the most decimals that keep the text, sign and point included, within 11 characters, with trailing zeros and a trailing point dropped, **if** that text fits 11 characters at 0 decimals.
- Otherwise, as Excel switches when the plain form does not fit, including a negative value from `-1E10` that is not whole (`-12345678901.5` shows `-1.2346E+10`) and a value that rounds up to `1E11` (`99999999999.5` shows `1E+11`), it is shown in scientific notation `d.dddddE+NN`, with the mantissa rounded to the most decimals that keep the whole, sign included, within 11 characters, trailing zeros dropped, and an exponent of at least two digits; a mantissa that rounds to 10 becomes 1 with the exponent raised by one. So `123456789012345678` shows `1.23457E+17`, `1E-12` shows `1E-12`, and `0.00001234` shows `1.234E-05`.
- This is Excel's display in a column of standard width. Excel narrows it further in narrower columns, which the note does not follow.
- **(Amended 2026-11-24, the owner's choice [Q-034](../archive/OWNER.md), «Все цифры»: all digits) Whole numbers keep all their digits.** When the 15-digit value is a whole number of magnitude below `1E15`, `General` writes all its digits in plain notation: `-` before it when negative, no grouping, no point. Wholeness is judged on the 15-digit value, not on how `v` is written, so `1.23456789012E+11` and `123456789012.0` are whole, and `123456789012345.6` rounds to the whole `123456789012346`. A number that is not whole after the 15-digit rounding, and any value of magnitude at least `1E15`, keeps the two rules above. This holds wherever the `General` rule applies: the keyword `General` in a section (`[Blue]General`, `General" kg"`), a cell with no format, and every fallback this specification sends to the `General` rule (unsupported, ambiguous and over-cap codes, dates out of range). It departs from Excel's screen, which switches to scientific notation at 12 digits (Microsoft, "Available number formats in Excel", read 2026-11-24), because a 12-digit identifier stored as a number (a tax or personal number, an account) read as `1.23457E+11` can no longer be found. Examples:

  | `v` | Shown |
  |---|---|
  | `123456789012`, `987654321098`, `100000000001` | as written |
  | `-123456789012` | `-123456789012` |
  | `-12345678901` | `-12345678901` |
  | `999999999999999` | `999999999999999` |
  | `1.23456789012E+11`, `123456789012.0` | `123456789012` |
  | `123456789012345.6` | `123456789012346` |
  | `123456789012.5` | `1.23457E+11` (not whole) |
  | `-12345678901.5` | `-1.2346E+10` (not whole) |
  | `1E15`, `999999999999999.9` | `1E+15` |
  | `1234567890123456` | `1.23457E+15` |

  As built before this amendment, a whole number was written in full only when its `v` was a string of at most 15 ASCII digits without a sign, point or exponent (a fast path), so `-123456789012`, `-12345678901`, `1.23456789012E+11` and `123456789012345.6` were shown in scientific notation. The fast path is replaced by this rule. **On negatives,** the SheetJS format emulator (`general_fmt`, read 2026-11-24) gives a negative number 12 characters, its sign not counted, and cuts rather than rounds: it shows `-12345678901` as `-12345678901`, as this rule does, but `-12345678901.5` as `-12345678901`, where this specification counts the sign within 11 characters and shows `-1.2346E+10`. Excel itself was not run.

**Dates and times follow their format's units, in ISO order.** The recommendation was ISO, and it is kept. Built-in id 14 is drawn from the viewer's locale (`1/2/2025` in one, `02.01.2025` in another), and day-first and month-first codes are easily misread. So every date is written `YYYY-MM-DD`, whatever the order of its code. What the display does follow is the format's units:

| Format shows | Shown |
|---|---|
| a date (any of `y`, `d`, month `m`) | `YYYY-MM-DD` |
| hours and minutes, no seconds | `HH:MM` (24-hour; `AM/PM` and `A/P` give the same 24-hour time) |
| seconds (with or without hours) | `HH:MM:SS`, or `MM:SS` when there is no hour unit, then `.` and as many fraction digits as the `0`s after `s.` |
| date and time | the date, a space, and the time as above |
| elapsed `[h]`, `[m]` or `[s]` | the total of that unit from the whole value (`H`, `M` or `S`), then the smaller units the format shows (`36:00:00` for `[h]:mm:ss` on 1.5) |

The time is rounded half up to the second, or to the fraction digits when the format shows them; units the format does not show are then dropped by truncation, as Excel does: `h:mm` on 13:45:59 shows `13:45`.

**Dates and times** are computed from the exact decimal `v`, not from the canonical number. The integer part is the day, the fraction the time. The time is the fraction × 86,400 seconds, rounded as the table above says; a rounding that reaches 86,400 carries to the next day. **(Amended 2026-11-24) A date-only format does not round the time.** Under a format that shows a date and no time unit, the day is the integer part of the value after the value is rounded half up to the millisecond (the fraction × 86,400,000): a value within half a millisecond of midnight, as a binary float error leaves one, gives the next day, and any earlier time stays on its own day. So under `yyyy-mm-dd`, `45658.999999` (23:59:59.914) shows `2025-01-01` and `45658.9999999999` shows `2025-01-02`; under `yyyy-mm-dd hh:mm`, `45658.999999` shows `2025-01-02 00:00` by the rounding to the second. As built before this amendment, `45658.999999` under `yyyy-mm-dd` showed `2025-01-02`. The rule follows the SheetJS format emulator (`parse_date_code` and the time rounding of `eval_fmt`, read 2026-11-24), which rounds no time for a format without a time unit and carries only a remainder above 0.9999 of a second; this specification's guard is half a millisecond. Excel itself was not run. In the 1900 system day 1 is 1900-01-01, day 60 is written `1900-02-29` (the day Excel keeps for compatibility), and day 61 and later count from 1899-12-30. In the 1904 system day 0 is 1904-01-01. Under a date or date-and-time format, a value with a day below 1 (1900) or below 0 (1904), a negative value, or a value after 9999-12-31 is shown by the `General` rule and counted under `dates_out_of_range`. Under a time or elapsed format, any non-negative value shows its time (time: of the fraction; elapsed: of the whole value); a negative value is shown by the `General` rule and counted the same way. A date-formatted cell that holds text shows the text.

**Where the exact value stays.** The table shows the display. The exact value, in canonical form, stays in two places only: the column profile's number ranges (`min … max`, computed on the 15-digit values) and chart tables, both from the cache and from cells filled into it. No header key or machine index holds cell values. Both are functions of the bytes alone, so re-derivation reproduces them like the rest of the note: a change of display rule changes the converter ID (`xlsx-ooxml/2` with this amendment), and an earlier note then fails re-derivation with `xlsx_note_invalid` until `again`.

**Merged cells.** A merged range shows its top-left value; the cells it covers are empty. A covered cell that holds a value is not shown, does not enter the profile or `cells`, and is counted under `merged_hidden_values`. Ranges are counted under `merged_ranges`.

**(Amended 2026-11-24) Overlaps, counters and cost.**
- **Overlaps are refused.** At the end of a worksheet's first pass, its merged ranges are checked: two ranges that share at least one cell give `xlsx_malformed` with `check=merge`, before the second pass of any sheet. Excel treats overlapping merges as damage and offers to repair the file; this specification refuses it, as it refuses rows out of order. The check costs O(m log m) for m ranges: for example, the ranges sorted by first row and swept, each one compared with its neighbours by first column among the ranges open at its first row.
- **Coverage per row.** In the second pass, the ranges that cover a row are kept ordered by first column, which is a strict order once overlaps are refused; a range enters that set at the first row element read at or after its first row (a range whose first row has no row element still covers the rows read after it) and leaves it after its last row. A cell's covering range is found by binary search on its column. So a row costs work for the ranges that start or end at it, and a cell costs O(log m), however many ranges are open. As built before this amendment, every cell was compared with every open range and every row rebuilt the open set: 4,000 one-column ranges over every row and 61 rows of 4,000 cells took 8.9 s (measured), 2,000 and 100 rows took 4.0 s, and the growth is quadratic in the open ranges.
- **A covered cell touches one counter at most.** Whether a covered cell holds a value is decided by the first pass's rule ("Shown rows and columns"). A covered cell that holds a value is counted under `merged_hidden_values` and under no other counter; a covered cell without a value, a covered formula with no cached value included, touches no counter at all. Neither adds to `formulas`, `formulas_without_value`, `values_invalid`, `controls_removed`, `texts_cut`, `rich_values`, `dates_out_of_range`, `formats_ambiguous`, `formats_unsupported` or `values_hidden`, and its value is not built. As built before this amendment, a covered formula with an invalid value and a covered string with a control character added 1 each to `formulas`, `values_invalid` and `controls_removed`.

**Hyperlinks.** A cell in the `ref` of a hyperlink (its top-left cell for a range) whose relationship target is external and starts with `http:`, `https:` or `mailto:` is shown as `[text](target)`, unless the target is longer than 2,000 characters or holds a control character, a line break or white space other than the space; then, and for any other target (an internal `location`, `file:`), the text alone is shown. In the target, every byte of its UTF-8 form outside printable ASCII, and space, `<`, `>`, `(`, `)`, `|`, `\` and `` ` ``, are percent-encoded. Links are counted under `hyperlinks` and never followed; those shown as text alone because of their target under `links_dropped`.

**Not shown, counted:** comments (`comments`) and threaded comments (`threaded_comments`), counted from their parts by streaming, as DOCX counts Word comments ([Q-022](../archive/OWNER.md)); no author name is stored. Data validations (`data_validations`) and conditional formats (`conditional_formats`) are counted from the sheet. Sheets whose `headerFooter` holds text are counted under `header_footer`, and that text is not shown. Hidden rows and columns are shown, and those that hold values are counted under `hidden_rows` and `hidden_columns`. (Amended 2026-11-24.) A column is hidden when any `col` element with `hidden` `1` or `true` covers it; the flags are folded into one map of 16,384 entries while the `col` elements are read, so memory is constant and `hidden_columns` is one look-up per shown column. Every `col` element counts against `limit_kind=elements`. As built before this amendment, the entries were kept in a list and each shown column was compared with all of them: 20,000 entries for column `XFD` and one row of 16,384 values took 6.0 s (measured), growing linearly with the entries. Form controls and embedded objects (`controls`, `oleObjects`) are counted under `objects` and never opened.

### Drawings: charts, text boxes and pictures

A worksheet's or chart sheet's `drawing` relationship names a drawing part, read through `Package.xml`. Its anchors (`twoCellAnchor`, `oneCellAnchor`, `absoluteAnchor`) are taken in document order, groups depth-first to 16 levels. After the sheet's cells, each object gives a block in that order:
- **a chart frame** (`a:graphicData` with the chart URI): see "Charts".
- **a `cx` chart** (the chartex namespace), directly or in an `mc:AlternateContent` choice: `*Chart (sheet K) — not read*`, counted under `charts_unread`. Any other `mc:AlternateContent` gives `*Content (sheet K) — not read*`, counted under `other_unread`; its fallback is never read.
- **a shape with text** (`xdr:sp` with a non-empty `xdr:txBody`): the label line `**Text box**`, then its non-empty paragraphs, read with PPTX's imported `paragraphs`, written as block text ("Text outside tables"). Counted under `text_boxes`.
- **a shape without text or a connector**: counted under `drawn_unread`.
- **any other graphic frame**: counted under `other_unread`.
- **a picture** (`xdr:pic`): see "Pictures".

### Charts

A chart part is read by PPTX's `chart_block(root, number)`, imported, numbered across the workbook. It renders a label line `**Chart N** · <plot types>`, title lines and a table, with PPTX's rules: cached values as written, multi-level categories forward-filled, `formatCode` not applied, at most 2,000 values.

**Chart values stay as the cache stores them** (amended after Q-027). They are not displayed through the series' number format: `chart_block` is shared with PPTX, a cache holds the exact value, and a chart's table is its data rather than its picture. So a percentage series shows `0.688188223748111` there while the cell shows `68.8%`. Formatting chart values is a change of the shared `chart_block` for both formats; it is an open question, not part of this specification.

**Chart type names** (amended after Q-027; the fix lives in the shared `chart_block` and changes PPTX notes too). A `c:barChart` or `c:bar3DChart` is named by its `c:barDir`: `col` (the schema's default, also when the element is absent) gives `column` or `column3D`, and `bar` gives `bar` or `bar3D`. As read in the PPTX converter before this amendment, every bar chart was labelled `bar`, so a column chart read as "bar". The other plot names are unchanged. PPTX's expected notes with a column chart change with it; the PPTX Implementer applies the fix and its own criteria are re-run. `None` gives `*Chart (sheet K) — not read*`, counted under `charts_unread`.

**Escaping is `chart_block`'s.** As read in the PPTX converter before its escaping change, `chart_block` escaped only `\` and `|` in its table and wrote title lines raw, so a title `<!--` or ```` ``` ```` would swallow or fence the rest of the note. PPTX's amended rule (SPEC-016, "Escaping (amended 2026-11-23)") has `chart_block` escape all chart text with the shared `markdown_escape.py`. SPEC-019 relies on that fixed `chart_block` and adds no escaping of its own to its output, so nothing is escaped twice. Its own guards: **before** `chart_block` is called, a chart whose texts (every `c:v`, `c:f`-filled value and title or axis-title run text) hold one over 2,000 characters or more than 50,000 characters in all is not read; **after** it, a block with a line longer than 2,000 characters or more than 60,000 characters in all is not placed. Either way the chart is disclosed as not read and counted under `charts_unread`.

**Charts without cached values.** openpyxl, for one, writes chart series as references with no cache (DEC-020). Before `chart_block` is called, XLSX fills each `c:strRef` or `c:numRef` that has an `f` and no cache, when `f` is one area on one row or one column of a worksheet of this workbook (`Data!$B$2:$B$4`, `'Sheet name'!B2:B4`, absolute or not) of at most 2,000 cells. The fill inserts a cache of `c:ptCount` and one `c:pt idx=i` with `c:v` per non-empty, not covered cell. `c:v` holds what a cache holds: for a number cell, the canonical number with no format applied (a date as its serial number, a percentage as its fraction); for any other cell, its value as shown, with CR, LF and tab as spaces and the control characters already removed, without Markdown escaping. `chart_block` escapes it as it escapes cached values. Anything else stays without a cache, so the series reads as PPTX reads it. A chart with at least one filled reference is counted under `charts_from_cells`.

### Pictures

**Unit and ordinal.** The unit is `sheet` and the ordinal is the sheet's one-based position in the workbook, chart sheets included, passed to `admit` and `read_visual`. This is the format's `egress_unit`: in restricted mode `MEMORY_OS_ALLOWED_PAGES` names sheets. The service's `PAGE_MODEL_*` events carry the sheet ordinal under the key the service uses (`picture=` under SPEC-014's stage A trace), and `XLSX_PICTURE_DECIDED` carries both `sheet` and `picture`.

**Numbering.** An `xdr:pic` with an embedded image (`a:blip r:embed`) is a picture. Pictures are numbered from 1 in source order: sheet order, then drawing order. Every picture keeps its number whether it is read, refused, decorative or a repeat. A picture with an external target (`r:link`) is counted under `linked`, gets `*Linked picture (sheet K) — not fetched*`, and is never fetched.

**Qualifying.** A picture is `decorative` when both displayed edges are at most 48 px (457,200 EMU), as in DOCX. The displayed size is its own `xdr:spPr/a:xfrm/a:ext`, else the anchor's `xdr:ext`, scaled inside groups by each enclosing group's `a:ext` against its `a:chExt`, as PPTX scales. If no size is found, the picture qualifies. A decorative picture gets no picture line, only its alt text if any.

**Repeats.** A picture whose media part is the same as that of an earlier picture with an accepted reading is a `duplicate`: `*Picture N (sheet K) — same picture as Picture M (sheet J)*`, with no request. A picture whose earlier use got no accepted reading is tried on its own.

**For each qualifying picture that is not a repeat, in numbering order** (amended 2026-11-26):
1. Check the media part's declared size (at most 50 MiB, at most 200:1 above 1 MiB) with `Package.media_check`; otherwise unread with `picture_limit`, not inflated. A declared EMF, WMF or SVG part with no raster fallback is unread with `picture_unsupported`, not decoded.
2. `session.admit("sheet", sheet_ordinal, "mixed")`. A refusal leaves it unread with that reason, with no decoding.
3. Inflate the part, the only picture held. Look for an accepted reading of the same bytes in this session with `session.reuse(data, 1, mode, sheet_ordinal, event, language=language)`, first in `mixed` mode, then in `scan` mode on a miss. A hit is placed for this picture in its original reading mode. On two misses call `normalize_picture(data, declared_media_type, session=session)`, so the decode counts against the session's 16; a refusal leaves it unread with that reason. The XLSX code never imports Pillow.
4. For a newly normalized picture, emit `XLSX_PICTURE_DECIDED` and call `read_visual("sheet", sheet_ordinal, picture, native_text, session, trace, mode="mixed", language=language)`. An accepted reading finishes the picture. Only a refusal with reason `model_abstained` reaches step 5. Any other refusal keeps its own reason.
5. Ask once for a transcription with `read_visual("sheet", sheet_ordinal, picture, "", session, trace, mode="scan", language=language)`. Use the same normalized PNG, session, sheet ordinal and language. The scan request carries the image and its ordinary scan instructions. Native cell text, sheet name, alt text and prior answers are excluded. An empty or whitespace-only scan is unread with `model_abstained`. Any other refusal, including a budget refusal before dispatch, keeps its own reason in `provenance.unread`. The note uses its existing unread line.

For a newly accepted or reused scan, apply the shared `escape_block` once to the accepted transcription and store the result in `provenance.readings` as the exact text to place between the picture delimiters. It preserves the transcription's line breaks and removes leading horizontal indentation on each line. Thus a printed heading, link or marker is literal text in the note. The UTF-8 reading range covers those placed bytes and is wholly ineligible. Count the picture once in `model_read` on acceptance or once in `visual_unread` on refusal. An accepted same-part repeat retains its existing duplicate disclosure and contributes no second reading. Historical readings and mixed readings keep their existing representation. Re-derivation places each saved string verbatim.

Without a page role, no picture reaches step 1: each qualifying picture is unread with `model_not_configured`.

`native_text` is the shown text of the cells under the picture's anchor (from its `from` cell to its `to` cell; the `from` cell alone for a one-cell anchor; empty for an absolute anchor), row by row, cells joined by ` | `, cut at 2,000 characters. (Amended 2026-11-24; found while amending, not by the review.) It is taken from at most the first 64 rows of the anchor's row span that hold any shown cell of the sheet (a row with no cell under the anchor's columns still counts as one of the 64), and a picture stops collecting once it has 2,000 characters; in a row, the cells under the anchor are found by binary search on the row's cells, ordered by column. So collecting costs at most 64 row visits and 2,000 characters per picture, whatever the anchors span. As built before this amendment, every row with cells visited every picture whose anchor covered it and joined the row's cells for each, so 10,000 pictures anchored over the whole sheet cost about 10,000 joins per row. `language` is the conversion's one code, as "Language of the picture readings" below states (amended 2026-11-24; before, it was not passed). A cache miss costs at most one decode, one mixed request and, on abstention, one scan request. Both requests spend the same workbook allowance of 16 requests, 16 decodes, 600 seconds and 256,000 accepted text characters. Cache hits retain the session's existing accounting for placed text. After the first `model_budget` or `model_output_limit`, no later picture is admitted. The `describe` mode of the picture kinds is not used, as in DOCX and PPTX today (open question).

**Alt text.** A picture's `xdr:cNvPr/@descr` is written under it as `Alt text: …`, as block text, whether or not the picture is read.

The claims and credits a reading returns are counted in the trace and not published, as in PPTX.

**Language of the picture readings (amended 2026-11-24).** SPEC-015 (DOCX), SPEC-016 (PPTX) and SPEC-019 (XLSX) share the language rule. Each format selects its own native text and reading modes. A Verifier found the defect on the real page model: a Russian DOCX with a wordless figure got an English reading, and its trace said `PAGE_MODEL_STARTED … language=none`. The reader passed no `language`, so the request carried nothing of the document's language. PPTX and XLSX passed none either. SPEC-013 ("Language hint for visual reading") asks every format other than PDF to compute the hint from its native layer, and SPEC-014's `read_visual` forwards it.
- **One code per conversion, computed by code.** The conversion calls `hint = language_hint(text)` (`memory_os/language.py`) once, over the text that "Which text" names, when its first picture reaches `session.reuse` or `read_visual`. It is never a model call. A conversion in which no picture gets that far makes no call. The text itself may be gathered earlier, while the native layer is built; "Which text" says when.
- **Which text.** XLSX reads its text cells: the cells whose value is text, which `WorksheetReader._build` marks `is_string` (a shared string, an inline string, or a formula's string result). Each is read as the string the cell stores, with its control characters cleaned, before a text section of its number format is applied and before the note's `<br>` and escaping: a text section can add words of the format code (`"Item: "@`), and `<br>` holds letters. They are collected while the second pass builds them, sheet by sheet in workbook order, hidden sheets included, row by row; a row's text cells, joined by a space, are one part. The paragraphs of the workbook's text boxes follow, each a part, in note order. Collecting happens in `read_native` for every workbook, re-derivation included, and stops at the cut below, so it costs at most 16,000 characters whatever the workbook holds; only the `language_hint` call waits for the first picture. Not read: numbers, dates, times, booleans and errors, whose shown form can hold words of the format code or of the application (`1 pcs` under the format `0 "pcs"`, `TRUE`, `#N/A`); sheet names, which are often the application's defaults (`Sheet1`); headings, column-group lines, shape, profile, area and omission lines; chart blocks; comments, headers and footers, which the note leaves out. Text cells are read whether they end up eligible or kept: `read_native` decides the cells budget, the drawing budget and the kept placement before the pictures are read, and by then each cell's class is gone, so the text cells are collected while the second pass builds them. Only the code leaves, which SPEC-013 allows for text that is not eligible, as it allows for a picture's own transcription. A CSV file has no pictures, so nothing changes for CSV.
- **What every format leaves out.** Words that code writes (headings, labels, markers, disclosure lines, picture placements), link targets, alt text and picture readings are never read. A reading is model text. Alt text is often written by the application, in its own interface language. Generated words and link targets add Latin letters to a document in any language, and they can push a Cyrillic text under the 90% share that `language_hint` requires; the criterion below measures such a case.
- **Joins.** The parts that "Which text" names are joined by a blank line, as PDF joins the text of its pages. A join holds no letter. Markdown markers, escapes and pipes hold none either; a marker that holds letters is read as "Which text" says.
- **The cut and the minimum.** The text is cut at its first 16,000 characters, PDF's cap on the eligible text it hints from (`pdf_text.MAX_ELIGIBLE_CHARACTERS`). The minimum is `language_hint`'s own: at least 200 letters, at least 90% of them in one script, and exactly one row of its table passing. Below it there is no hint: no hint rather than a wrong hint (SPEC-013).
- **The code sent.** `language = hint or session.roles.visual_language`. `session.roles` are the roles the conversion's visual session holds: the converter's `roles`, or empty `ModelRoles()` when that argument is none, so the code is then none (SPEC-014). `visual_language` is the instance setting `MEMORY_OS_VISUAL_LANGUAGE` as `ModelRoles.from_env` reads it; the converter never reads the process environment. This is how the shared reading applies the setting when a caller passes no code, and how SPEC-014's image converter passes it. The same `language` goes to every `read_visual(…, language=language)` of the conversion and to every `session.reuse(…, language=language)` the format makes (PPTX and XLSX make them; DOCX keeps one number per distinct picture and makes none). The reuse key holds the code (SPEC-014), so a reuse asked without it would never find a reading stored with it. With neither a hint nor a setting, `language` is none. The mixed request on the same image is byte-identical to its equivalent before the language amendment.
- **Trace.** No new event and no new key. For each XLSX request the shared emitter writes `PAGE_MODEL_STARTED picture=N mode=<mixed|scan> language=<code|none> transcription=none` with the actual mode and language. Both modes report `transcription=none`. `picture=` carries the format's ordinal: the picture number in DOCX, the slide ordinal in PPTX, the sheet ordinal in XLSX.
- **Egress.** Only the code leaves: `ru`, `kk` or `en`, which the reader checks against its list before the request. No document text is added to any request.
- **Re-derivation.** The code is not stored, and `--reverify` does not re-check it. Re-derivation places the stored readings again with no model call, so the code cannot change its result. A note made before this amendment, whose readings are in another language, still re-derives as before; its readings change only when the item is converted again. The note, its header, its spans and its provenance gain no field, so the note of a document without pictures is byte-identical to the one made before this amendment.

## CSV

### Admission and decoding

**The legacy encoding setting.** `MEMORY_OS_CSV_LEGACY_ENCODING`, read from the process environment at each CSV conversion, is `windows-1251` when unset (the owner's default, [Q-026](../archive/OWNER.md)) or set to `windows-1251`, and off when set to `none`. Any other value fails the conversion with `csv_setting_invalid` before the bytes are decoded.

The checks run in this order on the verified bytes:

| # | Input | Outcome |
|---|---|---|
| 1 | Empty | `empty_source` |
| 2 | A binary signature of the text route (PNG, JPEG, GIF, ZIP, gzip, ELF; after a UTF-8 byte-order mark too), or a CFB container | `csv_not_text` |
| 3 | Starts with a UTF-32 byte-order mark (`FF FE 00 00` little-endian, `00 00 FE FF` big-endian; checked first, amended 2026-11-24); otherwise starts with a UTF-16 byte-order mark (`FF FE` little-endian, `FE FF` big-endian): decoded as that UTF-16; if it does not decode | `csv_encoding_unsupported` |
| 4 | Otherwise, a NUL byte anywhere. A UTF-16 file without a byte-order mark always lands here, because every CSV holds an ASCII delimiter or line end, whose second byte is NUL | `csv_not_text` |
| 5 | Starts with a UTF-8 byte-order mark: the rest decoded as UTF-8; if it does not decode | `csv_encoding_unsupported` |
| 6 | Otherwise decoded as UTF-8; if that fails and the setting is on, decoded as Windows-1251 (Python's `cp1251`); if that fails too (the byte `98`, undefined there), or the setting is off | `csv_encoding_unsupported` |
| 7 | After decoding: C0 and C1 control characters other than tab, LF and CR are removed and counted under `controls_removed`, as XLSX removes them | — |
| 8 | A quoted field still open at the end of the file | `csv_malformed` (`check=quote`) |
| 9 | A field over 1,048,576 characters, more than 16,384 fields in a record, or more than 5,000,000 fields in non-empty records in all | `csv_limit` (`limit_kind=field`, `columns` or `cells`) |
| 10 | No non-empty field after parsing, a byte-order mark and white space included | `empty_source` |
| 11 | A note over 16 MiB | `markdown_limit` |

A UTF-32 file is refused rather than read (amended 2026-11-24): as built before, `FF FE 00 00` was read as UTF-16LE, each character followed by a NUL that the control step then removed, so a file of characters inside the Basic Multilingual Plane read correctly by accident with one control counted per character, and any other character was garbled. Reading UTF-32 would add a sixth `source_encoding` for a form CSV exports rarely take; refusing it says plainly what the file is.

The encoding used is `utf-8`, `utf-8-bom`, `utf-16-le`, `utf-16-be` or `windows-1251`, written in the header as `source_encoding`. A file that is valid UTF-8 is never read as Windows-1251, so ASCII files and UTF-8 files are unaffected; any non-UTF-8 byte string except one holding `98` decodes as Windows-1251, so the fallback is a rule, not a guess.

**Re-derivation** applies the same order with the setting current at that moment, and requires the whole note, header included, to equal the stored one. A change of the setting between conversion and description therefore gives `csv_note_invalid` and keeps the base note; `again` converts afresh under the current setting.

### Dialect and parsing

**The delimiter.** If the first line, after decoding, is exactly `sep=X` with X one character other than `"`, CR or LF, X is the delimiter and that line is not a row (`sep_line: true`). Otherwise each of comma, semicolon, tab and pipe is tried on the first 100 records that hold a non-empty field, taken from at most the first 1 MiB of decoded text and parsed by the rules below. A candidate's width is the most frequent field count of those records, the larger on a tie, and its score is the number of records with that count. Only a width of at least 2 counts. If no candidate has a width of at least 2, every record is one field.

**(Amended 2026-11-24, corrected after the reading) Decimal commas, then the ranking.** A CSV saved where the comma is the decimal separator (Russian and Kazakh settings among them) uses `;` between fields and `,` inside numbers. Its comma candidate can tie with the semicolon, or beat it on width, though it splits numbers rather than fields. So, before ranking:
- **A decimal-comma number** is a field that, with U+0009, U+000A, U+000D and U+0020 removed at both ends, matches in full `[+-]?[0-9][0-9 ]*,[0-9]+` in which the class `[0-9 ]` holds the ASCII digits and exactly three space characters: U+0020 (space), U+00A0 (no-break space) and U+202F (narrow no-break space), the group separators such exports write. So `1234,50`, `-1 234,50`, `12,30` and `1 000,5` are decimal-comma numbers; `1,234.50`, `,5`, `1,` and `Оплата, аванс` are not.
- **The comma is set aside** when some other candidate has a width of at least 2 and, parsed with that other candidate, at least half of its sampled records (the records it counted for its width) hold at least one decimal-comma number. The comma's own parse is not looked at.
- **The ranking** is then, among the candidates left with a width of at least 2: the highest score, then the larger width, then the order semicolon, comma, tab, pipe. On a full tie of score and width the semicolon comes first: a file in which every record holds as many semicolons as commas is more often a semicolon file with commas in its values than the reverse.

For example, 30 records `01.02.2025;1234,50;12,30` (no header): parsed with the semicolon, every record holds `1234,50`, so the comma is set aside and the semicolon is chosen, with three columns. The same records with a fourth field `Оплата, аванс` in Windows-1251, records `1234,50;12,30;7,5` (where the comma's width 4 would beat the semicolon's 3), and records `Иванов, И.;Оплата, аванс;1000,50` (where the comma also has width 3, splitting text, not numbers) are all read with the semicolon. As built before this amendment, all four were read with the comma.

A comma file is not moved by a semicolon or a pipe inside its text: records `0,0.5,0,ok; checked` and `0,0.5,0,a|b` (numbers with decimal points, and a last field holding a `;` or a `|`) give the semicolon or the pipe a width of 2, but no field that candidate makes is a decimal-comma number, so the comma stays. (A first draft of this amendment looked instead at where the comma's own splits fall; it sent these two files to the semicolon and the pipe and missed the `Иванов, И.` file. The reading of 2026-11-24 found both.)

The cases accepted before this amendment keep their delimiter:
- AC-9's 12 records with comma, and their UTF-8 byte-order-mark, UTF-16LE, UTF-16BE, CR LF and CR variants: no other candidate has a width of 2, so the comma stays;
- AC-9's semicolon, tab and pipe variants and the Windows-1251 semicolon twin: their comma candidate has width 1 (only two records of twelve hold an unquoted comma), so it does not qualify; the `sep=;` file names its delimiter;
- AC-9's 50,001-record file `id;name;amount;when`, whose amounts are `N,M`: the comma (width 2) is set aside, since nearly every record parsed with the semicolon holds a decimal-comma amount, and the semicolon (width 4) wins as it won before on score;
- AC-8 run 17's CSV of two comma-separated fields: no other candidate has a width of 2, so the comma stays;
- AC-3's one-column CSV and AC-10's files: unchanged, none has two qualifying candidates;
- a comma file of numbers only, such as `1,2,3`: no other candidate qualifies, so the comma stays.

AC-9's files, AC-8 run 17's CSV (at a smaller size), the numbers-only file, the four semicolon examples, the two comma files with `;` and `|` in their text, and two files with grouped amounts (`-1 234,50` with spaces, `1 234,50` with no-break spaces) were run through a prototype of this rule on 2026-11-24: each accepted case and both comma files kept the delimiter they had, and the four examples changed from comma to semicolon. AC-3's and AC-10's files were checked by reading.

**Records** (RFC 4180, lenient where a reader would be):
- Records end at CR LF, LF or CR outside quotes.
- A field that starts with `"` is quoted: it runs to the next `"` that is not doubled, and `""` inside it is one `"`. It may hold delimiters and line breaks.
- Text between a closing quote and the next delimiter or record end is appended as written, and the record is counted under `quote_irregular`.
- A `"` inside an unquoted field is literal.
- An empty line is an empty record. It keeps its row number, is not shown, and counts toward no limit except the source size.

**Row numbers** are record ordinals from 1, the `sep=` line excluded, so a quoted field with line breaks keeps one row number, as Excel numbers the rows of a CSV it opens. Records of different widths are kept as they are: a short record leaves its last cells empty, a long one widens the table, and both are counted under `ragged_rows`. Fields are shown exactly as written, with no type conversion. The CSV table is rendered, sized and budgeted exactly as one worksheet, in two passes over the decoded text.

## The tables

**Shown rows and columns.** A column is shown when any cell of the sheet holds a value in it, a covered merged cell included (first pass). (Amended 2026-11-24.) In the first pass a cell holds a value when its text (the shared string for `t="s"`, the `is` text, or else the `v` text) is still non-empty after the clean-up of "Cells" (`_x` escapes decoded, control characters and lone surrogates removed) and after U+0009, U+000A, U+000D and U+0020 are removed at both ends; no format is applied. So a string of control characters only, or of spaces only, marks no column, as it shows nothing in the second pass; a value its format hides (`;;;`) still marks its column. A row is shown when it holds a shown, non-empty value (second pass). Empty rows and columns are omitted, so the used range is trimmed at every edge and a sparse sheet stays small. The row numbers and column letters still say where each cell is. The large form uses the same shown columns as the full form would.

**A table** has the header `| # | A | B | … |` of the shown columns' letters, the delimiter row `| --- | --- | … |`, and one row per shown row: `| 17 | … |`, the row number, then each shown column's cell. CSV columns are lettered the same way.

**Escaping is the module's shared one.** Every piece of source text the note shows is escaped with `memory_os/markdown_escape.py` (`escape_inline`, `escape_block`), the shared escaping whose rule SPEC-016 states in "Escaping (amended 2026-11-23)"; this specification defines no escaping of its own. Its consequences hold here as there: spans, model-reading ranges and evidence refer to the escaped body; a consumer recovers source text by removing each backslash before an ASCII punctuation character; and where a criterion says a value appears in the note, it compares the value with the unescaped note text.

**Text in a table cell**, in this order:
1. CR LF and CR become LF; a tab becomes a space.
2. Leading and trailing U+0009, U+000A, U+000D and U+0020 are removed; other spaces, such as U+00A0, are text.
3. `escape_inline` is applied to the whole text.
4. Each LF becomes `<br>`, which is generated and so not escaped.
5. A hyperlink is then wrapped as `[text](target)`; the brackets and parentheses are generated.

The same steps apply to the profile's cells and the shape line's values. Sheet names in headings follow "Sheet names" below.

**Text outside tables** (long-cell paragraphs, text-box paragraphs, alt-text lines) is block text: steps 1 and 2, then `escape_block` on each line, which removes its leading spaces and tabs and escapes a line-initial heading, quote, list, setext or rule marker and the `.` or `)` of a leading number, so `---`, `- item`, `1. second`, `# x` and `> x` stay text. Lines of one paragraph are joined by `\` and LF (a hard break, generated); a run of empty lines becomes one paragraph break. Each line or paragraph is capped as "Long text" says.

**Row blocks.** A table is cut into blocks, each a complete table with its own header and delimiter rows, separated by one blank line. A block ends after the row that brings it to 8,192 bytes or more, and holds at least one row. Each block start is a Markdown block start and so a fragment-start candidate; SPEC-018 keeps refusing to cut inside a table, and no table row is near its 60,000-character window (below).

**Wide sheets.** With more than 64 shown columns, the columns are taken in groups of 64, left to right, and each group is its own sequence of row blocks over the same shown rows, under the eligible line `**Columns A–BL**` (the group's first and last letters). A row empty within one group is still shown in that group, so the groups align by row.

**Long cells.** A cell whose table text (after step 4, before step 5) is longer than 300 characters shows its first 100 characters, cut at a character boundary and never inside an escape or `<br>`, then ` … (C17)` with its address, and no link. Its whole text follows the row block that holds it, as a paragraph `**C17** · …` in block text, with its link when it has one, `[text](target)`. Counted under `long_cells`. A table row is therefore at most 64 cells of about 310 characters, about 20,000 characters, inside one window.

**Long text.** Every eligible paragraph or line outside a table (a long-cell paragraph, a text-box paragraph, an alt-text line) is eligible up to its first 2,000 characters, cut at a character boundary, never inside an escape, a `<br>` or a link (a link that would be cut stays whole in the eligible part when the link alone fits in 2,000 characters, and is shown as its text otherwise, counted under `links_dropped`). The eligible part ends with the generated ` …`. The rest is a **remainder**: after one blank line, the line `<!--mdfy-xlsx-n-more-M-->` (M numbering remainders across the note; `mdfy-csv-n-` for CSV), the rest as block text, and the line `<!--mdfy-xlsx-n-more-M-end-->`, not eligible, one kept unit under the kept budget (below). An omitted remainder leaves nothing in its place; it is counted in its sheet's omission line.

**Sheet names** are cut at 200 characters before escaping, with ` …`, counted under `names_cut`. In a heading, LF and tab become a space before `escape_inline`, so a heading is always one line.

## Large sheets — the owner's choice, option (C)

A 50,000-row sheet as one table is unreadable and far beyond what the text model can take: 7.7 MB, about 129 discovery windows of 60,000 characters, more than the 128 text-model calls a description may make (measured, DEC-020). The owner chose option (C) ([Q-026](../archive/OWNER.md)): a summary for the text model, then every row kept in the note but not sent, within a budget.

**Two eligible budgets, decided at two moments.**
- **The cells budget, 1,500,000 bytes,** is applied in step 3, sheet by sheet in workbook order, to each sheet's **cells part**: its heading, column-group lines, tables, the eligible parts of its long cells, its shape line, profile and `Columns not profiled` line. Every byte of these is known at the end of the sheet's second pass.
- **The drawing budget, 300,000 bytes,** is applied in step 4, in note order, to the **drawing blocks**: chart blocks, text-box blocks and alt-text lines. A block is eligible while it fits; a block that does not fit is one kept unit, after the line `*Kept, not sent to the text model*` (the line is part of the unit). Later blocks that fit are still eligible.

Headings are always placed and eligible and count against the cells budget. A name is cut at 200 characters, which escape to at most 400 characters and about 800 bytes, so 1,000 headings take at most about 850 KB; with names of Excel's usual 31 characters, about 60 KB. The workbook's eligible text is therefore at most about 2,650,000 bytes (about 45 windows, far inside the 128 calls) and, with ordinary names, at most about 1,860,000.

**Forms.** A worksheet, or the CSV table, takes the first form that fits the remaining cells budget:
1. **Full form**, when its cells part in full form is at most 250,000 bytes (about 1,600 rows of 10 columns) and fits: all its tables, eligible.
2. **Large form**, when its cells part in large form fits: the summary below, eligible, then its other rows as kept text.
3. **Kept only**, otherwise: its heading is eligible, and its cells are kept text. Counted under `sheets_not_sent`.

A chart sheet's, macro sheet's or dialog sheet's cells part is its heading and, for the last two, its line; its chart is a drawing block.

**The summary of the large form**, in this order:
1. the shape line, for example `**Shape** · 50001 rows with values (rows 1–50001) × 10 columns (A–J); rows 1–50 and the last 5 below`;
2. the **column profile**, a table with the header `| Column | First row | Filled | Numbers | Dates | Text | Booleans | Errors | Range | Distinct text | Most frequent text |` and one row per shown column, for the first 256 shown columns; further columns are summed in the line `Columns not profiled: N`. The profile is cut into row blocks like any table (8,192 bytes, each block with its own header and delimiter rows), so no eligible run of it passes one window. Its cells, in this order:
   - the letter;
   - the first shown row's value, cut at 60 characters (often its label);
   - over the other shown rows: the count of non-empty cells, then the counts of numbers, of dates and times, of text, of booleans and of errors;
   - the range: `min … max` of the numbers, in canonical form, then `; ` and `first … last` of the dates, as ISO, each part only when present, each of the four values cut at 40 characters;
   - the number of distinct text values of at most 100 characters, exact up to 1,000 and `> 1000` above;
   - when there are at most 1,000, the three most frequent text values with their counts, `value (count)` joined by `; `, ties in code-point order, each value cut at 40 characters.

   For CSV, a field is a number when it is an optional sign, digits and at most one `.` or `,` followed by digits; a `,` is read as the decimal point for comparison (`1,234` is 1.234), and min and max are printed as written. A field is a date when it is `YYYY-MM-DD` with an optional ` HH:MM` or ` HH:MM:SS`, or `DD.MM.YYYY`; it is compared as a date and printed as written. Anything else is text. All cells are table cells, escaped by the steps above.
3. the first 50 shown rows and the last 5, as tables in row blocks, in the first column group only; a sheet with at most 55 shown rows shows them all here.

**Kept text and its two lines.** A sheet's part, in order: its heading; its eligible cells content; then, for a large-form or kept-only sheet, its **kept cells area**; then its drawing blocks (eligible, or kept units); then its **omission line**, if any.
- The kept cells area begins with one line, which is native and fixed before any cut:
  - large form: `*Rows kept below, not sent to the text model: R rows*`, with R the number of row lines the area plans to hold, over all its column groups;
  - kept only: `*Cells kept below, not sent to the text model: the workbook's limit was reached*`.

  Then, after one blank line, `<!--mdfy-xlsx-n-rows-K-->` (K the sheet ordinal; `mdfy-csv-n-rows` for CSV), the area's tables, and `<!--mdfy-xlsx-n-rows-K-end-->`. For each column group in order, the area holds the shown rows that the eligible content does not show in that group, as tables in row blocks under the group's line; the long-cell paragraphs of kept rows follow their row blocks, as in eligible tables.
- The omission line, at the end of the sheet's part, is present when any kept unit of the sheet was omitted: `*Not in this note: U kept rows and V other kept items of this sheet*`, with U the omitted row lines and V the omitted remainders and kept drawing blocks. It is the only disclosure of an omission, one wording in one place.

**Units.** Kept text is placed unit by unit in note order. Each unit's size is its own bytes plus what its placement adds, so a reader can sum them by hand:
- a **row unit** is its row line and LF; the first row of a row block adds its header line, delimiter row and their LFs, and, when not the area's first block, the blank line before it; the first row of a column group adds the group's line, its LF and a blank line; the area's first row adds the two delimiter lines with their LFs and the blank line after the area. A long-cell paragraph of a kept row is its own remainder-like unit: a blank line, `**C17** · ` and its text, and LF.
- a **remainder unit** is its blank line, two delimiter lines, text and LFs;
- a **kept drawing block** is its blank line, its `*Kept, not sent to the text model*` line, a blank line, the block and its LF.

Row blocks in a kept area are cut by the 8,192-byte rule over the rows actually placed, so the cut never changes earlier blocks. A unit's delimiter lines count the prefix at 6 digits for `n`, as N does, so which units are kept never depends on the `n` that readings force.

**The kept budget** depends on the source alone:

K = max(0, 11 MiB − N − 160 × P),

where:
- N is every byte of the body except kept units, picture headings, picture delimiters, picture lines and readings. It includes headings, anchors, separators, all eligible text, the area lines, and every possible omission line at its longest (both counts written with 7 digits). Each occurrence of the prefix is counted at a width of 6 digits for `n`; a prefix that would need more is refused with `xlsx_limit limit_kind=prefix` (`csv_limit` for CSV).
- P is the number of numbered pictures; 160 bytes each cover a picture's heading, delimiters and line at their longest (`### Picture 10000 (sheet 1000)`, its two delimiter lines and blank lines, or its longest disclosure line).

Kept units are placed in note order while their total stays at most K. At the first unit that does not fit, it and every later kept unit of the workbook are omitted.

**What stays under `markdown_limit`.** N is at most about 4 MB (about 2,650,000 eligible bytes, the anchors, separators and lines of at most 1,000 sheets, and the disclosure lines of at most 20,000 drawing objects), and 160 × P at most 1,600,000 bytes, so K is always positive. Then:
- the body without readings is at most 11 MiB;
- the session accepts at most 256,000 characters of readings, including reuse. A character uses at most four UTF-8 bytes in the note even after scan escaping (each punctuation character that gains a backslash is ASCII), so readings add less than 1 MiB;
- the header is under 8 KiB.

The base note is therefore under 12 MiB plus 8 KiB, whatever the workbook, and `markdown_limit` (16 MiB) is not reached.

Large-form sheets are counted under `large_sheets`, kept row lines under `rows_not_sent`, and omitted row lines under `rows_omitted`. A large sheet of 10 short columns keeps about 74,000 rows.

Measured on the 50,001 × 10 sheet: the summary is about 9 KB, the kept rows about 7.7 MB, all within K.

## The note

```markdown
## Sheet 2 (hidden) · Visits <a id="mdfy-xlsx-0-s2"></a>

| # | A | B | C | D |
| --- | --- | --- | --- | --- |
| 1 | Month | North | South | Share |
| 2 | 2025-03-01 | 14 | 9 | 12.5% |
| 3 | 2025-04-01 | 22 | 11 | 15% |

**Chart 2** · bar
Visits by pier

| Series | Mar | Apr |
| --- | --- | --- |
| North | 14 | 22 |

**Text box**

Counts from the north gauge only.

### Picture 3 (sheet 2)

<!--mdfy-xlsx-0-picture-3-->
…the page model's reading…
<!--mdfy-xlsx-0-picture-3-end-->

Alt text: Tide gauge at the north pier
```

**Layout.**
- Sheet parts are separated by one blank line. A heading is `## Sheet N`, then the marks in parentheses (`chart sheet`, `hidden`, `very hidden`, joined by `, `), then ` · ` and the sheet name (cut, with LF and tab as spaces, then `escape_inline`; "Sheet names"), then the anchor.
- Inside a part: the cells (in their form), then the drawing's blocks in drawing order. A worksheet with nothing to show gets `*No cells with values*`.
- The prefix `mdfy-xlsx-n-` (`mdfy-csv-n-`) uses the smallest `n` that occurs in none of the rendered native strings and none of the accepted readings, checked once all readings are known and re-derived the same way, as in PPTX.
- A CSV note has no heading and no anchor: its body is the table in its form.

**Disclosure lines,** each on its own line, holding no reason (the reason is in the summary and the trace):
- `*Picture N (sheet K) — not read*`, the repeat line, `*Linked picture (sheet K) — not fetched*`;
- `*Chart (sheet K) — not read*`, `*Content (sheet K) — not read*`;
- `*Macro sheet — not read*`, `*Dialog sheet — not read*`, `*No cells with values*`;
- the kept-area lines, `*Kept, not sent to the text model*` and the omission line ("Kept text and its two lines").

**Spans** partition the body from byte 0 to the end, contiguous, on UTF-8 boundaries; for XLSX each carries `sheet`.
- **Eligible:** everything code derives from the source and places in the summary or full form: each heading line up to its anchor; the tables with their header, delimiter and row-number cells; the column-group lines; the eligible parts of long text; the shape line, the profile and `Columns not profiled`; chart blocks; text-box blocks; alt-text lines.
- **Not eligible:** anchors, the separators between blocks, disclosure lines, each picture heading with its delimiters and reading, and all kept text with its delimiters.

So every sheet part begins with an eligible byte at the start of its heading line, every eligible row block begins a block, every eligible line is at most 20,000 characters and every eligible paragraph at most 2,000 characters, and the text model can tell hidden sheets and sheet boundaries apart. A workbook whose only eligible text is its headings is still described; one with no shown cell, chart, text box or picture anywhere was refused as `empty_source`.

**Header.** `---`, the YAML header, `---`, an empty line and the body, as `notes.render_note` lays it out. The header is written with `SafeDumper`, `allow_unicode=True`, unbounded width and each top-level key on one line in flow style, so it stays within 9 lines. Keys in order: `kind`, `media_type`, `sha256`, `size_bytes`, `converter`, then:
- XLSX: `xlsx_properties` with whichever of `title`, `created` and `modified` are valid in `docProps/core.xml`, by DOCX's rules (title collapsed, at most 240 characters, without control characters; times as UTC `YYYY-MM-DDTHH:MM:SSZ`). The creator, last editor, company and manager are never written ([Q-022](../archive/OWNER.md)). Then `xlsx_census`: every counter of the summary.
- CSV: `source_encoding` (above), `csv_dialect` (`delimiter` as `comma`, `semicolon`, `tab`, `pipe`, `none` or `other`, and `sep_line`) and `csv_census`.

**Summary** (`sheets` for XLSX; every key written, zero included): `sheets`, `chart_sheets`, `hidden_sheets`, `very_hidden_sheets`, `macro_sheets`, `dialog_sheets`, `cells` (shown non-empty cells), `formulas`, `formulas_without_value`, `values_invalid`, `dates_out_of_range`, `controls_removed`, `rich_values`, `merged_ranges`, `merged_hidden_values`, `hidden_rows`, `hidden_columns`, `hyperlinks`, `links_dropped`, `long_cells`, `names_cut`, `texts_cut`, `formats_ambiguous`, `formats_unsupported`, `values_hidden`, `drawing_blocks_not_sent`, `large_sheets`, `sheets_not_sent`, `rows_not_sent`, `rows_omitted`, `comments`, `threaded_comments`, `data_validations`, `conditional_formats`, `header_footer`, `tables`, `pivot_tables`, `external_links`, `connections`, `macros`, `objects`, `charts`, `charts_from_cells`, `charts_unread`, `text_boxes`, `drawn_unread`, `other_unread`, `pictures` (all numbered), `model_read`, `visual_unread`, `decorative`, `duplicate`, `linked`.

Summary `table` for CSV: `rows` (records with a non-empty field), `columns`, `cells`, `ragged_rows`, `quote_irregular`, `controls_removed`, `long_cells`, `texts_cut`, `large_sheets` (0 or 1), `sheets_not_sent` (0 or 1), `rows_not_sent`, `rows_omitted`.

**Provenance** saved at conversion holds `epoch`, `note_sha256`, `spans`, and for XLSX the accepted readings keyed by picture number and the unread pictures with their reasons. `reverify` converts the native layer again from freshly verified bytes, re-places the saved readings, rebuilds the header, body and spans, and requires all of them to equal the stored ones; otherwise `xlsx_note_invalid` or `csv_note_invalid`. It returns the readings' byte ranges as model-reading ranges for SPEC-013's span checks, and none for CSV.

**Determinism.** The native layer is a pure function of the source bytes, the converter ID, the Python minor version and, for CSV, the legacy-encoding setting, which the header records: no clock, locale, directory listing, hash-randomized order or model answer. The forms, the drawing placement and the kept budget are all computed before any reading. The time zone never enters a date.

## Trace

Functions `read_host_xlsx`, `read_host_csv`, `reverify_xlsx` and `reverify_csv`, with `operation_id`, `sha256` and `reader` on every event:
- source and route: `STARTED mode`, `VALIDATED`, `ROLES_READY page text`, `SOURCE_OPENED size_bytes`, `SOURCE_READ bytes_read`, `IDENTITY_VERIFIED`, `ROUTE_SELECTED kind=xlsx|csv`;
- XLSX: `XLSX_INSPECTED main_type members sheets date_system` (`main_type` is `workbook`, `workbook_macro`, `template` or `template_macro`; every line's `reader` is the short code `xlsx` or `csv`, apart from the note header's `converter`), `XLSX_PARTS_CHECKED streamed_parts declared_bytes`, `XLSX_SHARED_STRINGS_READ strings characters`, one `XLSX_SHEET_SCANNED sheet cells columns merges hyperlinks` per worksheet (first pass), one `XLSX_SHEET_READ sheet type state form cells rows columns formulas charts text_boxes pictures long_cells eligible_bytes kept_candidates` per sheet (`form` is `full`, `large`, `kept` or `none`), `XLSX_DRAWINGS_PLACED blocks eligible_bytes kept_blocks`, `XLSX_KEPT_BUDGET budget native_bytes pictures kept_units omitted_units`, `XLSX_PICTURE_DECIDED sheet picture decision ?reason`, `XLSX_PICTURE_READ sheet picture characters claims credits`, the shared input's `PAGE_MODEL_*` and `PAGE_EVIDENCE_VALIDATED` events in order;
- CSV: `CSV_DECODED encoding bytes characters controls_removed`, `CSV_DIALECT_CHOSEN delimiter sep_line records_sampled score width`, `CSV_PARSED records rows columns cells ragged_rows quote_irregular form`, `CSV_KEPT_BUDGET budget native_bytes kept_units omitted_units`. (Amended 2026-11-24.) In `CSV_PARSED`, `records` is the number of records parsed, empty lines included and the `sep=` line excluded, which is the last row number; `rows` is the number of records with a non-empty field, as the summary's `rows`. As built before this amendment, `records` repeated `rows`: `a,b`, two empty lines and `c,d` gave `records=2`, where this rule gives 4;
- end: `XLSX_REVERIFIED` or `CSV_REVERIFIED outcome spans`, `NOTE_RENDERED characters body_bytes spans eligible_bytes`, `SOURCE_CONFIRMED`, `FINISHED outcome ?reason duration_ms`. A failure emits `FAILED stage reason error_class ?check ?limit` once.

No event carries cell text, sheet names, text-box text, alt text, link targets, names or paths. Every block and key is in `tests/fixtures/trace_samples/xlsx.txt` and `csv.txt`, optional keys marked as in PPTX's sample; until SPEC-013 slice 1 brings the folder's shared comparison, the format brings its own comparison test, as DOCX did.

**Values from the source (amended 2026-11-24).** No trace value is copied from the source: `state` is the mapped value ("The sheet's state") and every other value is the operation's identifier or digest, a count, an ordinal or a fixed word of this specification. The two keys below are emitted, in the module as read on 2026-11-24, only by `XLSX_SHEET_READ` and `CSV_DECODED`. The host's vocabulary (`tests/fixtures/host_vocabulary.json`, which the host's own key sets are to learn) gives two keys a form of their own:
- `state` takes the new form `sheet_state`, pattern `(?:visible|hidden|veryHidden|other)`, in place of `code`;
- `encoding` takes the new form `text_encoding`, pattern `(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251)`, in place of `version`.

The new `check=merge` and `limit_kind=elements` and `styles` are values of the existing `code` form; no reason, summary key or trace key is added.

## Stage B

These items hold once SPEC-013's slices are in place.
- **Description** is the `fragments` adapter over the eligible spans, giving a compact note, of the `section_map_version` the shared writer writes, with Brief, Contents and Outcomes. Sheet headings and row blocks are ordinary block-start candidates. The text model receives only eligible spans: never readings, anchors, disclosure lines, kept text, comments, file names or layout text.
- **Offline reading.** Shared packaging writes `eligible_runs` into the header; the shared `scenarios/compact_note_reader.py` recovers the note through it with no spreadsheet code, and refuses evidence inside a reading or kept text.
- **Restricted mode.** The text role follows SPEC-013's rule for a format with an `egress_unit` (XLSX) or without one (CSV).
- **Host:** one file and one table line per kind under SPEC-013 slice 5, with the suffixes, reasons, trace keys and summary of this specification.

## Acceptance criteria

The fixtures are invented and contain no real names, user paths or machine addresses. `scenarios/sheet_fixtures.py NEW_DIR` writes the hand-made workbooks and CSV files with the standard library and fixed ZIP timestamps, and beside each the expected body and summary, written by hand from this specification and never produced by the converter. The main workbook carries Russian and Kazakh letters (ә, ғ, қ, ң, ө, ұ, ү, һ, і) in a sheet name, a shared string, an inline string and a chart category.

**Independent producers** ([lesson of 2026-11-23](../archive/LESSONS.md)): the stage A tests also convert workbooks written by XlsxWriter 3.3.4, already locked through python-pptx, and by openpyxl 3.1.5, added to the module's `dev` group only, whose expected notes come from the values given to the producer, not from the converter. They cover strings, numbers, a date, a date-time, a percentage, a currency format, booleans, a cached error, a formula with a cached value (XlsxWriter) and one without (openpyxl), a merged range, a hidden and a very hidden sheet, a comment, a hyperlink, a data validation, a conditional format, a chart with caches (XlsxWriter) and one without (openpyxl), a chart sheet, an embedded picture with alt text, the 1904 date system, and XlsxWriter's `constant_memory` mode, which writes inline strings.

### AC-1 · A fictional workbook gives one part per sheet with every cell value as specified

- **Verified by:** `read_host_sheet.py --kind xlsx`, with no model role, on the main fixture. It holds:
  - five sheets: a worksheet whose cells start at `C5`, a hidden worksheet, a very hidden worksheet, a chart sheet, and an Excel 4.0 macro sheet;
  - shared strings with a rich-text item and a phonetic run, an inline string, `_x0001_` and `_x005F_x0041_` escapes, a `|`, a `#tag`, a `<b>`, a non-breaking space at the end of a value and a line break in cells;
  - numbers in `General` (`0.1`, `123456789012345678`, `1E-12`, `0.00001234`, `999999999999999.9`, `1_000`), `0.0%` on `0.125` and on `0.688188223748111`, `#,##0.00 "₸"`, `[$€-407] #,##0.00`, `"$"#,##0.00` on a negative value, `0.00` on `2.675` and on `-0.001`, `0` on `-0.4`, `0;(0);"zero"` on `-5` and on `0`, `#,##0,`, `0.0,,"M"` and `#,##0,.00` on `1234567`, `0,.0` on `12345`, `0.00E+00` on `9.999`, `##0.0E+0` on `999999`, `#.##` on `5`, `0.0?? "kg"` on `1.5`, `[Blue]General` and `General" kg"` on `5`, `General;-General` on `-5`, `"Code: "@` on a text cell, `-12345678901` (cell `D9`) and `99999999999.5` in `General`, built-in ids 5 on `-1234` and 41 on `0`, and 48 on `12345`, `0.00E+00` on `12345`, `000-0000` on `5551234`, `"Yes";"Yes";"No"` on `3` and on `0`, `# ?/?`, `[>100]0;0`, `;;;`, and built-in ids 3 and 7;
  - dates under built-in ids 14 and 22, a custom `dd.mm.yyyy hh:mm`, a time `h:mm` on 13:45:59, a `mm:ss`, a `hh:mm:ss.00`, a `h:mm AM/PM`, a `mmm yyyy`, an elapsed `[h]:mm:ss` of 1.5 days, the serial 60, and a date-formatted `-1`;
  - `TRUE`, `#DIV/0!`, a formula with a cached value and one without, a `t="d"` cell;
  - rows and cells without `r`, an empty row and an empty column inside the used range;
  - a merged range with a value in a covered cell; a hidden row and a hidden column with values;
  - an `https` hyperlink and an internal one; two comments; a data validation; a conditional format; a header with text;
  - a cell of 500 characters whose text holds lines `---`, `- item` and `1. second`;
  - a drawing with a chart with caches and a two-level category axis, a chart whose title is `<!--`, a `cx` chart, a text box whose text holds a line `# x`, a connector, and a chart sheet's chart.
- **Passes when:**
  - The note has five parts in workbook order, with the marks `hidden`, `very hidden` and `chart sheet`, and the macro sheet's disclosure line.
  - Each table starts at the first shown row and column, skips the empty row and column, and leads each row with its sheet row number.
  - Every cell's unescaped text equals the expected value, and its escaped text equals `escape_inline` of it with `<br>` for line breaks; among the values (U+202F written here as ` `) `0.1`, `1.23457E+17`, `1E-12`, `1.234E-05`, `1E+15`, `1_000` (counted invalid), `12.5%`, `68.8%`, `1 234.50 ₸`, `€ 1 234.50`, `-$1 234.50`, `2.68`, `-0.00`, `-0`, `(5)`, `zero`, `1 235`, `1.2M`, `1 234.57`, `12.3`, `1.00E+01`, `1.0E+6`, `5.`, `1.5   kg` (two spaces for the `??`, then the literal space), `5`, `5 kg`, `-5`, `Code: ` and the text, `-12345678901` (cell `D9`, written in full under Q-034; it was `-1.2346E+10` before that choice), `1E+11`, `(1 234)`, `-`, `12.3E+3`, `1.23E+04`, `555-1234`, `Yes`, `No`, the `General` display for the fraction and the condition (`formats_unsupported` 2), an empty cell for `;;;` on a non-zero value, `1 234` and `1 234.50` for ids 3 and 7, `2025-01-02`, `2025-01-02 13:45`, `13:45`, `02:05`, `13:45:59.00`, `13:45`, `2025-03-01`, `36:00:00`, `1900-02-29`, `-1`, `TRUE`, `#DIV/0!`, the cached formula value, an empty formula cell, the escaped `_x0041_` literal, the kept non-breaking space and no phonetic text.
  - The merged range shows its top-left value once, and the covered value is absent from the table and the summary's `cells`.
  - The long cell shows its first 100 characters, then ` … (ADDRESS)` with its own address; its paragraph follows the row block, and its lines `---`, `- item` and `1. second` render as text, not as a heading, a list or a rule.
  - The chart with caches and a two-level category axis is a column chart labelled `**Chart 1** · column`, its table holds the cached values as stored, and it forward-fills its outer category; the `<!--` title is text and the next sheet's heading still renders; the `cx` chart is disclosed; the text box is a block whose `# x` is text; the connector is counted.
  - No comment text, header text, author name or link target other than the `https` one appears in the note.
  - The summary equals the expected counts, among them `formulas_without_value` 1, `dates_out_of_range` 1, `values_invalid` 1, `controls_removed` 1, `merged_hidden_values` 1, `values_hidden` 2 (`;;;` on a non-zero value and `Yes` on `3`), `formats_unsupported` 2, `comments` 2, `hyperlinks` 2, `long_cells` 1, and zero model requests are made.
- **Trace:** `ROUTE_SELECTED kind=xlsx`, `XLSX_INSPECTED sheets=5 date_system=1900`, `XLSX_PARTS_CHECKED`, `XLSX_SHARED_STRINGS_READ`, three `XLSX_SHEET_SCANNED`, five `XLSX_SHEET_READ` with `form=full` or `none`, `XLSX_KEPT_BUDGET`, `NOTE_RENDERED`, `FINISHED outcome=success`.

### AC-2 · Workbooks from independent producers convert to the values given to them

- **Verified by:** a module test writes the XlsxWriter and openpyxl workbooks listed above into a temporary directory, runs the reader on each, and compares with notes derived from the values passed to the producer. It also runs XlsxWriter's 1904 workbook.
- **Passes when:**
  - Every cell shows the value given as the format given to the producer displays it under this specification's rules: the date as `YYYY-MM-DD`; the date-time to the units of its format; the percentage rounded to its format's decimals (`0.0%` on `0.688188223748111` shows `68.8%`); the currency format with its symbol, `.` decimals and U+202F grouping (`#,##0.00 "₸"` on `1234.5` shows `1 234.50 ₸`); the booleans; the error; XlsxWriter's cached formula value; and nothing for openpyxl's formula without a value.
  - The 1904 workbook shows the same date as the 1900 one for the same date given.
  - The `constant_memory` workbook gives the same body as the shared-strings workbook with the same values.
  - XlsxWriter's column chart is labelled `column`, and its table equals its cache, which holds the values given as XlsxWriter writes them (integers, and the raw fraction for a percentage). openpyxl's chart, written without caches over integer and text cells, gives the table of the values given from the cells, and `charts_from_cells` is 1.
  - The hidden and very hidden sheets are marked, the picture is numbered with its alt text, and the comment is counted.
- **Trace:** as AC-1, with `date_system=1904` for that workbook.

### AC-3 · Large sheets follow option (C), and the text model's share and the note stay bounded

- **Verified by:** the reader on: XlsxWriter's 50,001 × 10 sheet of invented values; a workbook of seven sheets of 1,500 rows × 10 columns (about 232 KB each in full form, so six fit the cells budget and the seventh does not); a large sheet of 300 columns × 60 rows of text heavy in `|`; a sheet of 200 columns × 30 rows; a large sheet of 100 columns × 60 rows whose cells hold 50 characters each (6,000 cells of about 53 bytes, over 250,000); a workbook of 300 sheets of 1,600 rows × 10 columns (4,800,000 cells, under `limit_kind=cells`); a workbook of one small sheet and 40 charts of about 10 KB each; and a one-column CSV of 900,000 records whose kept rows pass K; and its workbook twin, a one-column worksheet of the same 900,000 values, once without a picture, once with one picture without alt text, and once with one picture with alt text.
- **Passes when:**
  - The 50,001-row sheet is in large form: its shape line gives 50,001 rows and 10 columns; the profile has 10 rows whose counts, ranges and most frequent text values equal those computed from the values given; rows 1–50 and 49,997–50,001 are eligible tables; rows 51–49,996 follow in its kept cells area, after `*Rows kept below, not sent to the text model: 49946 rows*`, and are not eligible; there is no omission line. Its eligible bytes are at most 20,000, and `rows_not_sent` is 49,946.
  - In the seven-sheet workbook, sheets 1–6 take full form and sheet 7 large form, as computed from their rendered sizes.
  - The 300-column sheet's profile has 256 rows in row blocks of at most 8,192 bytes after their last row, and the line `Columns not profiled: 44`.
  - The 200-column sheet is in four column groups of 64, 64, 64 and 8 columns.
  - The 100 × 60 large sheet shows its summary in the first group only, and keeps every row of its second group, and rows 51–55 of its first.
  - In the 300-sheet workbook, the cells parts' eligible bytes stay at most 1,500,000 plus the headings placed after the budget was used; the sheets past it are kept only, with their area line; `rows_omitted` counts what K left out, and the note is under 12 MiB plus 8 KiB.
  - In the 40-chart workbook, the chart blocks are eligible in note order until the next would pass 300,000 bytes; every later one is a kept unit after `*Kept, not sent to the text model*`, and `drawing_blocks_not_sent` counts them.
  - For the 900,000-record CSV, a script independent of the converter computes N and K from the rules of "Large sheets" and sums the unit sizes in note order. The note's last kept row is the one that script finds, its area line gives R as planned, and its omission line gives U equal to R minus the rows kept and V = 0. The same holds for the workbook twin. Against the twin without a picture, K is smaller by 160 bytes for the picture without alt text, and by 160 bytes plus its alt-text block's bytes in N for the picture with alt text (the alt-text line is a drawing block, so it counts in N); the script's answer moves accordingly.
  - The workbook twin with one picture without alt text, converted once with no page role and once with a page role on a stub answering a 30,000-character reading, keeps exactly the same rows.
  - In every note, every row block is at most 8,192 bytes after its last row is removed, every block starts at a line start, no eligible line is over 20,000 characters, and no eligible run between two block starts is over 60,000 characters.
  - The 50,001-row conversion finishes in under 10 s with peak resident memory under 500 MiB, measured with `/usr/bin/time -l`.
- **Trace:** `XLSX_SHEET_READ form=large rows=50001`, `XLSX_DRAWINGS_PLACED kept_blocks=…`, `XLSX_KEPT_BUDGET budget=… native_bytes=… omitted_units=…` (and `CSV_KEPT_BUDGET`), `NOTE_RENDERED eligible_bytes=…`.

### AC-4 · The same bytes give the same note, and re-derivation binds it to the source

- **Verified by:** the scenario twice in two processes on each fixture of AC-1, AC-3 and AC-9, then `--reverify` on the saved results: once unchanged, once with one saved reading altered (on AC-5's fixture), once with the saved result of a fixture differing in one cell, against that fixture's bytes, and once on the Windows-1251 CSV with `MEMORY_OS_CSV_LEGACY_ENCODING=none`.
- **Passes when:**
  - Both runs give byte-identical `markdown`, `spans` and summary.
  - The spans partition the body on UTF-8 boundaries, Cyrillic and Kazakh included. No eligible span contains a byte of an anchor, a separator, a disclosure line, a picture heading, a delimiter, a reading or kept text, and every heading line and eligible row block starts with an eligible byte.
  - The unchanged re-derivation reproduces the result. The other three give `xlsx_note_invalid` or `csv_note_invalid`.
- **Trace:** `XLSX_REVERIFIED outcome=match|mismatch spans=N`, `CSV_REVERIFIED …`.

### AC-5 · Embedded pictures are read by the real page model, labelled, and kept out of eligible text

- **Verified by:** the scenario on the picture fixture with the real `page` role. Sheet 1 holds a qualifying picture whose number exists only in its pixels, drawn from a built-in bitmap digit font, a decorative 32 × 32 px icon, an EMF picture and alt text on the first picture. Sheet 2 holds a second qualifying picture with another number, the first picture again, and a linked picture.
- **Passes when:**
  - Exactly two requests are sent. Each reading contains its number and sits between its delimiters under its picture heading, in a span that is not eligible.
  - The repeat gets its "same picture" line, the EMF and the linked picture their disclosure lines, and the alt text is an eligible line.
  - The counts are `model_read=2`, `decorative=1`, `duplicate=1`, `linked=1`, `visual_unread=1` (EMF, `picture_unsupported` in the trace).
  - A loopback listener named as the linked target receives no connection.
- **Trace:** `XLSX_PICTURE_DECIDED sheet=K picture=N decision=read|decorative|duplicate|linked|unread reason=…`, followed in order by the service's `PAGE_MODEL_*` events and `PAGE_EVIDENCE_VALIDATED`.

### AC-6 · Without a role, in restricted mode, or with a failing model, no picture leaves that should not and the native note stays

- **Verified by:** AC-5's picture fixture:
  - with both roles unset;
  - in restricted mode with the real model (`MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, `MEMORY_OS_ALLOWED_SHA256` the fixture's digest, `MEMORY_OS_ALLOWED_MODEL` the page model), first with `MEMORY_OS_ALLOWED_PAGES=3` (no such sheet holds a picture), then with `1`;
  - against a loopback endpoint that refuses connections, and one that never answers;
  - and a fixture with 18 qualifying distinct pictures on one sheet against a loopback stub that always answers validly.
- **Passes when:**
  - Without a role, every qualifying picture, the EMF included, is unread with `model_not_configured`, zero requests are made, and `visual_input` is not imported.
  - With `3` listed, the three qualifying non-decorative pictures (the two and the repeat, which has no accepted reading to repeat) are refused with `visual_unit_not_authorized`, with no decoding and zero requests. With `1` listed, exactly one request is made, for sheet 1's picture; sheet 2's picture is refused, and its repeat of the first picture gets the "same picture" line.
  - The failing endpoints give `reason: null` and a native part equal to the no-role note, with `model_unreachable` and `model_timeout` in the trace.
  - The 18-picture fixture sends 16 requests and leaves pictures 17 and 18 unread with `model_budget` and no decoding.
- **Trace:** `XLSX_PICTURE_DECIDED decision=unread reason=model_not_configured|visual_unit_not_authorized|model_budget`; no `PAGE_MODEL_*` request event for a refused picture.

### AC-7 · Files that are not readable workbooks are refused with stable reasons

- **Verified by:** the scenario with `--kind xlsx` on: an empty file; a CFB with `EncryptionInfo` and `EncryptedPackage`; a CFB without them (a stand-in `.xls`); an HTML file; a file that starts with `PK` and has no central directory; a ZIP with two members differing only in case; a ZIP member with the encryption flag; a generated DOCX; a package whose main part `xl/workbook.bin` has the `.xlsb` type through a `Default` for `bin`; a Strict workbook; a workbook whose only sheet is empty; a sheet part cut off mid-element; a cell `XFE1`; rows `3` then `2`; a shared-string index past the end; a sheet relationship pointing outside the package; a wrong expected digest.
- **Passes when:** they give, in that order: `empty_source`, `xlsx_encrypted`, `xlsx_legacy_binary`, `xlsx_not_workbook`, `xlsx_malformed` (`zip`), `xlsx_malformed` (`duplicate`), `xlsx_encrypted` (`member`), `xlsx_not_workbook`, `xlsx_binary_unsupported`, `xlsx_strict_unsupported`, `empty_source`, `xlsx_malformed` (`xml`), `xlsx_malformed` (`cell_ref`), `xlsx_malformed` (`order`), `xlsx_malformed` (`shared_string`), `xlsx_malformed` (`target`), `source_changed`. The JSON `outcome` is `unsupported` for the reasons of the record's `unsupported` list and `failed` otherwise. Each exits 1, with no Markdown and zero requests.
- **Trace:** one `FAILED stage=… reason=… error_class=…` with `check=` or `limit_kind=` where defined, then `FINISHED outcome=failed`. No cell text, name or path appears.

### AC-8 · Hostile workbooks are refused or disclosed within bounds

- **Verified by:** each run under `/usr/bin/time -l`, on:
  1. a sheet part declaring 512 MiB in under 1 MiB;
  2. a 2 MiB sheet part compressed more than 200:1;
  3. 10,001 members;
  4. three sheet parts of just under 256 MiB declared each, passing the ratio;
  5. 1,001 sheets;
  6. 5,000,001 cell elements;
  7. 2,000,001 shared strings;
  8. a sheet nested 65 elements deep;
  9. a sheet part with a DTD and an entity, one whose `<!DOCTYPE` straddles the 64 KiB chunk boundary, and a UTF-16 sheet part;
  10. a sheet whose only cells are `A1` and `XFD1048576`, with `dimension` `A1:XFD1048576`;
  11. with a page role on a loopback stub, a qualifying picture whose media part compresses at 1,024:1;
  12. external picture, hyperlink, external-link and connection targets;
  13. a macro-enabled workbook with a `vbaProject.bin` and an Excel 4.0 macro sheet;
  14. at the limit: 5,000,000 cell elements in one sheet;
  15. at the limit: a 64 MiB shared-strings part of characters outside the Basic Multilingual Plane;
  16. a shared string and an inline string of 40,000 `|` characters each, a text box of one 70,000-character paragraph, alt text of 40,000 characters, a hyperlink target of 3,000 characters, and a chart whose title is 3,000 characters;
  17. at the limit: one sheet of 1,900 inline strings of exactly 32,767 characters each, `|` with one hexadecimal digit, drawn from a fixed seed, after every 64 (so each string differs and the part compresses at about 50:1, under the ratio limit); and a CSV of 750 records of two comma-separated fields of exactly 32,767 characters each, `\` with a hexadecimal digit after every 64, so that the delimiter rule finds the comma.
- **Passes when:**
  - Runs 1–8 give `xlsx_limit` with `limit_kind=` `declared_size`, `ratio`, `members`, `stream_bytes`, `sheets`, `cells`, `shared_strings` and `depth` respectively; run 4 before any part is inflated, run 6 in the first pass.
  - Run 9 gives `xlsx_malformed` with `check=doctype` twice and `check=encoding`, and no entity is expanded.
  - Run 10 gives a table of 2 rows and 2 columns (`A`, `XFD`) in under 1 s.
  - Run 11 is read, and its picture is unread with `picture_limit` and not inflated.
  - Run 12's targets are counted and never fetched: a loopback listener receives no connection.
  - Run 13 is read; the macro part is never inflated and the macro sheet is never parsed.
  - Runs 14 and 15 are read: run 14 within 30 s, run 15 within 20 s.
  - Run 16 is read: both strings, the text box and the alt text are cut at 32,767 characters with ` …` and counted in `texts_cut`; each long text has 2,000 eligible characters and its remainder as a kept unit; the link is shown as text and counted in `links_dropped`; the chart is disclosed as not read before `chart_block` is called; no eligible line is over 20,000 characters.
  - Run 17 is read with no text cut, and its note is under 12 MiB plus 8 KiB.
  - Every other run finishes in under 20 s, and every run under 800 MiB of peak resident memory.
- **Trace:** `FAILED stage=inspect|read reason=xlsx_limit limit_kind=…` or `reason=xlsx_malformed check=…`.

### AC-9 · Fictional CSV files give the specified table under each dialect and encoding

- **Verified by:** `read_host_sheet.py --kind csv` on fixtures: the same 12 records with Russian and Kazakh text written with comma, semicolon, tab and pipe; with a `sep=;` line; in UTF-8, UTF-8 with a byte-order mark, UTF-16LE and UTF-16BE with byte-order marks; with CR LF, LF and CR line ends; the same records in Russian only, encoded in Windows-1251 with semicolons, with the setting unset and then `none`; a field with a delimiter, a doubled quote and a line break; `a,"b"c,d`; a stray quote inside an unquoted field; a form feed in a field; a blank line; a short and a long record; a one-column file; and a 50,001-record file.
- **Passes when:**
  - Every dialect and encoding variant of the 12 records gives the same body, and the header names its `source_encoding` and delimiter, `sep_line: true` for the `sep=` file.
  - The Windows-1251 file gives the body of its UTF-8 twin with `source_encoding: windows-1251`; with `none` it gives `csv_encoding_unsupported`.
  - The quoted field shows its delimiter, one `"` and a `<br>`; `a,"b"c,d` shows `bc` and counts `quote_irregular` 1; the stray quote is literal; the form feed is removed and counted under `controls_removed`.
  - The blank line's row number is skipped in the table; the short record leaves empty cells and the long one adds a column, with `ragged_rows` 2.
  - The one-column file is one column.
  - The 50,001-record file follows AC-3's large form for its one table, with its profile counting numbers written with `,` as numbers.
- **Trace:** `ROUTE_SELECTED kind=csv`, `CSV_DECODED encoding=…`, `CSV_DIALECT_CHOSEN delimiter=…`, `CSV_PARSED`, `CSV_KEPT_BUDGET`, `NOTE_RENDERED`, `FINISHED outcome=success`.

### AC-10 · CSV files that cannot be read are refused with stable reasons and within bounds

- **Verified by:** the scenario with `--kind csv` on: an empty file; a file of a byte-order mark and spaces; an XLSX renamed; UTF-16LE without a byte-order mark, of Russian text; the same of Kazakh text (`ә` is `D9 04`, not valid UTF-8); UTF-16LE with a byte-order mark and an odd byte count; a UTF-8 byte-order mark followed by invalid UTF-8; a non-UTF-8 file holding the byte `98`; a NUL in a UTF-8 field; an unterminated quoted field; a field of 1,048,577 characters; a record of 16,385 fields; 5,000,001 fields; `MEMORY_OS_CSV_LEGACY_ENCODING=koi8`; a wrong expected digest; and, accepted, 50 MiB of empty lines. Each under `/usr/bin/time -l`.
- **Passes when:** they give, in that order: `empty_source` twice, `csv_not_text` three times, `csv_encoding_unsupported` three times, `csv_not_text`, `csv_malformed` (`quote`), `csv_limit` with `field`, `columns` and `cells`, `csv_setting_invalid`, `source_changed`; the file of empty lines gives `empty_source` in under 20 s. Each exits 1, with no Markdown, in under 20 s and under 800 MiB.
- **Trace:** `FAILED stage=… reason=… error_class=… ?check= ?limit_kind=`, `FINISHED outcome=failed`.

### AC-11 · The log tells the story and matches its samples

- **Verified by:** a module test compares the events of the no-role and loopback-stub runs of AC-1 to AC-10 with `tests/fixtures/trace_samples/xlsx.txt` and `csv.txt`. A Verifier compares the real-model runs of AC-5 and AC-6 from their stderr, then reconstructs one successful and one failed run of each kind from stderr alone.
- **Passes when:** every emitted event matches its sample line, except keys the sample marks optional; every value matches its key's form in `tests/fixtures/host_vocabulary.json`, `state` the form `sheet_state` and `encoding` the form `text_encoding` (amended 2026-11-24); the Verifier's account of the stages, the route, the form of each sheet, the kept budget, the outcome and the last good boundary agrees with the JSON result; no line holds cell text, a sheet name, a file name or a path.
- **Trace:** as sampled.

### AC-12 · Stage B: watched workbooks and CSV files are published and described through the host

Applies once SPEC-013's slices are in place.
- **Verified by:** `scenarios/check_watched_xlsx.py` and `scenarios/check_watched_csv.py` place the main, picture and 50,001-row fixtures in a watched Knowledge OS folder, with the real page and text roles. The fixtures carry distinct sentinels in a visible cell, a hidden sheet, a very hidden sheet, a comment, a picture's pixels, a kept row of the large sheet, the file name and a header. The drivers read each note through the service API and through the offline reader. They also place a `.xlsm` copy, a stand-in `.xls`, a DOCX renamed `.xlsx`, a `.tsv` export in UTF-16LE and a Windows-1251 `.csv`.
- **Passes when:**
  - Each readable item is final with convert `done` and describe `described`, and its note is a compact note of the version the shared writer writes, with Brief and Contents.
  - The text requests contain the visible-cell, hidden-sheet and very-hidden-sheet sentinels, and none of the comment, picture, kept-row, file-name and header sentinels.
  - The shared offline reader accepts each note through `eligible_runs`, and no evidence falls inside a reading or kept text.
  - Host, HTTP, SQLite and the export agree on each note's SHA-256.
  - The `.xlsm` is described like the `.xlsx`; the `.xls` gives `xlsx_legacy_binary` and the renamed DOCX `xlsx_not_workbook`, both `unsupported`; the `.tsv` is read with `delimiter: tab`; the Windows-1251 file is described with `source_encoding: windows-1251`.
- **Trace:** `CANDIDATE_SELECTED kind=xlsx|csv`, `RECEIPT_COMMITTED kind=…`, `PROVENANCE_VERIFIED`, `RESULT_COMMITTED step=describe outcome=done`. The host drops no line.

### AC-13 · Stage B: changed bytes never reach the text model, and other formats are unchanged

- **Verified by:** a watched workbook and a watched CSV whose bytes are replaced between conversion and description; a watched Windows-1251 CSV whose service is restarted with `MEMORY_OS_CSV_LEGACY_ENCODING=none` between conversion and description; then SPEC-013's AC-1 to AC-3 replay on the merged code.
- **Passes when:** description fails with `xlsx_note_invalid`, `csv_note_invalid` or `source_changed`, the base note stays, and zero text requests are sent. PDF, text, speech and the formats merged before keep their goldens.
- **Trace:** `DESCRIPTION_FAILED reason=xlsx_note_invalid|csv_note_invalid|source_changed phase=provenance`.

The four criteria below were added by the pre-merge review amendment of 2026-11-24. They belong to stage A. Each "Fails before" line says what the code as reviewed did on the same input, so a test of the criterion fails before the fix and passes after it.

### AC-14 · Cell values, counters and the sheet state follow the amended cell rules

- **Verified by:** `read_host_sheet.py --kind xlsx`, with no model role, on `review.xlsx`, written by `scenarios/sheet_fixtures.py` with its expected values by hand. It holds:
  - sheet 1, a worksheet with: in `General`, cells whose `v` is each `v` of the example table under "`General`" (`123456789012`, `987654321098`, `100000000001`, `-123456789012`, `-12345678901`, `999999999999999`, `1.23456789012E+11`, `123456789012.0`, `123456789012345.6`, `123456789012.5`, `-12345678901.5`, `1E15`, `999999999999999.9`, `1234567890123456`), and the same `-123456789012` and `123456789012345.6` under `[Blue]General` and under a code past the caps; the cells `<c t="s"/>`, `<c t="s"><v></v></c>` and `<c t="s"><v> </v></c>`; an empty shared string under `"Code: "@` in a column with no other value, and another in a column that holds a value in another row; `45658.999999` under `yyyy-mm-dd` and under `yyyy-mm-dd hh:mm`, and `45658.9999999999` under `yyyy-mm-dd`; a `t="e"` value of `#N/A`, U+0085 and `x`; a `t="d"` value `2025-01-02_x0001_`; a number cell whose `v` is `1_0` followed by U+0085; a cell `0.5` whose style's `numFmtId` 164 is defined only in a `dxfs/dxf/numFmt` (`0.00%`); and a merged range `A20:D20` whose `A20` holds `7`, whose covered `B20` is a formula with the cached `v` `1_0`, whose covered `C20` is the inline string `a_x0001_b`, and whose covered `D20` is a formula with no cached value;
  - sheet 2 with `state="x y=1"`, sheet 3 with `state="HIDDEN"`, sheet 4 with `state="hidden"` and sheet 5 with `state="veryHidden"`, each with one value;
  - and two one-sheet workbooks: one with `<row r="2"><c r="A5">`, one with a row without `r` after row 1 that holds `<c r="A3">`.
- **Passes when:**
  - The `General` cells show, in that order, `123456789012`, `987654321098`, `100000000001`, `-123456789012`, `-12345678901`, `999999999999999`, `123456789012`, `123456789012`, `123456789012346`, `1.23457E+11`, `-1.2346E+10`, `1E+15`, `1E+15` and `1.23457E+15`; under `[Blue]General` and under the over-cap code, `-123456789012` and `123456789012346`.
  - The workbook is read, and the three cells with an empty `v` are empty.
  - Neither empty shared string shows anything: the column with no other value is absent from the table, the other column's cell is empty in that row, and `Code:` occurs nowhere in the note.
  - The dates show `2025-01-01`, `2025-01-02 00:00` and `2025-01-02`.
  - The error cell shows `#N/A` and `x` within one table row; the `d` cell shows `2025-01-02`; the invalid number shows `1_0`; no byte of the note is U+0085 or U+0001; sheet 1's controls add 3 to `controls_removed`, and the invalid number adds 1 to `values_invalid`.
  - The `0.5` cell shows `0.5`.
  - The merged range shows `7`; `merged_hidden_values` is 2 (`D20` holds no value), and `B20`, `C20` and `D20` add nothing to `formulas`, `formulas_without_value`, `values_invalid` or `controls_removed`: the summary equals the counts of the other cells alone, written by hand.
  - Sheets 2 and 3 have headings with no mark and are counted under neither `hidden_sheets` nor `very_hidden_sheets`; sheets 4 and 5 are marked `hidden` and `very hidden`; `hidden_sheets` and `very_hidden_sheets` are 1 each.
  - The two one-sheet workbooks give `xlsx_malformed` with `check=order`, exit 1, with no Markdown.
- **Fails before:** the workbook was refused with `xlsx_malformed check=shared_string` because of `<c t="s"/>`; with those three cells removed, `-123456789012`, `-12345678901`, `1.23456789012E+11` and `123456789012345.6` in `General` showed `-1.2346E+11`, `-1.2346E+10`, `1.23457E+11` and `1.23457E+14`, `0.5` showed `50.00%`, `45658.999999` showed `2025-01-02` under `yyyy-mm-dd`, U+0085 reached the note, the covered cells added to `formulas`, `formulas_without_value`, `values_invalid` and `controls_removed`, the trace carried `state=x y=1` with a forged key, and `<row r="2"><c r="A5">` was read into row 2 (observed 2026-11-24 on equivalent small fixtures).
- **Trace:** five `XLSX_SHEET_READ` lines with `state=visible`, `other`, `other`, `hidden` and `veryHidden`, no other key than the sample's, each `state` value matching the form `sheet_state`; for the refusals, `FAILED stage=read reason=xlsx_malformed check=order`.

### AC-15 · Number-format codes stay within their caps, and a display never fails a conversion

- **Verified by:** `read_host_sheet.py --kind xlsx`, with no model role, on `formats.xlsx`, one sheet whose cells have these codes:
  1. `0"` and 253 `x` and `"`, 256 characters, on `5`;
  2. a code at every cap, 255 characters: `0.`, 31 `0`, `%%%%`, then 216 `x` in quotes, on `1` and on `-1.7976931348623157E308`;
  3. `0.` and 32 `0` (33 placeholders) on `1.5`;
  4. `0%%%%%` (five `%`) on `0.5`, and `0%%%%` on `0.5`;
  5. `0.` and 70,000 `0` on `1E300`;
  6. 255 `@` as the only section, on an inline string of 32,767 `y`;

  and, under `/usr/bin/time -l`, a sheet of 1,000,000 number cells under code 2, whose values cycle through ten values from `-1.7976931348623157E308` to `1.7976931348623157E308`.
- **Passes when:**
  - Codes 1, 3, the five-`%` code and code 5 show `5`, `1.5`, `0.5` and `1E+300` by the `General` rule, and `formats_unsupported` is 4.
  - Code 2 is applied and not counted: on `1` it shows `100000000.`, 31 `0`, `%%%%` and the 216 `x`; on the negative value it shows `-179769313486232`, 302 `0`, `.`, 31 `0`, `%%%%` and the 216 `x`. The four-`%` code shows `50000000%%%%`.
  - Code 6's display is cut at 32,767 characters with ` …` and counted once under `texts_cut`; the cell then follows "Long cells"; the note is under 100,000 bytes.
  - No run gives `unexpected_error`; each gives `outcome: done`.
  - The 1,000,000-cell sheet converts in under 60 s and under 800 MiB, with `formats_unsupported` 0.
- **Fails before:** code 5 gave `unexpected_error` from `decimal.InvalidOperation`; code 6 alone made an 8,357,012-byte note; codes 1, 3 and the five-`%` code were applied (`5xxx…`, `1.5` with 32 decimals, `5000000000%%%%%`); `formats_unsupported` was 0 (observed 2026-11-24). The 1,000,000-cell sheet under a 240-character code took 31.6 to 35.1 s and at most 340 MiB as built, which bounds what the caps leave.
- **Trace:** `FINISHED outcome=success` for each; no `FAILED`.

### AC-16 · Merged ranges, hidden columns, elements, styles and picture anchors at their limits cost bounded time

- **Verified by:** each run under `/usr/bin/time -l` through `scenarios/check_sheet_limits.py`, with no model role unless said, on:
  1. one sheet with 16,384 one-column merged ranges `A1:A1048576` to `XFD1:XFD1048576`, rows 1 to 61 of 16,384 number cells each, then 1,000,000 empty `row` elements numbered 62 to 1,000,061;
  2. one sheet with 100,000 merged ranges, all `A1:B2`, and one value;
  3. one sheet with 100,000 disjoint merged ranges `A1:B1` to `A100000:B100000` and a value in `A` and in `B` of each row;
  4. one sheet with 1,000,000 `col` elements `min="16384" max="16384" hidden="1"`, with a `width` that varies so the part stays under the ratio limit, and one row of 16,384 values;
  5. a workbook whose streamed parts hold exactly 30,000,000 elements, almost all of them small elements after `sheetData`, with a varying byte every 64 bytes so the part stays under the ratio limit; and the same with 30,000,001;
  6. a styles part with 4,096 distinct `numFmt` of 255 characters each and 65,536 `xf` in `cellXfs`, and one sheet of 65,536 number cells, each of another style; the same with 4,097 `numFmt`; and with 65,537 `xf`;
  7. one drawing of 10,000 pictures sharing one media part, each anchored from `A1` to `XFD1048576`, over a sheet of 100,000 rows of 10 values: once with no role, and once with a page role on a loopback stub that answers validly and records each request.
- **Passes when:**
  - Run 1 is read in under 30 s: `merged_ranges` 16,384, `merged_hidden_values` 983,040 (rows 2 to 61), and row 1 shown with its 16,384 values.
  - Run 2 gives `xlsx_malformed` with `check=merge` in under 5 s, with no `XLSX_SHEET_READ` before the `FAILED` line.
  - Run 3 is read in under 20 s: `merged_ranges` 100,000, `merged_hidden_values` 100,000, columns `A` and `B` shown (a covered value marks its column, "Shown rows and columns") with every `B` cell empty.
  - Run 4 is read in under 20 s, with `hidden_columns` 1.
  - Run 5 at the limit is read in under 45 s; over it gives `xlsx_limit` with `limit_kind=elements` in under 20 s, with no `XLSX_SHEET_READ` before the `FAILED` line.
  - Run 6 at the limits is read in under 20 s, each cell shown by its own code; over either limit it gives `xlsx_limit` with `limit_kind=styles`.
  - Run 7 is read in under 30 s both times. With the stub, exactly one request is made (the other pictures share its media part and are repeats), and its native text is the shown text of rows 1 to 64 under the anchor, row by row, cells joined by ` | `, cut at 2,000 characters, written by hand.
  - Every run stays under 800 MiB.
- **Fails before:** runs 2, 5 and 6 over the limits were read, not refused; run 1's cost grows with the square of the open ranges (4,000 ranges over 61 rows of 4,000 cells took 8.9 s, so 16,384 of them about 17 times as much, some 150 s, before each of the 1,000,000 empty rows rebuilds an open set of 16,384 ranges); run 4's grows with the entries (20,000 took 6.0 s, so 1,000,000 about 300 s); run 7's grows with pictures times rows (found by reading, not measured). Measured 2026-11-24 on the code as reviewed.
- **Trace:** `XLSX_SHEET_SCANNED … merges=…`; for refusals `FAILED stage=read reason=xlsx_malformed check=merge` or `reason=xlsx_limit limit_kind=elements|styles`.

### AC-17 · The owner's semicolon CSV with decimal commas is split by semicolons, UTF-32 is refused, and the trace counts records

- **Verified by:** `read_host_sheet.py --kind csv` on:
  1. 30 records `DD.02.2025;NNNN,50;NN,30` with CR LF, no header, ASCII only;
  2. the same records with a fourth field `Оплата, аванс`, encoded in Windows-1251, with the setting unset;
  3. 30 records `NNNN,50;12,30;7,5`;
  4. `1,2,3` and `4,5,6`;
  5. `a,b`, two empty lines, then `c,d`;
  6. Russian text in UTF-32LE with its byte-order mark, and in UTF-32BE with its byte-order mark;
  7. 30 records `Иванов, И.;Оплата, аванс;NNNN,50`, encoded in Windows-1251;
  8. 30 records `N,N.5,N,ok; checked` (a comma file whose last field holds a `;`);
  9. 30 records `N,N.5,N,a|b` (a comma file whose last field holds a `|`);

  and AC-9's fixtures again.
- **Passes when:**
  - File 1 has `delimiter: semicolon`, `source_encoding: utf-8` and three columns; its cells show the amounts as written, such as `1000,50` and `10,30`.
  - File 2 has `delimiter: semicolon`, `source_encoding: windows-1251` and four columns, with `Оплата, аванс` in one cell.
  - File 3 has `delimiter: semicolon` and three columns; file 4 has `delimiter: comma` and three columns.
  - File 7 has `delimiter: semicolon`, `source_encoding: windows-1251` and three columns, with `Иванов, И.` and `Оплата, аванс` each in one cell.
  - Files 8 and 9 have `delimiter: comma` and four columns, with `ok; checked` and `a|b` each in one cell.
  - File 5's trace has `CSV_PARSED records=4 rows=2`.
  - Both files 6 give `csv_encoding_unsupported`, exit 1, with no Markdown.
  - AC-9's fixtures keep the delimiters AC-9 names.
  - Every `CSV_DECODED encoding=` value matches the form `text_encoding`.
- **Fails before:** files 1, 2, 3 and 7 were split by the comma; file 5 gave `records=2`; the UTF-32LE file was read as `utf-16-le`, and the UTF-32BE file gave `csv_not_text` (observed 2026-11-24).
- **Trace:** `CSV_DIALECT_CHOSEN delimiter=semicolon` for files 1 to 3 and 7 and `delimiter=comma` for files 4, 8 and 9, `CSV_PARSED records=… rows=…`, and for files 6 `FAILED stage=… reason=csv_encoding_unsupported`. Files 8 and 9 already passed on the code as reviewed; they are here because the first draft of the rule would have broken them.

### AC-18 · A picture is read in the workbook's language, from one code computed from its cells

- **Verified by:**
  - `scenarios/sheet_fixtures.py NEW_DIR` also writes these invented workbooks. Each holds, on sheet 1, the wordless figure of SPEC-014 AC-14: an invented PNG drawing that holds only the letters `a`–`h`, `S`, `K` and `V`, anchored over cells and large enough to qualify.
    1. **Russian:** 8 rows of 6 text cells, short Russian phrases, 496 letters, all Cyrillic (measured: `language_hint` gives `ru`).
    2. **English:** 8 rows of 6 text cells, short English phrases, 672 letters (measured: `en`).
    3. **Too little text:** 4 Russian text cells of 125 letters in all (below the floor: no hint).
    4. **Left out:** fixture 1's cells; a column of 24 numbers in the format `0 "pcs"` (shown `0 pcs` to `23 pcs`); a column of 24 booleans; the sheet named `Sheet1`; the figure with the alt text `A picture containing diagram`. Read as "Which text" states, the text has 496 Cyrillic letters and gives `ru`. Read with the numbers' shown text, the booleans and the sheet name, it has 496 Cyrillic and 185 Latin letters and gives no hint.
    5. **Two pictures and a copy:** fixture 1 with a second sheet that holds a second, different wordless drawing and the first drawing's bytes stored again in another media part.
    6. **No picture:** fixture 1's cells alone, and AC-9's CSV files.

    The writer computes `language_hint` over the texts it writes, joined as "Which text" reads them, and, for fixture 4, over the same texts with the numbers' shown text, the booleans and the sheet name. It refuses to write a fixture whose results differ from the ones stated here.
  - A module test runs the reader with a stub page reader that records the `language` of each request, and a spy that counts the calls of `language_hint`. It runs fixtures 1 to 6 with no setting, and fixture 3 again with roles carrying `visual_language="kk"`.
  - `read_host_sheet.py --kind xlsx` with the real page model (`gpt-6.1-terra`), twice each on fixtures 1 and 2, then `--reverify` on each saved result.
  - With no setting, an observer of the transport on fixture 3. Fixture 6 and AC-1's fixtures with no page role. Both are compared with the reference copy: the code before this amendment, whose source-tree digest the task records.
- **Passes when:**
  - The stub records `ru` for fixture 1, `en` for 2, none for 3 with no setting and `kk` with the setting, and `ru` for 4.
  - Fixture 5 makes two requests, both `ru`, and the copy is reused with no request (`PAGE_MODEL_ACCEPTED … reused=1`).
  - `language_hint` is called once per conversion on fixtures 1 to 5, and not at all on fixture 6, on a CSV file or with no page role.
  - In both real runs of fixture 1, the accepted reading has more Cyrillic than Latin letters, the letters `a`–`h`, `S`, `K` and `V` aside. In both real runs of fixture 2, it has no Cyrillic letter. A run ending `model_unreachable` is not counted and is run again; after 3 such runs the criterion is reported pending.
  - Each `--reverify` reproduces the saved note, with no request.
  - Fixture 3's mixed request body with no setting is byte-identical to the reference copy's on the same file.
  - The notes, spans and provenance of fixture 6 (the CSV files included) and of AC-1's fixtures with no page role are byte-identical to the reference copy's, and their traces have no `PAGE_MODEL_*` line.
- **Trace:** `PAGE_MODEL_STARTED picture=1 mode=mixed language=ru transcription=none` for fixture 1 (`picture=` is the sheet ordinal), `language=en` for fixture 2, `language=none` for fixture 3 with no setting and `language=kk` with it.

### AC-19 · A text scan inside a sheet gets one transcription after the mixed reader abstains

- **Verified by:** upload a fictional workbook with a qualifying text-only scan and a code present only in its pixels. Open its Note in the host, compare the Markdown with the note HTTP response and the stored conversion for the same digest and epoch, and inspect the correlated trace. Exercise the configured real page model on the fictional scan. Use a controlled page role on the same route for repeatable abstention, refusals, request boundaries and literal text. Use `scenarios/read_host_sheet.py SOURCE SHA256 --kind xlsx` and its `--reverify SAVED_RESULT_JSON` option to check saved results.
  - For decode counts, invoke `memory_os.sheet_reader.read_host_xlsx` with an observer around the real normalizer that counts calls and returns its result. Compare `SheetResult.reading_ranges` from this call and from `reverify_xlsx` against the byte positions between delimiters in the saved Markdown body.
  - For the denied-sheet and cache checks, pass explicit test `roles=` with an allowed digest and sheet list to the library reader, or use an authorized restricted OpenAI configuration on the real route. The public restricted configuration checks the approved OpenAI endpoint; the controlled loopback role is a library test fixture.
- **Passes when:**
  - After a mixed abstention, one decode and two requests deliver the pixel-only code inside its picture's delimiters. Both calls use the same normalized image, sheet ordinal and language (a workbook hint, the configured fallback, or none per AC-18). No native workbook text or previous answer enters the request. The code appears only in the ineligible picture reading. A controlled scan containing a heading, link and delimiter lookalike preserves their visible text and line breaks without introducing Markdown structure. The stored reading equals the bytes of its UTF-8 body range after decoding.
  - A mixed acceptance, transport/validation failure or `native_text_repeated` triggers no scan. Two abstentions or a blank scan leave one unread picture with `model_abstained`. A scan transport failure keeps that failure's reason. Fifteen preceding accepted mixed requests followed by one mixed abstention yield exactly 16 dispatched requests, with `model_budget` on the attempted fallback and no later dispatch. Existing time, decode and output limits also apply. A picture with no page role or a denied sheet sends nothing.
  - A same-part placement after a successful scan gets only the duplicate line. Identical bytes in another admitted part reuse the accepted scan with zero additional decodes or requests, one reading at the new placement and identical literal bytes. A distinct part on a denied sheet gets no cached text. An earlier refusal gives no cache hit.
  - Re-verifying a new scan result without a model reproduces its Markdown, spans, reading ranges and provenance. Altering its saved reading alone yields `xlsx_note_invalid`. Saved pre-amendment results for a mixed acceptance and an abstention still match their original bytes. For picture-free and no-role XLSX, for a mixed acceptance with the same answer, and for CSV, Markdown, spans and provenance match the baseline on the same inputs and settings.
- **Trace:** on the real host correlate `XLSX_PICTURE_DECIDED` with `PAGE_MODEL_STARTED mode=mixed`, `PAGE_MODEL_REFUSED reason=model_abstained`, then the admitted `PAGE_MODEL_STARTED mode=scan` with the same `picture` (sheet ordinal), `language` and `transcription=none`. A successful scan gives `PAGE_MODEL_ACCEPTED` and one `XLSX_PICTURE_READ` with the character count of the placed reading. Scan reuse gives `PAGE_MODEL_ACCEPTED mode=scan reused=1`. For a request refused before dispatch, use the existing session refusal summary. The trace carries counts and fixed reason codes and excludes workbook and transcription text.

## Scope of change

**Embedded scan amendment (2026-11-26).** The XLSX picture loop in `src/memory_os/sheet_reader.py`, spreadsheet-specific fixtures, regression tests and scenario evidence. It uses the existing visual session, escaping helper, renderer, census, provenance and re-verification contract. Its implementation requires no change to shared visual, Markdown or host code, other formats, model selection, dependencies or enrichment.

**Stage A, new files only:**
- `src/memory_os/converters/xlsx_package.py`: the streaming part reader, its limits and the translation of PPTX's reasons;
- `src/memory_os/converters/xlsx.py`: workbook, styles and number formats, cells, drawings, chart filling, the two passes, the XLSX native layer;
- `src/memory_os/converters/csv_table.py`: decoding with the legacy-encoding setting, dialect and records;
- `src/memory_os/converters/sheet_render.py`: escaping, tables, row blocks, column groups, long cells and long text, forms, the profile, the kept budget, note, spans and header, shared by both kinds;
- `src/memory_os/sheet_reader.py`: `read_host_xlsx`, `read_host_csv`, `reverify_xlsx`, `reverify_csv` and the picture calls;
- `scenarios/read_host_sheet.py`, `scenarios/sheet_fixtures.py` and the scenario record;
- `tests/test_sheet_*.py`, `tests/fixtures/trace_samples/xlsx.txt` and `csv.txt`;
- `pyproject.toml`'s `dev` group gains `openpyxl==3.1.5` (with `et-xmlfile`), and `uv.lock` is regenerated for it, under SPEC-013's merge rule. No runtime dependency is added.

**Imported, not edited:** `converters/pptx_package.py` (`classify_container`, `Package`, `PptxError`), `converters/pptx.py` (`chart_block` as fixed by PPTX's escaping change, `paragraphs`), `markdown_escape.py` (`escape_inline`, `escape_block`, moved there by PPTX's Implementer), `visual_input.py`, `reader.py`'s helpers, `model_roles.py`. Nothing else is edited by this work: `door*.py`, `routes.py`, `reader.py`, `notes.py`, `model_roles.py`, `section_*.py`, `text_*.py`, `visual_*.py`, `pptx*.py`, `speech/*`, `../server/*`, `MAP.md` and the runtime dependencies stay as they are. The fix of `chart_block` is PPTX's own change, merged into the XLSX code.

**The pre-merge amendment (2026-11-24)** changes only stage A's own files: `xlsx.py`, `xlsx_values.py`, `xlsx_package.py` (the element count), `csv_table.py`, `sheet_render.py` where the display cap needs it, `sheet_reader.py`, `scenarios/sheet_fixtures.py` (`review.xlsx`, `formats.xlsx` and the CSV files of AC-17), `scenarios/check_sheet_limits.py` (AC-16's runs), the `tests/test_sheet_*.py`, the trace samples, and in `tests/fixtures/host_vocabulary.json` the two forms `sheet_state` and `text_encoding` and the keys `state` and `encoding` that use them. The host's own sets learn the two forms in the deferred host step. Each criterion's test asserts the one value this specification gives; a test that accepts either of two outcomes is rewritten. Code left unused by these rules (the module-level format table) is removed, not kept beside the new path. The `General` fast path for whole numbers is replaced by the Q-034 rule, applied to the 15-digit value inside the `General` rule itself and tested through the converter, so the keyword, the no-format case and every fallback share it.

**Stage B:** the two format record files and their list lines; the two host files and their table lines; `scenarios/check_watched_xlsx.py`, `scenarios/check_watched_csv.py` and MAP rows, under SPEC-013's merge rule.

**Must keep working:** every existing regression and watched-folder scenario, PPTX's tests on the merged copy unchanged except the expected chart label `column` of the shared `chart_block` fix, and in stage B SPEC-013's goldens.

**Reused, honestly counted.**
- Imported from PPTX: the guarded package (247 lines) and the chart and paragraph reading (about 180 lines of `pptx.py`).
- Shared: the picture input and visual reading (SPEC-014); description (the `fragments` adapter, discovery, synthesis and the compact-note wire, about 3,200 lines); the worker, store, HTTP service and host (about 1,900 lines).
- New: the streaming reader, the two-pass spreadsheet walk with number formats, dates and chart filling, the CSV decoding, dialect and parser, the shared table renderer with forms, profile and kept budget, the reader and scenario, the fixture writer and tests. Estimate: 2,000 to 2,600 lines with tests. Of the format-specific layer, about a fifth is reused; of everything that runs for a spreadsheet, most of it is.

**What a reader loses:**
- the exact stored value in cells (shown as displayed; it stays in the profile's ranges and chart tables),  the viewer's own separators and currency of built-in formats, colours, conditional sections and fractions (shown by `General`), and formula text;
- comments, threaded comments, headers and footers (counted);
- data validation lists, conditional formats, defined names, Excel table and pivot definitions;
- pictures placed in cells, linked data types, `cx` charts, shapes without text, SmartArt and connectors in sheets;
- macro and dialog sheets, external links and connections (never followed);
- EMF, WMF and SVG-only pictures, pictures beyond the budget and decorative ones;
- rows and long text past the kept budget (about 74,000 rows of 10 columns for one large sheet), disclosed;
- Strict, binary (`.xlsb`) and legacy `.xls` workbooks, workbooks with overlapping merged ranges or past the element and style budgets (amended 2026-11-24), and CSV in a legacy encoding other than Windows-1251 or in UTF-32;
- workbooks over 50 MiB, refused with `source_limit` by the document lane.

## Open questions

- **Amended after the owner's choice Q-027, 2026-11-23 (status back to `draft`).** Numbers are shown as their format displays them: sections, decimals and rounding, percent, U+202F grouping and scaling, scientific, literal text and units; `General` within 11 characters; conditions and fractions fall back to `General` and are counted. Dates stay in ISO order and follow their format's units. The exact value stays only in the profile's ranges and in chart tables, which keep their cached values. A column chart is labelled `column`; that fix is in the shared `chart_block` and changes PPTX notes. The converter ID becomes `xlsx-ooxml/2`. AC-1 and AC-2 are restated with display values, so the criteria change meaning for numbers and times, and built code changes. CSV is unchanged.
- [non-blocking] **For the owner: chart values through their number format?** Chart tables keep the cache's exact values (`0.688…` where the cell shows `68.8%`). Formatting them is a change of the shared `chart_block`, which PPTX uses too. Recommendation: format them later, in one change for both formats, if he wants charts to read like their cells.

- **Clarified 2026-11-23 (from the stage A acceptance).**
  - The column profile is cut into 8,192-byte row blocks like any table. A profile of 256 columns of `|`-heavy text made one eligible run of 102,453 characters, over SPEC-018's 60,000-character window. AC-3 gains a 300-column case.
  - AC-3's form switch uses seven sheets: six in full form, the seventh in large form. Five sheets of about 232 KB each all fit the 1,500,000-byte cells budget.
  - The picture effect on K is restated. It is 160 bytes for a picture without alt text; an alt-text line is a drawing block in N and adds its own bytes, observed 177 in all. The picture case uses a workbook twin of the CSV (Finding 31).
  - Findings 29 and 30: a limit of 20,000 drawing objects bounds the disclosure lines in N, now about 4 MB at most. Units count the prefix at 6 digits, as N does.
  - The criteria keep their meaning; AC-3's fixtures and cases are restated.

- **Clarified 2026-11-23 (from the stage A build; fixtures and one rule).**
  - AC-3's 300-sheet workbook has 1,600 rows per sheet: 2,000 rows made 6,000,000 cells, over `limit_kind=cells`.
  - AC-8 run 17's strings carry a hexadecimal digit after every 64 characters, because 32,767 identical `|` compressed at about 1,000:1 and were refused with `limit_kind=ratio`. Its CSV uses `\` and comma-separated pairs, because fields of `|` made the pipe the delimiter.
  - The East Asian built-in format ids were checked against ECMA-376 Part 1, §18.8.30 (the docx4java rendering of the standard, read 2026-11-23). The earlier list called 34 date and 35 time, but both depend on the locale, as do 52, 53, 55 and 56, and the file does not record which locale wrote it. Those six are now shown by the `General` rule (wording aligned with "Built-in ids" after Q-027) and counted under the new summary key `formats_ambiguous`.
  - The criteria keep their meaning: no criterion names these ids, and the new key is zero in every fixture.

- **Clarified 2026-11-23 (wording only).** SPEC-020 moves the shared compact-note writer from `section_map_version: 3` to 4 for everything it packages, and readers keep reading 3. "Stage B", AC-12 and "Reused, honestly counted" no longer pin version 3: they name the version the shared writer writes. No behaviour or criterion of this specification changes.

- **Closed by the owner ([Q-026](../archive/OWNER.md), 2026-11-23): large sheets.** Option (C): summary for the text model, then every row kept in the note but not sent. Written into "Large sheets"; the budgets are now the workbook's 1,500,000 eligible bytes and the kept budget K, whose base note stays under about 12 MiB, as the owner was told.
- **Closed by the owner ([Q-026](../archive/OWNER.md), 2026-11-23): CSV in Windows-1251.** Read, not refused: a CSV that is not valid UTF-8 and has no byte-order mark is decoded as Windows-1251 under `MEMORY_OS_CSV_LEGACY_ENCODING`, on by default, recorded as `source_encoding` and bound by re-derivation. Written into "CSV, Admission and decoding".
- [non-blocking] **For the owner: show spreadsheet comments?** They are counted and not shown, as Word comments are (Q-022). Notes in cells often explain a figure. Recommendation: as specified now; showing them later, as a block after the table without author names, is one rule.
- [non-blocking] **For the owner: register `.xls` under the spreadsheet kind?** It is specified so that an old workbook gets `xlsx_legacy_binary` (unsupported) instead of the unclaimed `not_pdf`. Recommendation: yes, it tells the user what to do (save as `.xlsx`).
- [non-blocking] **Dependency, the picture kinds.** XLSX starts in `mixed` mode and may transcribe an abstained picture under AC-19. If the other formats opt into SPEC-014's `describe` mode, XLSX follows by the same amendment.
- [non-blocking] **Dependency, the shared escaping.** SPEC-019 relies on `markdown_escape.py` and on `chart_block` escaping all chart text (SPEC-016's amended rule, Findings 6 and 8). AC-1 and AC-2 are accepted only after that change is merged into the XLSX code.
- [non-blocking] **For the Orchestrator, a later clean-up.** The generic parts of `pptx_package.py` and `pptx.chart_block` could move to neutral shared files (`ooxml_package.py`, `ooxml_chart.py`) with one neutral error class. Nothing in this specification needs it. If done, it is the Orchestrator's own small task after PPTX and XLSX are both on main, changing both formats' imports in one commit, accepted by both formats' fixtures and SPEC-013's goldens unchanged.
- [non-blocking] **For the owner: a private run on his own workbooks** after stage A, as for PPTX: restricted mode, an approved digest and sheet list, counts and findings only in the repository.

- Read 2026-11-23 by a Verifier (Opus), once, with one confirmation of each round of answers. The code was read in the built PPTX converter with its committed fixes, together with PPTX's escaping change then in progress (`markdown_escape.py`; `chart_block` escaping through it). The two rounds raised 28 findings, 11 of them blocking. All 28 were answered in the text and in DEC-020, and I removed them. Measured outside the repository:
  - `cp1251` and UTF-16 decoding;
  - two passes over 5,000,000 cells: 13.9 s at 51 MiB, without rendering;
  - the shared escaping: about 90 bytes per character, which the 32,767-character text limit now bounds.

  Checked by reading:
  - K's bound and its independence from readings;
  - the units of the kept text;
  - the two budgets, and the order of work they need;
  - AC-10's 15 fixtures against its 15 outcomes.

  Status set to `ready`. Findings 29–31, raised by the last check, were later answered in the text and removed; Finding 32 stays below.
- [non-blocking] **Finding 32 · The chart guard sits at SPEC-018's edge.** A placed chart block may hold up to 60,000 characters. SPEC-018 measured that a 60,000-character block followed by one blank line already ends `section_map_limit`. Setting the after-guard at 50,000 characters keeps a margin, as the row blocks have.

- Q-027 amendment read 2026-11-23 by the same Verifier (Opus), once, with two confirmations. The reading was of the amendment and the lines it changes, against Excel's display rules and ECMA-376's built-in codes, worked by hand on exact decimals. It raised 11 findings (33–43), 4 of them blocking (33, 34, 35, 41). All 11 were answered in the text, and I removed them.
  - Every new AC-1 value was recomputed from the rules. Among them: `1 234.57` for `#,##0,.00` and `12.3` for `0,.0`; `1.00E+01` and `1.0E+6` for the carry; `values_hidden` 2.
  - The built `xlsx_values.py` still has the pre-amendment rule; it must be rebuilt before AC-1 and AC-2 can pass.
  - Status set to `ready`.

- **Amended 2026-11-24 (pre-merge review; status back to `draft`).** Two reviewers read the built converter before it was merged; the Orchestrator's decisions on their XLSX and CSV findings are written into the text, each marked "(amended 2026-11-24)", and summed up under "What we build". Blocking: the sheet state (B1), caps on number-format codes and on a display (B2), `General` for 12 to 15 digits (B3), the empty shared-string cell (B4), merged ranges (B5), hidden columns (B6), and the CSV delimiter for a semicolon file with decimal commas. Non-blocking: `numFmt` inside `dxfs`, the UTF-32 byte-order mark, `records=`, a text section on an empty text, covered cells and counters, controls in values shown as written, a cell's row, date-only rounding, the parsed-code table, the element budget, and the vocabulary forms of `state` and `encoding`. Added while amending: the bound on a picture's native text, and the styles caps. New criteria AC-14 to AC-17; AC-11 also checks the vocabulary forms. The "Fails before" lines of AC-14, AC-15 and AC-17 were observed on the code as reviewed, on these fixtures or equivalent small ones; AC-16's were measured at smaller sizes and scaled (runs 1 and 4) or read in the code (runs 2, 5, 6 and 7). The criteria AC-1 to AC-13 keep their meaning: no value they name changes. Measured with the module's Python from a scratch directory: the `General` examples, the displays of AC-15, the per-cell costs, the end-to-end runs of 1,000,000 and 5,000,000 cells, the merged-range and hidden-column growth, the 10,000,000-element sheet, and a prototype of the delimiter rule over AC-9's files and the owner's three examples.
- **Closed by the owner ([Q-034](../archive/OWNER.md), 2026-11-24): identifiers stored as numbers.** Option «Все цифры» (all digits): a whole number of up to 15 digits is written in full under `General`. Written into "`General`".
- [non-blocking] **Overlapping merged ranges are refused, not repaired.** Excel offers to repair such a file and drops merges. Ignoring the later of two overlapping ranges would keep the note but make the result depend on which range is "later"; refusing is one rule and says what is wrong. Revisit if a real workbook is refused for it.
- [non-blocking] **The cost of a formatted cell.** A number under a format costs 6 to 45 µs to display, so a workbook at the cells limit under a common format takes about a minute and under a code at every cap about three minutes, inside the 20-minute conversion limit. A table of displays keyed by style and stored text would cut the common case; not needed for any criterion.
- **Reading of the pre-merge amendment, 2026-11-24 (status stays `draft`).** A Verifier read the amendment and raised 4 blocking findings and 3 non-blocking ones, answered in the text:
  - B-1: the owner chose all digits for whole numbers ([Q-034](../archive/OWNER.md), «Все цифры»). "`General`" now writes a whole 15-digit value below `1E15` in full, wherever the `General` rule applies, with the Verifier's example table. The earlier example `-12345678901` became `-12345678901.5`. AC-1's cell `D9` (`-12345678901`) now expects `-12345678901`. AC-14 uses the table, and its "Fails before" names the inputs observed to fail: `-123456789012`, `-12345678901`, `1.23456789012E+11` and `123456789012345.6`. The owner question is closed.
  - B-2: the CSV rule now looks at the fields of the other candidate: the comma is set aside when at least half of that candidate's sampled records hold a decimal-comma number, with the exact spaces allowed. The first draft's rule, which looked at the comma's own splits, is withdrawn. AC-17 gains `Иванов, И.;Оплата, аванс;NNNN,50`, which fails before, and the two comma files with `;` and `|` in their text, which the first draft would have broken. A prototype kept every accepted case.
  - B-3: AC-17 no longer claims a profile for a full-form CSV.
  - B-4: a covered cell without a value, a covered formula with no cached value included, touches no counter. AC-14's merged range gains such a cell; observed before: `formulas` 1 and `formulas_without_value` 1.
  - Non-blocking: SheetJS's handling of negatives under `General` is stated (it gives a negative 12 characters and cuts). The first pass judges a string after the same clean-up and trimming as the second. A merged range enters the open set at the first row element read at or after its first row.
- Confirmation of the corrected lines, 2026-11-24, by the same Verifier (Opus), once. The pre-merge amendment was read and corrected by 4 blocking findings and 3 non-blocking ones, all answered in the text. Checked: the `General` rule of Q-034 and its example table against the module's current output, with the four "Fails before" inputs observed failing; `D9`; AC-14's values and its `A20:D20` range; the decimal-comma rule, its trim and its three space characters, against a prototype that keeps AC-9's files, the 50,001-record file and `1,2,3`, keeps the two comma files with `;` and `|`, and reads the four semicolon examples with the semicolon; AC-17 files 7 to 9 and file 1 without the profile claim. Two non-blocking notes for the Implementer, needing no change of code: the pattern of "A decimal-comma number" shows its class with one visible space, and the prose naming U+0020, U+00A0 and U+202F is the rule; "An empty text is an empty cell" is read with the same trimming as "Shown rows and columns", so a string of spaces only is empty and takes no text section. Status set to `ready`.
- Amended 2026-11-24 by the Architect (Opus): the new "Language of the picture readings" under "Pictures", the `language=` argument in steps 3 and 4 of "Pictures" and the sentence on `language` after them, which said the code was not yet passed, and the new AC-18. A Verifier found on the real page model that a Russian DOCX with a wordless figure got an English reading (`PAGE_MODEL_STARTED … language=none`): the DOCX, PPTX and XLSX readers passed no `language`, although SPEC-013 asks every format other than PDF to compute the hint from its native layer. The rule is stated in the same words in SPEC-015, SPEC-016 and SPEC-019; only the text the hint reads differs by format; XLSX reads text cells before eligibility is decided, and CSV, which has no pictures, does not change. The letter counts and hints in AC-18 were measured in scratch with the module's `language_hint` on the invented texts. Status set to `draft` until one Verifier reading of the new section, the edited call lines and AC-18.
- The language amendment was read on 2026-11-24 by a Verifier, once. It raised 1 blocking and 5 non-blocking findings, and the Architect (Opus) answered all 6 in the text on the same day, with the Verifier's measurements rerun in scratch on the built reader.
  - **B1:** a date cell is shown as `YYYY-MM-DD`, not `Jan`, so AC-18 fixture 4's dates added no letter. They are replaced by 24 numbers in the format `0 "pcs"` (shown `1 pcs`), and "Which text" names `1 pcs` instead of `Jan`. Remeasured: 496 Cyrillic and 185 Latin letters, no hint; the rule gives `ru`.
  - **N1:** the eligibility sentence now says how: text cells are collected while the second pass builds them (`is_string` in `WorksheetReader._build`), up to the cut.
  - **N2:** collecting happens in `read_native` for every workbook, re-derivation included; only the `language_hint` call is lazy. The shared first bullet says the text may be gathered earlier.
  - **N3:** a text cell is read as its stored string, before a text section of its format and before `<br>` and escaping.
  - **N4, N5:** the joins (a blank line between parts, a space between a row's cells), `session.roles.visual_language`, and the fixture writer's assertion of each stated hint.

  The shared bullets were changed in SPEC-015 and SPEC-016 in the same words. Status stays `draft` until the Verifier reads the corrected lines.
- Confirmation of the corrected lines of the language amendment, 2026-11-24, by the same Verifier (Opus), once. The blocking finding is answered: fixture 4's dates are replaced by 24 numbers in the format `0 "pcs"`, which today's converter shows as `N pcs` (checked with openpyxl through `read_native`), and 72 of their letters with the 24 booleans and `Sheet1` give 496 Cyrillic and 185 Latin letters, no hint; the text cells alone give `ru`. The non-blocking answers hold, and the shared bullets are the same words in the three specifications. One clause is left for an in-place correction, needing no change of the rule or the code: "in XLSX, eligibility is decided when the note is rendered, after the pictures are read" is not so in the code, where `read_native` decides the cells budget, the drawing budget and the kept placement before `_read_pictures`; the rule it supports (text cells are read whether they end up eligible or kept, collected while the second pass builds them) stands as stated. The amendment was corrected by 6 findings (1 blocking). Status set to `ready`.
- Corrected in place 2026-11-24 by the Orchestrator, as the confirmation reading noted: the sentence on when eligibility is decided in "Which text" now says `read_native` decides the budgets and the kept placement before the pictures are read. The rule is unchanged; the status stays `ready`.
- 2026-11-25 · The owner's decision on a scan placed inside a document, built for DOCX only: `SPEC-015`, "Pictures" step 7, reads the same picture once more with `mode="scan"` when the mixed reading finds no figure in it, and writes "not read: the model found no readable content" when both readings find nothing. Here the same gap stays open: an embedded picture is read once, `mode="mixed"`, so a scan of a page with text is refused as `model_abstained` and its text is not in the note. Nothing of this format changed; the same rule needs its own build, its tests against the XLSX/CSV fixtures and a live run, and it is recorded in `docs/STATE.md`.

- 2026-11-26 · Draft embedded scan amendment (AC-19). On `0a9bb65`, a host upload of a fictional workbook with a text-only image gave one controlled mixed request in Russian, `model_abstained`, one unread picture and no reading. The Note omitted the pixel-only code. This reproduced the previous one-request rule. The amendment adds a bounded transcription for that case. It awaits an independent reading.

- 2026-11-26 · Independent reading of the embedded-scan amendment. The repeat order, shared request and decode ceilings, mode and language cache key, authorization before distinct-part cache lookup, wholly ineligible spans, and compatibility with the baseline's saved reading and unread values can be built inside the XLSX picture loop. The baseline Chrome upload and an independent read of its note HTTP response, item and SQLite confirmed the previous one-request result.

- 2026-11-26 · The Architect updated the language and AC-18 text for the actual request mode, and AC-19 names the library checks of decode counts, reading ranges and restricted roles. The three reading findings await confirmation.

- 2026-11-26 · Independent confirmation of the embedded-scan amendment. Three findings were answered, including one blocking finding. The language rule records the actual mode and compares only equivalent mixed requests. AC-19 names the public library result and real normalizer observer for reading ranges and decode counts, and distinguishes the controlled library roles from the provider-bound restricted route. Status set to `ready`.
