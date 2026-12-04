---
id: T-091
title: A page reading that loses lines or inserts junk is caught
status: backlog
roadmap: R-07
created: 2026-12-03
updated: 2026-12-04
---

## Goal

Page reading (scanned and mixed PDF pages, standalone pictures) was checked on `deepseek/deepseek-v4.1-flash` through OpenRouter.

A first check on invented pages found two defects, and the module's checks catch neither:
- One clean three-line scan page was read as its first line only, 5 times out of 5. The other pages of the same scan were read in full.
- A Russian diagram's 12 labels came back with the junk token `nder` inserted 17 times and in a partly wrong order. A Latin diagram once came back with a literal `/n` in place of a line break.

`_valid_text` refuses only control and separator characters and over-long text. The junk and the lost lines therefore pass into the note and into its evidence quotes.

After this task:
- the raw answer of a page reading is kept for diagnosis;
- the cause of the lost lines is found and fixed at its root;
- a reading with junk insertions or lost lines is caught before it enters the note. The reading is then retried, flagged or left unread; the specification decides which.

Evidence of the first check, with costs, is kept with the T-088 bench evidence, outside this repository.

## Acceptance criteria

These will be cut from the specification. They will include:

- [ ] The three-line scan page of the first check is read in full, or its lost lines are detected and reported. It is never published silently as one line.
- [ ] A reading with an inserted junk token or a literal escape sequence is detected on invented pages built for it, and handled as the specification says.
- [ ] Russian prose pages and the mixed page with its pixel-only number are read as in the first check.
- [ ] The raw answer of each page reading can be inspected for a failed or flagged page, without the page's text entering the log.
- [ ] Checks are kept modest: estimated before each run, capped in code and reported after it.

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the owner's word, passed on by the product level, after the first check of page reading on Flash (about $0.009, 31 calls, the pinned provider). To be built after T-088.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
