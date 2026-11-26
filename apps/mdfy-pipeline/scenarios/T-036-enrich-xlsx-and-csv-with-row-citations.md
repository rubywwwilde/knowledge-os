# Read a shipment exception and open its spreadsheet rows

This scenario checks spreadsheet enrichment on an isolated Knowledge OS instance.
The shipment data and supplemental workbook are fictional.
[Specification](../docs/specs/SPEC-025-enrich-xlsx-and-csv-with-row-citations.md)

## Set up and use the app

1. Build the app and start an isolated server as described in
   [Checking a change in the running app](../../../docs/development.md#checking-a-change-in-the-running-app).
   Start with empty data, blob and watch directories. Give the text role the approved model
   and leave the page role unset.
2. In installed Chrome, use **Add folder** to register the empty watch directory. Place the
   workbook and CSV from the specification there. From the file list open each file after
   it reaches **Ready**. Use **Download** to retrieve the original from its file page.
3. Read **Brief** and **Contents**. Follow the 42-unit observation with the pointer and the
   50-unit requirement with Enter. Record the control, focused line, current file route and
   the destination's visibility in the scrolled Note panel.
4. Read the current note from the app and the standalone service. Read the item and event
   rows independently from `door.sqlite3`. Decode the exported Markdown with
   `compact_note_reader.py`. Use the standalone XLSX or CSV reader on the original bytes to
   compare the unmarked body and conversion metadata. Match the note and item digests to
   the host and worker traces.
5. Repeat the watched-folder path with an unreachable loopback text endpoint and with no
   text role. Seed a separate instance on the earlier conversion-only revision, reopen its
   two terminal notes after the upgrade, and explicitly reprocess each one after checking
   that reading left its history intact.
6. Use isolated HTTP instances to control the restricted transport, modified stored
   provenance and source replacement timing. In a separate Chrome pass, route canonical
   compact-body fixtures to the Note panel for mixed references, an absent or duplicated
   span ID, a literal external link and an evidence target past the display cap.

## Independent run on 2026-11-26

The real-model run used the application assembled on base
`f858498545d093abb02f5ce4b4b05414b1c685db`. The frozen source-manifest SHA-256 was
`e4316d6bcbe3f9d0dc32771a3cb936d3916210ebb2892824e69b340bc784eac7`.
The text role made three requests per original to `gpt-6.1-terra` at the OpenAI endpoint.
The final UI-only amendment was checked on a copy of that stand with the model roles
unset. Its frozen source-manifest SHA-256 was
`e8fba6742deffb13c7aed8dbdfc42cc0d106669dd1a823e2dfbe85e159852122`.
All five acceptance criteria passed within the first-slice scope.

### AC-1 and AC-2 · The guide answers the question and opens the original rows

Both originals downloaded from their own file pages byte for byte. Both notes reached
**Ready** with conversion and description `done`. The app, service, SQLite and offline
export agreed on each note's SHA-256. The offline reader recovered the complete unmarked
XLSX body of 425 bytes and CSV body of 332 bytes. CSV record 2 kept the literal `<br>`
and records 3 and 4 kept their authored numbers.

| Original | Original SHA-256 | Standalone Markdown SHA-256 | Enriched Markdown SHA-256 |
| --- | --- | --- | --- |
| XLSX | `6201092a73eab7b1f10072065c8cf4db484331d2b7b7e44bd1774922fe72c8fd` | `82f7fb60d7eb6de13fb18be6273d7cd51bca245d5d81e5b56271bb2c3d1072f0` | `ec716da1657ef6b83aad3e25744b3a76342941dbdad70c673dafe47d3f5853c0` |
| CSV | `b348a3a11cc94e2c3f8714adb7c4d93a8076ed56d597b5e3cb309247b72bae4e` | `1929cc51faa45a09ebdd26d05d422c071b6acaff490bacade2a218e5cf78b07d` | `65d2fe3538732e15d19ec12be9bcac6baffdca90d0275905411b85eadc6fce66` |

The XLSX guide cited Inspections B1 and B3 for 42 units passed, and Release rules B1
and B3 for the 50-unit minimum. The below-minimum assessment cited Release rules D3
along with both values and roles. The CSV guide cited the receiving observation in
record 2 and the requirement and authored assessment in record 3. It kept the separate
QF-27 record out of the QF-17 conclusion.

| Contents destination | Input | Focused source line |
| --- | --- | --- |
| Sheet 1 · Inspections · Row 3 | Pointer | `\| 3 \| QF-17 \| 42 \| units \|` |
| Sheet 2 · Release rules · Row 3 | Enter | `\| 3 \| QF-17 \| 50 \| units \| QF-17 is below the release minimum. \|` |
| Record 2 | Pointer | `\| 2 \| Observation \| QF-17 \| 42 \| units \| Counted at<br>receiving \|` |
| Record 3 | Enter | `\| 3 \| Requirement \| QF-17 \| 50 \| units \| Minimum for release. QF-17 is below the release minimum. \|` |

The four controls matched the amounts' exact compact-index spans. Focus moved to the
source line and the file route stayed selected. On the original run, all four targets
moved from zero visible pixels to a visible line. Installed Chrome 158 reported a
`favicon.ico` 404 and recorded no page errors. The final UI reopened both saved notes
with their original digests, epoch, attempts and event sequences. It repeated all four
jumps with the same focus and scroll behavior. The startup reconciled two finalized
versions with zero submissions and made zero text requests.

In the supplemental Chrome fixtures, a cross-row quote and a generated table header
shared a § reference with a valid Record 2 quote. The app retained the literal § beside
the working Record 2 control. The same control survived a missing span ID, an ID assigned
to two different raw ranges, and a sibling target beyond the 2,000,000-character cap.
The source-supplied external link stayed visible as literal text.

The real-model trace matched `SUBMITTED`, the receipt, `XLSX_REVERIFIED` or
`CSV_REVERIFIED` with `outcome=match`, `PROVENANCE_VERIFIED`, the three text requests,
`TEXT_NOTE_PACKAGED`, and the describe commitment by item, epoch and unit. Both
terminal rows had epoch 0. XLSX used description unit
`01a21897-2d2a-71b5-a6c3-ac26d2a1350e`, reader
`94d15d50d3204bef8c89931a63eaac17` and event 18. CSV used description unit
`01a21896-d172-7237-ad34-84a583e6ced4`, reader
`30fb72484d3f46ec9635e32b003760c3` and event 10.

The first candidate's XLSX quantity statements bound their values without their role
headings. The corrected guide supplies both in **Brief** and **Contents**. A controlled
source-review answer using `@row` on the corrected service published four single-row
spans for the workbook and two for the CSV.

### AC-3 · The text role uses the verified authorized part

Eleven controlled service cases exercised real configuration and policy checks before
a fixture transport. A mismatched endpoint, mismatched model and explicitly empty ordinal list
were refused at startup. A wrong digest, XLSX without ordinals, and CSV with an ordinal
list each returned `source_not_authorized` before dispatch. Workbook sheet 1 reached the
model while the sheet 2 heading, minimum and assessment stayed local. Authorizing absent
ordinal 3 yielded `no_eligible_text` with zero calls. An authorized empty sheet's heading
was the only published eligible span when the other sheet held the excluded data. The
authorized CSV used both records with the ordinal variable absent.

A second workbook carried distinguishable chart, picture, kept-row, print, comment,
filename, hidden-sheet and very-hidden-sheet markers. The authorized chart and authored
alt text were available. Model picture text and the kept row survived in the local
conversion with zero occurrences in the eligible bytes and text dispatches. The print
header and comment stayed out of the conversion. Hidden and very hidden sheets outside
the selected ordinal stayed local. The transport captured presence in memory. The logs
carried operation, unit, counts and outcomes. Every published evidence quote resolved
inside a half-open authorized UTF-8 range in the unmarked body.

### AC-4 · The published note stays bound to its original version

The isolated service checked six paths per kind. A rewrite after conversion, a corrupted
span and a mismatched nonzero provenance epoch each failed before dispatch. In a later
epoch, a stored legacy epoch-zero conversion re-derived and completed on both kinds.
The XLSX test reused saved picture placement with zero new picture requests after
restart. The CSV test recovered a saved UTF-16LE tab-delimited conversion.

A rewrite after the first successful text dispatch left one total request and no guide.
A rewrite after guide assembly reached `PUBLICATION_REFUSED` with `source_changed`
after three requests. In both, and in the three earlier failures, the only durable note
was the complete conversion. The terminal service response, SQLite digest, event number
and correlated commit or refusal agreed.

### AC-5 · Failed enrichment and old terminal notes keep the base

The unreachable loopback endpoint refused two connections for
each source. The panel showed **Not enriched**, gave the reason that the model could
not be reached, and kept the complete conversion with its standalone SHA-256. With no
text role the worker reported `model_not_configured` with zero text requests.
Historical `description_not_built` notes from `bedca9dc4200605ad5b88a04227ee3523f03b903`
reopened with their bytes, epoch, attempts and event lists intact. Explicit reprocessing
then completed in new epochs 17 and 26 through the controlled endpoint.

The supplementary workbook had one protected table row of 65,073 characters formed
by 64 long authored link targets. It hit the existing 60,000-character discovery limit
before any text request, kept its complete 67,185-byte base note and reopened in Chrome
with `Not enriched: section_map_limit.` This bounds the result for oversized protected
rows. The wider spreadsheet format and profile qualification in SPEC-019 remains open.
