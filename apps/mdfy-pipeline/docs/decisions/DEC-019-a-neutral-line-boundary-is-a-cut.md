---
id: DEC-019
title: Inside a long paragraph of native text, a line boundary that changes nothing rendered is a cut and a candidate
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

A 300,103-character invented chat with no blank line was refused `section_map_limit` before any request ([T-023](../../tasks/done/T-023-describe-long-text-without-blank-lines.md)). Markdown reads it as one paragraph; the window cutter allowed a cut inside a paragraph only before a letter-led line of a paragraph free of inline markup, and such a cut gave the model no candidate inside the window. The specification is [SPEC-018](../specs/SPEC-018-cut-long-paragraphs-at-neutral-line-boundaries.md).

## Options

Criteria: one general mechanism, not a format list; every source byte published once and recovered by the offline reader; the published note renders the source as before; texts described today unchanged where possible; within 128 calls and 1,200 s.

1. **Recognise one more clock format.** Smallest change. Fixes this chat only; a log, a pipe-table export or a chat with an underscore in one name still fails, and the next format needs the next pattern.
2. **Any line boundary of an over-size paragraph is a cut.** General and simple. Cuts inside a code span, emphasis or link across lines, and before a line that becomes indented code, a definition or a list after the inserted blank line, change how the note renders.
3. **A line boundary is a cut when the parser reads both sides as before** (the line opens a paragraph on its own; its line break is a top-level break of one inline parse of the paragraph). General, uses the same parser the cutter already uses, linear in the paragraph's size, and every cut option 1 or today's rule allows passes it. Chosen. Its literal form, comparing the parse of head and tail with the whole at every line, is quadratic: about 65 ms per line on a 320,000-character chat.
4. **Cut at a character when nothing else fits.** Gives a guide for a blob line; splits a line into two paragraphs and sends opaque data to the model. Lost.

Candidates: every neutral line as a candidate would make the 48-candidate cap cut chat windows to about 3,600 characters, about 83 windows for the chat, past the measured time per request. Candidates are thinned to at least 1,250 characters apart (60,000 / 48), so a window keeps its 60,000 characters.

## Decision

Option 3, for long top-level paragraphs of native text only — those whose next block start lies more than 60,000 characters after their start, which are exactly where today's cutter can fail; line candidates at least 1,250 characters apart are candidates and window boundaries. Other block types stay protected. Native text computes every window before its first request, so with no candidate within a window the description fails `section_map_limit` with no request, keeps the base, and the log names the cause.

## Consequences

Chat exports, logs and pipe-table exports of any length get windows of about 60,000 characters and fragments of at least about 1,250. A text with a long paragraph that was described before gets more fragments on its next description; texts without a long block are unchanged. An embedded line over 60,000 characters still costs the whole guide; withholding such lines from the model is left to the owner. Lists and block quotes over one window remain undescribable until a specification opens them with the same test.
