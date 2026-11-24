---
id: T-005
title: Give the reader a section map and a header for the whole book
status: done
roadmap: R-03
spec: SPEC-005
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Deliver one Markdown note whose contents connect section concepts to exact passages, and whose book description draws on every entry. Preserve the base note on failure and make each unit observable through Knowledge OS.

## Acceptance criteria

- [x] AC-1 — Resolve every contents entry to its paired markers and recover the base body byte for byte.
- [x] AC-2 — Verify complete section coverage, same-pass grounded keywords and a whole-book description derived from the full map through the normal host.
- [x] AC-3 — Verify safe model inputs, failed or interrupted attempts, legacy results and explicit restart.
- [x] AC-4 — Read the authorized mixed PDF through the watched-folder route and use its map to answer the private early, middle and late reading probes. Confirm the late argument in the overall summary.

## Evidence

The [ready specification](../../docs/specs/SPEC-005-whole-book-section-map.md) defines the checks. The previous [mixed-PDF acceptance](../../scenarios/T-004-read-and-enrich-mixed-pdfs.md) supplies the baseline. The pinned source, existing export and reading probes are held with the owner's private resources. Independent acceptance ran against the working tree based on `197aabd`, following the [recorded scenario](../../scenarios/T-005-whole-book-section-map.md).

- **AC-1 passed.** The real loopback service published a two-section, two-window map of 75,121 base bytes, including its original tag-like text, Unicode and all local model blocks. With HTML enabled and GFM tables enabled, every link resolved and escaped metadata rendered literally. The independently read native layer matched the discovery stream. A separate 61,199-character prose line split at 60,000 while the oversized fence failed without a model call. The incorrect source and recipient were refused without dispatch. A scan-only conversion retained its body and made zero text calls. The worker correlated the prepared and validated windows with provenance and body verification.
- **AC-2 passed.** The normal watched-folder route returned three sections and one synthesis request for the smaller input. The 150-section fixture took two first-level synthesis requests and one final request. The ordered first-level records matched the complete canonical map and the final request used only the validated consecutive group descriptions. Beginning, middle and end concepts reached the final header. The Host result matched the stored Markdown and hash, epoch and both durable finished units.
- **AC-3 passed.** HTTP and Host cases covered malformed boundaries and keyword evidence, refusal, invalid reduction, an unclosed fence, changed and missing source between passes, default model-free processing and the two old storage schemas. The loopback reduction-failure trace reached a validated window and a verified base, then reported `section_map_invalid` in reduction. Its terminal feed and SQLite retained the earlier base hash. Recovery restarted with a fresh same-epoch unit after interruption during synthesis, and explicit reprocessing started a fresh epoch. Removing the role and resuming a preupgrade row produced their respective skip reasons. The real 90-second timeout preserved the base and let the following description complete. Isolated subprocesses with only the call cap or cumulative deadline lowered exercised both budget gates. The code defaults of 128 calls and 1,200 seconds were checked independently. The Host observer's stale and mismatched state regressions passed in the 20-case pipeline test run.
- **AC-4 passed.** The real fictional fixture independently matched the Host, SQLite, renderer, recovered base and pre-send receipt. Before the repeat private run, all four passages were checked independently against the PDF and eligible offsets. Both late locators were beyond the previous prefix. The accepted private Host note mapped every page into a section. Each of the four probes independently resolved to a distinct section opening on its source page. The pre-send observer matched six image requests, one discovery request and one synthesis request to the approved inputs and recorded zero unauthorized dispatches. All six local visual blocks were in mapped ranges. The final summary explained the late causal argument using the corresponding section entry. The rendered links, reconstructed base, final export, Host result, feed and SQLite record agreed. Earlier attempts exposed ungrounded or invalid model replies, omissions in the catalog or final description, and one unavailable visual response. Failed attempts were kept out of the accepted export. Private inputs, passages and evidence are outside version control.

## Work log

- 2026-11-20 · Orchestrator. Recorded the agreed behavior in [DEC-003](../../docs/decisions/DEC-003-whole-book-section-map.md). The Architect compared the current module with the donor's measured section maps and full-note reduction. An independent reader confirmed the corrected specification and checked the private acceptance probes locally. This is the next implementation task.
- 2026-11-20 · Orchestrator. The owner authorized development and the watched-folder run on the same privately authorized source. Implementation and independent acceptance are in progress.

- 2026-11-20 · Verifier. Accepted AC-1 through AC-3 using the HTTP service, normal watched-folder Host, logs, feed, SQLite and rendered Markdown. Verified the private probe locations before the repeat run.
- 2026-11-20 · Verifier. Accepted AC-4 after independently checking the final owner-accessible export, all four source anchors and the supported late causal claim in the final summary. All criteria have verified evidence.

- 2026-11-20 · Implementers. Added native provenance, section windows, grounded keywords, reversible navigation and bounded synthesis from the complete map. The host verifies both completed units and their final note. Discovery offers literal keyword examples and the synthesis prompt preserves the subject and object of later causal claims. The example passed the authorized live route. Deviations: none.
- 2026-11-20 · Orchestrator. Closed the independently verified slice in the local working tree and delivered the exact host Markdown outside version control. Integration remains a separate owner decision.
