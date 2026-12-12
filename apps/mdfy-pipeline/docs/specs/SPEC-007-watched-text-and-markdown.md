---
id: SPEC-007
title: Convert watched TXT, Markdown, JSON and XML to enriched Markdown
roadmap: R-03
status: ready
created: 2026-11-20
updated: 2026-12-12
---

## What we build

A newly registered version of a `.txt`, `.md`, `.json` or `.xml` file (JSON and XML since the amendment of 2026-12-12 below) in a Knowledge OS watched folder reaches the bundled pipeline, produces a Markdown note locally, and is described by the Harness passes route when its profile is set ([SPEC-099](SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md); the text-model description below is superseded, see the amendment). Knowledge OS reads the result and its processing history through the existing HTTP service. See [the routing decision](../decisions/DEC-005-watched-text-and-markdown.md).

**Intake.** Keep PDF signature selection for any watched name. For the new route, match the final suffix case-insensitively on the registered placement in the trusted folder-watch handoff. An extensionless watched non-PDF and any other suffix stay out of automatic text intake. An unchanged rename follows existing placement behavior and does not create a new content version. A version that gains a hint by a rename (for example `export.dat` to `export.json`) is offered under its new name at the next start: by the watch's catch-up of renames made while the app was off, and by the start-up submission of hinted versions whose item is `unknown`. Select eligible watch candidates before coalescing jobs by digest, so an ineligible placement cannot occupy the slot needed by an eligible one. The trusted handoff carries the eligibility bit and the existing content ID, without passing the original filename to Python.

The authorized loopback `POST /v1/notes` accepts the existing path-only request or the optional pair `"format": "text", "expected_sha256": "<64 lowercase hex>"`. Supply both or neither. Invalid combinations or values return HTTP 400 `usage`. An explicit pair enables inspection of an extensionless host blob or other direct local path. Path-only calls retain PDF signature selection and the existing unknown-format behavior for a new non-PDF digest, even if its direct path ends in `.txt`, `.md`, `.json` or `.xml`. For a hinted call, compare the opened file's stable digest with the expected digest before admission and again at take-in. A mismatch found before admission returns HTTP 409 `changed_since_submitted`. A mismatch found after a queued acknowledgement is a `changed_since_submitted` refusal visible to polling under the original digest through the current refusal contract. No replacement receipt or model call occurs. A verified PDF signature takes precedence over the hint. Keep the existing agreement on a shared source path and reuse the host's blob in place.

**Recognition and normalization.** The text candidate route uses a common kind `text` and media type `text/plain` for all four suffixes. Source bytes must meet the existing 50 MiB verified-source ceiling (52,428,800 bytes), decode as [SPEC-023](SPEC-023-read-text-in-an-older-encoding.md) says (UTF-8 with an optional leading BOM, or an older encoding it names), and have no C0 or C1 controls except TAB, CR and LF. Check binary signatures before decoding and check for an HTML document and control characters before describing. The binary signatures refused by the text reader are PNG, JPEG, GIF87a/GIF89a, ZIP, gzip and ELF. The explicit signature, encoding and control-byte tests define this bound; universal file-type inference is outside scope. The HTML-document refusal is the only one of its kind: a source with a leading HTML document declaration or root (`<!doctype html`, `<html`, `<head`, `<body`), matched ASCII case-insensitively after leading whitespace, complete leading comments (a comment opener followed at once by `>` is an empty one, as in HTML), an XML declaration and processing instructions (each ending, as an HTML parser ends it, at its first `>`), so an XHTML page is refused too; an unterminated comment or instruction leaves no root, and the source is text. JSON and any other XML document are text (amendment of 2026-12-12). Match tag names at tag boundaries. Text containing examples within paragraphs, fenced code, or Markdown with embedded HTML remains eligible. A TXT containing only ordinary prose is valid Markdown source for this route. No format guessing is used; decoding is SPEC-023's. The local body removes the first UTF-8 BOM, folds CRLF and bare CR to LF, and preserves all remaining characters, including the number of terminal line breaks, indentation, trailing spaces and Unicode composition. Do not add a final newline when the source has none. The complete base Markdown, including generated YAML, is limited to 16 MiB (16,777,216 UTF-8 bytes).

**Local note and model-visible input.** The generated outer YAML has `kind`, `media_type`, `sha256` (raw digest), `size_bytes` (raw size) and `converter`. The local body is the normalized source. Recognize source front matter conservatively when the first line is exactly `---`. For recognition, look past leading blank lines and lines whose first nonspace character is `#`. The next line is metadata-shaped when it begins with a YAML-style mapping key and colon, a flow mapping or collection (`{` or `[`), or a `%YAML` or `%TAG` directive. A mapping cue includes an unquoted letter/underscore-starting key of letters, numbers, spaces, underscores, hyphens or dots followed by a colon and whitespace/end of line, or a quoted key followed by a colon. A closing delimiter following only blanks and comments also qualifies. If the file ends after comments with no closing delimiter or body to distinguish them, treat it as an ambiguous candidate. A single thematic break followed by ordinary prose, a heading with ordinary prose, or a list stays body text when these cues are absent. A leading Markdown block with the same cues as metadata follows the conservative metadata rule. Reserve the opaque block through the first subsequent standalone `---` or `...` line. For a directive-led block, require an exact `---` line after the leading directive, blank and comment lines, and consume it as the YAML start marker before looking for the final delimiter. If either marker is absent, treat the candidate as unclosed. Keep the entire block as literal local source, including malformed YAML and fields with names used by the generated header. Do not parse or promote any source YAML into the generated header or model policy. With no closing delimiter, retain the local note and fail configured description with `source_frontmatter_unclosed` before a model call. With delimiters but no eligible non-whitespace after them, skip description as `no_eligible_text`. The same rule applies to identical bytes under any of the four suffixes.

Only the eligible normalized body goes to text discovery, as literal untrusted text. Inline or embedded HTML, Markdown links, images, reference definitions, code and relative paths are treated as authored strings. The pipeline neither renders nor executes them, resolves references against the filesystem, nor retrieves linked targets. Discovery sees the literal syntax including written URLs that occur in the eligible body. Synthesis receives only validated section metadata from discovery. Both calls exclude source front matter, host-supplied paths/names, generated wrapper and navigation, runtime credentials and any fetched content. Content is never sent to a visual model on the text route.

**Enrichment and positions.** Use the same bounded text discovery and reduction contract as PDF to cover the entire eligible text, preserving original language and source-grounded keywords. Emit the existing catalog fields and `enriched_by`, plus `section_map_version: 1` and an ordered `section_toc` with section title, summary, keywords, linked anchor, byte range, eligible and local byte counts. A section range uses half-open offsets in the unmarked normalized UTF-8 body and sections cover that body exactly once, including any local-only front matter. Use the existing generated Contents and paired section markers. Marker IDs avoid collisions with source literals. Removing only generated Contents and paired markers, including their generated padding, reconstructs the normalized body byte for byte. Markers must be active at safe top-level block boundaries. A body that absorbs a closing marker (for example, an unclosed fence) or cannot be covered within the existing section/window/model/output budgets produces a failed description and retains its local note. Use the existing discovery and reduction limits, including the 16 MiB final Markdown bound. Apply [the attributed-evidence contract](SPEC-006-grounded-document-evidence.md) to text in the same discovery calls. Each section exposes `claims` with subject, relation, object, attribution and source evidence. Preserve direction, speaker or viewpoint, conditions, uncertainty and negation in the source language. The YAML has `evidence_version: 1` and `document_credits` for supported explicit title, credited authors and date as written. Evidence has `source: native`, an exact `quote` and half-open UTF-8 byte offsets within the contributing section and one eligible native run. A claim's section is its containing `section_toc` entry. A credit carries its `section_id`. Opening credit cues apply to the first eligible lines of the document, measured from the start of eligible text. Do not infer credits from filenames, source YAML, contextual names or references. Keep unknown or conflicting singleton credits absent. Omit optional evidence with unmatched or ambiguous quotes after the existing layout-whitespace check, count refusals, and surface closed-schema violations as description failures. Text notes omit all page fields, page ordinals and page evidence. PDF continues to use its existing coordinates and egress rules.

**Durable stages and recovery.** At every reading boundary enforce the existing checks for a regular nonsymlink source, source identity, raw digest and changes during reading. Keep refused text candidates out of model dispatch. Text conversion reports `unsupported_format` for binary or control bytes or an HTML document, `invalid_text_encoding` for bytes SPEC-023 does not decode, `empty_source` for an empty, BOM-only or whitespace-only source, `source_limit` for a raw text candidate over 50 MiB, and `markdown_limit` for a complete base note over 16 MiB. `unsupported_format` and `empty_source` are unsupported conversion outcomes. The other reasons are failed outcomes. Conversion failure exposes no note and describe is skipped as `not_converted`. The usual source missing, changed and unreadable reasons apply on retry. With the text role unset, the successful local note is final and description is skipped as `model_not_configured` even if a visual role exists. Model failure, unauthorized source, map failure or invalid stored provenance retains the locally converted note. No partial enriched header or section map is published. Reverify the raw source, normalized body, generated source metadata, current epoch and base-note hash before description. Recheck the opened source identity before each provider request and before publishing. Report the actual successful model in both the stage and enriched header. Failed or skipped description never claims successful model provenance.

Deduplicate globally by raw digest. Store a single route and item per digest. A second submission of identical bytes under a different supported suffix sees the same item and current epoch. A normal hinted retry keeps that identity and kind. A no-hint submission cannot demote a recorded text item. One compatibility transition is allowed. A verified, recognizable text candidate can promote an existing `unknown` receipt to `text` exactly once in a new processing epoch, atomically with the new epoch and source reference, using the restart history plus the recorded submission. Preserve item ID, original receipt and earlier events. Later identical submissions see the current item. A simultaneous older-epoch result cannot publish into the new epoch. HTTP/host observation must target the promoted epoch. A no-hint submission or a refused text candidate cannot promote a prior `unknown` receipt.

An explicit restart reprocesses the stored kind and verifies the same digest. If a watch submission must be reissued before the first receipt, retain the original typed watch context and expected digest. Digest-only recovery can observe or restart an existing receipt. Without a receipt or trusted text candidate context, digest-only recovery does not infer text authorization from the blob. Worker recovery after a committed receipt uses the stored kind and existing epoch. Old versions at the same placement remain addressable by their distinct digests with their own host blobs and epochs.

**Private acceptance.** A separately authorized private run uses a fresh restricted instance. Honor the existing exact-source digest, allowed model and OpenAI endpoint restrictions for direct model access. A text-only private run can omit the PDF page list and must leave the visual role off. The no-page form authorizes text-source dispatch only and fails closed for PDF input. The existing restricted PDF form keeps its page list and existing egress protections. Check authorization before dispatch. Keep the private watch, host data, service instance, terminal capture, request audits and exported note in an access-restricted local workspace outside version control. The pipeline trace carries identifiers and counts as usual. Ordinary host diagnostics may contain filenames or filesystem paths on watch refusal, unsettled-file reporting or blob-copy fallback. Capture them only inside the private workspace and do not forward them to shared log sinks, console transcripts or repository evidence. Export only a content-free summary of permitted outcomes and aggregate counts. [The private request](../../OWNER.md#q-003--access--closed--supply-private-text-examples-for-the-watched-folder-check) records source-specific permission. It applies only to private acceptance.

## Amendment of 2026-12-12: JSON and XML are text

The owner's word of 2026-12-12 (translated): JSON and XML are already structured formats, so give them to the
Harness in our pipeline without pre-processing, and it will cope. The case behind it was a chat export saved as
JSON that the app showed as a kind it does not read. [DEC-084](../decisions/DEC-084-json-and-xml-are-text.md)
records the choice; it amends [DEC-005](../decisions/DEC-005-watched-text-and-markdown.md).

**Description is SPEC-099's.** Since [SPEC-099](SPEC-099-harness-enrich-with-review-passes-is-the-only-enrich.md)
the text route is described only by the Harness passes route
([SPEC-095](SPEC-095-harness-enrich-is-a-free-draft-then-review-passes.md)). The passages above on text discovery,
synthesis, `section_map_version`, `section_toc`, generated Contents and `evidence_version` claims, on the text role
and its model stamp, and on private text-model runs ("Private acceptance") describe that removed route: they are
superseded and are not checked. So are the criteria AC-4, AC-7 and AC-8, the clauses of AC-5 on an invalid model
response, an absorbed marker, an expired model budget, enriched output over 16 MiB, "no partial map" and "no
successful model stamp", and AC-6's section-map and grounded-evidence scenarios. What stands: the local conversion,
intake, identity and recovery rules, AC-1 to AC-3, the rest of AC-5 (the base note stays readable after a failed
description; unclosed front matter receives zero model requests; restart, recovery and late results) and the rest
of AC-6. Description, its egress and its failures are SPEC-099's.

What changes:

- **The host.** The watcher, the upload route and the start-up recovery hint `.json` and `.xml` names, in any letter
  case, as `text`, like `.txt` and `.md`; they all read one list of suffixes.
- **The text route.** It no longer refuses complete JSON, nor XML that begins with a declaration (XML without one was already text). Such a file is decoded and normalized like any text (an
  initial BOM removed, CRLF and CR folded to LF, an older encoding decoded as SPEC-023 says), and the Harness
  describes it. An HTML or XHTML document is refused `unsupported` / `unsupported_format` on the text route; it is
  read only under an `.html` or `.htm` name. The limits stay: a source over 50 MiB fails `source_limit`, a base note
  over 16 MiB fails `markdown_limit`, and a description stops at USD 0.50 (`described_capped`, or `description_cap`
  with nothing done), within the day's ceiling every description shares.
- **Stored files.** At each start the host submits every current version that has a hint and whose stored item is
  `unknown`. So a `.json` or `.xml` stored `skipped / unsupported_source` before this change is promoted to `text`
  at the first start after it, keeping its item ID, receipt and earlier events, and is described where a Harness
  profile is set; every such file is resubmitted at once and its descriptions draw on that day's ceiling. A file
  whose promotion is refused (an XHTML page named `.xml`, control bytes, a source over the limit) stays `unknown`,
  makes no model call, and is submitted again at each start, as for any hinted kind. A `.txt` or `.md` that holds
  JSON or XML and was refused `unsupported_format` before is stored as `text`, not `unknown`: it stays refused until
  a new version or `again`. Nothing else stored is submitted again.

## Acceptance criteria

### AC-1 · The running host selects the watched versions and keeps digest identity

- **Verified by:** Starting an isolated Knowledge OS normally, writing fictional `.TXT` and `.md` files, introducing byte-identical supported aliases and an unsupported alias, then changing an eligible placement's bytes. Read host outcomes, the authenticated note API, item history and the blob store.

- **Passes when:** the eligible inputs reach the extensionless host blob path, equal bytes yield one item and first processing epoch, changed bytes yield a new item, the old version can be reprocessed, and the unsupported alias cannot occupy an eligible job's digest slot. An extensionless ordinary file and an ordinary file under an unrelated suffix create no automatic pipeline receipt. No pipeline source copy is created.

- **Trace:** Selection or rejection, digest with watched registration ID, coalescing, submission and receipt, followed by the correlated host and worker unit outcomes.

### AC-2 · HTTP selects and validates the candidate against its source and version

- **Verified by:** Calling the authenticated submission endpoint with and without the candidate pair, including a legacy unknown receipt, concurrent identical submissions, a changed blob at the host submission boundary and an invalid pair. Read the snapshots and event feed.

- **Passes when:** no-hint behavior for new non-PDF bytes stays unknown, an explicit valid candidate works at an extensionless path, a legacy recognizable candidate transitions to one new epoch without replacing its original receipt/history, and a subsequent unhinted request leaves that epoch and type intact. Malformed pairs return 400 and changed bytes return 409 without a replacement receipt or call. A verified PDF with a hint follows PDF routing.

- **Trace:** Candidate route, digest comparison, receipt and promotion decision, historical and current epoch, or validation refusal.

### AC-3 · The local conversion is exact and handles bounded input and refusals

- **Verified by:** Observing watched fixtures with mixed newlines, BOM, multilingual characters, trailing spaces and source front matter under both role-disabled and page-only configurations, with a leading thematic break followed by ordinary prose as a separate fixture. Submit otherwise valid fixtures at and one byte above the raw-source limit and the complete base-note limit, whitespace, invalid UTF-8, UTF-16, binary controls, JSON object and array, an XML document, HTML and XHTML documents, and sources with Markdown code examples or inline HTML.

- **Passes when:** the generated header and normalized body match an independent byte comparison, a base note of exactly 16 MiB converts, a raw source of exactly 50 MiB reaches decoding and base-size validation, and exceeding either ceiling fails with its specified reason. Other fixtures produce the specified outcomes and reasons. Failed or unsupported conversions have no note and trigger zero model calls. Successful local conversions end with `model_not_configured` and have no page stats, model fields or enriched metadata.

- **Trace:** Source-open and verify decisions, raw and normalized sizes, normalization and route/failure reason, outcome, and model skip.

### AC-4 · Whole-text enrichment has reversible navigation and confined egress

- **Verified by:** Running fictional TXT and Markdown through the watched folder with both a controlled provider for deterministic checks and a live configured text model for at least one example of each format. Include a long multi-window input with a unique final passage, multilingual text, YAML resembling a generated header (including leading comments, flow collections and a directive with its YAML start marker), a lone thematic break followed by prose, quoted HTML, literal external and local targets, and source-inserted lookalike markers. Capture outgoing requests in memory and read the returned note, event history and stored note digest.

- **Passes when:** discovery covers each eligible byte, including the final passage, and sends none of the excluded material. No visual call or target lookup occurs. Synthesis uses validated discovery metadata and the final header agrees with the successful model stage. Each linked section resolves to its matching opening anchor, paired markers recover the exact unmarked body, and independent byte slicing covers the full body with the reported per-section counts. No text section or stage has synthetic page fields. The host verifies the source, note and returned body hashes. Model-facing fields never inherit the source YAML. The live model run supplies the same user-visible structure and passes the same position and provenance checks.

- **Trace:** Verified body and eligible byte counts, discovery window and candidate counts, reduction and packaging, model role/name, section count, unit history, final note and body digests. No raw paths, source text or model payloads in trace.

### AC-5 · Description failures, explicit restart and worker recovery keep a coherent note

- **Verified by:** Forcing an invalid model response, missing closing source delimiter after comments and a flow or directive start, absorbed marker, expired model budget, enriched output over 16 MiB with an in-limit base note, lost observation and service interruption between conversion and description. Restart a recorded item with its unchanged source, then retry with its source absent or modified. Read HTTP results, history and local note bytes.

- **Passes when:** the caller can still read the exact base note after description failures, with a stable reason, no partial map and no successful model stamp. Unclosed front matter and a configured model receive zero requests for that source. An unchanged recorded source can finish the new epoch, a recovered worker completes the due epoch with verifiable units, and an absent or changed source yields the existing source failure without model dispatch. A late result cannot overwrite a newer epoch.

- **Trace:** Last successful read/verification, failed stage and stable reason, skip or publication outcome, and restart or recovery with the corresponding epoch and unit.

### AC-6 · PDF behavior and existing instances continue to work

- **Verified by:** Opening an existing service database containing prior PDF history and exercising the existing mixed PDF, section-map, grounded evidence and PDF recovery scenarios alongside the text route.

- **Passes when:** prior notes and events remain readable and PDF routes, visual egress, pagination, grounded output and restart behavior still meet their existing criteria. No database reset or historical note rewrite is needed. A hint cannot displace PDF signature selection.

- **Trace:** Existing PDF route, page decisions and event sequence, with distinguishable text route and no text page-model work.

### AC-7 · Text credits and attributed claims resolve to their own passages

- **Verified by:** Checking controlled and live synthetic results from the watched route. Use explicit opening credits and an approximate date, a statement with a named speaker plus negation and a condition, a contrasting viewpoint, a cited or fictional person, ambiguous repeated quotations and a sparse source without credits.

- **Passes when:** title, credited authors and date as written identify the document. Cited names and characters do not become authors, and unknown or conflicting credits are absent. At least one attributed claim preserves the speaker, direction, negation and condition where present. Each published quote matches one eligible range inside its named or containing section, using independent UTF-8 byte slicing. Ambiguous or false quotes yield no claim or credit, and sparse sections can have an empty claims list. No evidence exposes a page coordinate.

- **Trace:** Discovery, accepted and omitted claim/credit counts, and final publication under the same durable unit.

### AC-8 · Private examples use only expressly authorized text processing

- **Verified by:** Before any private run, rehearse the isolated capture and evidence export with synthetic paths marked by unique sentinels. Drive the real watch through an unsettled/refused source and the blob-copy fallback, and inspect every exported or shared channel. After Q-003, place the authorized private examples in a fresh isolated watch and run the authorized processing on the supplied digests. Also test restricted-mode mismatch with a fictional decoy, and rejection of PDF model use under text-only authorization.

- **Passes when:** synthetic path sentinels may appear in isolated host diagnostics and cannot appear in exported/shared logs, reports or the pipeline trace. A local-only approval yields the verified base note. With full text-model approval, only the approved eligible text reaches the named text role/recipient and results are read from the normal host and note API. Independently verify the published evidence and credit ranges and representative attribution against the supplied source, when present. A nonmatching digest, a different model or endpoint, and PDF under the text-only scope generate zero provider calls. Record completion and aggregate evidence only. A local-only run can verify conversion. Leave private enrichment pending until the owner authorizes it and that run succeeds.

- **Trace:** Private-run evidence reports only permitted outcomes and aggregate counts. Audit local host diagnostics separately from the exported evidence and check the pipeline trace for path, payload or credential leaks.

### AC-9 · JSON and XML reach the note as text, and an HTML or XHTML document does not

- **Verified by:** Converting invented sources through the text route: a JSON object and array, an XML document with
  and without a declaration, with a processing instruction and a leading comment, one with a BOM and CRLF, and HTML
  and XHTML documents (a doctype, a root after an XML declaration, an empty comment closed by the `>` right after its opener, a bogus `<? ... >`
  comment). Asking the host for the hint of `.txt`, `.md`, `.json`, `.XML` and an unrelated suffix.
- **Passes when:** each JSON and XML source converts, with a body equal to the source for UTF-8 with LF and
  normalized as for any text otherwise; each HTML and XHTML source is `unsupported_format`; the host gives `text` for
  the four suffixes in any case and no hint for the other.
- **Trace:** `TEXT_NORMALIZED` with raw and body sizes, or the refusal's stage and reason.

### AC-10 · New JSON and XML files are described by the Harness on a running app

- **Verified by:** On a synthetic stand with a Harness profile and a models file of the synthetic layer, placing in
  a watched folder an invented chat export (`.json`) of at least 500 KB written like a messenger's export, a short
  one, an invented catalog (`.xml`) and an invented XHTML page named `.xml`. Reading each item's stages, its note and
  the log; reading the spend from the log.
- **Passes when:** the JSON and XML files end `convert done` and `describe` `described`, `described_capped` or
  `described_language_remark`, with a note whose header has a summary and sections; the XHTML page ends
  `unsupported / unsupported_format` with no model call; the spend stays within the per-description cap.
- **Trace:** `TEXT_NORMALIZED`, `HARNESS_PASS_ENDED` per pass, `HARNESS_PASSES_DECIDED`, the refusal of the XHTML
  page.

### AC-11 · A JSON stored as skipped before the change is promoted at the next start, and nothing else is

- **Verified by:** On the stand, before the change, placing an invented `.json` (stored `unknown`, `skipped /
  unsupported_source`) and an invented JSON or XML file the earlier text route refused (stored `text`,
  `unsupported_format`); then starting the
  app with the change. Reading both items, their receipts and events, and the start's log.
- **Passes when:** the `.json` keeps its item ID and earlier events, gains a new epoch of kind `text`, and is
  described as in AC-10; the refused text item stays `unsupported_format` with no new epoch; no other stored item gains an
  epoch at that start.
- **Trace:** the host's start-up reconcile line for the resubmitted version, `RECEIPT_COMMITTED` with the promotion
  and previous epoch, then the description lines.

### AC-12 · A refused promotion makes no model call and is tried again at each start

- **Verified by:** On a synthetic stand with a Harness profile, placing an invented XHTML page under a name with no
  hint (stored `unknown`), renaming it to a `.xml` name, then starting the app twice. Reading the item and the log.
- **Passes when:** at each of the two starts the promotion is refused, the item stays `unknown` with no new epoch,
  and the log has no Harness line for its digest.
- **Trace:** `PROMOTION_REFUSED` with its reason, once per start.

## Scope of change

Knowledge OS watched-version handoff, queue, HTTP client/result validation, bundled Python Door admission and text reader, shared model and section/marker plumbing, logs and isolated scenarios. Preserve the current PDF and host file/version contracts, authentication, and in-place read boundary. The donor text decoders and front-matter handling are references. Its broad encoding fallback, filename metadata and intake copies are outside this slice. No text formats other than these four suffixes, MCP, downstream display, search, graph extraction.

## Open questions

The owner supplied private examples and gave a source-specific text-model authorization in Q-003.

Independent reading on 2026-11-20, corrected by 2 findings. The amendment of 2026-12-12 was read twice on 2026-12-12 (7 findings, then 9), and corrected by both.
