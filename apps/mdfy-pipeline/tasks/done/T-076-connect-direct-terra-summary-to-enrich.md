---
id: T-076
title: Connect one-call Terra summaries to the native Enrich route
status: done
roadmap: R-04
spec: SPEC-058
created: 2026-11-29
updated: 2026-11-29
---

## Goal

Use the direct Terra experiment in the running application. Let the reader
verify claims against the source and reach the document's own headings.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3

## Evidence

**AC-1.** Controlled Door runs captured one request with the frozen system and
response-format hashes, the authorized eligible body and its final newline. Closed
front matter stayed in the export. Unclosed or metadata-only input, an unauthorized
or changed digest, and an absent model made zero sends. The direct path accepted
160,000 eligible code points. One code point more, the unset or disabled flag, a
different model or base, and CSV proceeded through the existing description path.
A timeout, reset or redirect made one send.

**AC-2.** The compact reader recovered the original and all indexed evidence in
controlled cases with repeated and overlapping text, missing text, multiple
excerpts, multiline evidence, Cyrillic and supplementary Unicode characters.
The retained Brief statements matched the catalog summary in order. Exact
duplicates shared one destination, and an invalid excerpt omitted its statement.
The Note panel's parser kept malformed bindings literal and excluded destinations
past its display limit. Invalid replies, zero supported statements, timeout,
transport failure and a source change after packaging kept the full conversion and
recorded the reason.

**AC-3.** On an isolated built app, installed Chrome 158.0.8127.88 watched two
invented Markdown files with the live Terra role. Both were visibly **Ready** after
31.4 seconds. The worker trace recorded one direct dispatch per version. The
host trace and read-only SQLite agreed on the successful Describe unit and note
digest. Chrome downloaded each original byte for byte. The independent compact
reader recovered those same bytes from the Markdown response, which also matched
the SQLite note byte for byte.

| Source | UTF-8 bytes | Describe | Brief links followed | Contents links followed |
| --- | ---: | ---: | ---: | ---: |
| Short study | 2,607 | 9,932 ms | 5 of 5 | 3 of 4 |
| Long program | 150,104 | 15,270 ms | 7 of 7 | 3 of 64 |

The long outline kept the first 63 and last of 166 source headings. Four of seven
model statements passed verification on the long file. Every Brief control
focused its indexed excerpt at the correct first character, including an interior
position on a line. The late condition in the long file began at byte 149,776.
On each file the first, second and final Contents controls reached their own
heading with pointer or Enter. Controlled cases separately recovered the
heading-free TXT fallback, repeated heading positions, Setext and ATX headings,
and excluded fenced examples and protected metadata from the outline. Chrome
reported only a favicon 404 and no page exceptions.

## Work log

- 2026-11-29 · Orchestrator. The owner requested direct Terra integration as
  a separate uncommitted change and a Chrome check on short and long Markdown.
  The Architect drafted the compact route and the independent Verifier read
  the specification. The isolated worktree is based on published main.
- 2026-11-29 · Verifier. Passed 28 controlled pipeline cases, three supplemental
  Door cases and 21 web navigation tests. Followed every Brief link and six
  Contents links in the isolated installed-Chrome run and checked the downloads,
  stored notes and correlated logs. Recorded acceptance for all three criteria.
- 2026-11-29 · Implementation and orchestrator closeout. Reused the compact
  v4 wire and source reader and enabled the route only through the opt-in
  with the approved Terra text role. Full locked Python suite: 2,783 passed,
  two skipped and one deselected. Workspace tests: Lake 131, server 512,
  web 122 unit and 69 Chrome tests. Type checks and the web build passed.
  Live artifacts stay outside git. The independently verified browser
  result SHA-256 is `70739ede7bc5aa70cba138d5ee0f168b225ea92d92d505042b286de007f3af8f`. The stand was stopped.
  Deviations: none. The existing compact writer may reject a source
  ending inside an unclosed Markdown block. The full conversion remains
  available in that case. At acceptance the change was uncommitted.
- 2026-11-29 · Owner authorized publication of this separate patch after
  two independent reviews. The route stays opt-in with the configured
  OpenAI Terra text role.
- 2026-11-29 · Verifier. Rechecked the two review fixes. Summary evidence
  made only of whitespace and byte-order marks is rejected. Contents
  requires the indexed span to match the complete displayed source line
  at its declared line number, including a final line without a newline.
  Passed 33 controlled pipeline tests and 23 web navigation tests.
  On a fresh stand, Chrome 158.0.8127.88 showed both Markdown files Ready
  after 29.4 seconds. Each made one live Terra request. The short file's
  Describe took 9,007 ms. All six Brief links and three of four Contents
  links opened their exact targets. The long file's Describe took 14,543 ms.
  Five of six statements were retained. All ten Brief links and three of
  64 Contents links opened their exact targets, including the late condition
  at byte 149,776 and the last heading at byte 149,108. Both original downloads
  and the compact reader's recovered source matched the frozen inputs byte
  for byte. The host, worker and SQLite agreed on the note digests
  `a0982b96f0f47138f1c802de8b2bdac28c7b484b8951371ed429dd0e3454cbf5` (short) and
  `8e92617df800ebde5e310b66a38fe88f710bc8d0bcb09e1cbda4a0a0767380be` (long).
  The verified rerun record SHA-256 is
  `99390193b7c7cd36892aa2bfec4c39e4daa2e7d178fa015cbf76f803dcdbc3f9`.
- 2026-11-29 · Verifier. Final build passed 40 controlled pipeline tests,
  two supplemental empty-conversion checks and 23 web navigation tests.
  Headings whose labels contain only whitespace and U+FEFF are skipped.
  The fallback skips those lines, and a multiline Setext heading reaches
  its first visible line. A converted body with only whitespace and U+FEFF
  keeps the base note with `no_eligible_text` and makes no model call.
  Empty bytes and a BOM that normalizes to empty retain the existing
  `empty_source` converter result without a model call.
  On a fresh stand in Chrome 158.0.8127.88, both Markdown files were Ready
  after 29.2 seconds, with one real Terra dispatch each. The 2,607-byte
  source took 9,417 ms to describe and all six Brief links worked.
  The 150,104-byte source took 14,714 ms, retained five of seven statements
  and all nine Brief links worked. Three Contents links per file reached
  the first, second and last headings. The long late condition remained at
  byte 149,776 and the final heading at byte 149,108. Both original downloads
  and recovered compact bodies matched the inputs byte for byte. The note
  digests confirmed by browser, SQLite and traces were
  `3e8862b84ea4228c7e740dbd193bd1b3211f3402931f7aa47ce0fc1b7f04b82c` (short) and
  `f70dd0001f0791454e072087e86bdf1edbdfec716288e7f4a50fc6a1a5cf7645` (long).
  The final verification record SHA-256 is
  `87a464802712e7af6f3ff77bfda778d9a7c0dea46f0e1a53d94497281423cfb4`.
