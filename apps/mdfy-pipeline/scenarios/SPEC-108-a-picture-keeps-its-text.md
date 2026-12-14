# SPEC-108 AC-3: a picture keeps its text (live check on the stand)

Checked 2026-12-14 by an independent Verifier on the stand of the line `pipeline-defects`, persona Dauren Alzhanov
(invented tide-gauge and dock notes, codes `46120`..`46165`). `<stand>` is the stand folder, `<check>` the check folder.

## What was run

- Pictures: 760x230 white PNG, three printed lines (`Tide gauge setting A1`, `Dune dock code <code>`,
  `Logged by Dauren Alzhanov`), one picture per document, each with its own code and its own bytes.
- Documents: three DOCX (pandoc from Markdown, picture inside) and three HTML pages (picture embedded as a `data:` URI),
  each with its own body text and picture. First run with Docling on (Harness profile on, so descriptions ran), then the
  same shape of six again with new bytes (batch B) with the earlier readers (no Docling, no profile).
- Placement: the stand's watched folder, registered in the web app ("Add folder" on the Folder type page).
- Reading: `read_pages` on the models file's DeepSeek V4.1 Flash.
- Note text read through the host's `GET /notes/sha256:<digest>` (`markdown`, `processing`) and in the web app's Note
  panel (file page `/objects/<id>`).

Commands (placeholders): `uv run --locked python <check>/gen.py <out> <batch> <first code>` (makes the pictures,
DOCX through `pandoc`, HTML); `cp <out>/* <stand>/watched/`; `python3 <check>/notes.py <watched> <codes-file>` (digest of
each file, fetch the note, is the code in `markdown`); `python3 <check>/logsum.py <line> <blocks>` (log lines by block).

## Results

Docling on (profile on):

| Document | Code in the note | Log of the picture's reading |
|---|---|---|
| DOCX 1 `fae8b59d2d0b` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| DOCX 2 `6be7acc8c983` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| DOCX 3 `f2df97f78294` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| HTML 1 `2bab2362c19a` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| HTML 2 `c287c75dc10a` | yes | `PAGE_TEXT_RECOVERED mixed lines=2` |
| HTML 3 `01f77ee0386c` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |

Earlier readers (Docling off, no profile):

| Document | Code in the note | Log |
|---|---|---|
| DOCX 1 `86f3fc92097f` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| DOCX 2 `930ddcd38e41` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| DOCX 3 `a8deacd7a703` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| HTML 1 `f18bd48113a7` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` (route `pandoc_local_document`) |
| HTML 2 `16c3a2324ecc` | yes | `PAGE_TEXT_RECOVERED mixed lines=3` |
| HTML 3 `406920ee2476` | yes | `PAGE_TEXT_RECOVERED mixed lines=2` |

- 12 of 12 notes hold the code. `PAGE_TEXT_INCOMPLETE` appeared 0 times, `MODEL_JOB_NOT_RUN ... text_incomplete` 0
  times (the earlier-readers run has `MODEL_JOB_NOT_RUN reason=model_not_configured` for the description, expected
  without the profile). `PAGE_TEXT_RECOVERED` appeared on every one of the 12 readings, so in every reading the model's `text`
  alone was short of a line.
- Also read: three standalone PNGs (`scan` mode), `PAGE_TEXT_RECOVERED scan lines=2` each; the code was in their notes.
- Web app: the Note panel of the first DOCX shows the sections and, in the note text, the line `Dune dock code 46120`.
- The loss path (`PAGE_TEXT_INCOMPLETE`, `text_incomplete`) did not occur, so it was not seen live (it is covered by
  the unit tests of AC-2).

## Observations outside the criterion

- A local HTML page with its picture as a separate file beside it (3 pages, codes 46123..46125) is read without the
  picture: no `PICTURE_FOUND`, the code is not in the note, and nothing is said (no `jobs_not_run` line). The brief allowed
  an embedded picture instead, which is what the 12 above use.
- The web app's Processing column shows "Ready" for these files whatever the picture reading found; it shows no
  `jobs_not_run` entry (the spec lists this as an open question).
- Spend of the phase: about USD 0.09, of which the pictures cost under USD 0.001 (the descriptions of 9 files made the
  rest).
