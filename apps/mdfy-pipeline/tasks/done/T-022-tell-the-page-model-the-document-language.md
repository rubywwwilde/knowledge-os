---
id: T-022
title: Tell the page model which language to describe a picture in
status: done
roadmap: R-06
spec: SPEC-013
created: 2026-11-23
updated: 2026-11-23
---

## Goal

A picture without words is described in the language of the document it sits in. Today the page model is told to use the document language but receives only the picture, so a wordless figure in a Russian document is described in an arbitrary language; the PDF route has the same exposure on mixed pages.

## Acceptance criteria

- [x] AC-8

## Evidence

Verifier pass, 2026-11-23, on the built tree applied to the module (base: the code before this change, uncommitted; module `src/` digest `0617f64d…`, 44 files, at the start). Recorded scenario and tools: [scenario record](../../scenarios/T-022-tell-the-page-model-the-document-language.md). Raw counts and digests are outside the repository, in the acceptance folder of this pass.

**AC-8: not accepted.** Every request-level condition passed; the trace condition fails through the host (D1).
- Russian ×5: 5 of 5 requests carried the Russian sentence and 5 of 5 descriptions, read by the Verifier, were in Russian. English: sentence sent, description English.
- Ukrainian, half Russian and half English, scan-only: 0 of 3 requests carried a sentence; each whole request body is byte-identical to the reference copy's on the same file (3 of 3); no `language` key in their trace lines.
- Hinted requests (6) differ from the reference's only by the appended sentence (user text, system text, data part and request shell equal).
- Corpus: `test_language.py` 61 and `test_language_route.py` 7 passed; independent run over the manifest: 56 texts, 0 wrong, 0 missed; 199-letter cut gets no hint. Full module suite 639 passed.
- `MEMORY_OS_VISUAL_LANGUAGE=xx`: exit code 2, `invalid_model_config`, with and without the page role.
- Trace: the standalone service logs `PAGE_MODEL_STARTED page=1 language=ru` and `language=en`. **Through the host the line is missing in 6 of 6 hinted runs** (and 3 of 3 extra), present without `language` in the unhinted runs.

**D1 (blocks).** SPEC-013, Logs: `language` is added to the host's code keys and the host's `Pipeline.test.ts` relays `tests/fixtures/trace_samples/pdf.txt`. `apps/server/src/PipelineProcess.ts` has no `language` in `codes`, so the host drops the whole line silently; no host test reads the sample. Reproduce: run the recorded scenario, read a hinted case's host `stderr`. Expected the line with `language=ru` after `PAGE_RENDERED`; the first missing event is `PAGE_MODEL_STARTED`.

Finding F1. With visible Russian page text the unhinted reference also answers in Russian (5 of 5), so the Russian case does not separate hint from no hint. An extra with white native Russian text did: reference English 4 of 4, built code Russian 3 of 3.

Tree state: `src/` digest `195f585f…` at the end (44 files); only `text_source_review.py` and `text_fragments.py` changed, by another session, off the PDF page path. `git status --porcelain -uall` before and after differ by this pass's new files (`scenarios/counting_proxy.py`, `t022_fixtures.py`, `check_t022_language.py`, the scenario record) and by another session's `tests/test_text_source_review.py` and `scenarios/check_t021_ac9.py`. The module's source files were not written by this pass.

**Rerun 2026-11-23 after the host fix and the amended AC-8 (SPEC-013 `ready`, with Finding 50 read in place).** Module `src/` digest `195f585f…` (unchanged by this rerun). Host: `language` in `PipelineProcess.ts` codes; `Pipeline.test.ts` 4 passed. **AC-8: accepted.**
- Trace through the host: `PAGE_MODEL_STARTED` with `language=ru` in all 11 Russian runs (5 visible, 6 hidden-text) and `language=en` for English; no `language` key for Ukrainian, mixed and scan-only; the standalone service agrees. Closes D1.
- Hidden-text Russian page (5 runs each, same code, batch `r3`): built code 5 of 5 in Russian, none in another language; reference 5 of 5 non-empty, 0 in Russian (all English). Finding 50's floor (at least 4 non-empty reference answers) holds. The full pass added one more run of each with the same result (built Russian, reference English); the earlier pass's 4 reference and 3 built runs under the pre-fix host gave the same, and are not counted.
- Full pass: Russian ×5 5 of 5 Russian; English in English; Ukrainian, mixed and scan-only no sentence and whole bodies byte-identical to the reference's (3 of 3); 6 hinted requests differ only by the sentence; `xx` refused with `invalid_model_config`; corpus 56 texts 0 wrong 0 missed (unchanged code). The proxy counted 1 request per run, all status 200.
- Visible Russian page: the reference also answered Russian 5 of 5, as F1 said; the hidden-text page is the one that separates the hint.

## Work log

- 2026-11-23 · Orchestrator. Reported by the team building the image, DOCX and PPTX converters: three wordless drawings in a Russian document were described in French, English and English. The Architect of the converter contract (Opus) specified one shared mechanism in [SPEC-013](../../docs/specs/SPEC-013-one-registration-per-format.md) — a language code computed by code from text the caller already holds, passed to the shared picture reading; without a code the request stays byte for byte as today — and a separate Verifier (Opus) read it in eight passes: a first table gave wrong codes to neighbour languages, so the rule became one table with present and absent markers, "no hint rather than a wrong hint" as the stated principle, and a corpus of texts in the supported languages, their neighbours and their mixes that the function must classify exactly. That guarantee is required for the corpus's languages and mixes; outside it the rule is best effort and a wrong hint found there adds a corpus text. This task builds it on its own, before the first slice of the contract's migration, so that the migration's reference results include it; the PDF route passes the code in the same change. Before the first edit a copy of the module's source is taken and its source-tree digest recorded here; the corpus is written by a different agent than the one who tunes the thresholds, and its digest is recorded here before tuning. Not started.
- 2026-11-23 · Orchestrator. Started: T-021 left the working tree unfrozen and SPEC-018 waits for T-021, so this task goes first. Step 1: the corpus under `tests/fixtures/language/` is written by an authoring agent (Opus) who will not tune the thresholds; its digest is recorded here before tuning.
- 2026-11-23 · Architect (Opus). The corpus author reported that natural Kazakh measured below SPEC-013's `kk` row, and that natural drafts had been withdrawn to keep the K band empty. Measured again with the author's definitions, on 8 new invented Kazakh texts (technical, instruction, official letter, minutes, contract, narrative and two loanword-heavy notes), the author's 3 withdrawn Kazakh drafts and the 6 corpus Kazakh texts.
  - Measurements:
    - K over `ә қ ғ ұ` was 1.5–4.8% in the loanword-heavy texts and 5.3–9.4% in the rest, so 3 of 4 loanword-heavy texts got no hint under the fixed 4.5%;
    - an invented Russian list of Kazakh staff names got `kk`, which is a wrong hint;
    - Kazakh typed with Russian look-alike letters got `ru` in all 8 texts tried.
  - Ruling, in [DEC-022](../../docs/decisions/DEC-022-kazakh-hint-decided-by-the-russian-share.md):
    - K counts `ә қ ғ ұ і`, at least 4.0% with 3 distinct letters (measured 6.7–14.4% in Kazakh);
    - a fixed share R of Russian function words, at most 5.0%, decides mixes (measured 0 in all 17 Kazakh texts and 10.6–23.8% in Russian);
    - the `ru` row gains Kazakh function words as look-alike typing writes them, as absent words.
  - SPEC-013's language hint and AC-8 are amended, with the changed lines named in its "Open questions", and the status is set to `draft` for a reading of those lines.
  - On the current corpus the proposed table gives every text its stated result. The author's withdrawn Kazakh drafts get `kk` and the Uzbek drafts get no hint.
  - For the corpus author, before the digest:
    - restore the withdrawn natural texts: Kazakh as positives, Uzbek as neighbours;
    - add the Kazakh kinds SPEC-013 now lists, including a text made mostly of loanwords, an official letter and minutes;
    - add a Russian list of Kazakh names with Russian titles (no hint) and a Kazakh text typed with look-alike letters (no hint);
    - remove `ru-09-short-list.txt`; the 200-letter floor is tested on a cut;
    - record K (five letters) and R in the manifest, and replace the band checks with the mix bands;
    - state the separating property for Bulgarian, Kyrgyz and Mongolian, and mark unchecked alphabets.

  No code and no corpus file was changed. Next: a Verifier reads the changed lines of SPEC-013.
- 2026-11-23 · Architect (Opus). Answered the Verifier's Findings 44–48 on SPEC-013's language hint before the corpus digest, using an exact-count model of the amended rule.
  - Ran it on 74 texts: the current 54-text corpus, the Architect's 10 drafts, the 2 reported drafts and the Verifier's 8 probes. Every corpus text gets its stated result. The 2 probes that differ from the Verifier's ideal are the two stated known limits, unchanged:
    - a Russian travel note dense with Kazakh place names loses `ru`;
    - a Russian route table of Kazakh place names gets `kk`.
  - **44 closed.** `і` is required among the `kk` row's three letters; it occurs 17–48 times in each of 19 Kazakh texts. The Uyghur probe (455 letters, K 11.4%, R 0) gets no hint, where it got `kk` before.
  - **45 closed.** `ушiн кейiн дейiн`, written with Latin `i`, join the `ru` row's absent words. Look-alike typing of all 19 Kazakh texts measures 1.25–10% absent words with either `i`, and every one gets no hint. The 474-letter probe went from `ru` (0 absent words) to no hint (2.78%).
  - **46.** The mix wording is corrected in SPEC-013 and DEC-022. Over 16 mix kinds, half Russian prose gets no hint, and half a Russian list of names can get `kk`.
  - **47.** Step 1 now states NFC, `str.lower()`, letters by `str.isalpha()` and words as runs of letters; step 3 states exact comparison on counts. Every distinct count is fixed. The manifest stores whole counts and the test compares them exactly. `ее` joins the `kk` word list.
  - **48.** Alphabets are compared with CLDR's main plus auxiliary sets for the letters a text may use, and the main set for the separating letters. The figure is now 8.6–19%.
  - DEC-022 is corrected in place, with a dated note, since it is not committed. SPEC-013 is set to `draft`, with its changed lines named.
  - For the corpus author, before the digest:
    - add a Cyrillic Uyghur text with no `җ`, expected no hint, with its separating property: none of `і ұ`, and letters outside Russian's alphabet at 0.5% or more;
    - add a second look-alike Kazakh text typed with Latin `i` for `і`, expected no hint, holding at least 1.0% of the `ru` row's absent words; keep `kk-ru-lookalike-01-chat.txt` as the `и` one;
    - switch the measuring script to NFC, `str.lower()` and `str.isalpha()` letter runs for words (not the regex), and add `ее` to the R list and the three Latin-`i` words to the `ru` absent-word list;
    - store whole counts in the manifest: letters, dominant-script letters, each of `ә қ ғ ұ і`, `ы э`, the `ru` excluded letters, the `kk` absent letters, words, the R words and the `ru` absent words; keep the shares only for reading;
    - check each neighbour text against CLDR main plus auxiliary exemplar sets, and take the distinguishing letters and separating properties from the main set. Words such as `концертте` (ky-01) and `концертда` (uz-02) may go back; the Kazakh-in-Latin text stays unchecked;
    - write 8.6% rather than 9% wherever the manifest quotes Kazakh's excluded-letter range.

  No code and no corpus file was changed. Next: a Verifier reads the changed lines of SPEC-013.
- 2026-11-23 · Architect (Opus). Finding 49 is fixed in place: SPEC-013 line 154 and the same sentence in DEC-022 now say what was measured. With the dense Russian numbers text, ordinary Kazakh gets `kk` at 15% Russian and none from 20%; loanword-heavy Kazakh gets none from 15%. The finding was removed with a dated line, and SPEC-013 stays `ready`.
- 2026-11-23 · Orchestrator. Corpus fixed before tuning: `tests/fixtures/language/`, 56 texts and `manifest.json`, written by an authoring agent (Opus) who does not tune; adjusted twice to the amended language section (natural Kazakh texts kept whatever they measure; Uyghur and Latin-`i` look-alike texts added; alphabets compared with CLDR 49.0.0 main plus auxiliary, Kazakh Latin and Uyghur Cyrillic unchecked for want of a locale). Corpus digest (`shasum -a 256 *` in the folder, `LC_ALL=C` sort, hashed): `8deb8b3285ab071f20770d6637aec7cbd1a4160b883d88d4323aa49a0ceca722`. Mixed-script words checked by code point. No native reader has checked the Kazakh, Uyghur or Turkic texts. Reference copy of the module's `src/` before the first edit, kept outside the repository: 43 files, source-tree digest `290a1f63b32fa7b32706c74b76b55a6a7c7b0fe21698f747a7917d20b46e6356`. The working tree is held for T-021's live acceptance, so the build happens in a copy outside the repository and is applied as a patch afterwards.
- 2026-11-23 · Architect (Opus). Ruled on the Implementer's four choices; the build read is outside the repository.
  - (1) Accepted: `invalid_language` is a per-page refusal. It reaches the host only in trace lines, where `reason` is checked for form, so the host's closed reason set does not change. `invalid_model_config` stays the startup refusal.
  - (2) Accepted: the instance default applies on the PDF route too.
  - Both readings are written in place in SPEC-013, which stays `ready`.
  - (3) Accepted, no spec text: the reader is called with `language=` only when a code is sent. It goes on the Implementer's `Deviations:` line.
  - (4) Required: `visual_language` is passed to `ModelRoles` as its own keyword on both return paths of `from_env`, not through the speech settings dict.
- 2026-11-23 · Implementer. Built AC-8's code in a copy of the module outside the repository; the patch is `t022.patch`.
  - `src/memory_os/language.py`: `language_hint(text)` over one table (rows `ru`, `kk`, `en`), NFC, `str.lower()`, letters by `str.isalpha()`, words as letter runs, exact comparisons on whole counts through `Fraction`. `measure` gives the counts the manifest stores; `decide` reads them.
  - `model_roles.py`: `read(..., *, language=None)` appends the one fixed sentence when a code is given and is otherwise byte for byte as before; a code outside the list is refused as `invalid_language` before any request. `MEMORY_OS_VISUAL_LANGUAGE` is checked against the list at start (`invalid_model_config`) and is the default when the source gives no hint.
  - `converters/pdf_text.py`: the hint is computed from the eligible native text read so far, the current page included, and passed only when there is one, so a reader that takes three arguments still works. `PAGE_MODEL_STARTED` carries `language=` only then. `tests/fixtures/trace_samples/pdf.txt` is the sample line; `tests/test_pdf_routes.py::fixture_pdf` takes an optional ToUnicode map so a fictional PDF can hold Russian native text.
  - Tests: `tests/test_language.py` (61: corpus digest, exact recount of every text, every stated result, the 199-letter cut, exact-count edge, odd inputs) and `tests/test_language_route.py` (7: route, log, trace keys against the sample, unhinted request text pinned to the reference digests, the appended sentence, refusal, the instance default).
  - Corpus result with the starting values of the table, no tuning needed: 56 of 56 texts equal to their manifest result, every stored count equal to the recount, the 199-letter cut gets no hint. Corpus digest recomputed: `8deb8b3285ab071f20770d6637aec7cbd1a4160b883d88d4323aa49a0ceca722`.
  - Suite in the copy: 620 passed, 3 failed (`tests/test_speech_golden_notes.py`, which reads host files by a repository-relative path that does not exist outside the repository); the reference source gives the same 3 failures, with 552 passed.
  - Deviations: none in the table's values (starting values kept; the corpus passed without tuning). The reader is called with `language=` only when a code exists (Architect's ruling 3); `from_env` validates `MEMORY_OS_VISUAL_LANGUAGE` and passes `visual_language=` as its own keyword on both return paths, the `speech` dict holding only the three speech settings (ruling 4).
  - Not done here: the live model runs of AC-8 and the independent Verifier's run.
- 2026-11-23 · Verifier. Ran AC-8 through the watched folder with the real page role (`gpt-6.1-terra`) at a counting loopback proxy, the built code against the reference copy on the same fixtures. Built `scenarios/counting_proxy.py` to the specification's Tooling text, `scenarios/t022_fixtures.py` and `scenarios/check_t022_language.py`, and the scenario record. Verdict: not accepted, one blocking defect (D1: the host drops the `PAGE_MODEL_STARTED` line that carries `language`). All request conditions, the corpus, the `xx` refusal and byte identity passed. AC-8 stays unticked. After the host's code keys gain `language` and a host test relays `trace_samples/pdf.txt`, the trace check is a rerun of the recorded scenario on the hinted cases (no new model runs are needed for the request conditions, which are unchanged by a host-only edit). MAP.md not changed: `gm.py check` has 0 errors and the file is at its 120-line limit.
- 2026-11-23 · Implementer (host), defect D1 of the live acceptance (SPEC-013 "Logs": `language` is added to the host's code keys). `language` is added to the `codes` set of `decodePipelineTrace` in `apps/server/src/PipelineProcess.ts`; its values (`ru`, `kk`, `en` and the like) fit the code pattern. The sample relay tests in `Pipeline.test.ts` now read `tests/fixtures/trace_samples/pdf.txt` as well as the speech sample: each line must be relayed with all its keys and values, and dropped whole with one unknown key added. Without the key the relay test fails on the `PAGE_MODEL_STARTED … language=ru` line. Other keys are still refused.
  Deviations: none.
- 2026-11-23 · Architect (Opus). Ruled on the acceptance's finding F1: AC-8 could not fail when the hint did nothing, because visible Russian text alone makes the model answer in Russian. AC-8 now also requires a page whose Russian native text is eligible but invisible in the picture (set in white): the reference answers in Russian at most 1 of 5, the built code at least 4 of 5 and never in another language. If the reference answers in Russian 2 or more times, the criterion is pending, not passed. SPEC-013 is set to `draft` for a reading of lines 5, 373, 383–387 and 393. The acceptance's existing `ru_white` case covers it once it is run 5 times on each side; the earlier 4 and 3 runs are too few.
- 2026-11-23 · Architect (Opus). Finding 50 is fixed in place in SPEC-013, which stays `ready`: on the hidden-text page, the reference copy must give at least 4 descriptions that are not empty or refused, at most one of them in Russian, or the criterion is pending.
- 2026-11-23 · Verifier. Rerun after the host fix and the amended AC-8: all conditions held (see Evidence); AC-8 ticked. The task's other work is the Orchestrator's to close.
- 2026-11-23 · Orchestrator. Closed: AC-8 accepted live by a Verifier (Sonnet) after the host fix D1; its figures checked by a separate read-only agent (Sonnet): 10 of 10 claims confirmed, two with qualifiers (the reference's visible-Russian result is recorded in the first pass; the pre-rerun source digest is the first pass's end digest). Descriptions are not stored; language verdicts rest on the Verifier's recorded reading.
