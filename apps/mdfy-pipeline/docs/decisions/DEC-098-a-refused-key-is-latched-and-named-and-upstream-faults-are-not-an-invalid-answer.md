---
id: DEC-098
title: A refused key is latched and named, and a run that only met upstream faults is not an invalid answer
status: accepted
date: 2026-12-14
decided_by: architect
---

## Context

SPEC-109, part K. On revision `edc0298` a model key the provider refused ended the item `failed / model_answer_invalid`
after 18 requests: the broker treated an upstream 401 as a temporary fault (502 `upstream`), the Harness retried it six
times in each of three passes, and the passes route reported every run without a description as an invalid answer.

## Options

- Keep 401 a temporary fault and only change the final reason. Lost: 18 requests to a provider that will refuse all of
  them, and the reason would still have to be guessed from the passes.
- Treat a 401 as a permanent fault of the request (`denied permanent=true`), not latched. Lost: the worker would still send
  every later request of the attempt, and the next passes would start.
- Latch a 401 as the 403 of a declared provider is latched (SPEC-099, E4), on every route, the OpenRouter pin included, and
  make it an epoch stop with its own reason. Chosen.
- For the final reason of a run with no description: a new reason per fault. Lost: the host and the web app would need a word
  for each; two reasons say what the person can do (`model_key_refused`: change the key; `model_unreachable`: try later).

## Decision

An upstream 401 is written `denied reason=key_refused status=401 permanent=true`, settles at USD 0, and is latched: no later
request of the attempt is forwarded. The worker ends the attempt `harness_key_refused`, which stops the description at once with
`failed / model_key_refused`. A run in which every pass that ran ended without output on `harness_upstream` or
`harness_upstream_stream` ends `failed / model_unreachable`; a short `rate_limited` counts as upstream too. Every other run without
a description keeps `model_answer_invalid`.

## Consequences

- A wrong key costs one request per item, and the person reads "the model provider did not accept the key".
- On the OpenRouter pin a 401 no longer books the call's ceiling; the pin's other non-200 statuses do (SPEC-099 E4 is amended for
  401 only).
- The graph module's Harness broker is not changed; it may show the same 18-request pattern (a separate task).
