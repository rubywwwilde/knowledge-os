---
id: SPEC-123
title: Read calendar events through watched text and keep the local date, time and place
roadmap: R-03
status: ready
created: 2026-12-17
updated: 2026-12-17
---

## What we build

A watched invitation currently gets no note because FolderWatch omits .ics from its text hints.
A raw text hint alone leaves compact dates and folded names difficult to find. Use the same
text receipt, digest and access rules plus a passive event reading. The service gets a text
hint and may see an opaque host path. Recognize the calendar envelope by content for hinted
text so identical bytes have one reading across aliases. No new kind or calendar actions.

Calendar-only exception to SPEC-007. Keep the complete normalized literal source as the
exact body prefix, including its original normalized terminal line breaks. Append a
separate, labelled deterministic reading in the same body, keyed by event ordinal in
source order. Both parts are untrusted eligible text for Enrich and note evidence under
the existing text authorization. Quotes and offsets refer to the actual combined body.
A rendered field is a transcription of its event property, never independent support
or a claim that the original bytes contain the formatted spelling. Include only fields
traceable to that event. Keep raw digest and size, recompute body and note hashes on
the combined representation. Bound construction by the existing Markdown ceiling.
If only the supplement would overflow, keep the whole literal body alone and report
the omitted reading. Never truncate source or publish a partial reading.

## Acceptance criteria

### AC-1 · An invitation reaches a readable, attributable note

- **Verified by:** Place a fresh mixed-case .ICS in a watched folder without models. Open
  Processing and Note in the browser. Discover and call processing and read_note over MCP
  for the same version. Separately submit the same bytes as hinted text via POST /v1/notes
  under an opaque name, poll GET /v1/notes/{sha256} and inspect the saved item and Markdown.
- **Passes when:** The source digest matches the original. Conversion finishes as text,
  description skips with model_not_configured and all readings agree. Each VEVENT in order
  has its own summary, location, description and status when present, with space/tab folds
  joined and escaped punctuation decoded. Valid basic dates appear as YYYY-MM-DD and timed
  starts and ends include HH:MM:SS and their own supplied TZID or UTC for Z. Floating time
  stays unzoned, date-only stays date-only and an all-day end remains exclusive.
  Compare the source prefix byte for byte with independent normalization. Check the
  eligible body and quote spans for a folded raw field and its formatted reading.
  Repeating intake creates
  no duplicate item. A formerly unknown digest follows existing text promotion on resubmission.
- **Trace:** Match host REQUEST_SENT and OUTCOME with RECEIPT_COMMITTED and RESULT_COMMITTED
  by digest and epoch. Calendar recognition reports outcome and event count without values.

### AC-2 · Calendar data cannot schedule work or invent dates

- **Verified by:** Repeat hinted intake with independent unseen events in other zones,
  a cancellation, recurrence rule and exception, quoted parameters, nested alarm, inline
  and remote attachments, invalid dates, broken envelope, excessive input and binary bytes.
  Observe network and file effects and compare ordinary TXT and JSON notes to their controls.
- **Passes when:** Show cancellation and recurrence qualifiers with their event, including
  supplied exception identity. Never expand a series, convert to host time, infer a missing
  value, mix nested alarm fields into an event or present an invalid date as valid. Preserve
  unsupported or malformed text literally when no safe reading is possible. No fetching,
  attachment decoding, command execution or added recipients. Apply existing text decoding,
  binary refusals and size limits including markdown_limit, with bounded work independent
  of occurrence counts. Ordinary non-calendar text stays unchanged.
- **Trace:** Calendar outcome or existing text failure reason accompanies the conversion
  operation. No source text, paths, URLs or names enter diagnostics.

## Scope of change

Host text hints, text conversion and their checks. Preserve the source in place and
the text route's authorization, restart and evidence contracts. No historical rewrite,
synchronization, model changes, new MCP tools or claims of improved answer quality.

## Open questions

2026-12-17 · Independent Verifier. One finding corrected. The calendar exception preserves the normalized prefix, defines evidence offsets and eligibility, and protects the literal body on overflow.
