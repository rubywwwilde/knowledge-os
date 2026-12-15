# The log

For acceptance and debugging, compare the real interface, log and independently
read state. The log alone should tell an agent what happened, in order, the
resulting state and where and why a failure occurred.

Log executable logic in services, commands, jobs and scripts in any language
with any logging library. Display-only code, configuration and edits that
add no branch are exempt.

## The event

The logger adds the time. Each event carries **importance** (1–10), the
emitting **function**, a **block** naming the step in capitals and a
**description** of safe facts including the operation identifier.
Default to one line of text with `key=value` facts.

```
2026-11-12 09:07:42,118 [IMP:9][import_orders][VALIDATION_SUCCESS] run=4f2a91c0 rows=3
```

Existing structured logs keep these four parts as fields.

An **operation** is one externally visible unit of work, such as a request,
a command invocation or an item that can fail independently. Its **trace**
includes all its events of importance 7 and above.

| Importance | Meaning |
|---|---|
| 1–3 | Loop detail, off except during debugging |
| 4–6 | Step start or end, branch taken |
| 7–8 | Reads and writes across file, database, service or process boundaries, long-lived state changes and recovered problems |
| 9 | Critical success, including passed checks, decisions and results. Normal negative answers such as a missing record or rejected input are decisions |
| 10 | Failure to perform the requested operation |

## Rules

1. **Report the critical path.** Emit 9 for each passed check and 10 before
   raising or handling a failure. Catch and report unexpected errors at entry.
2. **Show state.** Log startup and completion with outcome. Long-running
   programs also report readiness and shutdown. For long-lived objects such
   as orders, jobs and connections, record both old and new states.
3. **Correlate events.** Create the operation identifier at entry, pass it
   to every participating function and include it in every event. Programs
   serving multiple operations per run return the identifier in each answer.
4. **Locate failures.** Emit each failure once at detection. Identify the
   step, item, cause and error class.
5. **Protect data.** Log only safe facts such as identifiers, counts, sizes,
   file names, causes and error classes. Exclude secrets, tokens, personal
   data and raw payloads. Omit caller values or encode each safe value as
   one quoted, escaped string.
6. **Instrument changed paths.** Cover all new code. In existing code cover
   only added or changed branches. Leave untouched code alone.
7. **Make logs available.** Configure logging once at entry. Keep logs on
   stderr or in a file, separate from program output. Document the encoding,
   operation identifier field, destination and viewing commands in “Logs”
   in `AGENTS.md`.

## Testing

Where useful, automated regression tests check results and critical events,
print the trace and fail a successful path on an error event. They supplement
[independent acceptance](10-verification.md). A stand-in can show an attempted
call only. Verify real delivery separately and use actual requests for LLM
behaviour.

## Debugging

1. Find the first importance 10 event in the failed run. Read earlier events
   for that operation. Later errors may follow from the first.
2. Compare requirements, code, logs and actual data. Identify the cause before
   changing the code.
3. If the log hides the sequence or cause, fix that defect first. Add permanent
   events, reproduce the failure and repair its cause.
4. Rerun the failed user scenario. Check the answer, correlated trace and
   independently read state, then affected regressions. Reuse valid unchanged
   evidence. Add automated coverage where useful. Author tests alone cannot
   close the defect.
5. Remove temporary probes.
