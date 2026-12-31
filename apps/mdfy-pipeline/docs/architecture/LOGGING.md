# Logging and failure diagnosis

The trace of a request or job must show what ran, in order, where state changed,
the final outcome and the first failure. Apply this to new executable paths and
branches you change in services, commands, workers and scripts. A display-only or
configuration edit needs no new events.

## Events

Configure the logger at entry. Keep results on stdout separate from UTF-8 logs
on stderr or in a dedicated file. Record the timestamp and one event per line,
with the importance, function, uppercase step and safe facts. Preserve those
fields in structured logs. Use `-` for a missing value in text traces.

```text
2026-11-12 09:07:42,118 [IMP:9][reader][SOURCE_VERIFIED] operation_id=4f2a91c0 bytes=3200
```

Give each independently fallible request, command or item its own identifier at
entry. Pass it through every function and include it on every event. Multi-request
services return it to the caller. The pipeline uses `operation_id`. Join the host,
queue, worker and HTTP service with the item digest, epoch and unit ID when
available. Distinguish retries from resubmissions. Each child module documents
its additional fields and log destination in its own instructions.

| Importance | When to emit |
|---|---|
| 1–3 | Loop detail, disabled outside debugging |
| 4–6 | Step start or end and branches taken |
| 7–8 | Reads and writes across process, service, file or database boundaries, durable state changes and recovered problems |
| 9 | Passed checks, decisions and successful results, including ordinary refusals or absence |
| 10 | Failure to complete the operation |

Events of importance 7 and above form the operation trace. Record startup, readiness
and shutdown where applicable, every decisive branch, each I/O outcome and
completion. Give the old and new states for a transition. Emit a failure once at
detection before handling or raising it. Record the step, item ID, stable reason
and error class. Catch unexpected failures at entry. A terminal summary can refer
to the original failure.

Use identifiers, counts, sizes, durations and reason codes. Omit untrusted values
or quote and escape each safe value as one string. Exclude credentials, tokens,
personal details, machine paths, document text, queries, raw payloads and raw
exception messages. A stricter module policy takes precedence.

## Events of the page model's spending

- `SPENDING_COUNT_STARTED`: once per UTC day and process under the `owner` profile, at the first use of the limit. Facts: `outcome` (`kept`, `new_day`, `missing`, `damaged`) and `cost_usd`.
- `SPENDING_COUNT_NOT_WRITTEN`: the count could not be written down, so a request that was to be booked was not sent. Fact: `error_class`.
- `PICTURE_CALLS_COUNTED`: once per converted file that called the page model. Facts: `count`, `cost_usd`, `uncertain`.

## Verification

Capture stderr separately, for example by appending `2>trace.log` to a synthetic
[reader command](OPERATIONS.md#commands). Inspect the file with `less trace.log`
and follow a single ID. For a failure, start at the first importance 10 event and
read back to the last successful boundary. Compare the intended behaviour,
implementation, caller response and independently inspected state. Add permanent
events for any missing stages, reproduce, fix the cause and rerun the scenario
and affected regressions. Remove temporary probes.

Where useful, test critical events and fail a successful path on an unexpected
error event. Check both a success and a failure at the real entry point. A stub
shows what the caller attempted. Claims about actual delivery or model behaviour
need separately authorized live evidence. See [acceptance](../ACCEPTANCE.md).
