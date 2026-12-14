---
id: T-126
title: The web app says when a picture's text was left out and when the model key was refused
status: backlog
roadmap: R-04
created: 2026-12-14
updated: 2026-12-14
---

## Goal

The web app's Processing column shows "Ready" for a note whose picture text was left out (`text_incomplete` in the
convert stage's `jobs_not_run`), and "Not enriched" for a refused key, with the cause only in a tooltip. After this task
both are visible words of the row.

## Acceptance criteria

- [ ] A note with `text_incomplete` says so in its row, in words.
- [ ] A description that ended `model_key_refused` says in its row's visible words that the key was refused.

## Evidence

## Work log

- 2026-12-14, Orchestrator: created at the product session's word, after the acceptance of T-122 to T-124.
