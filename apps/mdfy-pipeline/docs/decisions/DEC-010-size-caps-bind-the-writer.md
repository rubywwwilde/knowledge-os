---
id: DEC-010
title: The Brief and Contents size caps bind the writer and are measured at acceptance, not enforced by readers
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

[DEC-009](DEC-009-speech-guide-v2-typed-brief-and-derived-timecodes.md) caps the published Brief and Contents of a speech guide by transcript size. [SPEC-011](../specs/SPEC-011-readable-timed-speech-guide.md) stated the writer's check, but not what a reader does with a note over a cap. Three independent builds of that specification split on it: a note with five Brief rows where its transcript allows four was accepted by the writer's reader and the host, and refused by the Verifier's reader.

## Options

- **Readers refuse a note over a cap.** A reader can then prove that a note is concise. But the caps become part of the wire: every later tuning of a cap needs a new guide version, and notes published under the old caps are refused.
- **The caps bind the writer, and acceptance measures them.** The writer never publishes over a cap. Readers validate the structure, the selection and the kinds, but not the counts. The caps can be tuned without touching the wire, and conciseness is proved by acceptance instead of by a reader.

## Decision

The caps bind the writer and are measured at acceptance. A version-2 reader does not refuse a note because of its row counts.

## Consequences

- The host and offline readers do not compute the caps.
- The Verifier's reader drops its `cap_exceeded` refusal.
- Tuning a cap later changes the writer and its acceptance, not the guide version.
