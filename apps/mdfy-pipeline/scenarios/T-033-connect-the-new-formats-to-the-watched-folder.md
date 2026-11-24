# Connect the new formats to the watched folder (SPEC-022)

Pictures and scans, DOCX, PPTX, XLSX and CSV files placed in a watched folder reach the service by the hint of their suffix and end as final items with their notes; any other file ends as an item the service marks `skipped / unsupported_source`. The independent Verifier drives a running host through `scenarios/check_watched_formats.py`, on invented files only (made by `image_fixtures.py`, `docx_fixtures.py`, `pptx_fixtures.py` and `sheet_fixtures.py`). The driver starts its own host with a new data directory and blob store and no `OPENAI_API_KEY` or `MEMORY_OS_*` of the caller.

## How to run

From `apps/mdfy-pipeline`, with `uv` and `pnpm` installed:

1. Run A, no model role, every case: `uv run --locked python -B scenarios/check_watched_formats.py NEW_DIRECTORY`. The directory must not exist. Cases can be named: `image`, `docx`, `pptx`, `xlsx`, `refusals`, `unsupported`, `links`, `again`, `startup`. The case `again` reprocesses what the cases before it placed, so run it with them.
2. Run B, the page and the text role `gpt-6.1-terra`: with `OPENAI_API_KEY` in the environment (it goes to two `counting_proxy.py` proxies and no further), `uv run --locked python -B scenarios/check_watched_formats.py NEW_DIRECTORY image docx pptx xlsx --run B`. A run that ends `model_unreachable` on a picture is repeated.
3. The driver prints one JSON line per check and `passed`; a failed assertion stops it with the file or digest named, never a file's content.

## What each case checks

| Case | Acceptance | What it places and expects |
| --- | --- | --- |
| `image`, `docx`, `pptx`, `xlsx` | AC-1 to AC-4 | A HEIC photo, a three-page TIFF scan and a PNG diagram; two DOCX; two decks; two workbooks, a `.xlsm` copy, a 50,001-row workbook, CSV in three encodings and delimiters. Each ends final, of its kind, converted; its note is read as `GET /v1/notes/{sha256}`, as the pipeline view's `note` and `states` and as the host's own record, and the three SHA-256 agree. Run A: the note equals the stage-A reader's byte for byte, no model, describe not due. Run B: `convert.model` is the page model where pictures were read, every page request is a `PAGE_MODEL_STARTED` of the trace, the text role gets 0 requests, describe is `skipped / no_eligible_text` for a picture and `skipped / description_not_built` for the others. |
| `refusals` | AC-5 | Eleven files that are not what their name says, and a fictional PDF named `.jpg` and a PNG named `.txt`: each ends with its kind's stable reason, `note: null`, top-level `state: failed`, `describe: skipped / not_converted`, and the host's `OUTCOME ok=false` with the same reason; the PDF is a `pdf` item converted. |
| `unsupported` | AC-6 | A ZIP, a CFB stand-in `.doc`, 4 KiB of random bytes, a 1 GiB file `big.bin`: each is an item of kind `unknown`, final, `convert skipped / unsupported_source`, read by no converter (`CONVERSION_SKIPPED`, no reader line), within 60 s; an extensionless PDF is a `pdf` item; no `PREFIX_*` line. The 2 GiB bound has its own module test (`tests/test_door_formats.py`). |
| `links` | AC-7 | The same bytes as `report.docx` and `report.docx.bak` in one pass; the `.bak` first and the `.docx` two seconds later; a `.bin` renamed to `.png` and found again by the next worker's reconciliation. The item ends of the hinted kind with the stage-A reader's note; the hinted version ends `ok=true`, the other `ok=true` or `unsupported_source`. |
| `again` | AC-8 | `again` on one item of each of the five kinds (same note SHA-256 in a new epoch) and on the ZIP item (again `skipped`); a describe-only request is refused 422 `step_not_supported`. |
| `startup` | AC-12 | With the host stopped, 20 files (4 of each kind) and 5 unsupported ones are put into a watched folder; the host starts. All 25 become final items, each with one `received` event; the next worker's reconciliation finds all 25 final and submits none. |

At the end of every run the driver checks that the host dropped no relayed service line (`RELAY_DROPPED` counts 0), that no host line carries the token or a path of the run, and that each placed version has a candidate line and an outcome.

## Repeat the run

Suites: `pnpm check` and `CI=1 pnpm test` at the repository root, `uv run --locked pytest -q` and `python3 methodology/gm.py check .` in the module. The existing drivers that SPEC-022 AC-11 names run unchanged except for the assertions of the filtering they had: `check_host_pipeline.py NEW --only versions`, `check_watched_text.py`, `check_text_host_versions.py`, `check_http_service.py`, `check_mixed_pdf_host.py`, `check_watched_speech.py NEW SOURCE interrupt`, `check_speech_formats.py` and `check_pipeline_view.mjs`.
