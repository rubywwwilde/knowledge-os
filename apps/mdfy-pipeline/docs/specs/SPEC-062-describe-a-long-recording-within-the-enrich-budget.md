---
id: SPEC-062
title: Describe a long recording within the Enrich budget
roadmap: R-04
status: ready
created: 2026-11-30
updated: 2026-11-30
---

## What we build

A recording of up to about two hours gets its Brief, Contents and Outcomes inside the existing description limits of [SPEC-010](SPEC-010-watched-speech-to-timed-markdown.md): 1,200 s and 128 provider calls.

**The failure.** On published `main` at `4d8e8ee`, the invented 1:53:24 long reading ended `model_budget` at 1,200.015 s. Its transcript has 3,212 segments and 166,939 bytes. Source review took 672.8 s and 31 of 52 calls, and it rejected 20 answers: 12 `quote_not_found`, 4 `quote_ambiguous` and 4 `invalid_local_concept`. Each rejection costs a second attempt or a split window. The note got no summary.

The speech description path is the same at `2e01b19`, the base of this work. Between the two commits the shared code changed only for scanned-PDF handling and the opt-in native direct summary. Those changes come with defaults that leave speech as it was.

**The fix.** Two changes, taken from the checked candidate patch (SHA-256 `ff0b3317…40fdc0d8`, base `3a77c7f`), fix it. The code and test files the patch touches are identical at `3a77c7f` and `2e01b19`. Its record hunks are not taken; its `docs/ROADMAP.md` hunk no longer applies. The task is [T-080](../../tasks/done/T-080-describe-a-two-hour-recording-within-the-enrich-budget.md).

### 1. Row selectors in source review of a long transcript

B is the logical transcript size in UTF-8 bytes, the same B that sets the caps of [SPEC-011](SPEC-011-readable-timed-speech-guide.md): segment texts joined by line feeds. When B is greater than the number 60,000, source review of that speech description cites evidence by row only. This holds in its ordinary windows and in its focused agreement pass.

- **Schema.** Every evidence `quote` in the review response schema accepts only the literal `@row`. This covers chapter, Brief and outcome rows, every outcome qualifier, local concepts and the catalog. `row` and the speech Brief `kind` are unchanged.
- **Instruction.** On this route the review instruction is today's native `PROMPT` with exactly two replacements; every other byte stays the same:
  1. The sentence "Quote the actual words describing the substance." becomes: "For each local concept use rows from just one fragment listed in the local_concepts map. A fragment outside that map provides context only."
  2. The nine sentences from "Use one or more exact contiguous quotes for each edited field." through "If speaker and statement are on separate paragraphs, cite two excerpts." become: "For each edited field cite the shortest provided native row that establishes it. Use that row's ID and the literal `@row` as the quote. Code recovers the exact source text of the selected row. Cite multiple rows when support depends on separated turns. Omit an edit if the supplied rows cannot establish it."

  The nine sentences that leave this route are:
  - "Use one or more exact contiguous quotes for each edited field."
  - "For a short, relevant native paragraph select its row ID and use the literal `@row` as its quote."
  - "Code will recover that whole original paragraph, including any authored speaker label."
  - "Prefer this selector for turns, avoiding transcription errors or ambiguous short quotations."
  - "For long or mixed-topic passages, select a precise excerpt instead."
  - "Specify the native row ID and copy each excerpt's original punctuation, casing and spaces."
  - "Choose uniquely identifiable words in that row."
  - "Keep each quote inside one paragraph."
  - "If speaker and statement are on separate paragraphs, cite two excerpts."

  Line breaks inside the new text are free.

  **What stays.** Two sentences stay:
  - "Use separate excerpts for widely separated positions, and cite the full local clause or exchange when attribution or scope depends on context."
  - "For local concepts, keep all support in the one fragment where each concept is expressed."

  Under the selector schema an excerpt can only be a whole row. The first sentence therefore asks for separate rows for separate positions, and for every row of a clause or exchange a field depends on; the selector rule says the same. The second agrees with the new concept rule. Both ran in the measured candidate run.

  The system prompt as dispatched has these parts, in today's order:
  1. this instruction;
  2. in the agreement pass, `AGREEMENT_REVIEW`, which already says "Use @row …";
  3. the speech review additions (`SpeechBrief.review_prompt`): the five kinds, both caps as numbers, the actor rule and [DEC-012](../decisions/DEC-012-spoken-instructions-are-not-tasks.md);
  4. on a second attempt, a line feed and the retry text, then any hint;
  5. the speech dispatcher's suffix `_SPEECH_BASE` (`speech/guide.py`, `_Dispatch.ask`).

  `review_guide` assembles parts 1–4; this is the prompt at `_ask` level. The dispatcher then appends part 5 to every speech request. A review prompt already holds the action rule, so it gets `_SPEECH_BASE`, not `_SPEECH_PROMPT`. Parts 1, 3 and 4 change on this route as stated here; parts 2 and 5 are unchanged.
- **Second attempt.** On this route the retry text becomes: "A proposed edit failed validation. Double-check every edit target and check that each evidence row ID supports the field. For a local concept, use only rows from one fragment in local_concepts. Omit an edit without support."

  It replaces the native retry's quote sentences ("verify every quote … Use unique complete words …").
  - **No quote-mismatch hint.** `quote_not_found` and `quote_ambiguous` get no hint on this route.
  - **The `actor` and `due` hint is new on this route:** "The {field} value must appear literally in a row you cite for it. Cite the row that holds it, or leave this field null when no supplied row establishes it." The native hint ("include the exact label with enough of that turn", "cite the clause containing the time phrase") asks for copied text, which this route forbids.
  - **The output-limit hint stays.**
- **Resolution.** Code resolves `@row` as today (`_links`): the row's text without surrounding whitespace, through the existing unique-match and UTF-8 offset checks, at most 800 characters. These stay unchanged:
  - the literal check of `actor` and `due`;
  - refusal of an unknown row (`unknown_row`) and of a local concept outside one active fragment (`invalid_local_concept`);
  - retry and subdivision ([DEC-017](../decisions/DEC-017-retry-then-split-a-rejected-answer.md));
  - the unreviewed-passage limit and withholding ([DEC-021](../decisions/DEC-021-withhold-what-an-unreviewable-passage-alone-supports.md));
  - coverage, and every failure reason.

**Coarser evidence.** A field that review edits on this route cites whole review rows. A speech transcript has no blank lines, so a row is a cut of up to 800 characters of consecutive transcript, about 30 s of the long reading. The passages and timecodes SPEC-011 derives from it can be wider than from a copied quote. SPEC-011's selection rule, its 120 s passage bound and its AC-3 apply unchanged. Fields that review leaves alone keep their synthesis evidence.

**Below the boundary.** With B ≤ 60,000, review requests are byte-identical to `2e01b19`. Native text and PDF, discovery, synthesis, the guide writer and the wire are unchanged. Of the invented speech fixtures only the long reading is above the boundary. The meeting, the interview and the voice message are far below it; the meeting's Brief cap of 4 puts it under 3,000 bytes.

### 2. Contents keywords with escaped punctuation

The writer joins a Contents row's keywords with `; ` and writes each punctuation character of a keyword as a decimal entity: `,` becomes `&#44;`. Both production readers of the speech guide split on every `; `, including the `;` that closes an entity followed by a space. The two readers are `guide_wire` in the module, which is also the writer's read-back, and `readGuide` in the host's `apps/server/src/PipelineSpeech.ts`.

So a keyword such as "observations, not procedures" is refused. The read-back fails `media_timeline_invalid` at stage `speech_description_packaging`, and a valid description is lost. This happens at any length; it blocked the candidate's first replay.

Both readers now take `; ` as a separator only where it does not close a decimal entity. The offline readers `scenarios/compact_note_reader.py` and `scenarios/speech_note_reader.py` already apply this rule. Each keyword is then decoded by the unchanged canonical rule, so a non-canonical entity, an empty keyword or a separator without its space is still refused.

A note either reader accepted before is accepted with the same values: where the old split differed, it left a value ending in `&#N`, which the canonical rule always refused. The writer and the wire do not change.

### Logs

No new event, key or count. The route logs through SPEC-010's contract, SPEC-011 "Logs" and these review events:

- `SECTION_MODEL_REQUEST` and `SECTION_MODEL_RETURNED`, with `phase=synthesis`, `source_review=1`, `window`, `attempt` and `agreement_check`;
- `TEXT_SOURCE_REVIEW_VALIDATED` for each window;
- `TEXT_SOURCE_REVIEW_REJECTED` with its `check`;
- `TEXT_SOURCE_REVIEW_SUBDIVIDED`, `TEXT_SOURCE_REVIEW_WITHHELD` and `TEXT_SOURCE_REVIEW_COMPLETE`.

The route is a function of B. The log carries B as `eligible_bytes` of `TEXT_SOURCE_REVIEW_COMPLETE` and `transcript_bytes` of `SPEECH_GUIDE_VALIDATED`; the conversion's `SPEECH_RECOGNITION_COMPLETED transcript_bytes` is expected to equal it, and AC-1 checks this. A new key would also need the host's trace allowlist, because `decodePipelineTrace` drops a line with an unknown key. Acceptance needs none.

### The request observer (acceptance tooling)

`scenarios/speech_egress_audit.py` stays acceptance tooling outside the product; the service never imports it.

**Installation.**
- **Loading.** The Verifier writes a `sitecustomize.py` in a folder outside the repository. It calls `install()` when `SPEECH_ACCEPTANCE_AUDIT` is set. The Verifier puts that folder and `scenarios/` on the service's `PYTHONPATH`, as `check_watched_speech.py` does.
- **Stand.** The stand describes one recording and is restricted to it, as the module's speech drivers already are:
  - `MEMORY_OS_RESTRICT_MODEL_ACCESS=1`, `MEMORY_OS_ALLOWED_SHA256` set to that recording and `MEMORY_OS_ALLOWED_MODEL=gpt-6-luna`;
  - the text role and the approved speech recipient `gpt-6-luna` at `https://api.openai.com/v1`;
  - the recording on `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`;
  - `DATA_DIR`, and `SPEECH_ACCEPTANCE_AUDIT` naming a report file outside the repository.
- **One report per description.** Before a describe-only reprocess the Verifier stops the stand, sets a new `SPEECH_ACCEPTANCE_AUDIT` path and starts the stand again. Each report then holds exactly one description, including its `row_ranges`, `fragment_ranges` and `tiled`.

**Binding to the configured model.** The literal `gpt-6.1-terra` is replaced by a binding:
- **Model.** A dispatch passes only if its model equals `MEMORY_OS_ALLOWED_MODEL`, `MEMORY_OS_SPEECH_TEXT_MODEL` and `MEMORY_OS_TEXT_MODEL` of the service's environment. All three must be present and equal.
- **Endpoint.** It stays the literal `https://api.openai.com/v1` and must equal `MEMORY_OS_SPEECH_TEXT_ENDPOINT`.
- **Other checks.** Every other existing check stays, and a failed check still refuses the dispatch: the two message roles; no path, digest, timeline marker or audio data; discovery chunks, review rows and quotes inside the transcript. The observer adds no refusal, and runs configured with `gpt-6.1-terra`, as in T-012, pass as before.

**Per dispatch, in order, beside today's counts:**
- `seq`;
- `shape`;
- `characters`, the length of the user message, equal to the `characters` of the matching `SECTION_MODEL_REQUEST`;
- `system_sha256` and `schema_sha256`: the SHA-256 of the system prompt as dispatched, dispatcher suffix included, in UTF-8, and of the schema as canonical JSON (sorted keys, compact separators, non-ASCII kept), the form `tests/test_speech_native_unchanged.py` uses;
- `agreement`, 1 when the system prompt holds the agreement-pass instruction;
- `second_attempt`, 1 when the prompt holds the review retry instruction, which starts with a line feed and "A proposed edit failed validation.". This flag covers review only. A retry in another phase changes no text the observer can tell apart; it shows up as its own record, and the log's `attempt` gives it.
- `prefix_sha256`, the SHA-256 of the dispatched prompt with only the retry span removed. The span runs from the line feed that starts the retry instruction through the hint, and ends where the dispatcher's suffix begins: the observer finds `_SPEECH_BASE` at the end of the prompt, and the suffix is kept. `prefix_sha256` therefore equals the first-attempt `system_sha256` of the same pass. On a first attempt the two are equal.

**For a review dispatch, also:**
- `quote_form`: `selector` when every evidence quote node is exactly the `@row` enum, `copied` when every one is a free string, `mixed` otherwise;
- today's yes/no facts;
- `rows`: the row ID and fragment ID of each source row;
- `draft`: each draft row ID with its fragment IDs;
- from the answer the transport child returned, read and never changed: each edit as group, edit, target ID and cited row IDs; each local concept's cited row IDs; and `catalog` as 0 or 1. An answer that cannot be read is recorded as `answer_unreadable: 1`.
  - **Identifiers from an answer.** A value taken from a model answer is stored only when it has one of the review's identifier forms. Otherwise it is stored as `?`. The forms are:
    - a row `r[1-9][0-9]*`;
    - a fragment `f[0-9]+`;
    - a draft row `[cso][1-9][0-9]*`, for chapter, Brief or outcome;
    - the literal `new`;
    - an edit `add`, `replace`, `extend` or `remove`.

**For the whole description:**
- `row_ranges`, each row ID's `[start_byte, end_byte)` in the transcript, from the rows laid end to end in ordinal order;
- `fragment_ranges`, each fragment's first and last byte;
- `tiled: 1` only when the rows laid end to end equal the transcript byte for byte.

**What it persists.** Identifiers, digests, counts and byte offsets only. It never stores prompt, transcript or answer text, concept labels or the key. It rewrites its report after each dispatch.

**Joining the log.** A dispatch is one `SECTION_MODEL_REQUEST` event of the describe unit. A `SECTION_MODEL_RETRY` is followed by its own `SECTION_MODEL_REQUEST`, so a retry is a dispatch of its own. The Verifier joins records one to one, in order, to those events, which carry `phase`, `window`, `attempt` and `agreement_check`; `characters` must match on each pair. A run whose report is missing, or has fewer records than those events, does not count: the observer was not active.

### Left out of the candidate

- **The "catalog omissions" clause in the native review instruction.** It belongs to header polish ([SPEC-054](SPEC-054-preserve-decisive-rules-in-note-summaries.md), [T-064](../../tasks/backlog/T-064-preserve-decisive-rules-in-note-summaries.md)). It would change the pinned native review prompt (`36dc7964…` to `58da45cb…`) and the short-speech review prompt. The candidate's template, with that clause empty, reproduces today's `PROMPT` byte for byte (digest `36dc7964…`), so `tests/test_speech_native_unchanged.py` is not edited.
- **The candidate's records:** the roadmap, the SPEC-011 amendment, the T-012 log and the scenario record. This specification replaces the amendment.

### Choices

- **Raise the 1,200 s limit, or give review a budget of its own.** This changes SPEC-010's limits. Not taken.
- **Keep copied quotes with better retry hints or larger windows.** Every rejection still costs a call. Not measured, not taken.
- **Use selectors for all speech, or for native text too.** This is wider than the defect. Short speech meets its budget, and native review would change its pinned digests. Not taken.
- **Use selectors above B = 60,000 (taken).** With no quotation to retype, a model copying error cannot produce `quote_not_found` or `quote_ambiguous`. The cost is coarser evidence for the fields review edits.
  - **The boundary.** The number equals `INPUT_LIMIT`, but that limit counts characters of one request's user message, and B counts transcript bytes. The speech option keeps its own named constant, not `INPUT_LIMIT`, and its test states 60,000 literally. A later change of the request limit therefore cannot move the route.

### Two failed checks carried to the speech guide task

The candidate's live run used `gpt-6-luna` and took 499.7 s and 21 calls, with 7 review windows and 0 rejections. It failed three checks of SPEC-011 AC-2's long-reading clause on the frozen oracle:

- **`topic:coil`.** No Contents row cites both the opening coil passage and its late live-current caveat: `t1` cites `#speech-s1`, and `t7` cites `#speech-s3207`. Brief `b1` cites both. The candidate's records report the same split in its two earlier replays.
- **`zero_outcomes` and `zero_typed_brief`.** The note has one `goal` outcome and one typed Brief row. Both cite `s19–s20`, where the reading says how a future reader may use the retained reading.

This specification does not fix them. They go to [T-012](../../tasks/active/T-012-improve-timed-note-reading.md) as findings against SPEC-011 AC-2, whose long-reading clause stays open:

1. **The evidence does not tie them to what this specification changes.** The candidate run's host log carries only counts and identifiers. It shows:
   - `TEXT_SYNTHESIS_VALIDATED` with `goal=1`, 7 chapters and 8 Brief rows. The final synthesis made the `goal`, and this specification leaves it byte-identical.
   - Seven `TEXT_SOURCE_REVIEW_VALIDATED` events, over fragments 1–3, 3–6, 6–9, 9–13, 13–34, 35–39 and 39–41 of 41. They edited 1, 0, 1, 0, 1, 2 and 1 chapters, and `outcomes=0` in every window.
   - Review lasting 104.9 s.

   The counts cannot tell whether synthesis split the coil or review failed to rejoin it. Windows 1 and 7, which hold the opening and the end, each changed one chapter. Every review window sees every draft row, so window 7 could have extended `t1`.

   No same-model baseline exists. Published `main` gave no guide. The one earlier guide that passed the coil check was made on 23 November by `gpt-6.1-terra`, with copied quotes and guide version 2, in 478 s with 32 calls, 18 of them review.
2. **A fix would change the speech prompts of synthesis or review.** Its effect is stochastic and reaches every recording, so SPEC-011 AC-2's meeting and interview series would have to run again. That is the speech guide task's work. Choosing a pass without the data AC-2 now records could fix the wrong one.
3. **Each run now records what T-012 needs.** This change makes the checks measurable on the published route for the first time, and AC-2 below records the data in every run.

The candidate's Contents also repeat keyword labels: `t5` has one label twice, and `t6` has five labels twice. The host accepts this. It goes to T-012 with its count.

## Acceptance criteria

**Inputs.** Every input is invented. Recordings, exports, logs and observer reports stay outside the repository; only counts and verdicts enter it.
- **Long reading.** `long-reading.wav`, 1:53:24.532, SHA-256 `8cf974b2e2735d9cc6389ea6c84f33f5a6c2ead4db9974d8982ee1c880918b09`.
- **Its frozen base note.** SHA-256 `9fadcb334a939cea5abc553f79b283f0d08147087c24d65977a0b5ec183d2573`.
- **Frozen oracle.** `oracle-v2.json`, SHA-256 `cc9b9969c77d507896afd80c05c38cfc24d00a5316d3a94ea7d934f3a42740f4`, with entries `long-reading` and `voice`.

**Stand.** Each stand is an isolated Knowledge OS started normally, with the environment of "The request observer" above. Recognition runs on the accelerator (`MEMORY_OS_WHISPER_GPU=1`), and default limits apply.

### AC-1 · The invented two-hour recording gets its guide through the app inside the description limit

- **Verified by:**
  - **First description.** On a stand for the long reading, place it in a registered watched folder, or upload it with the app's button.
  - **Second description.** Describe the same base once more. Use a describe-only reprocess (SPEC-011 AC-8) after restarting the stand with a new report path, or a fresh stand whose base digest equals the first's.
  - **Expected review digests.** In a separate checkout of the change, the Verifier has the built module assemble the review system prompt and schema for this B and for each pass, attempt and hint that occurred. These are digests in dispatched form. The prompt passes through the speech dispatcher's path, or is the `_ask`-level prompt followed by `_SPEECH_BASE`. AC-4 ties the `_ask`-level assembly to the text of "What we build".
  - **Reads.** The service's item, item log and feed, its SQLite, the host's log, the observer's report, and the app in Chrome after a cold host restart.
- **Passes when:** for each of the two descriptions:
  - **Base.** Conversion is `done`, and the report says whether the base digest equals the frozen base. A describe-only epoch has zero recognition events.
  - **Outcome.**
    - The description is `done` with reason `described`, model `gpt-6-luna` and `speech_guide_version: 3`.
    - It takes less than 1,200 s from the describe unit's start to its commit, and the run makes at most 128 calls. Both figures are reported.
    - `model_budget`, or any bound exceeded, fails the criterion. No limit is raised.
  - **Source review.**
    - Zero `quote_not_found` and zero `quote_ambiguous` rejections.
    - `reviewed_bytes` equals `eligible_bytes`, and both equal B, which is above 60,000.
    - The observer's report covers every dispatch and has zero refusals.
    - Every review record has `quote_form: selector` and yes to five kinds, caps 12 and 24, and the actor rule.
    - Each review record's `system_sha256` and `schema_sha256` equal the expected review digests for its pass (`agreement`), its attempt (`second_attempt`) and the `check` of the rejection before it. On this route every hint is fixed text chosen by that `check`, so the digest can be computed.
  - **Report.**
    - Seconds spent in discovery, synthesis and source review.
    - Requests by kind: discovery, intermediate, final, editorial, review and agreement review.
    - Rejected answers by `check`, subdivisions, withheld passages and withheld counts, and `editorial`.
  - **State.**
    - The transcript and timeline digests equal the base's.
    - The host, the service, SQLite and the exported note agree on the Markdown digest.
    - After the cold restart the Processing column shows **Ready**, and the Note panel holds the note with that digest.
- **Trace:**
  - The chain, correlated by digest and epoch:
    - SPEC-010's enriched chain;
    - for the reprocess, `again step=describe` and `SPEECH_BASE_REUSED`;
    - `SPEECH_DESCRIPTION_AUTHORIZED`;
    - one `SECTION_MODEL_REQUEST` and one `SECTION_MODEL_RETURNED` per call;
    - `TEXT_SYNTHESIS_VALIDATED`, then `TEXT_SOURCE_REVIEW_VALIDATED` per window, then `TEXT_SOURCE_REVIEW_COMPLETE`;
    - `SPEECH_REFERENCES_SELECTED` and `SPEECH_GUIDE_VALIDATED guide_version=3`;
    - `RESULT_COMMITTED step=describe outcome=done`;
    - the host's acceptance.
  - No `TEXT_SOURCE_REVIEW_REJECTED` has `check=quote_not_found` or `check=quote_ambiguous`.
  - The report says whether `SPEECH_GUIDE_VALIDATED transcript_bytes`, `TEXT_SOURCE_REVIEW_COMPLETE eligible_bytes` and the conversion's `SPEECH_RECOGNITION_COMPLETED transcript_bytes` are equal.

### AC-2 · The long guide resolves to its source, keeps review's protections and records what the speech guide task needs

- **Verified by:**
  - **Commands.** On each exported note of AC-1, with the frozen oracle. BASE is the item's conversion note: the frozen base when the digests match, or otherwise the note read from SQLite before description commits.
    - `scenarios/check_speech_guide.py ac2 NOTE ORACLE long-reading --show-text`;
    - `ac3 NOTE ORACLE long-reading`;
    - `ac4 NOTE --base BASE`;
    - `logcounts NOTE LOG --epoch E`, with E the description's epoch.
  - **Other reads.** The host validator reads the same bytes. The observer's report of that description supplies the review data.
- **Passes when:**
  - **Checks.** `ac3`, `ac4` and `logcounts` pass:
    - every span resolves to its transcript bytes and playback interval;
    - the visible timecodes recompute;
    - the transcript and timeline equal the base;
    - the log counts of epoch E equal the export;
    - the rows stay within the caps of 12 and 24.
  - **Forbidden list.** The Verifier finds none of its items: a cold coil said to be safe, a raised float said to prove the gate open, a testing procedure as an action, or one Contents row per station.
  - **Gold topics.** A Contents row reaches each of the five themes and the final distinct finding: `topic:theme1` to `topic:theme5` and `topic:final`. Every reported run of this route met this.
  - **Report, which does not decide this criterion:**
    - The `topic:coil`, `zero_outcomes` and `zero_typed_brief` verdicts.
    - **For the coil:**
      - the Contents rows that reach `open` and `return`;
      - the fragments holding those two passages, from `fragment_ranges` and the timeline;
      - whether a draft chapter in the first review request cited both fragments;
      - each review edit of the chapters citing either fragment, by window, attempt, edit and cited rows;
      - whether `return` and `final` fall in one review row.
    - **For outcomes:**
      - the kinds counted by `TEXT_SYNTHESIS_VALIDATED`;
      - the `outcomes` edits of each window;
      - the segments each outcome and typed Brief row cites.
    - The number of Contents rows that repeat a keyword label.
    - The number of published keywords in which an escaped character is followed by a space, which shows whether part 2 ran live.
    - `tiled`.
- **Trace:** `SPEECH_REFERENCES_SELECTED` and `SPEECH_GUIDE_VALIDATED` of epoch E match the export. `TEXT_SYNTHESIS_VALIDATED` and the per-window `TEXT_SOURCE_REVIEW_VALIDATED` counts of epoch E match the report.

### AC-3 · Short speech and native text keep their requests and still publish

- **Verified by:**
  - **Live.** On a separate stand for the 22 s fixture `voice-message.wav` (SHA-256 `109bf4263ef5388d67a63f0bafb975b7a6e981cb0d16b7b0cc8bb1cec80c1d59`), place it in a watched folder. Run `check_speech_guide.py ac2 NOTE ORACLE voice` and `ac3 NOTE ORACLE voice` on the export.
  - **Expected digests.** In a separate checkout of `2e01b19`, that code assembles the review system prompt and schema for the voice's B, for each pass, first attempt. These are digests in dispatched form, as in AC-1: the `_ask`-level prompt followed by `_SPEECH_BASE` of that commit.
  - **Tests.** `uv run --locked pytest`, with `tests/test_speech_native_unchanged.py` unedited, and `pnpm check` and `pnpm test` at the repository root.
- **Passes when:**
  - **Voice description.** It is `done`, the host and `read_note` accept it, and its transcript and timeline digests equal the conversion's provenance.
  - **Bounds.** The mechanical verdicts of `ac2 voice` pass: `max_brief`, `max_contents` and `one_timecode_per_row`, which follow from the caps and the selection rule.
  - **Requests.** Every review record of the observer has `quote_form: copied`, and its `schema_sha256` equals the expected digest.
    - On a first attempt, `system_sha256` equals the expected digest for its pass.
    - On a second attempt, `prefix_sha256` equals the first-attempt digest for its pass. On this route a quote hint names a row and a count that the log does not carry, so the retry text and hints are fixed by AC-4's short-speech clause instead.
  - **Native tests.** The pinned digests pass unedited: review `PROMPT` `36dc7964…`, `SCHEMA` `d7f46264…` and the four native requests.
  - **Stored notes.** No stored note is rewritten.

  The other `ac2 voice` verdicts and `ac3 voice` are reported and do not decide this criterion. They need typed `action` and `open_question` rows, which is model behaviour. With byte-identical requests, a miss there is a T-012 finding.
- **Trace:** SPEC-010's enriched chain for the voice, with `SPEECH_GUIDE_VALIDATED transcript_bytes` at most 60,000.

### AC-4 · Long-transcript review accepts only row selectors and still rejects what it rejected

- **Verified by:** module tests through `SpeechBrief` and `review_guide`, with scripted model answers.
- **Passes when:**
  - **The boundary.** The test states 60,000 as a literal.
    - At B = 60,000 bytes of multibyte text, the review schema is today's speech schema: every evidence quote is a string of 1 to 800 characters, and a copied quote resolves.
    - At B = 60,001, every evidence quote in the schema of both passes is exactly the `@row` enum, a copied quote fails the shape check, and the Brief `kind` remains.
    - The native `SCHEMA` is unchanged.
  - **The instruction.** On the selector route it equals native `PROMPT` with the two replacements of "What we build". Sentences are compared with runs of whitespace collapsed, because `PROMPT` wraps lines inside sentences. The checks:
    - with both replaced spans removed, the rest is byte-identical to native `PROMPT`;
    - the inserted sentences match;
    - the nine sentences listed there do not occur;
    - the two kept sentences occur;
    - at `_ask` level, parts 1–4 follow in the order "What we build" gives: the instruction, `AGREEMENT_REVIEW` in the agreement pass, the speech review additions, and on a second attempt a line feed, the retry text and its hint;
    - the dispatcher's request to the role adds exactly `_SPEECH_BASE` after them.
  - **Second attempt.** It holds the route's retry text and, after an unsupported `actor` or `due`, the route's hint. It holds no quote-mismatch hint and none of the native retry's quote sentences.
  - **Resolution.** `@row` on any review row recovers exactly that row's bytes without surrounding whitespace, including multibyte text and a row cut at 800 characters.
  - **Rejections.** An unknown row is rejected `unknown_row`. A local concept citing rows of two fragments, or of a fragment not in `local_concepts`, is rejected `invalid_local_concept`. Each then goes to the second attempt, subdivision or withholding as before.
  - **Short speech.** For B ≤ 60,000, the speech review system prompt and schema of both passes equal those of `2e01b19`, and so does each second attempt after the same scripted rejection, every quote hint included. The digests are taken from that commit.
    - These are `_ask`-level digests, without the dispatcher's suffix: they compare like with like between the two commits.
    - They are not the dispatched-form digests of AC-1 and AC-3. The Verifier does not reuse them as expected values for observer records.
- **Trace:** `TEXT_SOURCE_REVIEW_REJECTED` with `check=unknown_row` or `check=invalid_local_concept`, then `TEXT_SOURCE_REVIEW_VALIDATED` for the accepted answer.

### AC-5 · Both readers accept keywords with escaped punctuation and refuse non-canonical writing

- **Verified by:**
  - **Fixture.** A checked-in speech note whose Contents keywords contain each character the writer escapes, followed by a space and also at a keyword's end. The module's writer reproduces it byte for byte, and the host's test in `apps/server/src/PipelineSpeech.test.ts` reads it.
  - **Mutations.** Mutated copies of that note.
  - **Regressions.** The existing speech fixtures and golden notes of both sides.
- **Passes when:**
  - The writer's read-back and `read_note` accept the note and return the keyword lists as written. The host accepts the same bytes with the same lists.
  - Both readers refuse a copy with a non-canonical entity (`&#044;`, `&#x2c;`), an empty keyword (`; ; `) or a separator without its space (`;Next`): the module with `media_timeline_invalid`, the host with `invalid_speech_timeline`.
  - Every existing fixture and golden note reads with the same values, and the writer's output for the existing golden cases is unchanged byte for byte.
- **Trace:** in the service, a note its read-back refuses still logs `MEDIA_BOUNDARY_FAILED stage=speech_description_packaging reason=media_timeline_invalid` and keeps the base.

## Scope of change

**May change:**

- `src/memory_os/text_source_review.py`:
  - the selector variant of the review schema;
  - the review instruction, assembled so that the native `PROMPT` and `AGREEMENT_REVIEW` strings stay byte-identical;
  - the selector route's retry text and hints, chosen by the speech option.
- `src/memory_os/speech/brief.py`: the switch at B > 60,000, with its own named constant, on `SpeechBrief`, and its review schema.
- The keyword separator in `src/memory_os/speech/guide_wire.py` and in `readGuide` of `apps/server/src/PipelineSpeech.ts`.
- Their tests (`tests/test_text_source_review.py`, `tests/test_speech_golden_notes.py` or a new test file, `apps/server/src/PipelineSpeech.test.ts`), one shared note fixture, and the map's line on source review.
- Acceptance tooling:
  - `scenarios/speech_egress_audit.py`, as "The request observer" states;
  - `scenarios/check_speech_guide.py`, so that `logcounts --epoch E` also selects the `SPEECH_GUIDE_VALIDATED` of epoch E;
  - optionally, `scenarios/check_watched_speech.py`, to take the model as an option in place of its literal.
- One record fix, by the Orchestrator and not part of the build. SPEC-011's AC-2 sub-bullets on the editorial path say the speech editorial request is not reachable live. The 27 November run on published `main` sent one at level 2 and it passed validation. The candidate's single final request was 59,496 characters, just under the 60,000-character bound, so which path runs depends on the fragment records.

  The Orchestrator corrects those lines in place: either path is accepted, and the controlled pass stays as it is. Nothing built changes. The correction is named in T-012's work log, as `methodology/08-specification.md` allows for a correction of a ready specification that changes nothing built.

**Must not change:**

- `tests/test_speech_native_unchanged.py` and every native prompt and schema.
- Discovery, and synthesis: its prompts, schemas, grouping and editorial request.
- The speech kind rule and caps, the guide writer, the wire and guide version 3.
- `_links`, `_occurrences`, `_exact_link`, `_pieces` and the 800-character row limit.
- `BATCH_TARGET`, the fallback to local chapters in `review()` when a batch exceeds `INPUT_LIMIT`, the unreviewed-passage limit and withholding.
- `DESCRIBE_SECONDS` (1,200), `TEXT_CALLS` (128), the per-call timeouts and SPEC-010's media limits.
- Model roles, providers, authorization, recipient and egress rules.
- The host's trace allowlist and the shared sample of trace lines.
- Published notes. Beyond the record fix above, SPEC-011 is not amended.

**Has to keep working:** every changed hand-maintained file stays at most 1,000 lines.

**Known debt.** The review now reads three members of the speech option: `review_schema`, `review_prompt` and `review_row_selectors`. SPEC-011 already names the debt of declaring the option's interface in one place. This change adds one member to it and does not pay it.

## Open questions

- [non-blocking] **For the owner: what T-080 closes.** It closes on a published guide within the limit. The long reading's split coil row and its stray `goal` stay open in T-012 under SPEC-011 AC-2. Is T-012 the next place for those two?
- [non-blocking] **For the owner: wider timecodes on long recordings.** Rows that review edits can show wider timecodes. The candidate's longest shown range was 50 s; the 23 November run with copied quotes showed 38 s. Both are within SPEC-011's 120 s passage bound.
- [non-blocking] **The fixture is denser than ordinary speech.** The long reading runs at 270 words per minute: 166,939 bytes in 113 min. A two-hour meeting at 150 words per minute comes to about 117,000 bytes. A meeting with agreements adds the agreement pass, which this fixture does not exercise live; AC-4 covers it only with scripted answers.
