---
id: T-034
title: Read a text file in an older encoding instead of refusing it
status: active
roadmap: R-03
spec: SPEC-023
created: 2026-11-24
updated: 2026-11-26
---

## Goal

One decoding rule serves TXT, Markdown and CSV (owner, Q-047). It keeps the source intact and supports evidence that leads to the exact source bytes. TXT and Markdown record the encoding and its basis in the note for UTF-16 and the supported Windows encodings. CSV records the encoding in the note and its basis in the trace. A file that the rule cannot decode receives a readable reason.

## Acceptance criteria

- [ ] AC-1
- [ ] AC-2
- [ ] AC-3
- [ ] AC-4
- [ ] AC-5
- [ ] AC-6
- [ ] AC-7
- [ ] AC-8
- [ ] AC-9
- [ ] AC-10
- [ ] AC-11
- [ ] AC-12
- [ ] AC-13

## Evidence

## Work log

- 2026-11-24 · Orchestrator. SPEC-023 drafted by an Architect (Opus): one shared decoding function; between Windows-1251 and Windows-1252 the choice is made by where letters stand in each reading, and a text that cannot be told is refused; the header names the encoding and its basis. Awaiting one Verifier reading.
- 2026-11-24 · Orchestrator. SPEC-023 read by a Verifier (Opus) with 3 blocking and 10 non-blocking findings, answered and confirmed ready; it follows the owner's Q-038 (an ambiguous text is read as Windows-1251, basis `guessed`) and Q-039 (CSV on the same rule), and vetoes 1251 readings that look like Kazakh KZ-1048.
- 2026-11-26 · Orchestrator. The ready SPEC-023 decoder is implemented and published in `main`. TXT,
  Markdown and CSV share it. Regression coverage includes `tests/test_text_decoding.py`. The
  recorded acceptance criteria remain open here. [Publication and checks](../../docs/archive/STATE.md#published-in-main).
