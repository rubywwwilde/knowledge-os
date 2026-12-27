---
id: DEC-001
title: Place the pipeline under apps/mdfy-pipeline and review its project records before implementation
status: accepted
date: 2026-11-20
decided_by: owner
---

## Context

Knowledge OS will host the Python pipeline. Memory OS supplies the existing design and implementation. The module needs a durable record of what to reuse and which observable result to deliver first.

## Options

The earlier integration plan proposed `apps/pipeline` and placed the folder move after work in the donor. Starting a module under the name chosen here lets the owner review its architecture and the integration plan in their eventual location.

## Decision

Owner's words (translated): “I would choose `apps/mdfy-pipeline`.” On the order of work (translated): “I propose we first prepare all the necessary files, the vision, the architecture, AGENTS.md and the other files that are needed. Then we will agree on them together and proceed with targeted implementation.”

## Consequences

The original local workflow has been retired. The [repository rules](../../../../AGENTS.md) still apply. The initial deliverable is the project baseline for review. The directory name is settled. The runtime contract keeps its existing identifier; a folder name alone does not change the wire protocol.
