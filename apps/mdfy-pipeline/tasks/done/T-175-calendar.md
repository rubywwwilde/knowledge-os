---
id: T-175
title: Calendar evidence in ordinary text intake
status: done
roadmap: R-03
spec: SPEC-123
created: 2026-12-17
updated: 2026-12-17
---

## Goal

Keep invitation dates, local time and place available to note readers. Preserve source identity and passive behaviour.

## Acceptance criteria

- [x] AC-1 · An invitation reaches a readable, attributable note.
- [x] AC-2 · Calendar data cannot schedule work or invent dates.
- [x] Unrelated inputs, limits and access controls retain their contracts.

## Evidence

2026-12-17 · Independent Verifier, local isolated app without models. Passed AC-1 and AC-2.

- Connect an empty folder with POST /folders. Place a mixed-case .IcS with CRLF,
  a folded Cyrillic summary, escaped location, Pacific/Chatham start and UTC end,
  cancellation, daily COUNT=99999999, exception, nested alarm and both attachment types.
  Include a second event with June 31 and hour 24 and a third with an all-day interval.
  In Chromium open File → Processing column and the object's Note. The base note showed
  three events in order, local and UTC times intact, exception, exclusive end, no alarm
  content or invalid dates in the reading. MCP tools/list, processing and read_note
  returned ready_base / model_not_configured and Markdown matching SQLite items and
  conversion SHA-256 prefix 4f455631124b. Source 487d7ace44b0, 686 bytes, epoch 0.
- Replay the bytes under an opaque name in a fresh service using POST /v1/notes
  unhinted then twice with format=text and expected_sha256. One item ID, unknown
  promoted to text, GET by digest identical both times. Missing authorization gave 401.
  Normalized prefix matched, eligible UTF-8 byte intervals [61,77) and [763,789)
  recovered the folded and transcribed text.
- Trace REQUEST_SENT → RECEIPT_COMMITTED → RESULT_COMMITTED → OUTCOME by digest.
  CALENDAR_READING reported rendered with three events. NUL input e21cd04f4f70
  reached text receipt then unsupported_format at conversion, no note in SQLite or MCP.
  Truncated envelope returned literal text and malformed. TXT and JSON retained their bodies.
  Python audit hook during warmed convert_text saw no socket, file open, subprocess or OS
  events. An extra 16 MiB yielded markdown_limit. Repeat regressions with
  `python -m pytest -q tests/test_calendar_text.py tests/test_text*.py` (115 passed).

## Work log

- 2026-12-17 · Orchestrator. Investigate the cause and test general behaviour on independent examples.
- 2026-12-17 · Implementer. Added the watched calendar text hint and bounded passive reading.
  The hint test and 115 Python calendar and text tests passed, including opaque-path promotion,
  byte spans, recurrence, invalid 24-hour rollover and literal fallback. The HTTP regression
  required loopback access. Independent browser, MCP and state verification pending.
- 2026-12-17 · Independent Verifier. Local acceptance passed on independent synthetic inputs.
- 2026-12-17 · Orchestrator. Closed after independent review and local verification.
- Deviations: none.
