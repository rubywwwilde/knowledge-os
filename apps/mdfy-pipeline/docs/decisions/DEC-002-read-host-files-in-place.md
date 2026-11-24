---
id: DEC-002
title: Read source files in place from the filesystem shared with Knowledge OS
status: accepted
date: 2026-11-20
decided_by: owner
---

## Context

Knowledge OS and the pipeline ship together and can read the same local filesystem. Knowledge OS already manages source files and versions. The Memory OS donor made an intake copy of each original.

## Options

Uploading the file would transfer bytes already available locally. Keeping an intake copy would consume disk space and let the pipeline reprocess an original independently of its host. Passing the path leaves source retention with the component that owns the file.

## Decision

Owner's words (translated): “This whole system, Knowledge OS and the pipeline, will come together. … Just a reference to it in the filesystem. We leave it alone, we can read it and transform it into Markdown. … We don’t need to save anything extra, to avoid duplication and wasting traffic and disk space.”

The caller supplies an absolute local path. The pipeline reads the original in place. It leaves the source file untouched and keeps no copy of its contents.

## Consequences

The processing record can hold the source reference, content hash, status and step events. Markdown is the conversion output. A receipt identifies a version of the host's file; its availability for later reads depends on the host. A missing or changed source must be visible to the caller before any new result can be attributed to that version.
