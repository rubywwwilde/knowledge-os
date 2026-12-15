---
id: T-132
title: A link class can be timeless
status: backlog
roadmap: R-07
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Some link facts have no date window, such as a work's `authored_by` and `published_by` from the pack `apps/graph/registry/proposals/concept-and-publication.toml`. The registry has no way to say so, so a date the model writes on such a link is kept.

In T-117's re-measure (F-8), the invented note `apps/graph/scenarios/publications/book-club.md` made the model write an authorship with `holds at` set to the note's document date. Read with `--today` set to a different day, the book's "Authored by" in the Lake is empty, while "Published by", which carries no date, shows. Authorship is not a one-day fact.

## Acceptance criteria

- [ ] A spec, read by a Verifier before code, says where a link class is marked timeless (pack and built-in classes), and what happens to a `starts`, `ends` or `holds_at` the model writes on one: dropped, kept only as written, or something else. It also says whether the prompt tells the model, and how links already stored are migrated without reading notes again.
- [ ] A timeless link written with a date shows on every day. Tests that fail on today's code show this.
- [ ] Checked on an invented store: the book's author shows in the Lake on any day, not only on the note's date (the graph read with `kos-graph --today` set to another day, and the object's page in the running app).

## Evidence

F-8, from the AC-26 re-measure of T-117 (planning session, 2026-12-15): the authorship from `book-club.md` was written as `holds at` the note's document date, so "Authored by" was empty when read on another day. The date kinds live in `apps/graph/src/kos_graph/extraction/draft.py` (`DATE_KINDS`).

## Work log

- 2026-12-15, Orchestrator: opened from T-117's findings. Number given by the orchestrating session.
