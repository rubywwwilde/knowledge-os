# T-023 acceptance scenario: a long text without blank lines is described (SPEC-018)

Verifier record, 2026-11-23. Base: the code before this change plus the uncommitted build of T-023 (reference copy of `src/` for "unchanged": 44 files,
source-tree digest `195f585f0613c6ad371b80d2c0407ceac05a743d05fa3c8c1b53a17b923e20b9`). Fictional material only; seed `20261124`
(digests in the task). Real model `gpt-6.1-terra` through the controlled provider's passthrough (it forwards to the model's HTTPS endpoint and
counts); the key reached only the provider processes. `EVIDENCE` is a new directory outside the repository; `SRC_REF` the reference copy of `src/`.

## Drivers

| Command | Covers |
|---|---|
| `scenarios/line_text_fixtures.py 20261124 $EVIDENCE/fixtures` | the fixtures (run twice, same bytes) |
| `scenarios/check_t023_cuts.py ac3 $EVIDENCE/fixtures $EVIDENCE/ac3` | AC-3 listing: mixed and protected, Verifier's own MarkdownIt head-and-tail test |
| `scenarios/check_t023_cuts.py ac5a $SRC_REF $EVIDENCE/ac5a FILES...` | AC-5 (a): windows and candidates, old copy against new code |
| `scenarios/check_t023_cuts.py ac7 $EVIDENCE/fixtures` | AC-7 timing of the cutter |
| `scenarios/check_t023_host.py ROOT FIXTURES ac1\|ac2\|ac3\|ac4\|ac6` | AC-1, AC-2, AC-3 (service part), AC-4, AC-6 through the real host (`pnpm start`) and watched folder |
| `scenarios/check_t023_host.py ROOT FIXTURES ac5b --old-src $SRC_REF --old-digest HEX --replay-dir DIR` | AC-5 (b): record with the old copy, replay to the new code |
| `scenarios/check_t023_host.py ROOT FIXTURES ac7 --logs-root ROOT` | AC-7: relayed keys, the account from the log, phrase search, shared-sample tests |
| `scenarios/check_t023_service.py ROOT FIXTURES` | the cases that never reach a model, through the module service alone (its own stderr log) |

`OPENAI_API_KEY` is set only in the environment of the command that needs a model. Each driver prints verdicts and counts, never text.

## Scenarios and observed results

1. **Chat (AC-1).** Place the 303,174-character chat in a watched folder of the real host. Expected: `describe` done, six discovery windows
   that tile the stream, source recovered byte for byte by `read_note`, fragments contiguous, every fragment after the first at a chat line,
   Contents links resolve and reach at least 3 windows; one `SECTION_PARAGRAPH_LINES` (`line_cuts` = `lines` - 1, `line_candidates` 194..244),
   six `SECTION_WINDOW_PREPARED` with `line_candidates`, no `SECTION_WINDOW_UNCUT`. Observed: done, 6 windows (59,002 / 59,274 / 59,361 / 59,308 / 59,476 /
   6,753 characters), 6 requests, 0 retries, 6 fragments, links reach 6 of 6 windows, `lines` 3,976, `line_cuts` 3,975, `line_candidates` 235,
   first window prepared 0.10 s after the describe step's first event, 171 s in all. **Pass.**
2. **Log, table, edge (AC-2).** Same procedure. Observed: log 3 windows, table 3, edge 2; all done; source recovered; windows tile; every fragment after
   the first at a line start. **Pass.**
3. **Mixed and protected (AC-3).** Listing (no model): 6 windows, 234 candidates, none at the code span's, the emphasis's, the indented, the definition or the
   `2. item` line; the Verifier's literal head-and-tail test holds at 234 of 234 candidates and rejects every forbidden line; each protected file lists no window and
   fails `section_map_limit` with `cause=protected_block` and its block. Through the host: mixed done, one `<code>` and one `<em>` in the rendered fragments,
   element counts equal to the source's; each protected file ends `section_map_limit`, 0 requests, note byte-identical to the role-off conversion.
   **Trace through the host: fails** (see defect 1). Through the module service alone the same files log `SECTION_WINDOW_UNCUT cause=protected_block block=...` before
   `DESCRIPTION_FAILED`. State and answers pass; the host trace does not.
4. **Long line and uncuttable (AC-4).** Both end `section_map_limit`, 0 requests, note equal to the converted base. Service log: `cause=long_line block=paragraph
   longest_line=70000` and `cause=no_neutral_cut block=paragraph`. Host log: the event is renamed (defect 1). **Trace through the host fails.**
5. **Unchanged (AC-5).** (a) 33 texts (22 measured T-020 materials including a 1.5 MB book and a 170 KB document, 2 watched-text sources, 7 semantic fixtures, edge, boundary):
   31 identical windows and candidates; the two that differ (the 300,103-character chat, edge) hold a long paragraph. (b) Old copy recorded, new code replayed:
   two built-in sources and a native PDF: 0 unknown requests, requests served = recorded (4 / 3 / 2), identical note digests, 0 retries or splits, 0 new events. A canary
   shows the old copy is what the service ran (it refuses the chat). (c) No SPEC-013 slice 1 goldens exist yet: not run. **Pass for (a) and (b).**
6. **Split (AC-6).** Chat through the controlled provider forwarding to the real model, discovery request 3 and its retry made invalid. Observed: done, 9 discovery requests
   (6 windows + 3), one retry, one `SECTION_WINDOW_SPLIT window=3`, parts 118,276-147,788 and 147,788-177,637 with 23 line candidates each, part 2 starts at a chat line,
   source recovered. **Pass.**
7. **Fast and readable (AC-7).** Cutter: 0.09-0.17 s for the chat, 0.46 s for 1.5 MB (limits 2 s, 10 s). First window prepared 0.10 s after the step began. No fixture phrase in
   any of 106 log files (10 phrases). Shared-sample tests pass. From the host log alone each described run's windows, cuts, requests and outcome match the feed, note and provider counts.
   **The host does not relay `SECTION_WINDOW_UNCUT` under its name (defect 1): fails.**

## Rerun after the fix (2026-11-23)

The fact is now `block_type`; the host writes its own record keys after the facts. `check_t023_host.py ac3`, `ac4`, `ac7 --logs-root` and `check_t023_service.py` rerun: the host log holds `SECTION_WINDOW_UNCUT` under that name in 7 of 7 runs with `cause`, `block_type` and, for the long line, `longest_line=70000`; scenarios 3, 4 and 7 now pass.

## Defect 1 (first run, since fixed)

Place `long-line.txt` (or any protected or uncuttable fixture) in a watched folder of a host with the text role enabled. Expected in the host log: an event with
`block=SECTION_WINDOW_UNCUT`. Observed: `"function":"describe","block":"paragraph",...,"cause":"long_line","longest_line":70000` (the other cases: `fence`, `bullet_list`, `blockquote`,
`table`, `html_block`), so no event of that name exists and the block type is the only trace of it. The module's own stderr line is right
(`[SECTION_WINDOW_UNCUT] ... cause=long_line block=paragraph longest_line=70000`). Cause: `pipelineTrace` in `apps/server/src/PipelineProcess.ts` writes
`{ ..., block, ...fields }`, so a fact named `block` replaces the event name; the decoder keeps `block` among the fields. The relay test compares only the decoded fields, so it does not see it.
