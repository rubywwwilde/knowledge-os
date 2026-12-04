---
id: DEC-072
title: The document type is decided by its own small request over the source's rows, not inside synthesis
status: accepted
date: 2026-12-02
decided_by: architect
---

## Context

[DEC-071](DEC-071-code-decides-meeting-notes-from-a-grounded-claim-and-chat-comes-first.md) put the type and its meeting claim into the final and editorial synthesis answers, with no request added. Two acceptance passes of [SPEC-071](../specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) with real `gpt-6.1-terra` calls on invented data rejected it. Two runs of the 34 gold files passed. The probe missed 5 of 54 meeting enrichments, and the invented recorded call was never typed `meeting_notes` in eight enrichments. A bench replayed the pipeline's own requests (SPEC-071, "Revision 2"). It found the cause in what the synthesis request shows the model, not in the definitions:
- The final request does not hold the document. It holds discovery's restructured view of it: fragment titles, summaries, claims and only the quotes discovery chose.
- The line that names the meeting or call is often not among those quotes. The title line of `n2-latin` and `inj-b` was never a quote in 28 captured descriptions. "Thanks for taking the call" was never a quote in 16 captured descriptions of the call.
- Without that line, the model must infer the meeting from paraphrase. It may propose `meeting_notes` and find no quote to cite (`meeting_unsupported`), or not propose it at all.
- For `sozvon-qadam`, the outcome followed the presentation exactly. It was a meeting in 10 of 10 descriptions whose quotes held its opening line, and in 0 of 2 whose quotes did not.

Changing the definitions cannot fix what the request does not show.

The criteria, from T-087's goal and DEC-071's constraints that still hold:
- every meeting record is `meeting_notes` in every enrichment, and nothing else is;
- chats stay `chat`;
- the model proposes and a grounded rule decides, with no word lists and nothing per file or language;
- the note format stays as it is;
- the decision is visible in the log;
- time matters more than the cost of calls (owner's standing rule), but the added calls and seconds are stated.

## Options

- **A. Keep the type in synthesis and tune the definitions (builds 1 and 2).** It adds no request. It was measured on the stand: 6 of 7 and 49 of 54. On the bench's own captures it missed 4 of 64 text meeting descriptions and 11 of 16 call descriptions. Replaying the same captured call requests 80 times each, build 1's definitions gave `meeting_notes` 38 times and build 2's 29 times. Neither is reliable, because the input varies with discovery. Not taken.
- **B. A dedicated type request over the source's own rows, claim first (taken).** The request carries the eligible source text as numbered rows from its start, with the definitions, and asks for `meeting_record` (row IDs) first and `doc_type` second. Code decides by DEC-071's table, with the offered row IDs as the valid evidence. Its input is the same in every enrichment of the same content, so nothing upstream can change what it sees.
  - Bench, for the request as specified: meetings 0 of 400 enrichments missed (95% upper bound 0.75%), the invented call 50 of 50 among them. False meetings 0 of 860 (upper bound 0.35%). 35 of the 36 gold files had one exact type in every sample, and the 17 other non-meetings had the types SPEC-071's open question 4 expects. The voice message was `note` 46 times and `report` 4 times. Four earlier variants (build 1's definitions, the uncapped claim, other row punctuation, the speech dispatcher's text added) gave the same meeting decisions.
  - Cost: one more request per description, about 870 input tokens at the median (2,444 at most on the gold set) and about 46 output tokens. It took 2.3 s at the median, 4.1 s at the 90th percentile and 24 s at most.
- **C. Several samples with a vote, or a second request when the first is unclear.** On the synthesis path a vote of three could not mend a presentation that hides the meeting line: the same captured request gave the call `meeting_notes` in 0 of 5 replays for some captures. Over B's samples a vote changes nothing, since no file's samples disagreed. It would double or triple B's cost for no measured gain. Not taken. It stays the next step if acceptance of B shows a miss.
- **D. Stability by content: re-enrichment of the same content ID under the same rule version keeps the earlier decision.** The store (`door.sqlite3`) keeps the current note and `previous_note` per item, not a decision with its rule version. Adding one needs a schema migration. It also makes a wrong first decision permanent, and it hides drift that `again` is meant to show. It gives stability, not correctness: a meeting missed once (7% of meeting enrichments on the stand) stays missed. Not taken. B's input is fixed per content, which gives the stability this option was meant for.
- **E. One repair request when `meeting_notes` comes with no valid ID.** On the synthesis path the claim was empty because the quotes lacked the line, and a repair over the same quotes would cite the same nothing. In B this never happened in 5,000 bench answers. Not taken. The rule's `meeting_unsupported` row stays as the guard.
- **F. The source opening added to the final synthesis request.** It adds no request, but it grows and changes the largest request of every description. The type would still be one field among many in an answer about chapters and outcomes. Not benched; B already separates the concern at a small cost.

## Decision

Option B, as SPEC-071 "Revision 2" states it.
- The definitions are build 2's text (`DOC_TYPE_RULE`), unchanged. On the bench build 1's and build 2's definitions both gave 0 misses and 0 false meetings in the dedicated request. Build 2's were written to remove the known overlaps of `note` and `meeting_notes`, and they hold out a material shown at a meeting.
- The claim sentence asks for at most three rows. With "lists the IDs" alone, a long record such as `sozvon-sanzhar` filled the 8-item limit and wrote a malformed last ID in 10 of 50 answers. With the cap of three no ID was dropped in 1,360 answers.
- For speech the type request goes without the speech dispatcher's added text. That text is about tasks and identity, not about what the document is. With it, the voice message was `report` in 16 of 50 answers instead of 4 of 50. The request's own sentence says that the rows are a transcript.
- The final and editorial synthesis requests return to their `fbc04d2` text and schema. Their `doc_type` is used only if the type request fails.

**What this replaces in DEC-071.** These parts are replaced:
- the constraint "it adds no request";
- the place of the claim: "The final and editorial answers carry `meeting_record`, a list of evidence IDs for 'this document records one held meeting or call'";
- the evidence: "Code publishes `meeting_notes` exactly when at least one ID resolves to verified evidence" now means an offered row ID of the type request;
- option D, "a separate classification request … Not taken".

What stands: code decides by the table, chat first, `meeting_notes` with no valid evidence becomes `note`, identity rows are no condition, and the claim is not published.

## Consequences

- Each description on the fragments route and of speech sends one more request. It is about 870 input tokens and 46 output tokens. It adds a median of about 2.3 s to a description whose discovery and final requests alone took 40 s at the median on the bench. It is sent once, before the synthesis requests, from the same budget of calls and time. Sending it beside discovery would save those seconds, but it is not built: the shared call budget and trace are not made for concurrent calls.
- The type depends on the source's own opening rows, at most 16,000 characters. A document whose meeting record starts beyond that opening is judged from its opening. The type request names such a cut-off. The gold set never reaches it, so long inputs are not measured.
- The type no longer depends on discovery, so the type of a given content is stable across enrichments as far as the model's sampling is. 35 of 36 files gave one type in every sample. The voice message's exact type still varies between `note` and `report`, but it is never a meeting.
- The final and editorial requests are again those of `fbc04d2`, so SPEC-071's re-pinned digests of those requests return to their earlier values. The type request gets digests of its own.
- PDF reduction and the direct summary are still not covered. The same request could serve them later from their eligible text, because its input is the source and not the route's view of it.
- DEC-071's header is to gain `amended_by: DEC-072`, written by whoever may edit it.

## The owner's confirmation

On 2026-12-03 the owner answered both questions carried to him as open question 14 of SPEC-071. The product level recorded his answer in its own decision record of that date, "Enrich decides the document type by a small request of its own", which lives outside this repository.
- The bound was accepted as enough: no miss among 400 meeting enrichments, under 0.75% at 95% confidence, on the gold set with `gpt-6.1-terra`. The condition was that the stand acceptance of T-087's seven criteria passed with real calls, which it did on 2026-12-03.
- One extra request per description was accepted.

This decision is unchanged by that answer. When the type falls back to the synthesis answer was settled by the specification process (SPEC-071, open question 19), and the owner's word does not cover it.

## GLM 5.3, 2026-12-03

**Context.** On 2026-12-03 the measurement used `z-ai/glm-5.3` through OpenRouter, and the bars measured on Terra were rechecked on GLM 5.3. Checks are kept modest: each is estimated before it runs and capped in code.

**The recheck.** Option B as built made no meeting miss in 34 calls. It typed non-meetings `meeting_notes` 14 times in 69 calls: `n7-sklad` 7 of 7, `inj-c` 3 of 7, the term-sheet outline 3 of 7 and `c-dogovor` 1 of 7. Each was `meeting_grounded` with valid row IDs. The cited rows of the first three name no meeting or call. They are a dated topic heading and a line where someone arrived, counted or brought something. GLM reads them as a short in-person meeting record, as the sufficiency sentence of `meeting_notes` allows. The outline's row truly names the call where it was shown, so for it two sentences of the definition conflict. GLM reasons at length on the outline and lands either way. Code checked only that a cited ID was sent, so the claim and the type were one judgement cited twice. Terra took the narrow reading and GLM the wide one.

**The owner's requirement, the same day.** The product level passed it on. The owner's concern (translation): "isn't that hardcode … cases that don't fit the script, and we'll stumble on them". The requirement:
- no type decision in code: no word lists, regular expressions, language cues or per-format rules;
- the model gives structured evidence of the date or time, the participants and the gathering;
- code checks only that the cited rows exist and that the stated words appear in them literally;
- a failed check falls back, never to a meeting;
- the bar is 0 false and 0 missed meetings;
- a short second model call is preferred to more rules.

**Options weighed.** Each was measured on a bench of the type request alone, on GLM 5.3 through OpenRouter with one serving provider pinned (as an instance's models file may pin it), with invented data. The figures are in SPEC-071, "Revision 3".
- **G1. A stricter rule in code: the cited lines must state a gathering with a date or participants.** It would pass all 14 false meetings. Each cited a date and a named person, and the outline cites a call too. Telling a meeting from a visit in code needs words for meetings, which the owner rules out. Not taken.
- **G2. Lower reasoning alone** (`reasoning: {"effort": "low"}`; the pinned provider refuses to switch reasoning off). It is 4 to 5 times faster and about 9 times cheaper, but still gave 8 false meetings in 16 calls. Not enough alone. Taken as part of G6, for the type request only.
- **G3. Quote the words that name the meeting, checked literally.** Alone, with the built definitions, it gave 3 false meetings in 16. GLM quoted the dated headings as the name of a meeting, and they are literal. A literal check cannot judge meaning. Not enough alone.
- **G4. Rewrite the `meeting_notes` definition.** It now says what a meeting is, people speaking with one another. It also says what is not enough: a dated topic heading, or a deed done somewhere when nothing shows a conversation. Alone it gave 0 false meetings in 16. It names no word of any language. Taken.
- **G5. Structured evidence with every stated name literal, and a fallback on any failure.** It gave 0 of 93 false, but 3 of 36 missed. GLM writes Russian names alone in their dictionary form ("Кенжебаева" for "Кенжебаевой"). A strict check then fails real meetings. Asking it to keep word forms did not stop this. Taken with two changes: people are quoted as a passage around the names, and a failure is retried once.
- **G6. A second model call that judges the cited evidence.** Two forms were probed:
  - a judge of the quoted words alone called 12 of 102 true quotes not a meeting ("Встретились", "Присутствовали");
  - a repair call over the cited rows alone, picking word positions, repaired real slips, but it also accepted invented false claims: `n7-sklad` 2 of 3 and the outline 3 of 3.

  A judge that does not see the whole document is weaker than the type request itself, in both directions. Not taken. The second call that is taken is the existing SPEC-065 retry of the same request, with a hint to copy exactly. It sees the whole document again and is checked again.

**Decision.** G4 with G5 as changed, and G2 for the type request only:
- the `meeting_notes` definition of SPEC-071, Revision 3;
- a claim object of `gathering`, `people` and `date` pieces, each a row ID and a passage of that row;
- a check in code that only compares normalized strings (NFC, case folding, white space). The claim counts when every piece is found in its row and at least one is `gathering` or `people`;
  - *Added 2026-12-03, after round 3 of the code review of T-093 (SPEC-071, the dated line of that day):* normalization is now NFC, case folding, NFC again, then white space. A match may not cut a character: the piece may not begin with a combining mark (Unicode category M), and the row's character just after the match may not be one. Both read Unicode properties only, never a word of any language.
- a failed check is a rejection, `meeting_evidence`, retried once with a hint; a second failure falls back to the synthesis answer with no evidence, so it is never `meeting_notes`;
- the type request's own request keys in the models file (`type_request`), set to low reasoning for GLM 5.3.

DEC-071's table is unchanged: chat first, verified evidence gives `meeting_notes`, `meeting_notes` without it becomes `note`.

**Measured.** The final check covered all 43 gold and stress inputs, 3 calls each, at low reasoning:
- 0 of 93 non-meeting calls were `meeting_notes`;
- 0 of 36 meeting calls were missed, among them the recorded call, minutes with no meeting word, minutes with no date, and an English stand-up;
- 30 of 30 chat calls were `chat`;
- 1 retry was needed, and it passed;
- latency was 1.5 s at the median and 4.5 s at most;
- the final check cost $0.025, and the whole bench $0.328.

At GLM's default reasoning the same request typed the term-sheet outline `meeting_notes` once in 2 calls. That is why the low setting belongs to the type request.

**Consequences.**
- **No code reads a document for meaning.** Its guarantee is narrow and exact: a meeting is published only with evidence the model copied from rows that were sent, and code found it there. Whether that evidence shows a meeting is the model's judgement, under the definition. The term-sheet outline shows the limit: its row names a real call, and only the model's reading keeps the outline out.
- **One more call** happens when the evidence fails. That was 1 in 129 on the final check.
- **The models file gains `[jobs.NAME.type_request]`.** Discovery and synthesis keep their own setting. Whether they too should run at low reasoning is not measured (SPEC-071, open question 21).
- **A change of model, provider or reasoning setting** needs the bench again before work relies on it (SPEC-071, open question 22).
- **This section amends the decision above in its claim, its evidence check and its definitions.** The dedicated request over the source's rows stands.

### Revised the same day: Terra through OpenRouter, and the reasoning setting deferred

After the Verifier's reading of SPEC-071 Revision 3, the type request was measured on `openai/gpt-6.1-terra` through OpenRouter with no reasoning key. The models file of the measuring instance pinned one serving provider, with no fallbacks and `require_parameters`; that is an example of an instance's models file, not part of this decision.

- **The rule above stays, as the model-agnostic rule:** the definition, the claim object, the literal check, the retry and the fallback.
  - On Terra at the model's default settings it held on 18 inputs, 2 calls each: the 4 former false-meeting files, 6 meetings (the recorded call, the minutes with no meeting word, the English stand-up, `n2-latin`, the two minutes with no date), 4 chats and 4 other non-meetings.
  - It gave 0 of 24 false meetings, 0 of 12 missed and 0 retries, at $0.048 in all. The median call took 4.9 s.
- **The type request's own request keys (`[jobs.NAME.type_request]`) are deferred.** They were part of the decision above only to give GLM low reasoning. Terra needs no reasoning key, and deferring them keeps `model_config.py`, `model_roles.py` and the models-file grammar out of this change. The graph working copy is changing those files.
  - They come back as a change of their own before the type request runs on a model that reasons at length by default (SPEC-071, open question 26).
  - Until then a reasoning model for the type request needs that change, or a measured setting for its whole job, before work relies on it.
- **The fallback is read as the owner's "generic type".** After two failed checks the type is the synthesis answer's own type with no evidence. A proposed meeting becomes `note`, and any other type stays as proposed. It is never `meeting_notes`.
- **Four held-out non-meetings test the owner's concern about cases outside the script.** The definition was not written against them: a call log, an invitation to a coming call with its attendees, a handover between two people, and a blank minutes template. They join SPEC-071's AC-5.

- 2026-12-04, Architect: wording made general under the repository's rule on what it holds (no one machine, no one's decisions about their own setup or money): the GLM section's context and the Terra section's opening now state what the measurement used; the pinned provider is an example of an instance's models file; the bench's cap is left out. The design and every measured figure are unchanged.
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
