# SPEC-095 amendment of 2026-12-09: the live checks AC-22 and AC-23

These two checks run on a stand and call a model, so the Implementer does not run them. The offline checks (AC-15 to AC-21 and
AC-24 cases 1 to 8) are `tests/test_harness_spec095_size.py`; AC-24 case 9 is the web test of `processingWords.ts` and a look
in a real browser. A Verifier runs the rest, as [SPEC-095](../docs/specs/SPEC-095-harness-enrich-is-a-free-draft-then-review-passes.md)
says.

## AC-22: four invented large files on a local stand

1. Make the files and the planted facts, in a new folder outside version control:
   `python3 -B scenarios/spec095_size_files.py NEW_DIRECTORY` (writes `L1.md`, `L2.md`, `L3.md`, `L4.docx`, `facts.json`).
   - `L1`: a meeting transcript of about 90 KB, blank lines between turns (AC-18's shape (a)).
   - `L2`: the same shape with no blank line between turns (shape (b)), other text.
   - `L3`: a Russian report of about 170 KB in 16 chapters with lists and tables, chapter 3 holding one table over 10,000 characters.
   - `L4`: a Word file whose converted body is over 64 KiB, with headings, a table and a list per chapter.
   - `facts.json` lists 6 planted facts per file, at least 2 in the last third; read it before the run, as AC-14 does.
2. Start a local stand (profile `synthetic`) from the launch configuration with the build,
   `MEMORY_OS_DSH_ENRICH_ROUTE=passes` and `MEMORY_OS_DSH_PILOT_CAP_USD=1.30`. Print the estimate before each file (part F) and
   stop the run when one file passes USD 0.45.
3. Place the files one at a time in the order L1, L2, L4, L3. Read each item's state over HTTP and its log.
4. Report, beside the spend and the seconds of AC-22, the host bounds that the specification's tables do not review (R-6, S-4 of the
   build review): the largest Harness output line of each pass (`MAX_LINE` is 768 KiB, `harness_output_limit`), the largest response
   stream (`MAX_STREAM` is 4 MiB), the peak number of processes in the worker container (`--pids-limit 100`), and the peak memory of the
   broker container (`--memory 1g`, with up to 12 requests of up to 16 MiB each at once). Any pass that stops on one of them is a
   finding for the Architect, not a pass.
5. A separate read-only Verifier on Opus reads each file, its note and the passes' `candidate.md` and scores the bars of AC-22.

## AC-23: the owner's file, counts only

On the owner's word recorded in DEC-373, after AC-15 to AC-22 and AC-24 pass: `POST /v1/notes/{sha256}/again` for his
85,509-byte file in the deployed instance, then print only the fields AC-23 lists from the lines that carry the item's digest. Nothing else
of the instance is read.

## Part I additions (2026-12-09): fields to report

- AC-22, per file: `peak_rss_mib` from `HARNESS_PASSES_DECIDED` (a lifetime peak: the first file's value, then each later file's rise over the one before), `parse_skipped` and `parse_skip` (expected 0 and `-` on L1 to L4), `language_remark`, any `wrong_language` remark and any `value_not_in_quote` remark. None is barred; `described_language_remark` is accepted as an end of a description beside `described`, and reported.
- AC-23: also `parse_skipped`, `parse_skip`, `language_remark` and `peak_rss_mib` of `HARNESS_PASSES_DECIDED`, and `source_language` and `description_language` of `HARNESS_PASS_CHECKED` (codes and counters only). A description that ends `described_language_remark` is reported to the owner as such.
