# The log

An agent uses the application's real interface, its log and independently read stored state
to understand a run. The code reports what it does. The test of a good log: an agent that has nothing but the log can say what the application did, in what order,
what state it is in now, and, if something went wrong, where and why.

The log serves two uses: accepting a result — showing that the code did what the specification
says, not only that the assertions passed — and debugging.

This applies to code that runs logic: services, command-line tools, jobs, scripts, in any
language and with any logging library. It does not apply to code that only draws a screen, to
configuration, or to an edit that adds no branch.

## The event

Every event carries four things: its **importance**, a number from 1 to 10; the **function**
that emits it; the **block**, the name of the step inside that function, in capitals; and a
**description** — safe facts as `key=value`, the identifier of the operation among them. The
logger adds the time. The default encoding is one line of text:

```
2026-11-12 09:07:42,118 [IMP:9][import_orders][VALIDATION_SUCCESS] run=4f2a91c0 rows=3
```

A project that already logs in a structured form keeps the same four parts in fields.

An **operation** is one unit of work as seen from outside: one request, one run of a command,
one processed item that can fail on its own. Its identifier is created where the operation
enters the application and is passed down to every function that works on it. The **trace** of
an operation is its events of importance 7 and above.

| Importance | Meaning |
|---|---|
| 1–3 | Detail inside loops; off unless someone is debugging |
| 4–6 | Flow: a step starts or ends, a branch is taken |
| 7–8 | Boundary and state: something was read from or written to a file, a database, a service, another process; the state of a long-lived thing changed; a problem was recovered from |
| 9 | Critical success: a check passed, a decision was made, a result was produced |
| 10 | Failure: the operation could not do what it was asked to do |

A negative outcome that the code handles as a normal result — a record that is not there,
input turned down with an answer — is a decision, importance 9, not a failure.

## Rules

1. **The critical path is never silent.** A check that passes emits an event of importance 9;
   a failure emits an event of importance 10 before the error is raised or handled. An error
   nobody foresaw is caught at the entry point and reported there.
2. **State is in the log.** A program reports that it started and that it finished, with the
   outcome; one that keeps running also that it is ready and that it is stopping. A change of
   state of a long-lived thing — an order, a job, a connection — names the old and the new
   state.
3. **The chain can be followed.** Every event carries the identifier of its operation. A
   program that serves more than one operation in one run returns that identifier in its
   answer, so that whoever made the call can find its events.
4. **The culprit is named.** A failure event says which step failed, on which item, for what
   cause and with which class of error. It is emitted once, where the failure was detected.
5. **Only safe facts.** Identifiers, numbers, counts, sizes, file names, causes, error classes.
   No secrets, tokens, personal data or raw payloads. A value that came from the caller is left
   out or written as one quoted, escaped string.
6. **Only what was written.** New code reports its whole path; in existing code only the
   branches that were added or changed are instrumented. Untouched code is not retrofitted.
7. **The log can be obtained.** Logging is set up in one place, at the entry point. The log
   goes to the error stream or to a file and is not mixed with the program's own output. The
   "Logs" section of `AGENTS.md` says how the events are encoded, which field holds the
   operation identifier, where the log goes and which commands show it.

## Testing

Automated regression tests are auxiliary guards. Where useful, they check the result and
critical events, print the trace and fail a successful path on an error event. They do not
replace independent user-scenario acceptance ([10-verification.md](10-verification.md)). A
stand-in for an outside service shows that a call was made, not that the real behavior or
delivery worked; actual LLM behavior needs actual requests.

## Debugging

1. Get the log of the failing run and find the first event of importance 10: later failures
   are usually its consequences. Read the earlier events of the same operation.
2. Before changing code, compare what the specification requires, what the code does, what the
   log shows and what the data really is. Name the cause.
3. If the log does not show the chain or the culprit, that is the first defect: add the missing
   events, reproduce the failure, then repair the cause. These events stay.
4. Rerun the actual failed user scenario after the repair, checking its answer, correlated
   trace and independently read state, then the affected regressions. Reuse valid unchanged
   proof; add an automated regression only where useful. Author tests alone do not close
   the defect.
5. Remove temporary probes.
