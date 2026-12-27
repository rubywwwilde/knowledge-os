---
id: DEC-023
title: The header keeps five kinds of fact as literal-checked records shown in Contents
status: accepted
date: 2026-11-23
decided_by: Architect
---

## Context

The owner chose, in [OWNER.md Q-017](../archive/OWNER.md) (translated), "Four kinds of fact". After a Verifier showed that none of the items the measurement had labelled `event` was a dated event, he chose in [Q-018](../archive/OWNER.md) (translated) "Five kinds of fact". The header must keep, for text, speech and PDF alike:
- an event with its date;
- a quantity;
- the force of a requirement;
- a navigation target with its value;
- the document's identity: title, author, date or period, sides or parties.

The measurement of [T-020](../../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md) found that these facts survive today only when the model happens to write them into Brief or Contents prose. Printed credits are found but never shown, and PDF has no Brief. The same measurement found true but unstated trends written in the report's voice, so a new place for numbers must not invite derived statements. The specification is [SPEC-020](../specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md).

## Options

Criteria, from the owner's choices and the measurement's protocol:
1. The facts reach the Brief or Contents, the layer the frozen protocol scores.
2. Code can check that every shown value is in the source, so nothing derived is shown as a fact.
3. One mechanism serves text, speech and PDF, with no routing by genre and no per-format rule.
4. No model request is added, and no description changes its synthesis path.
5. Every earlier note stays readable as it is.

The options:

- **(a) Typed fact records, born in discovery, shown in Contents.**
  - Discovery returns per answer up to `min(16, 6 + floor(C / 1000))` facts, where C is the source characters of the window or split part. Each fact has a kind, a statement of at most 80 characters, exactly one quote of at most 160 characters, and the kind's values copied from the source. Code keeps a value only if it passes one literal rule against that quote, after collapsing the whitespace (line breaks included) in its generated strings. On text and speech every generated string is collapsed, as SPEC-008 says. On PDF only fact strings are, so SPEC-005's one-line metadata rule stands.
  - Synthesis picks the four content kinds by ID per chapter and cannot rewrite them. They are shown nested under their Contents row.
  - Identity is built by code, from the existing credits first, and shown as the first Contents rows.
  - PDF sections carry the same records.
  - Meets criteria 1–5. It costs a new text guide version, a new speech guide version (the host's speech reader changes), larger discovery answers, and a selection field in synthesis.
- **(b) Instructions only.** Tell discovery, synthesis and review to keep dates, amounts, modal words, targets and identity in prose. No wire change. Fails criterion 2: the measurement shows modal words lost exactly where prose was condensed, and nothing can check a paraphrase. Fails criterion 3 for PDF, which has no Brief.
- **(c) A separate `Facts` section after Contents.** Clear to read, but outside Brief and Contents, so the frozen protocol would not count it without changing the scoring. It also cuts facts off from the topic a reader navigates by. Fails criterion 1.
- **(d) Code extracts dates, numbers and modal verbs by pattern.** Checkable, but language- and format-specific. It cannot tell an event from a deadline or a target from a mention, and it is the per-format hard-coding the owner has ruled out. Fails criterion 3.

## Decision

Option (a). It is the only option that puts the facts where the reader and the protocol look, and lets code refuse a value the source does not state. Its sub-choices:

- **A value is a literal.** A value is accepted only when it occurs in one of the fact's matched quotes, with exact code points and case. It must not start or end inside a word, or inside a token joined by `.`, `/`, `:`, `@` or the like. A number value must not be cut at a digit separator, or lose a sign before it. The writer, every offline reader and the host apply the same rule against the recovered source. A resolved relative date, a converted unit, a sum, a trend, an inferred role or a period worked out from first and last entries can never be a value. The statement beside a value is the model's sentence, bound by the instruction and by acceptance, not by code.
- **Quotes are matched as claims are**, with the line-wrap-tolerant matcher, on every route.
- **Identity is built by code, not chosen.** Every native credit (title, authors, date) is shown, never capped or withheld. Facts fill only a role the credits did not find at all, compared under the credits' own key; a fact that disagrees with a credit is dropped. Period and parties come from facts. Identity rows open the Contents list. The catalog and credit records are unchanged, so nothing is said twice in different words.
- **A dated obligation is a requirement**, whose optional `date` is its own time limit as written. An event is an occurrence with a date. The document's own date and its period are identity.
- **The synthesis path does not move.** Every size that chooses the path is measured without fact entries. Offered facts have a budget of their own, 12,000 characters per request beside the records' 60,000, offered round-robin over fragments when it is short. A first design that used the room left under 60,000 starved M21, whose records alone came to about 59,900 characters.
- **Caps bind the writer, as [DEC-010](DEC-010-size-caps-bind-the-writer.md) sets.** The identity caps, the total fact cap and the length bounds are kept by the writer and measured at acceptance; no reader refuses a note over a count, so a cap can be tuned without a new version.
- **The total cap trims; it does not fail.** Each chapter's choice is bounded in the request schema, and an answer over that bound is an invalid shape, as today. The note's total of content facts is `min(48, 4 + floor(B / 500))`, where B is the bytes the description reads. A surplus is trimmed round-robin across Contents rows in Contents order. The speech row caps of [DEC-010](DEC-010-size-caps-bind-the-writer.md) fail the description instead; that rule is not followed here, because a surplus fact is a supplementary row, and losing a whole guide for it would cost the reader more than the trimmed fact.

## Consequences

- **Versions.**
  - Every note written by the shared `fragments` writer (text and the formats packaged like it) is `section_map_version: 4`.
  - New speech guides are `speech_guide_version: 3`.
  - New PDF notes keep `section_map_version: 1` and add `fact_version: 1`; a new offline PDF note reader checks them.
  - Earlier notes keep their bytes, and every reader reads them as before.
- **Other specifications.** The format specifications that name a v3 note need a version correction.
- **Requests.** Discovery answers and synthesis inputs grow, with the added discovery output bounded per answer. The first acceptance run measured about 1.44 s of discovery time per fact at the earlier record size (fit over 25 materials, base 1.09 × T-020); the lighter record is predicted at about 0.8 s. The number, kinds and conditions of requests do not change. A discovery call that still exceeds the 90-second limit is absorbed only by SPEC-017 as T-027 amends it; T-026 is built after T-027.
- **Outcomes.** A requirement is never an outcome by itself: outcome kinds and [DEC-012](DEC-012-spoken-instructions-are-not-tasks.md) are unchanged.
- **What the literal rule does not catch.** A value cut short at an ASCII space, or without its unit ("200" from "14 200", "15" from "15%"), still passes code. A person's reading of every fact row at acceptance catches it.
- **What a value cannot carry.** Facts the source does not state literally cannot be shown: a role inferred from who asks or answers, or a period or count worked out from entries. Questions that need them stay unmet by design.
- **What stays out.** Contract defined terms and procedure steps stay outside the fact kinds; adding a kind later means a new kind under the same record and a new version. A fact found only in a picture read by the page model is not a fact in this version.

## Amended 2026-11-24 (second acceptance run)

The second run on T-020's materials showed the decision's mechanism holding: 110 of 110 enriched notes passed their readers, and every value held under the literal rule. Three of its sub-choices did not hold. [SPEC-020](../specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md), "Changes after the second acceptance run", has the evidence.

- **One record shape for all kinds was the wrong wire.** The strict schema makes the model write all ten value fields on every fact, so a record averaged 292 characters. Discovery time follows output (1.46 s per fact against T-020; input size and machine load explain nothing). The answer now holds one list per kind, each record with only its kind's fields (166 characters for the same facts). Code reads the lists as identity, requirement, quantity, event, target, each in answer order, so stable IDs, aliases and offering keep one defined order.
  - Considered and not taken: a lower bound, which loses the facts the contract and report materials lack; a split predicted before the call, since output cannot be predicted from input; raising the 90 s call limit, which bounds every request kind. The limit is left to the owner if the rerun still times out.
- **"Requirements first" in one shared bound starved every later kind.** Requirement-like clauses filled the bound on contracts and API references, so amounts, events, targets and parties were lost. Identity now has its own limit of 6 records per answer outside the bound, enough for a title and five parties in one window. The bound is spent coverage first: one fact of each kind the window states, then the rest in the order requirement, quantity, event, target.
- **The kind definitions were too loose for a literal check to help.** The literal rule proves a value is in the source, not that it is the right kind of fact or in the document's own voice.
  - `force` is now modal or deontic wording, excluding imperative steps, notices, dialogue, table flags and present-tense descriptions.
  - Identity `date` is the whole document's date.
  - A role is never a header label, and a signer or minute-keeper is a party.
  - A statement in another voice names that voice.
  - Synthesis does not choose a value that another offered fact revises, judged by content and not by offering order, because a revision in another window cannot be seen in discovery. PDF has no fact selection, so there such a pair is still shown.
- **Identity gap-filling.** When facts alone disagree on a title or date, the first in source order now fills it, as for period and parties. Dropping all of them lost dates the source states.

Unchanged: the literal rule, identity built by code from credits first, the separate synthesis budget, caps binding the writer, the total cap, and every note form and version.

## Amended 2026-11-24 (third acceptance run)

The owner decided «Один узкий круг, потом принять»: one narrow round on regressions and clear defects, then acceptance with the remaining gaps recorded. The per-kind lists and the coverage-first order held: AC-3 was met, and the bound no longer starved events or quantities. Four instruction-level choices and one schema-and-validation limit are amended. The 320-character identity quote is that limit: the schema's and the validator's length bound for identity records. [SPEC-020](../specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md), "Changes after the third acceptance run", has the evidence.

- **Voice in records of conversation.** Excluding "a line of dialogue" and requiring a named voice dropped every requirement from M13's call script in 3 of 5 runs. A participant's statement of the document's business is now the document's own voice. Only a request, promise or intention voiced in conversation is excluded.
- **What a statement may add.** "Nothing beyond the quote" marked true statements as asserting, because they named a pronoun's referent or a section's subject. A statement may now add the referent, the rest of the quoted sentence and the headings above the quote, from the same fragment or section, and nothing else.
- **Roles and the identity quote.** A role is the assigned side, else the organisation or function, else an address. A party's name is never an address. An identity quote may run to 320 characters, because a contract's defining passage for a party can exceed 160: M12's Supplier needs 168.
- **Prose fidelity in chapter and overview prose.** Offering monthly quantities side by side led synthesis to rank them. One sentence is added to the intermediate, final and editorial instructions. It forbids an unstated ranking, comparison, trend, range or total; it asks that an assumption, condition, offer or proposal be stated as such, and that a claim be named with its person or source. The last two answer M14 f2 and M25 q5. This is a named exception to the rule that the Brief and overview instructions stay as they were.
- **A discovery call may take 120 s.** By the owner's decision «Да, 120 с»: six descriptions of the third run had a discovery call stopped at 90 s, and one of them was lost. Every other request keeps 90 s, and the per-description budget is unchanged. The earlier amendment of DEC-017 did not raise the limit, because it bounds every request kind; this one raises it for discovery alone.
- **A "Required" or "Optional" marker is not a force,** whether in a table or as a label line.

Left as known limits, by the owner's decision, each with its cause in SPEC-020's "Known limits for the owner's acceptance":
- M24's reading position and its q6 reading;
- M03's link titles;
- M15's table units and trend;
- M19's exercises, its Contents order (5 of 5) and its definitions;
- M18's action outcome and Brief emphasis;
- M10's credit-sourced message date and its address-only sides;
- M12 PDF's cap and notice period;
- M21's lookups;
- C3 q5;
- two uncertain fact rows (an ordinal as an amount; a validity condition as a force);
- any description still lost to a discovery timeout at 120 s.

