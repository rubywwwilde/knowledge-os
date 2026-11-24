# Give a converted PDF a whole-book section map

The [specification](../docs/specs/SPEC-005-whole-book-section-map.md) defines four acceptance criteria. Run this scenario from the module root. Install the locked Python environment and the host dependencies first. The Host scenarios use the normal repository start command with an isolated data directory, watched folder, and blob store. Loopback HTTP access is required.

```sh
run="$(mktemp -d)"
for case in map long-line restrictions small large negative budget; do
  .venv/bin/python -B scenarios/check_sections.py "$run/$case" "$case"
done
for case in routes host recovery timeout migration; do
  .venv/bin/python -B scenarios/check_pdf_recovery.py "$run/regression-$case" "$case"
done
```

## Map and navigation

Submit the fictional mixed PDF to the actual loopback service. Capture the convert note while discovery is in flight. Verify the final YAML covers every base byte exactly once. Strip the generated contents and pairs and compare the result, including the final newline, with the captured base. Render with raw HTML anchors and GitHub Flavored Markdown tables enabled. Resolve every contents link and check that titles, summaries, and keywords render as literal text. Inspect headings, lists, fenced code, and tables. Independently read the fixture's native PDF layer and compare it to all the discovery inputs in order. Check the local scan and illustration attachments and ensure the model cannot see their sentinels or the hidden-glyph marker. Run an additional long-line fixture to exercise an actual cap cut inside a top-level paragraph. Reject a wrong recipient or source digest without dispatch. Verify a scan-only conversion produces a usable base with zero text calls.

## Complete synthesis through Knowledge OS

Watch an empty inbox using the normal Host. Move the fictional PDF into the folder. Compare the ordered first-round synthesis records with every matching YAML entry. In the larger run, compare each next-round record with the exact consecutive group it represents. For both runs, check the beginning, middle, and end concepts in the whole-book header, the Host's note hash, the SQLite note, and the current conversion and description units from the feed. Synthesis inputs contain the grounded catalog without the raw source sentinel or filename.

## Failure and recovery

Reject invalid boundary replies, cross-section keywords, refusal, malformed reduction, and an unterminated fence. Confirm the verified base survives each case. Stop the worker during reduction and verify that the reopened instance starts a fresh unit in the same epoch. Repeat with the text role removed and verify the skip. Recreate the older SQLite schema in the isolated instance and confirm a pending epoch without provenance skips while an explicit restart converts and describes again. Preserve completed earlier notes and history. Check removed or changed source between the two passes, a slow trickling response, and a later queued item. The budget case first lowers only the dispatch cap and then lowers only the cumulative deadline in separate isolated CLI processes. It verifies the normal limits of 128 calls and 1,200 seconds in code and exercises the dispatch guards without exceeding the existing PDF conversion limit or delaying the run by 20 minutes. The timeout scenario uses the production 90-second limit.

## Authorized private document

Run only in an authorized isolated Host with the approved source hash, provider, model, and image ordinals configured. First exercise the real provider with fictional input. For the private document, locate the acceptance-card passages independently in the local native source and verify their allowed offsets before model dispatch. Use the pre-send observer to verify the image and text payloads in memory. Compare its sanitized counts, the Host and SQLite note hashes and epochs, and the recovered base. Render and check all links, the private probes, and the final summary against the source. Keep the card, exported Markdown, and private evidence outside version control.

## Observed results

The mixed fixture recovered 75,121 base bytes across two discovery windows. The separate 61,199-character line split at the cap in prose, while the equivalent fenced source kept its base after a limit failure. The small Host run produced three sections and one synthesis request. The larger Host run produced 150 sections, two first-level requests and a final request combining their validated descriptions. The failure and recovery scenarios preserved the base. The production timeout canceled a trickling response after 90.0 seconds and the following item's description completed.

The real-provider fictional run used one visual request, one discovery request and one synthesis request. The accepted private Host run mapped every page into a section. Four distinct anchors led to their source passages, including the late argument that also appeared in the final summary. The in-memory outbound check matched six visual requests, one discovery request and one synthesis request, with zero unauthorized dispatches. The Host result, SQLite and the owner-accessible export had the same final hash. Stripping the generated contents and pairs recovered the original base bytes.
