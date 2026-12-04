---
id: T-092
title: Each model call logs its tokens and cost
status: backlog
roadmap: R-07
created: 2026-12-03
updated: 2026-12-04
---

## Goal

Checks and a user's instance run under a spending limit, and spend can be followed only from outside the module. The product level recorded the need in its decision of 2026-12-03.

Today the module neither asks a provider for usage nor reports it. Spend is followed only by bench scripts and the provider's own account. After this task:
- every model call's log line carries its input, output and reasoning tokens and, where the provider reports it, its cost;
- a description's end line carries the sums;
- the host relays these values, so the spend of a description or a day can be read from the logs alone.

The owner asked for this through the product level. The T-088 Architect ruled on 2026-12-03 that it is a task of its own, not a part of SPEC-072, for three reasons:
- **The host relay.** It drops any line that carries an unknown key and takes only integer counters (`apps/server/src/PipelineProcess.ts`), so the change needs new relayed keys. The note-header working copy touches that file too.
- **The request body.** It differs by provider kind (`usage: {include: true}` on OpenRouter, `stream_options.include_usage` on OpenAI), so the module needs the provider's kind from the models file (`model_config.py`, which the graph working copy changes). The egress audit and the replay hashes must leave the key out.
- **Unstreamed calls.** The direct summary and the page role are not streamed and have their own path for usage.

The Architect's suggestion: new relayed keys `input_tokens`, `output_tokens`, `reasoning_tokens` and `cost_microusd`, on `SECTION_MODEL_RETURNED` and the page-reading lines, with sums on the describe step's end line.

## Acceptance criteria

To be cut from the specification. They will include:

- [ ] A streamed text call, an unstreamed page call and a direct summary, each through a local fixture provider that reports usage, log their tokens and cost, and the host relays every such line.
- [ ] A provider that reports no usage leaves the keys out, and no line is dropped.
- [ ] One real description on the stand, through OpenRouter, logs a sum within 1% of the account's own figure for its calls.
- [ ] Request bodies differ from today's only by the usage key for the provider's kind, and the egress audit and replay fixtures still match.

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the owner's request, passed on by the product level, after the T-088 Architect ruled it a task of its own. To be built after T-088, and coordinated with the note-header and graph working copies, which change `PipelineProcess.ts` and `model_config.py`.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
