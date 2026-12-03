# The note header holds everything Enrich knows, and Contents is only the anchor dictionary

Task T-089, specification SPEC-073 (decisions DEC-074, DEC-075). Run on 2026-12-03 by an independent Verifier on the
uncommitted change over `fbc04d2`, against a clean checkout of `fbc04d2` as the base. Real calls to one OpenAI text and
page model, local speech recognition, search by words only (no embed job configured). Invented data only: the invented
persona corpus, invented office files and PDFs, two invented recordings and two made for this run (a long reading and
a long text). Evidence (notes, logs, scripts, recordings of model answers) is kept outside the repository, beside the
stand. No key, key path, machine path or note text is recorded here.

## Procedure (repeatable)

1. **Inputs.** One invented file per family: TXT, Markdown, Markdown on the direct route, DOCX, picture, PPTX, XLSX,
   CSV, HTML, EPUB, text PDF, scanned PDF, a short recording (voice message) and a two-person call (one proposes, both
   agree, one promises a dated action); then a 10.5-minute invented reading (transcript 15,486 bytes), invented long
   texts of 26,743, 23,198 and 24,863 bytes, a Markdown file with its own `## Brief` heading and a text PDF with a printed title
   and date.
2. **Base app.** The base build's server started from the launch configuration with the stand's models file
   (synthetic layer; direct job off for this phase); the watched folder added with `POST /folders`; all 13 AC-1 files
   placed; every note read through the app (`GET /notes/sha256:…`), the store row and the correlated log events kept.
3. **Replay wiring.** Per build a standalone `memory-os serve` (environment from `scenarios/service_env.py`) behind
   `scenarios/replay_provider.py`: the base build in `record` mode against the real model on the AC-1 inputs (six groups
   in parallel, the direct route in its own run), then the base build and the new build in `replay` mode on the same
   inputs. A loopback tamper provider (the Verifier's, replaying the same recordings) edited one final answer: tag
   and first summary point `1e3` (AC-1), a summary point typed `goal` with no goal outcome (AC-6), a typed point with a
   matching outcome (AC-6).
4. **New app on the same store.** The base server stopped; the new build's server started on the same data folder;
   every note read again and its bytes and digests compared; `again` (`step: full`) asked for every item through the
   stand's reprocess hook; then `step: describe` for both recordings; the long sources, the own-Brief file and the
   extra PDF placed in the watched folder; then the models file switched to the direct job and the direct-route
   Markdown placed.
5. **Checks.** An independent checker (the Verifier's code, not the module's readers) over every new note: fence lines,
   the header parsed by PyYAML and by the host's YAML 1.2 parser with the host's options, version markers, flat keys,
   item ids, every anchor re-derived from the index spans (compact), from the segments by the passage rule (speech) or
   from the evidence bytes (PDF), literal fact values, `dates`, the visible guide, DEC-009. Checked against itself on 28
   mutated goldens (all caught). Base rows (base build's own reader) compared with the new header items (own parser)
   field by field and span byte by span byte. Every reader of both builds, search's cut of both builds and the web
   panel's contents function of both builds run on every earlier note. The MCP `read_note` (pages joined) and `search`
   on the running app. The Note panel in a real browser on version-4 and version-6 notes. Logs read by digest and epoch.
6. **Static.** The module's tests (`uv run --locked pytest`), search's tests, the server's pipeline tests; SHA-256 of
   every prompt, schema and limit constant at base and build.

## Result, per criterion

| AC | Observed | Result |
|---|---|---|
| 1 | Real calls in the running app: 10 compact notes (TXT, Markdown, direct Markdown, DOCX, picture, PPTX, XLSX, CSV, HTML, EPUB) carry `section_map_version: 6, evidence_version: 2`, 3 recordings `speech_guide_version: 5`, 3 PDFs `fact_version: 2`. 36 new notes in all (app, replay, tampered, the two long sources) parse to equal values in PyYAML and in the host's YAML 1.2 parser, every string reading back as itself; exactly two fence lines, no header line `---` or `...`, flat keys scalars or lists of scalars. The quoting rule, run on 44 strings (the 13 of the criterion and 31 more) in the block and the flow form: all read back as strings in both parsers. The replayed voice message with tag `1e3` and summary point `1e3`: `NOTE_HEADER_WRITTEN quoted=2`, the host's note check accepts it and reads both as the string `1e3`. One `NOTE_HEADER_WRITTEN` per note with the right family and version. Docling and hybrid PDF: tests only | accepted |
| 2 | Replay of the base recording: 12 compact and speech pairs and 2 PDFs. Counts (base rows, new items) equal per letter for every note (207 compact and speech items, 9 PDF facts); ids, kinds, statements, titles, descriptions, keywords, qualifiers and fact values equal; each content fact's `topic` is its base parent; every field's spans hold the same bytes; catalog keys equal; PDF: the base identity rows and section facts equal the new `facts` in order and values, `document_credits` and the rest of `section_toc` unchanged. A negative control (one statement changed) is caught. For all 17 new real-call notes: header counts equal `NOTE_HEADER_WRITTEN`; `facts - facts_identity` and `facts_identity` equal `HEADER_FACTS_PUBLISHED` `facts` and `identity_rows`; compact `summary_points`/`topics`/`outcomes` equal `TEXT_GUIDE_VERIFIED` `overview`/`chapters`/`outcomes` | accepted |
| 3 | 0 failures over the 36 new notes: every item has non-empty anchors of its family's pattern, no repeats, numeric order, present in the body, equal to the anchors re-derived from its spans or evidence; every fact value literal in its field's spans or evidence quote; every `dates` literal on each item it lists and every date, period and due of a published item in `dates`. The module's offline readers accept all of them | accepted |
| 4 | Every new guide block holds only `## Contents`, one row per topic in header order with the title and the links of its anchors (speech: at most three timecodes of its passages; PDF: one row per section), no description, keywords, indent, `bN`/`kN`/`oN` row or `**kind**`. The source's own `## Brief` heading stays in its fragment. Both recordings: `## Time Contents` and `## Transcript` byte-equal to the base build's for the same replayed answers; the base header keys byte-equal | accepted |
| 5 | 28 mutations of the v6, v5 and PDF fact-version-2 goldens: the compact, speech and PDF readers and `guide_wire.read_note` refuse every one with a stable reason (guide_wire always `media_timeline_invalid`); the host's check refuses all 11 speech mutations (`invalid_speech_timeline`, version 4 `invalid_note_header`). Search cuts every refused note by headings with a refusal named, except compact version 5, cut by headings with no refusal named. The web panel gives no control and no error for a generated Brief and for version 5; for a row with a description, a link to a missing fragment and guide records out of order on a real version-6 XLSX note it drops only the bad row or keeps the controls (3 or 4 of 4), with no error, as the version-4 panel does today | not accepted: two deviations from "Passes when" |
| 6 | Real call: the call recording has 2 typed summary points, each with an outcome of its kind overlapping its statement span (the voice message 2 as well). Replayed: the matching point keeps its `kind`; the point typed `goal` is published without `kind`, `SPEECH_REFERENCES_SELECTED typed_brief=1 brief_kind_unmatched=1`; the speech reader, `guide_wire` and the host's check accept all three notes | accepted |
| 7 | Recording, real call, B = 15,486: `summary_points` 6 ≤ 12, `topics` 7 ≤ 24, content facts 0 ≤ 34, `HEADER_FACTS_PUBLISHED facts_cap=34` = min(48, 4 + B // 500). Text, real call on a standalone service of the build: an invented 24,863-byte English text (E = 24,863) described with `HEADER_FACTS_PUBLISHED facts_cap=48`, 0 content facts and 1 identity fact, `summary_line` 7; the 23,198- and 26,743-byte Russian texts were not described in five runs (build three, app one, base one): the second half of the discovery window ends `model_timeout` at the 120-second call limit, on base as on the build. Scripted: 60 facts over 8 topics publish 48 with `facts_trimmed=12`; 10 authors publish 8 with `identity_dropped=2`; three title facts without a credit publish one with `identity_dropped=2` (Verifier's call); a 70-heading outline publishes 64 topics ending with the last; 13 direct statements refused; a review that pushes a speech count over its cap fails `section_map_limit` (test on a short transcript) | accepted (the trimming at 48 only by the scripted case) |
| 8 | Replay: 51 requests per build, 0 unknown, equal per item and phase. SHA-256 of 161 prompt, schema and limit constants equal at base and build. Real calls on the same 13 inputs: 43 requests at base and 43 on the build | accepted |
| 9 | 33 earlier fixtures and 27 base-build notes (13 from the base app, 14 from the base replay): every reader of the new build accepts every one and returns results equal to the base build's (82 reader runs); search's units and cards equal for all 60 (`CUT_VERSION` stays 4); the web panel's controls equal. The graph's seed builder gives equal seeds from the base reader on version-4 notes and the new reader on the version-6 notes of the same answers; the version-4 golden still reads. Real browser on the new build: a version-4 XLSX note shows its 25 citation controls and a click jumps to the cited row | accepted |
| 10 | After the new build started on the base store, the 13 notes' bytes, digests and store rows were unchanged. After `again`, every note carries its new version and passes AC-3 and AC-4. Describe-only on a version-5 recording in the app, and on a base version-3 recording in a base instance opened by the new build: `SPEECH_BASE_REUSED`, then `NOTE_HEADER_WRITTEN`; the version-3 note became byte-equal to the fresh version-5 note | accepted |
| 11 | `read_note` pages joined equal the stored note's SHA-256 for all 18 notes read (17 new, 1 conversion-only). Search (words only) finds the new text note with `via` `fact` and `outcome`, the text PDF with `via` `fact` in the section unit that holds the fact's first evidence byte, and the PDF with a printed title with `via` `credit`. The three recordings reach the host's `OUTCOME ok=true` with the stored note's digest. Real browser, new build: version-6 PPTX (14 controls in 4 topic rows), XLSX (21 in 4) and direct Markdown (8 in 8) notes show one control group per Contents row, no Brief or Outcomes section, and a click jumps to the cited slide line, sheet row or heading; no console error | accepted |
| 12 | Every new note has one `NOTE_HEADER_WRITTEN` with all twelve keys, counts only, relayed by the host with none dropped; every compact note logs `TEXT_NOTE_PACKAGED summary_line` (at most 7) and no `guide_heading_line` | accepted |

Tests: module 3151 passed, 2 skipped; search 188 passed, 4 skipped; the server's pipeline tests 93 passed. No key-like
string in the logs or the evidence.

## Defects and deviations

- AC-5, search: a compact note with `section_map_version: 5` is cut by headings with no refusal named (the cut has no
  reader for that version and records none).
- AC-5, web panel: for row-level faults (a Contents row with a description, a link to a missing fragment, guide records
  out of header order) the panel drops only the faulty row or keeps the controls, instead of showing no controls. No
  error is shown; the version-4 panel behaves the same today.
- Not of this change: today two invented Russian texts of more than 22,000 bytes could not be described with real
  calls, on base as on the build (a discovery call over the 120-second limit, `model_timeout`).

## Departures

- The replay wiring used a models file per standalone service, with the chat jobs on a loopback proxy provider that
  forwards to OpenAI, instead of the endpoint variables: the direct route needs its own job, which the variables
  cannot point at a loopback address. Both builds used the same wiring.
- The replayed `1e3` speech note was given to the host's `verifyNote` by a script of the Verifier's, not by a server
  test. The tamper was the Verifier's provider: the final answer edited, the source review answered with no edits.
- The direct-route file was placed after the other phases, with the stand's models file switched to the direct job.
- The speech over-cap scripted case is the module's test on a short transcript, not 13 points at B ≥ 10,000.

## Re-acceptance of AC-5 (2026-12-03)

After the fix of both AC-5 deviations (search's dispatch and the web panel's version-6 checks), an independent Verifier
ran AC-5 again on the working copy, with no model calls, and checked that AC-9 and AC-11 still hold for search and the
web Note panel.

1. **Search.** The 30 notes of AC-5 (mutations of the v6, v5 and PDF fact-version-2 goldens and their good originals)
   cut by the new `cut.py`. Every one of the 27 malformed notes is cut by headings with a refusal named; the compact
   version-5 note gives `unknown_section_map_version` (reader attempted: compact). The other 29 results are equal to the
   first acceptance's. The good notes keep their reader (compact, speech, PDF).
2. **Web panel, mutations.** Three real version-6 notes of the running app (PPTX, XLSX, direct Markdown) mutated in 15
   ways: a Contents row with a description, a link to a missing fragment, a link to an existing fragment its spans do
   not cite, a cited link left out, guide records out of header order, a guide record missing or repeated, a row
   repeated, misnumbered, indented or without its marker, a fact row, a generated Brief, a generated Outcomes, version 5.
   All 43 faulty notes give 0 controls and no error; the good notes give 14 controls in 4 rows (PPTX), 21 in 4 (XLSX),
   8 in 8 (direct). The first acceptance's 5 faulty notes give 0, its good note 4, its two faulty version-4 notes 14 as
   at base.
3. **AC-9 and AC-11 kept.** On the 60 earlier notes (33 fixtures, 27 written by the base build) search's units and cards
   (521 and 599) and the panel's controls are equal to the base build's. On 30 new notes the cut is equal to the first
   acceptance's, and the panel's results on the 14 replayed notes are too.
4. **Real browser** (the new build on the stand): a version-6 XLSX note shows its 21 controls and a click focuses the
   cited sheet row; a version-6 PPTX note whose first Contents row was given a description, by editing the note
   response in the page (the store untouched), shows the note as plain text with no controls. No console error from
   the panel (the only console entries are WebSocket retries from before the server answered; their count did not grow).
5. **Tests.** Search 196 passed, 4 skipped; web vitest 177 passed; `pnpm check` exits 0.

| AC | Observed | Result |
|---|---|---|
| 5 | Every strict reader refuses every mutation (first acceptance, code unchanged); search names a refusal for all 27 malformed notes; the web panel shows no controls and no error for every faulty version-6 note | accepted |

Observation, not a deviation: a description written with an escaped separator (`&#183;`) cannot be told from a title
holding a middle dot, so the panel keeps the controls of such a row; it checks the row's shape and bindings, not the
header's title; the version-4 writer separates a description with an unescaped ` · `, which the panel refuses.

