---
id: DEC-089
title: An assistant in a chat is known by the note and the store, not by a list of names
status: accepted
date: 2026-12-14
decided_by: owner
---

## Context

SPEC-103 drops a Task assigned to the owner when both its quotes lie in an AI assistant's turns of a chat: an assistant's
advice is not the owner's to-do. Code must then tell an assistant's turn from a person's. Acceptance on invented data showed that
on a fresh store, with a note whose Enrich header is format 1 (the code's default), nothing marks the speaker "ChatGPT" as an
assistant when the model's answer makes no item for it, so its advice stays the owner's Task.

## Options

The rule must never take a person's turn for an assistant's (a real request to the owner would then be lost), must work without
the owner's upkeep, and must follow the standing rule that code keeps no word lists.

- A list of assistant names in code. Closes the gap on format 1 at once; needs upkeep as assistants appear, and takes a person named
  like an assistant (Claude, Алиса) for one. Lost: it is a word list, and its errors drop real tasks.
- The source file's own front matter (an exporter's `source` or `participants`). Lost: it lies outside the eligible text the graph
  reads, and its words are one exporter's.
- Structure: any speaker nobody calls a person. Lost: unsafe on a fresh store, where a person the store does not know yet would
  become an assistant.
- The note and the store: a speaker is an assistant when it meets a product the answer, the store, or an Enrich format-2 header
  mention typed product names, and never when it meets a person. Chosen.

## Decision

The owner chose "accept, format 2": no list of assistant names goes into code. On a format-1 note, one extra Task per chat with an
assistant the graph has not met yet stays a known limit until the graph learns that assistant; where Enrich writes format 2, its
typed mentions close it.

## Consequences

- The graph's quality on AI chats depends on Enrich's note format. The code's default is still format 1; a deployment that wants the
  rule whole sets `MEMORY_OS_HARNESS_NOTE_FORMAT=2` with the mention types file (SPEC-097). This is a risk to keep in view, not a
  change of the default in this work.
- A new assistant costs at most one extra owner Task per chat on format 1, until a note or the store makes it a known product.
