# Verify watched TXT and Markdown

Use the locked environment from the pipeline directory. Each command takes a new
workspace outside version control. The runners use fictional sources and keep
their source bytes, local HTTP traces and databases in those workspaces.

```sh
.venv/bin/python -B scenarios/check_text_host_versions.py NEW_VERSION_WORKSPACE
.venv/bin/python -B scenarios/check_text_acceptance.py NEW_CONTROLLED_WORKSPACE
```

For the real-model pass, start the watched-folder runner with
`MEMORY_OS_TEXT_MODEL=gpt-6.1-terra`, the OpenAI Chat Completions base URL
in `MEMORY_OS_TEXT_ENDPOINT`, and the existing process environment key. Leave
the page role unset. The runner uses the normal Knowledge OS startup and checks
request payloads in memory before each send. Use these same two fictional
sources when replaying the egress and evidence checks.

```sh
.venv/bin/python -B scenarios/check_watched_text.py NEW_LIVE_WORKSPACE NEW_EXPORT_DIRECTORY
.venv/bin/python -B scenarios/check_text_acceptance.py NEW_LIVE_WORKSPACE --live-exports NEW_EXPORT_DIRECTORY
```

## Independent acceptance, 2026-11-20

- **AC-1.** The normal watch selected the uppercase TXT and Markdown placements
  sharing a digest even when an unsupported alias registered first. One
  receipt used the extensionless host blob. The extensionless ineligible
  placement was refused. Changed bytes made a second item. The first item
  remained readable and restartable against its original host blob.
- **AC-2.** The authenticated HTTP endpoint refused malformed candidate pairs
  and pre-admission mismatches. Four concurrent hinted submissions promoted one
  legacy unknown receipt in one new epoch and preserved earlier events. A
  later unhinted call saw the promoted epoch. A hinted file with a PDF
  signature remained PDF. A queued file changed before take-in exposed the
  refusal under the original digest and had no replacement receipt.
- **AC-3.** Byte comparison covered BOM removal, CRLF and bare CR folding,
  decomposed Unicode, whitespace and terminal breaks. A thematic break and
  literal markup examples remained eligible. A base note of exactly 16 MiB
  succeeded. One extra byte failed with `markdown_limit`. A 50 MiB input
  reached base size validation, and one extra raw byte failed with
  `source_limit`. The signature, encoding, control and structured-document
  fixtures produced their specified outcomes. Page-only configuration
  dispatched no model requests for text, and a successful local note carried
  only the generated source header.
- **AC-4.** In the controlled normal watch, discovery received 60,941 eligible
  UTF-8 bytes in two windows. Their concatenation matched the full eligible
  stream, including the late passage. The authored directive-led metadata
  stayed local. Literal links, HTML, a table, comments, a fenced block and
  source marker lookalikes survived. Synthesis received only the validated
  titles, summaries and keywords. No visual request occurred with both roles
  configured. The rendered links matched the active anchors, and removing
  generated navigation and markers recovered all normalized bytes.
- **AC-5.** The controlled service retained the exact base note after an invalid
  reply, unclosed metadata, an absorbed marker, expiry of an isolated
  one-second description deadline, and final packaging over 16 MiB. An opaque
  flow block without eligible body skipped description. The front-matter
  refusals, empty eligible body and absorbed marker dispatched no model
  requests. Killing the process during description and reopening its SQLite
  database recovered the existing epoch. An explicit restart advanced the
  epoch with the same identity. Missing and modified sources failed without
  dispatch. After an acknowledged submission lost its child process before
  the first receipt, the real Host recovered the typed watch registration.
  A digest-only request without that registration could only record unknown.
- **AC-6.** The PDF recovery routes, Host, timeout, migration, restricted
  dispatch, section map and controlled grounded evidence scenarios passed in
  13 runs. The locked Python suite reported 159 passed.
- **AC-7.** The controlled watch retained the explicit title, author and
  approximate date, and one attributed conditional negative claim. Duplicate
  and fabricated evidence was omitted, and a sparse section carried an empty
  claim list. In both live synthetic notes, the independently sliced UTF-8
  quotes matched their section and eligible range, and the published credits
  agreed with the printed title, byline and date.
- **AC-8.** Synthetic restriction checks refused an unapproved digest and a
  digest-authorized PDF under the text-only, no-page form. Neither produced a
  provider dispatch. The owner subsequently authorized the private run documented below.

The successful live watch used one discovery and one synthesis call per file,
all recorded under `gpt-6.1-terra`. The TXT note had five sections and eight
claims. It retained the recommendation to postpone watering the northern bed
until ventilation when drops appear. The Markdown note had four sections and
six claims. It preserved the difference between the character's belief that
the bell brings the boat home and the score's instruction to ring only after
the boat arrives. The exported bytes and SQLite note digests matched on both
items. Earlier live attempts exercised malformed discovery and transport
failure outcomes before the successful replay.

With density-aware native windows, the controlled 60,941-byte watch case split
into 13 discovery requests and one synthesis. Their ordered input reconstructed
the entire eligible stream. The late evidence, complete navigation, SQLite
note and host output passed the same checks.

## Private acceptance

Both owner-supplied documents (kept outside the repository) yielded sections and attributed claims, and each used one final synthesis; the TXT needed several discovery windows. The raw TXT was refused as invalid UTF-8 before any model request. Its one legacy-encoded copyright character was transcoded in a staging file outside the repository. Reverse conversion reproduced the original bytes. The exported TXT note identifies the staged UTF-8 version.

Both isolated runs restricted the recipient, model and source digest and left the page role off. The pre-send check compared the complete eligible stream with discovery input and the exact section catalog with synthesis input. The published note matched the host, event feed and SQLite. Removing generated navigation and markers restored the normalized source. Every published evidence quotation resolved to its source byte range.

Earlier private TXT attempts retained the conversion note after an invalid section map or provider timeout. The catalog schema now advertises the bounds checked locally, dense native inputs use bounded groups of candidate starts, and the text prompt directs keyword selection to literal choices from each section’s start. The full controlled synthetic scenario and the 169-test Python suite passed.

The independent verifier counted the literal section keywords in both. TXT published no document credits. Markdown published one grounded title. All quoted evidence matched its source. The semantic cross-check was limited to lexical agreement and numbers within the source section. Human review of the paraphrased claims remains separate.
