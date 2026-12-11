# Docling is the default route for the qualified formats

The live pass of [SPEC-090](../docs/specs/SPEC-090-docling-is-the-default-route-for-qualified-formats.md). A Verifier
runs it on one Knowledge OS stand with the integrated pipeline, started from the product's launch configuration, one
stand at a time. Every input is invented. The driver `scenarios/check_docling_default.py` places the corpus and
judges the independent reads; it starts nothing and calls no model.

## The stand

- a models file of the `synthetic` layer;
- `read_pages` on `deepseek/deepseek-v4.1-flash` through a loopback forwarding proxy, declared `cloud` with
  `forwards_to` OpenRouter, provider `order = ["wafer", "deepinfra"]` and `allow_fallbacks = false`; the proxy
  writes one JSON line per request with `model`, `provider`, `cost` and the payload digest;
- the Harness jobs of the first Harness profile, with `MEMORY_OS_DSH_PROFILE=synthetic`, and a listed text egress
  rule that allows the digests of the corpus's PDF, HTML and text files;
- local Whisper for speech; Pandoc for the earlier HTML and EPUB reader;
- `MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_TOKENIZER` set, and no `MEMORY_OS_T325_*` variable.

## Running the driver

Run it from `apps/mdfy-pipeline` with the module's own Python: `uv run --locked python -B
scenarios/check_docling_default.py ...` (or `.venv/bin/python -B ...`). The driver imports `memory_os`; with the
system `python3` it stops with a message that says so and does not print a traceback.

## Steps

1. `uv run --locked python -B scenarios/check_docling_default.py manifest > manifest.json`, then edit
   `manifest.json`: for every file whose entry has `"quote": null` (the picture files: PDF `scan-control`, the HTML,
   DOCX, PPTX, XLSX, EPUB and PNG fixtures) set `quote` to the text its picture shows, known from the fixture. `check`
   reports a file with an empty quote as a problem and never takes the quote from the note it judges.
2. `... place --manifest manifest.json --corpus CORPUS --watched WATCHED`. The driver generates the files that are
   marked `generated`, checks each frozen digest prefix, and writes the full digests into the manifest before any
   file reaches the stand. Supply the files marked `supplied` and the named PDF, HTML, DOCX, PPTX, XLSX and PNG
   fixtures of the product's earlier checks in `CORPUS`.
3. Wait until every item is final. Read each note over the app's MCP (`processing`, `read_note`) and save its bytes
   as `MCP_DIR/<sha256>.md`.
4. `... check --manifest manifest.json --instance INSTANCE --service http://127.0.0.1:PORT --evidence NEW_DIR
   --host-log HOST.log --service-log PIPELINE.log --proxy-log PROXY.jsonl --mcp-dir MCP_DIR` with
   `MEMORY_OS_DOOR_TOKEN` in the environment. `HOST.log` is the host's relayed log, one JSON object per line;
   `PIPELINE.log` is the service's own stderr log (the `[IMP:n][function][BLOCK]` form). Exit status 0 means no
   problem; `report.json` in the evidence directory holds the figures. With `--service-log`, `check` also compares the
two logs per operation and per block (AC-4: a line the host dropped is a difference). `check` takes one time cut
before it reads anything and compares only the lines logged up to it, so its own HTTP requests (the service logs
them at once, the host relays them later) are no difference; the per-unit comparison is not loosened. With
`--proxy-log` it
compares each file's started `PAGE_MODEL_STARTED` reads with the distinct `payload_sha256` values at the proxy
(a retry is not a read). A line without a `unit` is placed in the unit whose `CONVERT_ROUTE_SELECTED` to
`CONVERT_ROUTE_FINISHED` window holds it, with all lines of its `operation_id`; lines outside every window are
compared as a per-block total.

`check` judges one epoch at a time: `--epoch first` (the default) the first conversion of every file (item epoch 0),
`--epoch again` the conversions that `again` started later. The picture reads, bytes and times of the other epoch
are not mixed in. Run it for the first epoch, with `--mcp-dir`, before `again`; a check run after `again` with
`--epoch first` leaves out of the MCP comparison, and lists, the notes the second epoch replaced, and a run with
`--epoch again` compares MCP bytes saved after `again`.

## What `check` judges (AC-1, AC-2, AC-4, AC-6)

Per file, from the service's HTTP reply, `door.sqlite3` opened read-only, the receipt in `docling/` and the host's
relayed log (read as JSON objects): the converter and the `step_finished` route; the receipt's status and
`markdown_sha256` against the conversion base (the note body, or for a note the Harness described the `source` that
`memory_os.harness_note_reader.read_note` returns on the note's bytes); the route, reason, fallback and Docling's own reason that the log alone states, against the manifest; no
receipt left by a fallback; the quote at its slot; the MCP bytes against the HTTP bytes. Globally: the start line
`DOCLING_RUNTIME_CHECKED outcome=available`, no `comparison_*_policy_invalid`,
`comparison_image_recipient_invalid` or `comparison_office_visual_relay_required` anywhere, no dropped line of the
new blocks, no path or key in them, every proxied request on the Flash model at `wafer` or `deepinfra`, and the
spend under USD 1.00.

## Controls the Verifier runs beside the driver

- AC-2 (a)(b): `ember.pptx` and `scan-control.pdf` on a fresh instance with no page or text role, first with
  `MEMORY_OS_DOCLING_TIMEOUT_SECONDS=1`, then with `MEMORY_OS_DOCLING_PYTHON` naming a Python without Docling. The
  second file of (b) shows `reason=docling_unavailable` and no Docling child. (c) is the unit tests
  `tests/test_docling_default.py` (invalid worker reply, `KeyError` during reconciliation).
- AC-3: four instances (no Docling variable; a text role on a closed loopback port and no
  `MEMORY_OS_DSH_PROFILE`; restricted mode with no models file; a models file that lists pages for
  `scan-control.pdf` only). Each converts `ember.pptx` and `scan-control.pdf`. The routes are decided per source
  (Amendment 1, E): (a) `docling_unavailable` with `DOCLING_RUNTIME_CHECKED reason=not_configured`; (b)
  `earlier_describe_route`; (c) `source_restricted` for both files; (d) `source_restricted` for `scan-control.pdf`
  and `docling` / `qualified` for `ember.pptx` (`fallback=none`, `converter: docling-comparison`). Check them with
  `... routes --host-log HOST.log --expect SHA=earlier/source_restricted --expect SHA=docling/qualified`. Every
  note that takes the earlier reader is byte-identical to the build before this change on the same configuration.
- AC-5: (a) `MEMORY_OS_DOCLING_ALLOWED_SHA256` and `MEMORY_OS_DOCLING_TIMEOUT_SECONDS=abc`, then `again` on
  `dune2.docx`; (b) and (c) the `MEMORY_OS_T325_*` override for `flint.xlsx`.
- AC-6: a second short run whose models file excludes `gale.png`'s digest for `read_pages`.
- AC-7: convert on the build before this change, restart on this build, then `again` on `ember.pptx`.
- AC-8: on the AC-11 configuration, replace the watched `ember.pptx` with other invented bytes (one that holds a
  marker string only they contain) while its Docling worker runs. The Door reads the host's content-addressed copy,
  so the two digests each get their own unit; `source_changed` and a superseded unit are covered by the unit tests
  (Amendment 1, F). Run `... versions --instance INSTANCE --service URL --host-log HOST.log --first SHA --second SHA
  --marker TEXT --replaced-file WATCHED_FILE`: the replaced file's modification time must fall between the old
  unit's `DOCLING_OFFICE_WORKER_START` and its `DOCLING_COMPARISON_EXTRACTED` (otherwise the driver exits 2 and the
  run is repeated, not judged); then each digest `done` on `docling` with `fallback=none` in its own unit, its receipt matching its
  own conversion base, different notes, the marker only in the second, and no `DOCLING_FALLBACK` or
  `READER_RETURNED` line for either.
- AC-9 (Amendment 1, D): record start-to-ready with and without the Docling variables, the peak RSS of the process
  tree every 100 ms, and per Docling conversion the worker time (`DOCLING_COMPARISON_EXTRACTED duration_ms`), the
  end-to-end time (`CONVERT_ROUTE_FINISHED duration_ms`) and the picture-read time (`PAGE_MODEL_STARTED` to
  `PAGE_MODEL_ACCEPTED`, from the service's log). `check` takes `--service-log`, `--ready-with`, `--ready-without`,
  `--peak-rss-mib` and, for the earlier readers' medians, `--earlier-host-log` of a baseline run with the Docling
  variables unset. It judges: start-to-ready differs by under 2 s; every Docling conversion logs the extracted
  line; the judged epoch's median worker time is at most 25 s; no fallback `timeout`; peak RSS at most 3 GiB. It
  reports, without judging, the medians per kind and the estimate of a 300-file first sync (300 times the first
  epoch's median worker time). Run the same corpus once on a fresh instance with the Docling variables unset and pass
its logs as `--earlier-service-log` and `--earlier-proxy-log`: `check` then fails a Docling file that sent more
reads or more than 110 % of its payload bytes than the earlier reader: DOCX, PPTX, XLSX and HTML per file; PDF and
images as a total per kind, where extra reads must be listed one by one in `--explained-reads` (a JSON list of
`{kind, name, bytes}`); the report lists each file's `extra_reads`. The earlier readers' reads are taken from
every `PAGE_MODEL_*` line of the file whatever function logs it (`read_picture` for office, web and images,
`extract_text` for PDF); a Docling file the earlier build's log never mentions is a problem, and a kind with no rule
(CSV) is listed under `no_picture_rule` and is a problem when it logged reads. After the second epoch (`again` on `ember.pptx`, `scan-control.pdf`,
  `html-resources.html` and the CSV), pass `--second-epoch-log`: the driver lists what `docling/` still holds.
- AC-11: no paid call. `read_pages` on the OpenRouter base URL with a placeholder key, a `pages` egress rule for an
  unrelated digest, local Whisper and the Docling variables; convert `ember.pptx`, `gale.png` and
  `scan-control.pdf`, and watch the service tree's outgoing connections.

## Observed

Not yet run.
