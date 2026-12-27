# Checking a pipeline change

Run from `apps/mdfy-pipeline` on synthetic data in an isolated instance. Use
`uv run --locked pytest` for regressions. Check the affected route from the
caller's entry point with its real prerequisites. Follow the [repository rules](../../../AGENTS.md)
for independent review and browser verification before a commit.

## Evidence to collect

1. Name the revision, local changes, input class, enabled settings and repeatable
   command. Record any absent dependencies, skips and use of stubs.
2. On success, check the version, unchanged source digest, readable note,
   expected evidence ranges and processing history. Submit the same bytes again
   and verify that explicit restart keeps earlier history when applicable.
3. Exercise a refusal or failure. Check that the caller gets a reason and another
   item still progresses. Follow the [trace](architecture/LOGGING.md) through the
   last successful step. Compare it with independently read state.
4. Record the actual result, limits and unresolved criteria. A simulated endpoint
   establishes only the exercised caller behaviour. Model quality and installation
   claims require their own authorized checks on the intended target.

## Scenario and evidence index

Some early scenarios describe drivers removed in `1ee59a0`. For example,
`check_mixed_pdf_host.py` and `semantic_text_audit.py` are in the
`apps/mdfy-pipeline/scenarios/` tree of its parent `eb873f8`. Read those
commands as evidence of that revision. Do not run the retired procedures
against the current pipeline or count a historical result as a current pass.

- [Standalone HTTP](../scenarios/T-002-observe-and-restart-a-pdf-over-http.md)
  and [the host](../scenarios/T-003-run-the-first-pdf-through-knowledge-os.md)
  cover submission, observation, versions and restart.
- [Watched text](../scenarios/T-008-watched-text-and-markdown.md) and
  [timed media](../scenarios/T-011-watched-speech-to-timed-markdown.md)
  include checks written for earlier readers. Match them to the relevant build.
- [Docling conversion](../scenarios/SPEC-090-docling-is-the-default-route.md),
  [local pictures](../scenarios/SPEC-110-a-picture-beside-the-page.md) and
  [scan reading](../scenarios/SPEC-115-granite-reads-scans.md) exercise separate routes.
- [Describe again](../scenarios/SPEC-114-enrich-again.md) covers reuse of the stored
  base. [Pass reconciliation](tool-trace.md) describes how to inspect a supplied
  synthetic trace without opening a workspace.
- [Table and receipt evidence](../tasks/done/T-160-a-published-note-has-a-true-receipt-and-keeps-every-table-row.md) and
  [calendar intake](../tasks/done/T-175-calendar.md) document scoped results.

See [the plan](PLAN.md) for items whose earlier checks were incomplete and
[the archive](archive/README.md) for detailed evidence. No scenario is marked
as rerun by this index.
