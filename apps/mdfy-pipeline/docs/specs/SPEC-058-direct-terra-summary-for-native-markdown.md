---
id: SPEC-058
title: Read a direct Terra summary with links to the original Markdown
roadmap: R-04
status: ready
created: 2026-11-29
updated: 2026-11-29
---

## What we build

On an opted-in instance, opening an enriched native Markdown or TXT file gives the reader a Russian summary, an outline and the converted source. Terra reads the complete eligible text in one request. The summary appears as ordered statements in the compact guide’s Brief and as the same statements joined with spaces in the catalog’s `summary`. Every published statement has controls in the Note panel leading to its supporting excerpts. Contents leads to the document’s own headings.

The fresh Markdown comparison in T-075 found repeated verbatim quotes and two dense documents whose multi-call synthesis timed out. Appending a summary call to that synthesis would retain the timeout dependency. A new note format would require new readers. The direct route therefore uses the existing compact v4 guide, paired source wrappers and indexed UTF-8 spans. It marks its own header with `summary_method: direct_terra_v1` so the web reader can recognize these notes. The existing compact reader must open them without modification.

## Acceptance criteria

### AC-1 · The configured role makes one bounded request for the eligible text

- **Verified by:** submit native text via the normal host or Door on isolated instances and inspect the outbound request with a controlled transport. Exercise an authorized digest, closed and unclosed source front matter, a metadata-only file, a mismatched digest and a role configuration with no model.
- **Passes when:** `MEMORY_OS_DIRECT_TERRA_SUMMARY=1` selects this route only for `kind: text` with the already configured text role `gpt-6.1-terra` at the canonical OpenAI base. Unset or `0`, another model or endpoint, other kinds, and sources above 160,000 eligible Unicode code points follow their existing routes. Values other than `0` and `1` fail configuration. A source at the bound qualifies. The new flag supplies no endpoint, key or authorization. The request carries only the eligible normalized body as its user message, including its final newline when present. Closed source front matter is excluded. An unclosed candidate, empty eligible text or denied authorization sends nothing. The existing source digest, identity, per-call timeout and description deadline apply. There is at most one actual send per direct Describe attempt, including on a transport error, and no discovery, synthesis or review sends.
- **Trace:** correlate `PROVENANCE_VERIFIED`, `SECTION_MODEL_REQUEST` with `phase=direct_summary`, the returned or failed dispatch and the terminal unit with the captured payload. The system message matches the frozen T-075 request (UTF-8 SHA-256 `8a762b6fefe27f4267cd7dd7a26769b38158bba847941b75cbd56c3183c00983`). The complete `response_format` matches SHA-256 `39a5f3f9c496b633d8502db465e7a344806200bbfebd0df1391f52b3cdc8790e` over sorted-key, compact UTF-8 JSON. Production traces contain codes, counts and digests only.

### AC-2 · Every summary statement leads to all its exact supporting excerpts

- **Verified by:** submit controlled replies with unique, missing and repeated quotes, an overlapping repeat, multiple excerpts, multiline evidence, Cyrillic and an astral character before a target. Open the saved note with `scenarios/compact_note_reader.py` and exercise the Note panel.
- **Passes when:** validate the frozen response shape and bounds locally. Preserve model order among retained statements. Publish a statement only when every supplied excerpt occurs exactly once in eligible text, including overlapping occurrences. Omit the entire affected statement when any quote fails. Deduplicate identical destinations within a statement. The catalog and Brief contain the same retained statements. Each distinct excerpt is individually reachable at its exact first character and its indexed byte slice equals the entire quote. Source or model text resembling a link or HTML remains inert. A malformed response or zero publishable statements fails Describe and retains the conversion.
- **Trace:** match `SECTION_MODEL_RETURNED`, `TEXT_GUIDE_VERIFIED` and `RESULT_COMMITTED` or `DESCRIPTION_FAILED` to independently decoded source slices and saved Markdown. On a timeout, invalid response or a source-identity change before publication, a fresh submission retains its complete conversion and records the reason.

### AC-3 · Contents and the complete source are available in Chrome on both lengths

- **Verified by:** submit two invented Markdown files through the host, a short file and a dense file near 150,000 characters with meaningful text near the end. Use the configured real Terra on each. Open both versions in Chrome, click every displayed summary citation and representative first and last Contents controls, and compare the actual scrolled or focused positions with an independent reading of each file, its persisted note and the compact index. Include a non-ASCII case. Also exercise a heading-free TXT control, repeated headings and a fenced heading lookalike with a controlled provider.
- **Passes when:** each live version completes Convert and Describe with a single direct dispatch. Chrome shows the Brief, Contents and literal source. Each citation opens the correct excerpt, including an interior position on a line. Contents uses source-order top-level Markdown heading blocks (ATX and Setext) and their actual positions, even when labels repeat. Fenced examples and protected metadata supply no entries. For an outline longer than 64 entries, show the first 63 and last heading. Where no usable heading exists, one Contents entry leads to the first eligible nonblank source line. The saved export recovers the complete normalized source byte for byte once, including protected front matter. The uploaded bytes retain their original digest. Invalid bindings, a body digest mismatch or a destination beyond the panel’s display limit cannot create a clickable guess.
- **Trace:** match the submitted digest, Describe unit, `SOURCE_CONFIRMED`, `RESULT_COMMITTED`, saved Markdown SHA-256 and browser version. Record both input sizes, send counts, destination observations and source comparisons.

## Scope of change

The change covers role configuration, native Describe dispatch, direct response validation and compact publication, plus native Brief and Contents controls in the web Note panel. Reuse the existing authorization, transport, compact publisher, source identity checks and the browser’s citation rendering and display bound. Preserve the existing converter, storage schema, old notes and the PPTX, XLSX and CSV navigation contracts. Run controlled route and binding regressions, the module tests and the repository checks for changed TypeScript. The change is local and uncommitted.

## Open questions

2026-11-29 · Independent Verifier read the draft against the frozen research request contract, the compact v4 reader and the Chrome acceptance route. No blocking findings. The specification was corrected for zero findings.
