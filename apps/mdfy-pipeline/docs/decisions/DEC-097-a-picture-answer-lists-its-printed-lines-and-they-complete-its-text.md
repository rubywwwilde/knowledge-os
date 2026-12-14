---
id: DEC-097
title: A picture's answer lists its printed lines, and they and its quotes complete its text
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

SPEC-108. The acceptance of `edc0298` found a three-line picture whose code reached the note in 9 of 11 Docling readings and
5 of 9 earlier ones, with nothing said. Measured (24 readings, DeepSeek V4.1 Flash): the model leaves lines out of `text` (it
describes the picture, or writes the first line only), but its claims quote them; the code dropped every claim whose quote was
not in `text`, and the text with it.

## Options

Measured on the acceptance's two invented pictures:

- A clearer prompt. 5 readings: no change. Lost.
- Complete `text` from the quotes, and ask for a count of printed lines to flag a shortfall; read once more in `scan` mode when
  short. 12 readings: the code reached the reading in 8; the count flagged 2 of the 4 losses and 2 complete readings whose lines
  ran together. The second reading would also bypass the Docling route's per-request receipt and take requests from later
  pictures' shared budget. Lost.
- Ask for the printed lines as a list (`lines`) and complete `text` from them and from the quotes. 12 readings: the code reached
  the reading in all 12; the model's own `text` held it in none. Chosen.
- A marker line in the note where text may be missing. Lost: inside the reading's text it reaches the description's language
  hint and context, and a quote that also occurs in it is no longer unique.

## Decision

A picture request asks for `lines`; a PDF page request asks for it empty. Before grounding, the listed lines, then the claims'
quotes, then the credits' quotes that `text` (or the native text the reading is checked against) lacks are added to `text`,
each once, within the answer's 32,000-character bound. Lines that do not fit are said: `PAGE_TEXT_INCOMPLETE`, and
`text_incomplete` in the item's `jobs_not_run`. `lines` is never stored.

## Consequences

- Each picture request costs more output tokens, about the length of the picture's text.
- A line the model neither lists nor quotes is still lost without a trace; none was in 12 measured readings.
- The web app does not show `jobs_not_run`; the service's convert stage and the log do (a separate task).
- Every recovered single-line quote grounds by construction, so a claim or a credit whose quote the model left out of its own text is
  now kept (before, it was dropped). A credit's value is still checked against its role as before.
- The text comes before a claim: when an added printed line repeats a claim's quote, the quote no longer grounds once and
  that claim is dropped (counted in `PAGE_EVIDENCE_VALIDATED`), rather than the line being left out of the note.
