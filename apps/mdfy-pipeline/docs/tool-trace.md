# Reconcile one Enrich pass

For engineering verification with a supplied server stderr capture, run the following
in the pipeline module's Python environment. The example selects an invented scope.

```sh
PYTHONPATH=src python -B -m memory_os.tool_trace \
  --workspace alpha --operation aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa \
  --unit bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb --harness-attempt 1 < capture.jsonl
```

Use the server workspace ID, Python operation, unit and pass number (1, 2 or 3)
from HARNESS_PASS_STARTED. Supply the original UTF-8 JSON lines including the
matching HARNESS_PASS_ENDED. Each line must have a block. The inclusive limits are
8,192 bytes per line including LF, 262,144 lines and 256 MiB total, including
unrelated records. A workspace is a 1–32 character server slug. An operation
or unit is a lowercase UUID or 32 hexadecimal digits. The reader only consumes
stdin and writes the JSON summary to stdout. Its two stderr lines share a new
command operation ID. It does not open the workspace or need a transcript.

* Exit 0 means complete trace evidence. A failed tool or rejected proposal can have a
  complete trace. Check pass_outcome, terminal and result_outcomes separately.
* Exit 1 means incomplete evidence. Compare calls and results to matched pairs by
  outcome, unresolved observation counts and other gaps. Each pair gives the
  call and result ordinals in HARNESS_PROGRESS and a pass-local random handle.
  Ordinals include session, step and final events. An unknown outcome keeps the
  pair but leaves a gap. Missing identity, conflicting IDs, duplicate keys,
  unverified lineage, orphans and missing results cannot establish a pair.
* Exit 2 means invalid input, inconsistent scope, or exceeded input limits. No
  offending field or raw input is printed. For a missing record check
  RELAY_DROPPED and RELAY_LINE_TOO_LONG in the same capture. These diagnostics can
  cover unrelated workspaces or attempts. Recapture the original event stream
  if available. Never retry processing just to settle a trace.

Compare HARNESS_TOOL_SUMMARY with the observed events and HARNESS_ATTEMPT_MEASURED
with sizes. The end checksum covers the start, ordered progress, summary,
measurements and end facts within one pass. It detects accidental loss and
edits. It provides no authentication. Treat incomplete sizes as partial, especially
with mirror_gaps. Only unique read and workflow pairs with consistent observer
measurements contribute bytes. A lead mirror never adds a second call. The
read_calls tally groups excess targets under other after 63 distinct targets.

One pass remembers up to 4,096 distinct (verified session, native ID) keys including
completed keys and mirrors. Additional keys report overflow without evicting old
ones. IDs must be nonblank strings of at most 128 UTF-8 bytes. Dashes and literal
None or null placeholders are missing. Comparison uses the exact original string.
The log holds only random handles. The corresponding main-session wrapper is
accepted for a verified root. Every child needs a start under a known parent.
A changed parent invalidates that lineage and its descendants, including earlier
attribution. Old captures without the summary cannot establish completeness.
No inference is possible about historical missing IDs or provider requests.
