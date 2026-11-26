# Read one host XLSX workbook or CSV file in place, as addressed Markdown tables

Stage A of [SPEC-019](../docs/specs/SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md): the direct reader
scenario `scenarios/read_host_sheet.py` for both kinds (AC-1 to AC-11). The Verifier fills in "Observed on" after running
the steps.

1. Write the hand-made fixtures with `uv run --locked python -B scenarios/sheet_fixtures.py NEW_DIRECTORY`. It prints
   `name sha256 bytes` for each: `main.xlsx`, `pictures.xlsx`, the refusal inputs, `large.csv` and the CSV variants.
   The expected value of every cell of `main.xlsx` is written by hand in `SHEET1_EXPECTED` of that file.
2. With `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_TEXT_MODEL` unset, run the scenario twice, in two processes, on `main.xlsx`
   and compare `markdown`, `spans` and `sheets` (AC-1, AC-4). Check the note against `SHEET1_EXPECTED` and `MAIN_COUNTS`.
3. Run the workbooks of independent producers: `tests/test_sheet_producers.py` writes XlsxWriter 3.3.4 and openpyxl
   3.1.5 files (a locked and a dev dependency) and compares with the values given to the producer (AC-2).
4. Run the large cases: `uv run --locked python -B scenarios/check_sheet_limits.py NEW_DIRECTORY` builds each heavy input
   into the directory, runs the reader on it under `/usr/bin/time -l` and prints name, expected and observed reason,
   seconds and peak MiB (AC-3, AC-8, AC-10). Name scenarios after the directory to run only those.
5. Picture criteria (AC-5, AC-6): `pictures.xlsx` with `MEMORY_OS_PAGE_MODEL=gpt-6.1-terra` and
   `MEMORY_OS_PAGE_ENDPOINT=https://api.openai.com/v1` (the key from the launcher's environment), then with the
   restricted-mode variables, then against a loopback endpoint that refuses and one that never answers.
6. Save one output and run `--reverify` on it: unchanged, with one reading altered, with the saved result of one
   fixture against a fixture that differs in one cell, and on the Windows-1251 CSV with
   `MEMORY_OS_CSV_LEGACY_ENCODING=none` (AC-4).
7. Run the scenario on each refusal input in the order of AC-7 and AC-10 and on a wrong digest. Require the listed
   reasons, exit status 1, no Markdown, and one `FAILED` event with `check=` or `limit=` where defined.
8. Reconstruct one successful and one failed run of each kind from standard error alone and compare with the JSON
   result (AC-11). `tests/test_sheet_trace.py` compares every event with `tests/fixtures/trace_samples/xlsx.txt` and
   `csv.txt`.
9. The pre-merge amendment (AC-14 to AC-17): `sheet_fixtures.review_workbook()` writes `review.xlsx` (expected values
   in `REVIEW_EXPECTED`, the `General` table in `GENERAL_WHOLE`), `formats_workbook()` writes `formats.xlsx` (expected
   displays in `formats_expected()`), `review_order_workbooks()` the two `check=order` inputs and `csv_decimal_files()`
   the CSV files of AC-17; run each through `read_host_sheet.py` with the matching `--kind`. The heavy runs of AC-15
   and AC-16 are `check_sheet_limits.py` scenarios (`number_formats`, `bulk_formats_1000000`, `merges_16384_columns`,
   `merges_overlapping_100000`, `merges_disjoint_100000`, `hidden_columns_1000000`, `elements_30000000`,
   `elements_30000001`, `styles_at_limits`, `styles_over_numfmts`, `styles_over_xfs`, `pictures_over_whole_sheet`);
   scaled copies of all of them are in `tests/test_sheet_review.py`.

## Run the caller

```sh
uv run --locked python -B scenarios/read_host_sheet.py "$PATH_TO_FILE" "$EXPECTED_SHA256" --kind xlsx > result.json
uv run --locked python -B scenarios/read_host_sheet.py "$PATH_TO_FILE" "$EXPECTED_SHA256" --kind xlsx --reverify result.json
uv run --locked python -B scenarios/read_host_sheet.py "$PATH_TO_CSV" "$EXPECTED_SHA256" --kind csv
```

Standard output is one JSON object (`operation_id`, `sha256`, `reader`, `outcome`, `reason`, `markdown`, `sheets` for a
workbook or `table` for a CSV, `spans`, `provenance`, `model`); the timestamped trace goes to standard error. The exit
status is 1 on any refusal or failure. `--kind` stands for the host's hint; the module never infers a kind from a name.

## Observed on

2026-11-23, Verifier (Opus), on the `formats/xlsx` worktree at base `790ed2d` plus the uncommitted stage-A files
(SHA-256 of the untracked files concatenated in name order: `ba5ce4b6…f9d2bd`); macOS, Python 3.14, `.venv` from
`uv sync --locked`. Every run below went through `scenarios/read_host_sheet.py` under `/usr/bin/time -l`, in a fresh
scratch directory (`$SCRATCH`), with the page role unset unless named. Inputs: `sheet_fixtures.py`, the module's
`check_sheet_limits.py` builders (kept on disk this time), and inputs the Verifier wrote itself from the
specification's words (XlsxWriter 3.3.4 and openpyxl 3.1.5 in a separate scratch venv; CSV files written by hand).

**Verdict: AC-1, AC-2, AC-4 … AC-11 accepted; AC-3 not accepted (finding 1).** Stage B (AC-12, AC-13) not in scope.

| Criterion | Seen |
|---|---|
| AC-1 | `main.xlsx` twice: exit 0, `FINISHED outcome=success`, `XLSX_INSPECTED sheets=5 date_system=1900`, three `XLSX_SHEET_SCANNED`, five `XLSX_SHEET_READ` (`full` ×3, `none` ×2). Every shown cell of sheet 1 re-derived by the Verifier's own reader of the workbook XML (zipfile + ElementTree, own canonical-number and date code): 39 of 39 equal, among them `1.23456789012346E+17`, `1E+15`, `1_000`, `12.5%`, `1234.5 ₸`, `€ 1234.5`, `$-1234.5`, `36:00:00`, `1900-02-29`, `-1`, the kept U+00A0, `_x0041_`, no phonetic text. Merged `D15` absent, `cells` 42. Long cell `C18`: 100 characters, ` … (C18)`, paragraph with `\---`, `\- item`, `1\. second`. Chart table `Q1 / Jan … Q2 / Apr`; title `\<!--`; `cx` chart disclosed; text box `\# x`; connector `drawn_unread` 1. No comment, header, author or internal target in the note. Summary equals `MAIN_COUNTS`. markdown-it: 5 headings, 6 tables, no list, quote, fence, rule or stray HTML. |
| AC-2 | `tests/test_sheet_producers.py` passes. Own XlsxWriter workbook (Cyrillic sheet, `dd.mm.yyyy`, `hh:mm`, `0%`, `[$₽-419]`, merged header, chart, text box, picture with alt text, 17 hostile cells, hidden sheet) and own openpyxl workbook (1904 system, uncached chart over a quoted Cyrillic sheet name, `-0`, `1E-10`, 15-digit rounding): every value as specified, `charts_from_cells` 1, `date_system=1904`. |
| AC-3 | 50,001 × 10 (own XlsxWriter, values recorded): large form, shape line `50001 rows … × 10 columns`, profile of 10 rows equal to the Verifier's recomputation from the values given, rows 1–50 and 49997–50001 eligible, area `49946 rows` holding 51–49996, no omission line, eligible 6,389 bytes, 3.3 s, 126 MiB, identical in two processes. Seven sheets of 1,500 × 10 (≈240,783 bytes each): six full, the seventh large. 200 × 30: groups `A–BL`, `BM–DX`, `DY–GJ`, `GK–GR`. 100 × 60 × 50 characters: summary in the first group, area `65 rows` (group 2 all 60, group 1 rows 51–55). 40 charts of 12,908 bytes: 23 eligible (296,898 bytes), 17 kept, `drawing_blocks_not_sent` 17. 900,000-record CSV and its one-column workbook twins: the Verifier's own sum of units gives K and the last kept row exactly as the note (CSV: K 11,533,122, last kept row 586035, U 313960; workbook with a picture: no role and a 30,000-character stub reading keep the same rows, 586023). 300 sheets of 1,600 × 10: 148 large, 152 kept only, eligible 1,494,220 bytes, note 11.5 MB, 30.6 s, 376 MiB — **but sheet 42's heading is glued to sheet 41's omission line (finding 1)**. |
| AC-4 | Two processes byte-identical (`markdown`, `spans`, summary, provenance) on `main.xlsx`, the CSV variants, `large.csv`, the 900,000-record CSV, 300-sheet and 40-chart workbooks, the picture fixture; also under another time zone, locale and hash seed. Spans partition every body on UTF-8 boundaries; no eligible span holds an anchor, delimiter, disclosure line or picture heading. `--reverify`: unchanged → same object, `XLSX_REVERIFIED outcome=match`; altered reading → `xlsx_note_invalid`; saved `main.xlsx` result against a copy differing in one cell → `xlsx_note_invalid` (`outcome=mismatch`); Windows-1251 CSV with `MEMORY_OS_CSV_LEGACY_ENCODING=none` → `csv_note_invalid` (finding 4). |
| AC-5 | Real `gpt-6.1-terra` on `pictures.xlsx` (linked target = a loopback listener): exactly two `PAGE_MODEL_STARTED`, readings `4821` and one naming `7305`, each between its delimiters under its heading, not eligible; repeat line, EMF (`picture_unsupported`) and linked lines; alt text eligible; `model_read` 2, `decorative` 1, `duplicate` 1, `linked` 1, `visual_unread` 1; the listener received no connection. |
| AC-6 | No role: every qualifying picture `model_not_configured`, no `PAGE_MODEL_*`, `memory_os.visual_input` and PIL not imported (checked in-process). Restricted, real model: `ALLOWED_PAGES=3` → pictures 1, 4, 5 `visual_unit_not_authorized`, zero requests; `=1` → one request (picture 1), picture 4 refused, picture 5 "same picture". Refusing port → `model_unreachable`; silent port → `model_timeout` (90 s per picture); both `reason: null`, body equal to the no-role body. 18 pictures on an always-valid stub: 16 requests, 17 and 18 `model_budget`. |
| AC-7 | The 17 inputs gave, in order, `empty_source`, `xlsx_encrypted`, `xlsx_legacy_binary`, `xlsx_not_workbook`, `xlsx_malformed check=zip`, `check=duplicate`, `xlsx_encrypted check=member`, `xlsx_not_workbook`, `xlsx_binary_unsupported`, `xlsx_strict_unsupported`, `empty_source`, `check=xml`, `check=cell_ref`, `check=order`, `check=shared_string`, `check=target`, `source_changed`; `outcome` `unsupported`/`failed` as listed; exit 1, no Markdown, one `FAILED`. The inputs were opened independently and are what the criterion names. |
| AC-8 | Runs 1–8: `limit=declared_size`, `ratio`, `members`, `stream_bytes` (stage `inspect`, before inflation), `sheets`, `cells` (no `XLSX_SHEET_SCANNED`, first pass), `shared_strings`, `depth`. Run 9: `check=doctype` (plain DTD+entity, and `<!DOCTYPE` at byte 65,532 across the chunk boundary), `check=encoding` (UTF-16). Run 10: 2 rows × `A`, `XFD`, 0.09 s. Run 11 (stub role, media part 1,025:1): `picture_limit`, its repeat too. Run 12: counted, listener got no connection. Run 13: read, `macros` 1; with `vbaProject.bin`'s compressed bytes corrupted it still converts (never inflated). Run 14: 21.8 s, 232 MiB. Run 15 (62 MiB, 16,213 strings outside the BMP): 0.4 s, 130 MiB. Run 16: `texts_cut` 4, 2,000-character eligible parts plus kept remainders, link as text (`links_dropped` 1), chart not read. Run 17: workbook 13.2 s, 476 MiB, note 11,476,030 bytes, `texts_cut` 0; CSV 10.5 s, 485 MiB. All runs under 800 MiB. |
| AC-9 | Comma, semicolon, tab, pipe, `sep=;`, UTF-8, BOM, UTF-16LE/BE with BOM, CRLF, LF, CR: one body; header names encoding and delimiter, `sep_line: true`. Own Windows-1251 files (12-line Russian and a semicolon file with quotes and a line break): body equal to the UTF-8 twin, `source_encoding: windows-1251`; `none` → `csv_encoding_unsupported`. Quoted field, `a,"b"c,d` (`quote_irregular` 1), stray quote, form feed (`controls_removed` 1), blank line (row 3 skipped), ragged (`ragged_rows` 2), one column: as specified. `large.csv`: large form, `1,1`-style numbers counted as numbers. |
| AC-10 | Own 16 inputs gave, in order: `empty_source` ×2, `csv_not_text` ×3, `csv_encoding_unsupported` ×3, `csv_not_text`, `csv_malformed check=quote`, `csv_limit` `field`/`columns`/`cells`, `csv_setting_invalid` (`koi8`), `source_changed`; 50 MiB of empty lines `empty_source` in 0.4 s, 145 MiB. All exit 1, no Markdown, under 2 s and 160 MiB. |
| AC-11 | 2,329 events from all the Verifier's runs (real model, stubs, refusals, re-derivations) each match their sample line in `xlsx.txt`/`csv.txt` (Verifier's own matcher); no line holds cell text, a sheet name, a file name or a path. One success and one failure of each kind reconstructed from stderr alone and matched to the JSON (see the task's Evidence). |

**Findings** (numbered as in the task's Evidence):
1. *Defect, AC-3 rejected.* When the kept budget runs out inside a sheet that is followed by another sheet, the
   omission line loses its separator and the next heading is glued to it:
   `*Not in this note: 1204 kept rows and 0 other kept items of this sheet*## Sheet 42 · S42 <a id=…>`.
   markdown-it finds 299 headings for 300 sheets. Breaks "Sheet parts are separated by one blank line",
   "Disclosure lines, each on its own line", "every sheet part begins … at the start of its heading line" and
   AC-3's "every block starts at a line start". Reproduce: build `sheets300.xlsx` (300 sheets of 1,600 × 10
   twelve-digit numbers, XlsxWriter `constant_memory`) and run `read_host_sheet.py … --kind xlsx`. Later sheets
   (all rows omitted) are separated correctly.
2. *Needs the Architect.* The column profile is one table, never cut into 8,192-byte row blocks. On a sheet of 300
   columns × 60 rows of text such as `|||…|0-1`, it is 102,453 characters between two block starts (over the
   60,000-character window SPEC-018 can take). The specification does not say whether "Row blocks" covers it.
3. Cosmetic: an area with no placed row leaves two blank lines between the area line and the omission line; a body
   ending in a kept area ends in three line feeds.
4. Trace: a CSV re-derivation under a changed legacy-encoding setting fails `stage=read error_class=CsvError` with no
   `CSV_REVERIFIED outcome=mismatch` event (outcome correct).
5. Trace: `XLSX_PICTURE_DECIDED picture=0 decision=linked` comes before the numbered pictures, not in source
   order; a picture that is tried and fails has two `XLSX_PICTURE_DECIDED` events (`read`, then `unread`).
6. Scenario tooling: `sheet_fixtures.py` writes no expected body or summary beside each fixture (only constants for
   `main.xlsx`), and does not write the AC-9 extra CSV files, the Windows-1251 file or the AC-10 CSV inputs;
   `check_sheet_limits.py` checks only the reason, deletes its inputs and prints no `limit=`/`check=`, and holds none
   of AC-3's five-sheet, 200-column, 100 × 60, 40-chart or picture cases.
7. Specification: AC-3's five sheets of 1,500 × 10 cannot show the change from full to large form (five full forms of
   at most 250,000 bytes never pass 1,500,000); seven sheets show it.
8. Specification wording: "K is 160 bytes smaller" holds for a picture without alt text; an alt-text line is eligible
   and enters N too (observed 177 = 160 + 17).


### Re-check after the acceptance fixes (2026-11-23, Verifier (Opus))

Same worktree and base, with the Implementer's fixes and the Architect's clarifications (SPEC-019 "Clarified … from
the stage A acceptance"; worktree copy byte-identical to the main tree). Fresh output directory, same inputs.

**AC-3 accepted.**
- 300 sheets of 1,600 × 10: markdown-it finds 300 headings; no omission line runs into a heading; 148 large,
  152 kept only, eligible 1,494,220 bytes, note under 12 MiB + 8 KiB, 30.6 s, 369 MiB; identical in two processes.
- Seven sheets of 1,500 × 10 (240,783 eligible bytes each): sheets 1–6 `full`, sheet 7 `large`.
- 300 columns × 60 rows of `|`-heavy text: profile of 256 rows in 13 blocks (each under 8,192 bytes without its last
  row), `Columns not profiled: 44`; longest eligible run between block starts 13,101 characters.
- 900,000 values, the Verifier's own unit sum (area owns its leading blank line; delimiter lines' prefix at 6 digits):
  last kept row and U equal the note for the CSV (586035, U 313960, V 0), the workbook twin without a picture
  (586032), with a picture without alt text (586024) and with alt text (586023). K: 11,533,072 → 11,532,912 (−160)
  → 11,532,895 (−177 = 160 + 17-byte alt-text line). The picture twin with a 30,000-character stub reading keeps
  the same rows (586024).
- 200 columns, 100 × 60, 40 charts and 50,001 rows as before (50,001 rows: 3.4 s, 126 MiB).

**AC-8, `limit=drawing_objects`:** 20,000 connector anchors read (`drawn_unread` 20000, 0.4 s); 20,001 refused
`xlsx_limit limit=drawing_objects` at stage `inspect`.

**AC-4 / AC-11 spot checks:** `main.xlsx` byte-identical to the first round and across two processes; 1,736 events
of this round match the trace samples; the Windows-1251 CSV re-derived under `none` now logs
`CSV_REVERIFIED outcome=mismatch spans=0` before `FAILED`; picture decisions follow note order, linked last, one
`XLSX_PICTURE_DECIDED` per picture; restricted mode with the real model and `ALLOWED_PAGES=3`: three
`visual_unit_not_authorized`, zero requests.

**Findings left (minor):**
- R1. The separator after a kept area is counted neither in N nor in a unit: N is 1 byte below what the rules give
  (CSV 1,212 vs 1,213; workbook 1,264 vs 1,265). This byte is always covered by the omission line counted at its
  longest, so the 11 MiB bound holds and every last kept row above agrees, but a hand sum can differ by one row
  in a marginal case.
- R2. Cosmetic: after a kept area two blank lines precede the next block or the omission line (`end-->\n\n\n`).
- R3. A tried picture that the model refuses keeps `decision=read`; the reason is only in `PAGE_MODEL_REFUSED`.

### Re-check after the owner's choice Q-027 (2026-11-23, Verifier (Opus))

Converter `xlsx-ooxml/2`; SPEC-019 as amended. The Verifier wrote its own display code from the amended rules (exact
decimals) and compared it with the notes.

**AC-1 and AC-2 accepted.** `main.xlsx`: 53 of 53 number, date, time and text-format cells equal the Verifier's display,
`values_hidden` 2, `formats_unsupported` 2, `dates_out_of_range` 1, charts labelled `column`. 36 extra edge cases
(openpyxl) agree. Own XlsxWriter workbook with `0.0%`, `#,##0.00 ₸`, `dd.mm.yyyy`, `h:mm`, `#,##0;(#,##0)`: 19 of 19
cells as Excel displays them with `.` and U+202F; its 1904 twin gives the same cells. 50,001-row sheet: 275,000 cells
agree. AC-3 and AC-8 re-run within bounds (5,000,000 cells 23.9 s / 233 MiB; 300 sheets 49.5 s, finding R4). AC-4:
a saved `xlsx-ooxml/1` note gives `xlsx_note_invalid`. AC-11: 1,866 events match the samples.



### Acceptance of AC-18 (SPEC-019), 2026-11-24, independent Verifier

XLSX. Reading formed from the specification before the diff: one code from the document's own eligible text, never from
code-written words, link targets, alt text or readings; sent as `hint or visual_language`; computed once per conversion
and only when a picture reaches the reader; no hint and no setting leaves the request byte-identical.

### Replay

```
uv run --locked python scenarios/sheet_fixtures.py "$SCRATCH/fx"
# the fixtures of the criterion: lang-1-russian, lang-2-english, lang-3-short, ...
# a recording loopback endpoint on PORT keeps each raw request body; it answers 503 (no model) or forwards to the provider
MEMORY_OS_PAGE_MODEL=stub MEMORY_OS_PAGE_ENDPOINT=http://127.0.0.1:PORT/v1 \
  uv run --locked python -B scenarios/read_host_sheet.py "$SCRATCH/fx/lang-3-short.xlsx" SHA256 --kind xlsx   # trace: language=none
MEMORY_OS_PAGE_MODEL=gpt-6.1-terra MEMORY_OS_PAGE_ENDPOINT=<https endpoint of the provider, or the loopback forwarder> \
  uv run --locked python -B scenarios/read_host_sheet.py "$SCRATCH/fx/lang-1-russian.xlsx" SHA256 --kind xlsx > out.json 2> out.err
uv run --locked python -B scenarios/read_host_sheet.py "$SCRATCH/fx/lang-1-russian.xlsx" SHA256 --kind xlsx --reverify out.json
MEMORY_OS_VISUAL_LANGUAGE=kk ...   # fixture 3: language=kk; fixture 1: still ru
uv run --locked pytest -q
```
The same commands ran on a scratch copy of the code before the amendment (the base) for the byte comparisons. The
provider key came from the environment and was never printed or written.

### Observed

- **Stub endpoint.** Fixture 1 `ru`, 2 `en`, 3 none and `kk` with the setting, fixture 4 (numbers `0 pcs`, booleans, the sheet
  name, alt text left out) `ru`. `language_hint` once on fixtures 1 to 5, 0 on fixture 6 and with no page role.
- **Real page model**, fixtures 1 and 2 twice each: fixture 1 readings 333 and 277 Cyrillic, 0 Latin; fixture 2 readings 0
  Cyrillic, 215 and 221 Latin. Fixture 5 (real): two requests, both `language=ru`, the copy `reused=1`. `--reverify`: same
  note, spans and provenance, no request.
- **Own invented workbooks.** Five rows with a Russian text cell, a number, a date serial and a boolean beside it, and the
  wordless figure: `language=ru`, reading 403 Cyrillic. English: `language=en`, 0 Cyrillic. Kazakh: `language=kk`. A workbook
  of 240 rows, 40 Russian then English: the text read is 16,000 characters, 0 Latin.
- **Byte identity.** Fixture 3's request body is identical to the base's; fixture 6 and the other fixtures with no page role
  equal the base, with no `PAGE_MODEL_*` line.
- **Observation, not blocking.** `Book.add_language` keeps each row's joined text whole, so one row of very large text cells is
  held until the cut; the 16,000-character bound is on what is read, not on what is held for that row (found by reading; not
  measured).
- `uv run --locked pytest -q`: 2,373 passed, 2 skipped.

### Verdict

AC-18 met. No defect found.

## Embedded scan fallback (AC-19)

### Run

Use an isolated Knowledge OS instance and the [browser procedure](../../../docs/development.md#checking-a-change-in-the-running-app).
Start with empty data and blob directories, a new Chrome profile and a free loopback port. Repeat with
the same fictional file bytes on the baseline and on the patched reader.

1. Build the web app from the repository root and set `WEB_DIR` to that build when starting the host.
   Upload the workbook and CSV through **Upload file**, wait for **Not enriched**, then open each **Note**.
   Compare the displayed Markdown with `GET /notes/<content ID>`, the service item and its change feed,
   the host outcome and the stored note at the same digest and epoch.
2. Build the workbook with the `Book`, `row`, `c`, `pic` and `anchor` helpers in
   `sheet_fixtures.py`. Use a visible sheet with Russian text cells (at least 200 letters), an ordinary
   hidden sheet, an unread dialog sheet and one qualifying text-only PNG attached to the first sheet.
   Put a formula with cached value `12.345` and built-in number format 2 in B2. Put an uncached
   formula in C2 and leave its cached value out. Use a hidden row, a hidden column and a header
   whose text should be counted and omitted. The PNG shows three lines ending in `ПЛОМБА 418573`.
   Confirm that `418573` is absent from the workbook XML. Write a Windows-1251 CSV with semicolon
   separators, Cyrillic fields, decimal commas, a quoted semicolon, a pipe and one quoted multiline field.
3. Set just the page role to a controlled Chat Completions endpoint on loopback. Return a valid empty
   reading for the mixed prompt and the three printed lines for a scan prompt. Observe that each request
   contains one normalized PNG and the ordinary prompt for that mode, with no native worksheet text,
   alt text or previous answer. Retain the mode, language, image count and PNG digest.
   Repeat through a watched folder with the approved real page role and a second fictional scan. Its
   PNG shows `ORCHID TRANSFER MEMO 4732` and two lines of instructions. The recording pass-through
   forwards both requests and records modes, language, PNG digest and upstream status.
4. From the pipeline module, save a result using the read command and verify the saved result with
   the page role unset. Run the watched-folder spreadsheet regressions on a fresh directory.
   For exact picture ranges and decode counts, call the existing `read_host_xlsx` and
   `reverify_xlsx` functions. Wrap the real normalizer to count its calls and compare
   `SheetResult.reading_ranges` with the corresponding UTF-8 slices of the Markdown body.

```sh
uv run --locked python -B scenarios/read_host_sheet.py "$XLSX" "$SHA256" --kind xlsx > "$EVIDENCE/sheet.json"
env -u MEMORY_OS_PAGE_MODEL -u MEMORY_OS_PAGE_ENDPOINT -u OPENAI_API_KEY \
  uv run --locked python -B scenarios/read_host_sheet.py "$XLSX" "$SHA256" --kind xlsx \
  --reverify "$EVIDENCE/sheet.json"
uv run --locked python -B scenarios/check_watched_formats.py "$EVIDENCE/watched-formats" xlsx --run A
```

### Observed on 2026-11-26

The baseline was `0a9bb655a7289630eff3916fbb2fcb357eefc38d`. The final isolated build used
that base and the scoped `sheet_reader.py` patch. The patched reader's SHA-256 was
`5e3b7319348d88b1d6120191647848c5447ce86e8e053c439d756c348e8c1453`.

- In Chrome 158.0.8127.88, the baseline sent one mixed request with `language=ru` and
  recorded `model_abstained`. Its picture line said "not read" and the code was absent.
  The new build sent `mixed` and `scan`, both in Russian with identical normalized PNG
  digests. The browser showed all three printed lines, including `ПЛОМБА 418573`, between
  the delimiters for Picture 1. The browser, public note response, pipeline item and feed,
  host outcome and SQLite agreed on the note of epoch 0. The census was one model reading
  and zero unread pictures. The app's panel displayed wrapped raw Markdown, including
  the table pipes, escapes and picture delimiters.
- Both browser runs showed the sheets in order, the hidden sheet labeled and populated,
  and the dialog sheet disclosed as unread. The cached formula displayed `12.35`.
  The uncached cell was empty, the census recorded two formulas and one missing cache,
  and neither formula expression appeared. The CSV note matched byte for byte. It recorded
  `windows-1251` and `semicolon`, kept the Cyrillic, semicolon and decimal commas in their
  fields and showed the escaped pipe and the embedded `<br>`.
- A separate real-model baseline sent only `mixed` to `gpt-6.1-terra` on the second fictional
  workbook and stored one unread picture with no transcription. After the change, the
  watched-folder run on the same source digest `8cf4998f80ac648c563ff7617071c69f306357d1704a50ac936bd616666b82b2`
  sent both requests to the real model. Both returned HTTP 200 and used the same normalized
  PNG digest. The trace recorded sheet 1, `language=ru` and `transcription=none` for both
  requests. The mixed result was `model_abstained`. The scan result put `4732` and both
  printed instructions in the picture block. The trace recorded one `XLSX_PICTURE_READ`
  with 94 characters and omitted the source text. Independent read-only SQLite inspection reproduced the
  note hash, the accepted reading, model name, conversion status, epoch 0 and wholly
  ineligible reading span.
- Sixteen controlled cases covered normal reading, literal Markdown, two kinds of blank
  answer, mixed and scan refusals, a malformed mixed reply, native text repetition,
  same-part repeats and distinct-part reuse with a denied sheet, retry after refusal,
  workbook language fallback and no hint, and the request, decode, time and output
  limits. A successful mixed-then-scan pair normalized once. Fifteen accepted mixed
  requests followed by one mixed abstention exhausted the 16-request allowance. The
  attempted fallback and subsequent qualifying picture recorded `model_budget`, with
  no further dispatch. With 15 unsupported decodes before a qualifying picture, the
  16th decode could still use both reading modes and the 17th was refused. Reuse on
  another admitted sheet made no additional request or decode.
- The literal fixture placed a heading, link and delimiter lookalike as text. An
  independent CommonMark parse found the genuine delimiters and the transcribed text
  and line breaks in the picture span. Re-verification reproduced Markdown, spans,
  reading ranges and provenance. Changing a saved reading alone returned
  `xlsx_note_invalid`. Saved historical mixed and unread notes re-verified against their
  original bytes. Fresh picture-free, no-role and mixed-accepted XLSX and the CSV
  matched their baseline Markdown, spans and provenance.

Evidence retained outside the repository includes the browser screenshots, raw note and
summary, both real-model request and trace records, and the controlled case assertions
and direct-reader trace. The recorded [task criterion](../tasks/active/T-025-convert-spreadsheets.md#evidence)
is accepted for the isolated build.
