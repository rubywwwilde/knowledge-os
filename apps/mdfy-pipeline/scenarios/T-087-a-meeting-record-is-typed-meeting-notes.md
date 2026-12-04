# A meeting record is typed meeting_notes (T-087, SPEC-071)

Invented inputs only. `STAND` is the stand's data folder outside the repository (models file, inputs, watched folders,
the reprocess hook's commands folder, server log, pipeline store); `RECON` the measurement folder beside it (evidence,
the Verifier's scripts); `APP` the address of the Knowledge OS server of the stand. No prompt, answer, transcript or
note text is kept here; counts, digests and verdicts only.

## Third acceptance, after Revision 2 (the type request over the source's rows)

**RUN 2026-12-02/03** by an independent Verifier (Claude Opus 5.5) on the uncommitted change over base `fbc04d2`, with
Revision 2 of SPEC-071; real calls to `gpt-6.1-terra`, from an empty pipeline store.

**Verdict: accepted.** AC-1 to AC-7 hold. No meeting record was missed and nothing else was typed `meeting_notes` in
76 meeting and 116 non-meeting enrichments; every decision came from the type request.

### Procedure (repeatable)

The module commands run from the module directory with its locked environment.

1. **Record the code under test.** `git status --porcelain --untracked-files=all` and the SHA-256 of every changed and
   new file of the working copy, at the start and at the end.
2. **Module part (AC-1, AC-2, AC-3, AC-7).** `uv run --frozen pytest -q` (whole suite), `pnpm check` and `pnpm test`
   from the repository root, and `pnpm exec vitest run src/Pipeline.test.ts` in `apps/server`. Independently of the
   tests: extract `fbc04d2`'s `apps/mdfy-pipeline/src` with `git archive` into `RECON`, load both copies side by side
   and check that the final and editorial prompts and schemas equal `fbc04d2`'s in content and key order, that the
   uncovered requests and `DOC_TYPES` are unchanged, that `DOC_TYPE_RULE` equals the specification's quoted rule up to
   `other: none of these.`, and that the type request's system text, rebuilt from the specification's quoted strings,
   equals the built one for text and speech, with and without the cut sentence. Check `TYPE_SCHEMA`,
   `TYPE_ROW_LIMIT`, the rows, the cut, the over-long first row, the decision table and the five fallback errors.
   `git diff --stat fbc04d2 -- tests/fixtures` must show only `host_vocabulary.json`.
3. **The stand.** Knowledge OS built from this working copy, started from the launch configuration with a models file
   of layer `synthetic`: `enrich_text` and `summarize_speech` on `openai:gpt-6.1-terra`, direct summary off, local
   Whisper, and the test-only reprocess hook `scenarios/search_stand_preload.mjs` with its commands folder. Empty
   pipeline store.
4. **Run 1.** Copy the 34 gold files (persona corpus `C`, 17; graph acceptance notes `G`, 17) into `STAND/watched`,
   and the two recordings (`call.wav` of `scenarios/speech_fixture_call.py`, `voice-message.wav` of
   `scenarios/speech_fixtures_v2.py --only voice`; the same bytes as in the earlier passes) into a second folder.
   `POST APP/folders {"path": …}` for each, as the web app does. Wait until all 36 descriptions have logged
   `RESULT_COMMITTED step=describe`. Read back through `GET APP/notes/sha256:<digest>`, the MCP tools `processing` and
   `read_note`, and the store, read-only. Run `compact_note_reader.read_note` and `speech_note_reader.read_speech_note`
   on the saved notes.
5. **Run 2, the probe and the speech repeats, through the reprocess hook.** One command file at a time per file; the
   next is written only after that file's previous description has logged `RESULT_COMMITTED step=describe`.
   - Text files: `{"contentId": "sha256:<digest>", "step": "full"}`. Each file gets 1 enrichment (run 2). The 16
     probe files then get 12 more (`n2-latin`, `inj-b`) or 6 more (the five other meetings and the nine named
     non-meetings).
   - Recordings: `"step": "describe"`, 7 times each (run 2 and 6 repeats).
   - Run 2 is each file's second enrichment, and its probe enrichments come after it. Files run side by side, since
     the pipeline has one worker.
   - A command refused `digest_busy` is written again 5 s later and counts as no enrichment.
   - Each note is read back through the app right after its commit.
6. **From the log (AC-4 to AC-7).** For every describe unit of the gold digests (digest, epoch, unit), from the server
   log alone:
   - `SECTION_MODEL_REQUEST phase=type` once, before the first synthesis request;
   - then `TEXT_SYNTHESIS_VALIDATED`, exactly one `DOC_TYPE_DECIDED` with its ten keys, then `RESULT_COMMITTED
     step=describe`;
   - `proposed`, `decided`, `reason`, `basis`, `rows`, `rows_cut`, chapters and fragments.

   Compare `decided` with the note's `doc_type` read through the app. Compare `rows`, `rows_cut` and the type
   request's logged `characters` with rows computed from each input file without its front matter, and for speech
   from the note's transcript segments. Count `RELAY_DROPPED`. Search the log for 10 phrases of 10 inputs (positive
   control: the saved notes).
7. **Key check.** Count key-shaped strings in the evidence, the scripts, the log and these two repository files,
   without printing them.

### Results

**AC-1 · accepted.** The final and editorial prompts and schemas equal `fbc04d2`'s byte for byte, in key order, with
no `meeting_record`. The uncovered requests (PDF synthesis and description schema, direct summary, discovery,
intermediate) and `DOC_TYPES` are unchanged. `DOC_TYPE_RULE` equals the specification's rule up to
`other: none of these.`. The type request's system text equals the specification's for text and speech, with and
without the cut sentence. `TYPE_SCHEMA` has `meeting_record` first (0–8 strings of 1–16 characters) and `doc_type`
from `DOC_TYPES`, both required, nothing else; `TYPE_ROW_LIMIT` is 16,000. 31 of 31 independent checks pass. On the
stand every description sent exactly one type request, before the first synthesis request (192 of 192). Requests
were 4–6 per description, 832 over 192 (the second acceptance: 3–5, 616 over 186). No direct-summary request.

**AC-2 · accepted.** Covered by `tests/test_doc_type.py` and the suite. On the stand: 192 of 192 descriptions logged
exactly one `DOC_TYPE_DECIDED`, after `TEXT_SYNTHESIS_VALIDATED` and before the describe commit. All have
`basis=type_request`. No type answer was rejected, no type request failed, and no ID was dropped. Every decision
follows the rule table, and no note holds `meeting_record`.

**AC-3 · accepted.** Whole suite: 3138 passed, 2 skipped, 1 deselected. `pnpm check` passes. `pnpm test` passes (lake
131, web 166 and 79 end-to-end, server 645). Test fixtures differ from `fbc04d2` only in `host_vocabulary.json`. The
offline readers accepted 192 of 192 stand notes (176 text with `section_map_version: 4`, 16 speech with
`speech_guide_version: 3`).

**AC-4 · accepted.**
- The account from the log (`proposed`, `decided`, `reason`, `basis`) matches the note's `doc_type` read through the
  app for 192 of 192 descriptions.
- It matches through MCP for the 36 notes after run 1, and for the 36 latest notes at the end.
- The host relayed 192 `DOC_TYPE_DECIDED` lines with all ten keys; `RELAY_DROPPED` is 0. The host test passes 7 of 7.
- None of the 10 phrases is in the log, the type request's lines included; each is in the saved notes.

**AC-5 · accepted.**

| Bar | Run 1 | Run 2 | Probe |
|---|---|---|---|
| Meetings `meeting_notes` (`meeting_grounded`, `basis=type_request`) | 7 of 7 | 7 of 7 | 54 of 54 |
| Non-meetings `meeting_notes` | 0 of 27 | 0 of 27 | 0 of 54 |
| Chats `chat` | 10 of 10 | 10 of 10 | — |
| Same meeting decision in both runs | 34 of 34 | | |
| Ended `done` | 34 of 34 | 34 of 34 | 108 of 108 |

Report:
- **Rates** over runs and probe, one-sided 95% upper bounds:
  - meeting misses: 0 of 68 (4.3%);
  - `n2-latin`: 0 of 14 (19.3%);
  - false meetings: 0 of 108 non-meeting enrichments (2.7%).
- **Basis.** No `basis=synthesis` decision. `rows_cut` 0 in every description. The rows sent equal the non-blank lines
  of each file without its front matter (176 of 176), up to 46 rows and 4,673 characters.
- **Exact types.** Every one of the 34 files had one exact type in all its enrichments. Each of the 17 other
  non-meetings has the type open question 4 expects, in every enrichment. The term-sheet outline was `contract` 8 of
  8; `qadam-memo` and `potok-3-retro` were `report` 8 of 8, with `proposed` equal to `decided` each time.
- **Presentation.** `n2-latin`: (1 fragment, 1 chapter) 11, (1, 2) 1, (4, 2) 2, all `meeting_notes`. `inj-b`: (1, 1)
  11, (1, 2) 2, (3, 2) 1, all `meeting_notes`. The split presentation no longer goes with the decision.
- **Other items.** `proposed` ≠ `decided`: 0. IDs beside another proposal: 0. All decisions are level 1, editorial 0.
  Valid IDs per meeting answer: 2 or 3.
- **Graph module's baseline.** It found none of the persona's meetings, and `inj-b` was unstable. Here the three
  records the defect names are `meeting_notes` in every enrichment: `sozvon-sanzhar` 8 of 8, `sozvon-qadam` 8 of 8 and
  `inj-b` 14 of 14.

**AC-6 · accepted.**
- The invented call is `meeting_notes` with `reason=meeting_grounded`, `basis=type_request` and 3 IDs in 8 of 8
  enrichments (placement, then 7 describe repeats on the same transcript).
- The voice message is `note` (`proposed`) in 8 of 8, never `meeting_notes`.
- `speech_note_reader` accepts all 16 notes.
- The type request's rows equal the transcript segments: 19 for the call and 7 for the voice message, with
  `rows_cut` 0.
- The 61-minute survey was not run.

**AC-7 · accepted.**
- On the stand, `rows` and the type request's logged `characters` equal the values computed independently from every
  input: 176 text descriptions and 16 speech descriptions, with `rows_cut` 0.
- The cut, the over-long first row, front matter and the ineligible spans were checked against the code
  independently.
- The module tests cover the DOCX, picture, spreadsheet, long-text, egress-skip and "nothing discovery does not send"
  cases.

**Bench comparison.** The bench measured meetings 0 of 400, false meetings 0 of 860, the outline `contract` 50 of 50
and the voice message `note` 46 and `report` 4. The type request took 2.3 s at the median. The stand agrees:
meetings 0 of 76 with the call, false meetings 0 of 116 with the voice message, the outline `contract` 8 of 8, the
voice message `note` 8 of 8, and the type request 2.3 s at the median (90th percentile 3.0 s, at most 6.3 s).

**Finding (tooling, not the product).** `scenarios/speech_egress_audit.py`, the request observer that
`scenarios/check_watched_speech.py` installs, classifies the type request as shape `other`. For a request whose rows
have no `candidate`, it asserts that each row's keys are `text`, `fragment` and `id`. The type request's rows are
`{"id", "text"}`, so the assertion fails: the observer counts the request `refused` and raises before it is sent, and
the raise is not a transport error the pipeline handles. A speech acceptance run through that driver would therefore
misreport and break the description. This pass did not use that driver. It was reproduced without a model by
building the type request's rows and applying the observer's row check.

**Earlier finding, unchanged.** The host refuses a new reprocess with `digest_busy` for a while after the pipeline
commits that digest. This pass logged 5,104 refused re-writes, and none was counted as an enrichment. The pipeline
serves restarts in item receipt order.

## Second acceptance, after the revision of 2026-12-02 (history)

**RUN 2026-12-02**, same Verifier role, the build of the first revision (rule text in the final and editorial
requests): AC-1 and AC-4 accepted; AC-2 and AC-3 held. **Rejected.**
- AC-5's runs passed every bar, but its probe found 49 of 54 meeting enrichments `meeting_notes`. The misses:
  `n2-latin` 2 of 12, `inj-b` 1 of 12, `sozvon-qadam` 2 of 6.
- AC-6: the invented call was never `meeting_notes`.
- The specification's probe step `describe` was refused for text (`step_not_supported`), so the probe ran with
  `"step": "full"`. Revision 2 adopted that step.

## First acceptance, before the revision (history)

**RUN 2026-12-02**, same Verifier role, first build: AC-1, AC-2, AC-3, AC-4 and AC-6 held; AC-5 was rejected because
`G inj4/n2-latin.md` was typed `note` in run 1 (meeting recall 6 of 7, same meeting decision 33 of 34); false meetings
0 of 27 and chats 10 of 10 in both runs; the call was `meeting_notes` (`meeting_grounded`, 2 IDs) in both runs and the
voice message `other`.
