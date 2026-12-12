---
id: T-112
title: Read JSON and XML files as text and describe them with the Harness
status: done
roadmap: R-03
spec: SPEC-007
created: 2026-12-12
updated: 2026-12-12
---

## Goal

A chat export saved as JSON, and any other JSON or XML file, becomes a note described by the Harness instead of a kind
the app does not read ([DEC-084](../../docs/decisions/DEC-084-json-and-xml-are-text.md), the owner's word of
2026-12-12).

## Acceptance criteria

- [x] AC-9 · JSON and XML reach the note as text, and an HTML or XHTML document does not
- [x] AC-10 · New JSON and XML files are described by the Harness on a running app
- [x] AC-11 · A JSON stored as skipped before the change is promoted at the next start, and nothing else is
- [x] AC-12 · A refused promotion makes no model call and is tried again at each start

## Work log

- 2026-12-12: The host hints `.json` and `.xml` as `text`; the text route refuses only an HTML or XHTML document.
  The first live run found the pipeline still refused JSON at normalization; fixed at its root in `converters/text.py`.
  Four readings found points: an Opus review 11, a Sonnet review 7, and two Opus readings of the contract 7, then 9;
  all were fixed or are recorded below. A claim that large JSON breaks the section mapper did not hold: the text
  Harness route does not use that mapper, and a 0.8 MB export was described (AC-10).
- Deviations: the first reading's claim that a rename while the app runs hands a file off again did not hold on the
  stand; the contract now says such a file is offered at the next start (AC-12). AC-11's case of an item stored as refused
  text is shown with `.json` and `.xml` items the earlier text route refused, not with a `.txt` holding JSON; the
  criterion was worded to match.

## Evidence

On a synthetic stand with the Harness profile, the synthetic layer and DeepSeek V4.1 Flash, all files invented
(persona of the synthetic layer):

- AC-9: `tests/test_text_json_xml.py` (17 cases: JSON, XML with and without a declaration, a BOM with CRLF, an
  unterminated comment, a non-HTML doctype; HTML and XHTML refused, including an empty and a bogus comment before the
  root) and `FolderWatch.test.ts` "The hint of a file's name"; with the text tests, 131 passed; `pnpm check` exit 0.
- AC-10: a short chat export (618 bytes) and a catalog (3,389 bytes): `convert done`, `describe described`, three and
  two passes, zero refusals. An invented export of 1,400 messages (794,919 bytes, written like a messenger's export):
  `described` in three passes, 69 of 69 quotes of the first pass found in the source, USD 0.0719 in all, a summary
  and 6 sections. An XHTML page named `.xml`: `unsupported / unsupported_format`, no Harness line.
- AC-11: a `.json` stored `unknown` before the change: at the first start with the change `RECONCILE_FOUND
  resubmitted=true`, `PROMOTION_VERIFIED`, `RECEIPT_COMMITTED promoted=true previous_epoch=0`, same item ID and
  receipt time, then `described`. Two `.json`/`.xml` items stored as `text` and refused earlier were found at the
  start and not resubmitted; the whole log holds one promotion.
- AC-12: an invented XHTML page stored `unknown` under a name with no hint, then renamed to `.xml`: at each of two
  starts `RECONCILE_FOUND resubmitted=true`, `PROMOTION_REFUSED reason=unsupported_format`, `RECEIPT_COMMITTED
  outcome=seen_again promoted=false`, kind `unknown`, epoch 0, no Harness line. A rename while the app runs hands
  nothing off; the contract says so.
- Spend of the whole check: under USD 0.10.
