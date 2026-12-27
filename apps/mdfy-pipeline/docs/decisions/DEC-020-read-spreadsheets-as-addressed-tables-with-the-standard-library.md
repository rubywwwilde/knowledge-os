---
id: DEC-020
title: Read XLSX with a streaming standard-library reader and CSV with a stated dialect rule, and render every sheet as an addressed table of canonical cell values
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

The owner asked for spreadsheets, XLSX and CSV, in the first release ([Q-025](../archive/OWNER.md), task T-025); the old binary `.xls` is refused for now. [SPEC-019](../specs/SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md) specifies the format. It fits the converter contract of [SPEC-013](../specs/SPEC-013-one-registration-per-format.md), which requires a deterministic native layer for re-derivation, and its closest sibling is the PPTX reader of [SPEC-016](../specs/SPEC-016-read-pptx-slides-from-their-xml.md) ([DEC-016](DEC-016-read-pptx-from-its-xml-without-rendering-slides.md)): the same guarded ZIP access, the same DrawingML chart parts, the same shared picture input. How very large sheets appear in the note is the owner's choice and is not decided here; SPEC-019 puts it to him with numbers.

Measured on 2026-11-23 in a scratch environment outside the repository, with Python 3.14.4, openpyxl 3.1.5 and XlsxWriter 3.3.4 (the version the PPTX converter already locks through python-pptx), on invented workbooks only:
- A sheet of 50,001 rows by 10 columns written by XlsxWriter is a 3.6 MB file whose sheet part inflates to 19.2 MB and whose shared strings inflate to 4.4 MB. PPTX's 8 MiB limit per XML part would refuse it, and a parsed tree of the whole part is not needed.
- A standard-library streaming reader (`xml.parsers.expat`, 64 KiB chunks, a handler that refuses a document type declaration) read that sheet's 500,010 cells in 0.67 s with a peak resident size of 25 MiB. A synthetic sheet of 5,000,000 numeric cells (164 MB of XML, a 31 MB file) took 5.0 s at 51 MiB.
- openpyxl 3.1.5 in read-only mode read the same 50,001 rows in 1.09 s at 50 MiB. On a 2-cell sheet whose cells are `A1` and `XFD1048576`, its row iterator pads every row to 16,384 cells: it had yielded 370,269 rows after 20 s and was stopped, with 17 billion cells to go.
- openpyxl writes charts with references and no cached values; XlsxWriter writes `c:numCache` and `c:strCache`. openpyxl writes a formula with no cached value; XlsxWriter writes `0` when no value is given.
- XlsxWriter writes control characters in strings as `_x0001_`, and a literal `_x0041_` as `_x005F_x0041_`.
- The full Markdown table of the 50,001-row sheet, with dates as ISO dates and numbers in canonical form, is 7.7 MB (155 bytes per row); a summary of the same sheet (shape, column profile, first 50 and last 5 rows) is 9.1 KB.
- Python's `csv` module, without `strict`, reads an unterminated quoted field to the end of the file as one field, and with `strict` also refuses the common `a,"b"c,d`; its default field limit is 131,072 characters.

## Options

Criteria: a deterministic native layer for re-derivation; bounded time and memory on hostile input (inflation bombs, huge shared strings, millions of cells, a declared dimension that lies); few new dependencies; fidelity of what a reader and the text model see; reuse of what PPTX already built.

**The XLSX reader.**
1. **Standard library, streaming (chosen).** The structure parts (content types, relationships, workbook, drawings, charts) go through PPTX's guarded `Package`, imported as is. The large parts (sheets, shared strings, styles, comments) are streamed through expat by a new file with their own declared-size limits and the same encoding and document-type refusals. Memory is bounded by what the note keeps, not by the file. No dependency. Cost: the module owns the OOXML spreadsheet walk, number formats and dates, about 1,000 lines.
2. **openpyxl in read-only mode.** Less code to write. But it trusts the declared extent of a sheet (measured above), brings `et-xmlfile`, reads no chart caches in read-only mode, and its own type conversions and date rules become part of the native layer, so an upgrade can change notes and fail re-derivation. Bounding it would need our own pre-scan of every sheet anyway. It lost.
3. **python-calamine or pandas.** Fast or familiar, but a compiled wheel or a large stack, their own value conversions, no charts, pictures or counts of what is left out. They lost.

**What a cell shows.**
1. **The displayed value, as Excel formats it.** What the author saw, and what Excel's own CSV export writes. But the separators and currency of the built-in formats depend on the viewer's locale, not on the file; a format can round `2.4` to `2`, scale by thousands, or hide a value entirely (`;;;`). It is not a pure function of the bytes, and it hides data. It lost.
2. **The stored value as written.** Exact, but a date is a serial number (`45659`) and a percentage a fraction, which a reader and the text model misread. It lost.
3. **A canonical value (chosen).** The stored number rounded to 15 significant digits, Excel's own precision, with only the parts of the format that change what the number means applied: a date or time becomes an ISO date or time, a percentage is multiplied by 100 with `%`, and the literal unit text of the format (a currency symbol, a quoted `"шт."`) stays beside the number. Grouping, fixed decimals, colours, scaling and conditions are not applied. It is a pure function of the bytes and keeps every digit Excel keeps.

**The header row.**
1. **Detect a header row by a rule.** Any rule misreads some sheets, and a data row shown as column names misleads silently. It lost.
2. **Always the first row as the header**, as the donor did. The same silent misreading, and its long rows were cut. It lost.
3. **Column letters and row numbers (chosen).** Every table is headed `# | A | B | …` and every row starts with its sheet row number, so nothing is guessed, every cell has its address (`C17`), and the sheet's own first row stays a data row. The column profile of a large sheet shows each column's first-row value as its label.

**The CSV dialect.**
1. **`csv.Sniffer`**, as the donor used. Deterministic for one Python version, but its rule is undocumented and it falls back silently. It lost.
2. **Comma only.** Wrong for the semicolon files Excel writes in many locales and for tab-separated exports. It lost.
3. **A stated rule (chosen).** An Excel `sep=` first line wins; otherwise comma, semicolon, tab and pipe are tried on the first 100 records and the one that gives the most records of one width of at least 2 wins, ties broken by that width and then by that order. Quoting follows RFC 4180, with an unterminated quote refused rather than swallowing the rest of the file. Encodings are UTF-8 with or without a byte-order mark, and UTF-16 only with its byte-order mark; no legacy encoding is guessed, as on the text route.

**Kinds.** One shared `table` kind would mix a container format admitted by inspection with a text format admitted by decoding. Two kinds, `xlsx` and `csv`, each with its own record, reasons and mismatch reason, share one new rendering file. Two kinds won.

**The picture unit.** `picture` with its number, as DOCX does, or `sheet` with the sheet ordinal, as PPTX uses slides. A sheet is a unit the owner can name when he approves a private run, and a workbook has few pictures. `sheet` won.

**Reuse of the PPTX code.**
1. **Import it as is (chosen).** `pptx_package.Package`, `classify_container` and `PptxError`, and `pptx.chart_block`, are imported unchanged; PPTX's reasons are translated to XLSX's at the call. XLSX is built on top of PPTX and merges after it. Nothing in a PPTX file changes.
2. **Move the generic parts into a shared OOXML module now.** Cleaner names, but it edits PPTX's accepted files and its trace while PPTX waits for its watched-folder stage. It is recorded as an optional later clean-up with no change of behaviour. It lost for now.
3. **Copy them.** Two copies of a security boundary drift apart. It lost.

## Decision

XLSX is read with the standard library: PPTX's guarded package for structure parts, a new expat streaming reader for sheets, shared strings, styles and comments, and PPTX's chart reading for chart parts, with cache-less series filled from the workbook's own cells. CSV is decoded and parsed by the stated rule. Every sheet and every CSV becomes Markdown tables headed by column letters, each row led by its row number, each cell showing its canonical value; formulas are never evaluated or shown. The two kinds share one renderer. Embedded pictures use the shared picture input with the unit `sheet`.

## Consequences

XLSX adds no runtime dependency and no external program; openpyxl becomes a development-only independent producer, beside the XlsxWriter already locked. The module owns spreadsheet number formats and the 1900 and 1904 date systems, and must keep pace with the features it claims; what it does not claim is counted. A reader sees addresses rather than column names in table headers, and numbers without grouping or fixed decimals. Legacy-encoded CSV (for example Windows-1251) is refused until the owner asks for it. XLSX depends on the PPTX code and merges after it; a later rename of the shared OOXML parts touches both formats in one change.

## Amended 2026-11-23, after the first reading of SPEC-019 and the owner's answer (Q-026)

The text above stands as the record of the first choice. Three things changed, and SPEC-019 carries them.

- **Large sheets.** The owner chose option (C) in [Q-026](../archive/OWNER.md) (translated): "Summary + all rows". A sheet too large for the text model gets a shape line, a column profile and its first 50 and last 5 rows, eligible, and every other row kept in the note but not sent. The reading found that a budget expressed as "the note stays at most 12 MiB" depended on the picture readings, which arrive after the model calls. The kept budget is therefore computed from the source alone, before any reading: 11 MiB less the rest of the native body and 100 bytes per picture. The cut unit is one row, in note order. One workbook budget of 1,500,000 eligible bytes now covers every form, so the text model's share is bounded however many sheets there are.
- **CSV encoding.** The owner chose (translated) "Read as 1251" in place of the refusal recorded above. A CSV that is not valid UTF-8 and has no byte-order mark is decoded as Windows-1251. The setting `MEMORY_OS_CSV_LEGACY_ENCODING` is on by default and `none` turns it off. The encoding used is written in the header as `source_encoding`, and re-derivation applies the same rule with the current setting, so a change of the setting fails description instead of passing silently. Only a file that is not valid UTF-8 is affected, and Windows-1251 decodes every byte except `98`, so the result stays a function of the bytes and the setting, never a guess.
- **Two passes and one escaping.** A worksheet puts its merges and hyperlinks after its cells, and a table header needs every shown column first. So each worksheet is streamed twice, a first pass that keeps no cell text and a second that renders; the streamed budget counts both. Escaping is no longer the DOCX rule copied here: every piece of shown text goes through the module's shared `markdown_escape.py`, whose rule SPEC-016 states, and `chart_block` escapes all chart text with it.

Consequences: CSV from Russian-locale Excel is read. The note stays under about 12 MiB, and a large sheet keeps about 74,000 rows of 10 columns. The reader costs one more parse per worksheet, measured at 0.67 s for 50,001 rows. XLSX depends on PPTX's escaping change being merged before its chart criteria are accepted.

## Amended again 2026-11-23, after the confirmation reading of SPEC-019

The confirmation reading of the corrections above raised three more blocking findings. Their answers change the shape of the budgets; the choices above stand.

- **Two eligible budgets.** A sheet's form is decided at the end of its second pass, when its drawings are not yet rendered. Forms are therefore decided from the sheet's cells alone, against 1,500,000 bytes. Chart blocks, text boxes and alt text are rendered at assembly and placed in note order against a separate budget of 300,000 bytes; a block past it is kept, not sent. The rejected alternative was to render drawings first. That needs the cells of every sheet before any form is decided, and so holds far more in memory.
- **A limit on every single text.** Each cell string, CSV field, text box and alt text is cut at 32,767 characters, Excel's own cell limit, as it is read. Chart text is checked before the chart is rendered. The shared escaping therefore never receives a text large enough to exhaust memory.
- **One omission line per sheet, counted in advance.** The kept budget is now K = max(0, 11 MiB − N − 160 × P). N includes every disclosure line at its longest and the prefix at a fixed width. A sheet has one line before its kept area, naming the rows it plans to keep, and one line at its end counting what was omitted. The cut can be summed by hand. The base note stays under 12 MiB plus 8 KiB for any workbook.

## Amended after the owner's choice Q-027, 2026-11-23

On an example workbook, a cell formatted `0.0%` showed `68.8188223748111%`. The owner chose (translated, [Q-027](../archive/OWNER.md)): "Yes, as displayed". This replaces the cell-value choice above: a number is now shown through its number format, as option 1 of "What a cell shows" proposed, with the two objections to it answered by rule.

- **Locale.** The separators are fixed rather than taken from a locale: `.` decimal, and U+202F (narrow no-break space) grouping, after ISO 80000-1. Neither a comma reader nor a point reader mistakes a group for a decimal part. Built-in currency formats show no symbol, because the file does not record it. The note therefore stays a function of the bytes.
- **Hidden data.** What the format hides is now hidden too: rounding, scaling, empty sections. Two things answer this. The exact value stays in the column profile's ranges and in chart tables, which keep their cached values. A value hidden by an empty section is counted (`values_hidden`).

Rounding is half away from zero on the 15-digit decimal value, as Excel displays it. `General` keeps to 11 characters, Excel's display at standard column width. Conditional sections and fractions are not built; they fall back to `General` and are counted. Dates keep ISO order and follow only their format's units, because a built-in date format follows the viewer's locale and day-first and month-first codes are easily misread. Chart values stay as cached, because formatting them is a change of the `chart_block` that PPTX shares. A column chart is now named `column` in that shared code. The converter ID becomes `xlsx-ooxml/2`, so a note written under the earlier rule fails re-derivation until it is converted `again`.
