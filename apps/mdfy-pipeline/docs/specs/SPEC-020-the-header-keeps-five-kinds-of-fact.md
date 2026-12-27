---
id: SPEC-020
title: The shared header keeps five kinds of fact - events, quantities, requirements, navigation targets and the document's identity
roadmap: R-04
status: ready
created: 2026-11-23
updated: 2026-11-24
---

## What we build

An enriched note of any content shows, in its Contents, the facts of five kinds the source states, wherever the description comes from: native text and the formats packaged like it, speech, and PDF.
- **Identity.** The document's identity comes first: its title, author, date or period, and its sides or parties.
- **The other four kinds.** Each sits under the Contents row of its topic:
  - an **event** with its date;
  - a **quantity**;
  - a **requirement** with its force;
  - a navigation **target** with its value.

Each shown value is a copy of the source that code checks against the passage it cites, so a reader sees "**requirement** The Client gives read-only access to the ledger · Force=shall · Date=by 1 March 2027" and can follow the link to the words. One mechanism serves every kind of content; nothing is routed by genre.

The owner's choices are [OWNER.md Q-017](../archive/OWNER.md) (translated) "Four kinds of fact" and [Q-018](../archive/OWNER.md) (translated) "Five kinds of fact". The design choice is [DEC-023](../decisions/DEC-023-literal-facts-under-contents.md); the task is [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md).

### What is there today (checked by reading the code on 2026-11-23)

- **Shared text and speech path.** Text and speech share four stages:
  - discovery, `text_fragments.build_fragments`, which gives per fragment `title`, `summary`, `credits`, `claims`, `concepts`, `mentions`, `time_cues`, `passages` and `signals`. Claims and credits are matched by the line-wrap-tolerant `section_evidence._find_quote`; signals and concepts by the exact `_exact_link`;
  - synthesis, `text_synthesis`, which builds chapters, overview, outcomes and the catalog. It adds an intermediate round when records exceed 60,000 characters, splits an intermediate line above 29,999 characters, and uses an editorial request from level 2 (`text_editorial.build_plan`), which refuses an unknown candidate ID;
  - source review, `text_source_review`, which applies add, replace, extend and remove, and withholds rows by [DEC-021](../decisions/DEC-021-withhold-what-an-unreviewable-passage-alone-supports.md);
  - the guide row builder, `text_guide._guide_rows`.

  Speech turns on its own Brief kinds and caps through `speech.brief.SpeechBrief` ([SPEC-011](SPEC-011-readable-timed-speech-guide.md)). A speech quote that crosses segments becomes one span per segment (`speech/guide.py`, `_SpeechEvidence.links`).
- **Outcomes and where facts end up.** Outcomes have five kinds with `modality` and `certainty` text. The instruction sends standing rules and manual instructions to the overview, so a requirement's force lives only in prose. `time_cues` keep explicit dates but no event. Nothing keeps a value with its unit, or a target with its value.
- **Credits.** Discovery's credits (title, author, date, with role checks) become `document_credits`, which keeps a title or date only when one distinct value was found. They are published as `credit` records in the text v3 index and as `document_credits` in PDF YAML. They are not shown in any visible row. Speech has no credits.
- **Readers.** Text v3 ([SPEC-009](SPEC-009-compact-source-linked-markdown.md)) and speech v2 (SPEC-011) are strict grammars. `scenarios/compact_note_reader.py`, `speech/guide_wire.py` and the host's `validateSpeechBody` (`apps/server/src/PipelineSpeech.ts`) refuse an unknown row, field or kind. The host checks only the identity keys of a text or PDF header; besides `PipelineSpeech.ts` and `PipelineResult.ts`, no host code reads a note version. No offline reader of PDF notes exists.
- **PDF.** PDF ([SPEC-005](SPEC-005-whole-book-section-map.md), [SPEC-006](SPEC-006-grounded-document-evidence.md)):
  - discovers sections (title, summary, keywords, credits, claims) and logs dropped evidence as `SECTION_EVIDENCE_REJECTED`, one event per record;
  - synthesizes only the catalog;
  - renders every section as a numbered Contents row under `section_map_version: 1`.
- **Other formats.** DOCX, PPTX and spreadsheets ([SPEC-015](SPEC-015-docx-to-source-linked-markdown.md), [SPEC-016](SPEC-016-read-pptx-slides-from-their-xml.md), [SPEC-019](SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md)) are to be described through the shared `fragments` writer under [SPEC-013](SPEC-013-one-registration-per-format.md). Their texts name the v3 note.
- **Host trace.** The host relays module trace keys only from its allowlist (`decodePipelineTrace` in `apps/server/src/PipelineProcess.ts`).

Not checked: the host's display of text and PDF notes beyond header checks.

### The five kinds

A fact is something the source itself states. Values have English labels and source text, at most 120 characters each; the statement is the model's sentence in the source language, at most 80 characters.

**Whose statement.** A fact is what the document states in its own voice. A statement made in another voice is a fact only with that voice named in its statement, as the source names it: a reader's comment, a quoted person, one side's estimate, offer or proposal ("A reader comment says the single fare rose to EUR 2.10"). Otherwise it is not given. In the record of a meeting, call, interview or correspondence, what a participant states as the document's business is the document's own voice: a clause read out, a rule stated, a decision recorded. The speaker is named only for one participant's own view, estimate, offer or proposal. (Changed 2026-11-24 after the third run, where M13's call script lost every requirement in 3 of 5 runs.)

**What a statement may say (changed 2026-11-24).** The statement says what its quote says. Beyond the quote it may add only what the same fragment or section states:
- the referent of a word in the quote: a pronoun or a short reference such as "she", "this", "the firm", "that case";
- the rest of the quoted sentence: its subject, object, condition or qualifier;
- what the headings above the quote name: a table's row and column headings (a unit only the column heading states, too), and the heading of the section that holds the quote.

It adds no other claim, no voice the source does not give, and nothing worked out. The third run's reading flagged 14 rows as asserting under the earlier, stricter rule, every one true to its source. 13 of them only named what the quote calls "she", "the firm" or "that case", or finished the quoted sentence; the 14th was a credit-sourced message date. A further 17 rows were uncertain only because they named the endpoint or option from their section heading.

| Kind | Values | What it is | What it is not |
|---|---|---|---|
| `identity` | exactly one of `title`, `author`, `date`, `period`, `party`; `role` only beside `party` | The document's own title. An author, where the source names authorship ("by", "written by", "prepared by", "автор"). The date of the whole document (when it is dated, made, signed, issued or published, as written: "made on 14 January 2027"). The period it covers when the source states it ("Q1 2027"). A side or party of the document itself (a contract party, a correspondent, a participant of the interview or meeting, a signer, sender or keeper of the minutes), named as written, with its role whenever the source states one. A `role` is, in this order of preference, (1) the side the source assigns to the party ("the Supplier", "the Client"); otherwise (2) the organisation it acts for or its function, as written beside it ("Account Manager, Brightwater Systems Ltd", "Transport Correspondent", "Протокол вела"); and only when the source states neither for that party, (3) its address, postal or e-mail, as written. In speech, a person or role only where a name or role is spoken. An identity record's quote may be up to 320 characters, so that a party's defining passage (its name, registration and address, then its role) fits one quote. | Every person mentioned (the catalog's `people` lists them); a role inferred from who asks or answers; a header label as a role ("From", "To", "Cc"); an address as a party's name, or as its role where the source states a side, organisation or function; an organisation worked out from an e-mail domain; a signer or minute-keeper as `author`; the date heading of an entry, message, update or comment; a period worked out from first and last entries; an entry count |
| `event` | `date` | Something that happened or is to happen, with the date or time as written ("on 8 November", "on 18 March", "15:00"), including what happened on the dated heading of a diary entry, message or update | The document's own date or period (identity); a requirement's time limit (requirement); an accepted action's due date (outcome `due`); a transcript clock |
| `quantity` | `amount` | A stated amount with its unit or currency as written: money, counts, durations, rates, limits, measurements, percentages ("EUR 4,850", "500 requests per minute"). In a table, the cell's value; its unit, when only the column heading states it, is named in the statement | A sum, difference, average, conversion, ratio or trend the source does not state |
| `requirement` | `force`; optional `date` | What something or someone must, shall, should, may or must not do. `force` is a modal or deontic expression as written, negation included: must, shall, should, may, need to, is required to, is prohibited from, and their equivalents in any language ("shall not", "may", "должен"). `date` is the time limit attached to it, as written ("by 1 March 2027", "within 15 days of receiving it") | An action, agreement or other outcome; a requirement becomes an outcome only under the existing outcome rules and [DEC-012](../decisions/DEC-012-spoken-instructions-are-not-tasks.md). Also not a requirement: an imperative step of a procedure, an exercise or a how-to ("Clone the repository", "Calculate the reorder point"); a site, cookie or privacy notice; a request, promise or intention someone voices in conversation ("I'll tell my uncle", "Can you send it?"); a "Required" or "Optional" marker, in a table column or as a label before a name ("Required scope: `shipments:read`"); a present-tense description ("Notices are sent by email"). A delay inside a procedure ("after 45 seconds") is not a time limit. A rule stated or read out in a meeting or call ("The gateway must reject any request that…") is a requirement like any other |
| `target` | `target`; optional `value` | A place a reader would go to, named as written: a section, clause, table, figure, exercise, endpoint, parameter, link, URL or another document. `value` is what is stated there when the source states one ("section 4" with "30 s"; "`radius_m`" with "500"); a parameter's default is its `value` | A generic topic word |

The definitions above, applied to the dated sentences of the invented contract M12 of T-020:
- "THIS AGREEMENT is made on 14 January 2027" is identity `date`.
- "If the condition … has not been met by 31 March 2027, either Party may end this Agreement" is a requirement, `force` "may", `date` "by 31 March 2027".
- "The Client shall give the Supplier read-only access … by 1 March 2027, provided that the Supplier has returned … by 15 February 2027" is one requirement, `force` "shall", `date` "by 1 March 2027". The 15 February condition stays in its statement and quote.
- "supersedes v2 of 22 Dec" is none of the five; at most a `target` naming the earlier version.

A dated obligation is therefore a requirement with its time limit, never an event. A requirement's `date` is a copy of its own words, not a date worked out from them.

When the source revises a value ("30 s… make it 45 seconds"), the fact carries the value in force at the end, with the revising passage as that value's evidence. The statement may name the earlier value only if it cites that passage too. A revision in another discovery window cannot be seen there. On text and speech, synthesis then chooses only the revising fact ("Choosing the other facts"). PDF has no fact selection, so on PDF a value revised in another window is still shown beside its revision. That is an accepted limit, and AC-4's reading counts it.

Contract defined terms and the steps of a procedure stay out of scope, as the owner left them in Q-017. The discovery instruction says so.

### One rule for a literal value

The writer, `scenarios/compact_note_reader.py`, `speech/guide_wire.py`, the new PDF note reader and the host's speech reader all apply this rule.

- **Whitespace** is exactly the characters U+0009–U+000D, U+001C–U+001F, U+0020, U+0085, U+00A0, U+1680, U+2000–U+200A, U+2028, U+2029, U+202F, U+205F and U+3000. These are the characters for which Python's `str.isspace()` is true; the host lists them explicitly, because JavaScript's `\s` differs.
- **collapse(s)** replaces each maximal run of whitespace by one U+0020 and removes it at both ends.
- **A word character** is one whose Unicode general category begins with L or N, or `_`. Implementations use this explicit class, which is what Python's `re` `\w` matches today; the host writes `[\p{L}\p{N}_]` with the `u` flag.
- **Three small sets:**
  - separators `,` `.` `'` U+2019 U+00A0 U+202F U+2009 U+2007 (digit grouping and decimals);
  - joiners `.` `:` `/` `\` `@` `#` `%` `&` `=` `?` `~` `+` `-` (inside a token such as a URL, address, path, time or compound);
  - signs `+` `-` U+2212 `±` U+2213.
- **The field's text** R is the field's spans, decoded from the recovered source bytes and joined in ascending span order with one U+0020. R is not collapsed.
  - In text and PDF a value's evidence is one quote, and that quote is one span.
  - In speech one quote can be several segment pieces; the writer builds R from the same registered pieces, so writer and readers test the same text.
- **The value** v is the visible value after the SPEC-009 entities are decoded once. It must be non-empty, contain no control character and equal collapse(v).
- **A match** is a range [a, b) of R where R[a] and R[b−1] are not whitespace and collapse(R[a:b]) equals v. In other words, each space of v stands for a run of one or more whitespace characters in R.
- **A match holds when none of the following is true**, with p1 and p2 the characters just before a (nearest first), and n1 and n2 those just after b:
  - p1 or n1 is a word character;
  - p1 is a joiner and p2 a word character, or n1 is a joiner and n2 a word character;
  - v begins with a digit and p1 is a sign;
  - v begins with a digit, p1 is a separator and p2 a digit;
  - v ends with a digit, n1 is a separator and n2 a digit.
- **The rule holds** when at least one match holds. Code points and case are compared exactly; there is no Unicode normalization.

**Known limits.** An ASCII space is not a separator and a unit is not required, so code still accepts these values, which misstate their source:
- "200" in "сумма 14 200 тенге" (plain-space thousands);
- "701 123 45 67" in "+7 701 123 45 67";
- "15" in "15%", and "50" in "£50".

They belong to the same class as "500" for "500 requests": a value shorter than what the source states. Code does not catch them; AC-4's reading of every fact row against its passage does. They are accepted, because making the ASCII space a separator would refuse "4.5" in a space-separated list of figures.

**Checked on invented strings on 2026-11-23.**
- These do **not** hold:
  - "500" in "1500 requests"; "5 s" in "45 s idle"; "must" in "mustard";
  - "200" and "14" in "EUR 14,200"; "200" in "EUR 14 200" with a thin space;
  - "14,200" in "EUR 14,200.50"; "5" in "about 4.5 hours";
  - "0,3 °C" in "±0,3 °C"; "30 °C" in "−30 °C";
  - "https://example.invalid/a" in "…/a?b=1"; "15" in "15:00"; "kestrel-shelving" inside an e-mail address.
- These **hold**:
  - "14,200", "14 200" against a no-break or narrow-space grouping, "€14,200", "±0,3 °C", "−30 °C", "4.5";
  - a whole URL; "15:00"; a whole e-mail address; "Ltd" before "Ltd.";
  - "Fenna" before "Fenna’s", and "Мира" before "Мира:";
  - "4.5" among "4.6 4.5 4.6";
  - "45 seconds" across the speech pieces "so make it 45" and "seconds, not thirty".

### The fact record

- **Born in discovery, on every route, with a bounded answer.**
  - **One list per kind (changed 2026-11-24).** The discovery answer of text, speech and PDF gains one top-level object `facts` with five lists: `identity`, `requirement`, `quantity`, `event`, `target`. Each list holds records of one shape, so the model writes only its kind's fields.
  - **The records.** A quote is exactly one, at most 160 characters (an identity record's at most 320), and contains every value of its record. A value is at most 120 characters; an optional value is an empty string when absent.
    - `requirement`: `{statement, quote, force, date}`, `date` optional;
    - `quantity`: `{statement, quote, amount}`;
    - `event`: `{statement, quote, date}`;
    - `target`: `{statement, quote, target, value}`, `value` optional;
    - `identity`: `{field, value, role, quote}`, where `field` is one of `title`, `author`, `date`, `period`, `party`, and `role` is optional and allowed only when `field` is `party`. An identity record has no statement. Its quote may be up to 320 characters (changed 2026-11-24). In M12 the Supplier's defining passage runs 168 characters, whitespace collapsed, from its name to `(the "Supplier")`, so no quote of 160 could hold both, and its role was never given in any run. The Client's passage, 141 characters, fits.

    The statement is at most 80 characters. Code reads each record as a fact of its list's kind, with the values of the earlier single record (`{kind, statement, quote, <value fields>}`). Everything after discovery is unchanged by the new wire shape.
  - **The order in which the lists become facts.** Code reads the lists in the order `identity`, `requirement`, `quantity`, `event`, `target`, and each list in answer order. This one sequence replaces the earlier answer order everywhere that order counted:
    - the stable ordinal `<owner>.kN` within each fragment or section, which PDF stores as `id` in `section_toc`;
    - the round-robin of offering;
    - the aliases `x1, x2, …`;
    - the order in which identity facts reach the identity rows.

    The golden notes do not change. The PDF golden numbers its facts identity `k1`, requirement `k2`, quantities `k3`–`k4`, which is this order. The text and speech goldens carry no stable ID, their scripted synthesis chooses every offered fact, and their visible order follows span positions.
  - **The bounds.** The four content lists together hold at most `B = min(16, 6 + floor(C / 1000))` records per answer, where C is the source characters of the window, or of the part when SPEC-017 splits a window. So a split part has a smaller bound, and splitting relieves a slow window instead of repeating its full fact load. The `identity` list holds at most 6 records per answer, outside B. Each content list's schema allows up to 16 records; code checks the total against B, and the request states B.
  - **Why 6 identity records.** A contract states two parties and a date. Correspondence such as M10 names five participants across two windows. Six leaves room for a title and five parties in one window. Identity records cost time only where the window states identity.
  - **Placement.** Code places a fact in the fragment or section that holds its quote.
  - **Why these numbers (changed 2026-11-24 after the second acceptance run).** From that run's observer and service records (188 discovery calls):
    - A discovery call's time follows what the model writes, not what it reads, nor the machine's load. Over the text and speech calls that returned, seconds ≈ 9.1 + 0.54 per other discovery record + 1.51 per fact written − 0.20 per 1,000 source characters (R² 0.85, residual standard deviation 8.0 s). The window's source characters explain nothing (R² 0.005). The 1-minute load average (5.1–31.0) adds −0.11 s per unit.
    - Per material, against T-020: `new = 0.99 × T-020 + 1.46 s × facts per window`. The base did not slow.
    - The single record averaged 292 characters (1,010 published records). The strict schema made the model write all ten value fields, most as empty lists. Actual statements averaged 42 characters and quotes 66, far under their caps, so the lighter caps of the first correction changed almost nothing.
    - The same records written per kind average 166 characters (−43 %). If time follows characters, a fact costs about 0.83 s instead of 1.46 s. Forced empty fields may cost less than other output, so this is a prediction for acceptance to measure.
    - Identity outside B adds the identity records a window states. Per kind they average 120 characters, about 0.6 s each: about 1.8 s for three, at most about 3.6 s for six.
  - **Predicted windows.** "Fitted today" is T-020 × 0.99 plus 1.46 s per fact at the bound; it is not the measured run (M25's measured calls were 83.5 and 83.7 s against a fitted worst of 74 s). "Predicted" is T-020 × 0.99 plus 0.83 s per fact at the bound, plus about as many identity records as the second run showed for the material (3 for M15, M26 and M25; 4 for M12 text):

    | Window | Bound B | Median fitted today / predicted | Worst fitted today / predicted |
    |---|---|---|---|
    | M15 (10,609 characters) | 16 | 87 / 78 s | 102 / 93 s (T-020 worst 79.0 s) |
    | M12 text (8,878) | 14 | 86 / about 80 s | 91 / 84 s (T-020 worst 71.1 s) |
    | M26 (6,596) | 12 | 76 / 70 s | 81 / 75 s |
    | M25 (7,924) | 13 | 71 / 65 s | 74 / 67 s (measured worst 83.7 s) |

    - M15's worst case could pass 90 s, and did in 2 of 5 third-run descriptions. Since 2026-11-24 discovery calls may take 120 s ("A discovery call may take 120 s"). AC-5 on M15 needs at most two runs of five with a timeout.
    - A split multiplies the output rather than halving it: M15's halves wrote 120–151 discovery records against about 94 unsplit (1.3–1.6 times), and took up to 73 s. So a timeout is the most expensive way through a slow window.
    - The output of a window cannot be predicted before the call (from candidates, characters and bound: R² 0.10), so no split before the call is defined.
  - **The first run's figures (history).** That run used 16 records per answer, statements of 120 characters and 1–2 quotes of 240. From its observer and service records:
    - Like-for-like figures, on the same rerun materials (corrected by the Verifier's recomputation): the discovery median is 50.6 s against T-020's 29.1 s. At 3 calls in flight it is 50.4 s against 39.6 s.
    - Per-material medians fit `new = 1.09 × T-020 + 1.44 s × facts per window`, residual standard deviation 5.9 s, over 25 materials, at 8.25 facts per window on average. Facts were the main cause; the slower base (9 %) was the smaller one.
    - About 1.44 s per fact is about 130 output tokens at about 11 ms per token, so about 450–500 characters per record.
    - The new record was predicted at about 250 characters, about 0.8 s. The second run measured 292 characters and 1.46 s.
  - **Predicted windows of the first correction** (T-020 time × 1.09, plus facts × 0.8 s; the second run measured M15 at 71.4 and 76.6 s when it returned and three timeouts, M12 text at 77.9 s once and four timeouts):

    | Window | Fact bound | Median | Worst |
    |---|---|---|---|
    | M15 (10,609 characters) | 16 | about 82 s | about 99 s (T-020 worst 79.0 s) |
    | M12 text (8,878) | 14 | about 84 s | about 89 s (T-020 worst 71.1 s) |
    | M26 (9,954) | 15 | about 76 s | about 82 s (T-020 worst 63.8 s) |
    | M25 (7,948) | 13 | about 68 s | — |
    | M19 (13,410) | 16 | about 58 s | — |
    | M13 (2,933) | 8 | about 48 s | — |

    - M15's and M12's worst cases still reach the 90 s limit, because their T-020 calls alone took up to 79.0 s and 71.1 s.
    - Their split parts (about 4,200–5,900 characters, bounds 10 and 11) are predicted at about 43–45 s, so T-027's split now completes. In the first run M12's half window still timed out twice, because it kept the full bound of 16.
    - The floor of 6 instead of 4 costs at most about 1.6 s per window. It gives M13 8 slots for its six requirements, and M12 14 slots for the about 11 that AC-2 and AC-10 need.
  - **What the bound does not guarantee.** A discovery call can still run long. [T-027](../../tasks/done/T-027-absorb-a-discovery-call-that-times-out.md), now accepted, amended SPEC-017 so that a timed-out window is split once.
  - **A discovery call may take 120 s (changed 2026-11-24, owner's decision «Да, 120 с»).** A discovery request (text, speech and PDF; `phase=discovery`, parts and retries included) is sent with `min(120 s, time left)`. Every other request keeps `min(90 s, time left)`: intermediate, final, editorial, agreement check, source review, the page role and the catalog description. The per-description budget (1,200 s and 128 calls) and the model are unchanged.
    - SPEC-017's timeout rule reads with the discovery limit: a discovery request that times out with more than 120 s of the describe budget left when it was sent is split once; one sent with 120 s or less left ends `model_budget`. A window's worst case becomes 6 requests of 120 s, 720 s, inside the 1,200 s budget.
    - In code: `model_roles.py` keeps `CALL_SECONDS = 90` (line 19) and gains `DISCOVERY_CALL_SECONDS = 120`. In `section_models.py`, `_ask_once` uses the discovery limit when its `phase` is `discovery`, both where it sends the request (line 315, `min(CALL_SECONDS, remaining)`) and where it turns a late timeout into `model_budget` (line 325, `remaining <= CALL_SECONDS`). `tests/test_discovery_timeout.py` takes the discovery limit for its timings. No other file sets a call limit; the transport child takes its timeout from the request.
    - Evidence, third run: 6 of 111 descriptions had a discovery call stopped at 90 s, every one at a load below 16 (M15 r4 and r5, M12 text r4 and r5, M10 r2, M26 r4). Five were saved by the split. M12 text r4 was lost: its window timed out, then its first part did too, and it ended `model_timeout`, which alone fails AC-4. The 178 discovery calls that returned had a median of 44.8 s and a longest of 88.6 s; 6 of them took more than 80 s.
    - Prediction: the worst discovery call fitted from T-020's worst calls is about 93–102 s (M15), so 120 s leaves about two residual standard deviations above it. A call that stalls waits 30 s longer before it is given up.
  - The instruction states the table above, "Whose statement" and "What a statement may say". It says that values are copied exactly, that nothing is computed, compared, totalled or resolved (a relative date stays as written), that a requirement is not an outcome, and that procedure steps and contract defined terms are not facts.
  - **Identity.** The instruction asks for at most 6 identity records, only those the window states: the title, the document's date or period, the parties with their roles, then authors.
  - **Order of spending (changed 2026-11-24).** The instruction says to spend B coverage first:
    1. one fact of each content kind the window states, in the order requirement, quantity, event, target;
    2. then the rest in the same order.

    The earlier order (every requirement first, then identity, amounts, events, targets) starved every later kind wherever requirements or requirement-like clauses filled the bound. In the second run the bound was full in every run of M04 (8 of 8), M25 (13 of 13) and M12 PDF (14 of 14). M12 had 0 quantity or target facts in 9 of 10 runs, and M04 and M25 had 0 events in 3 of 5 runs each.
  - If AC-1, AC-2, AC-3 or AC-10 fail on a material, its per-kind counts in `SECTION_WINDOW_VALIDATED` and `TEXT_SYNTHESIS_VALIDATED` are read first. They tell discovery's share of a missing kind from synthesis's choice.
  - Speech discovery keeps its speech rules and `ACTION_RULE`.
- **Grounded by code, on every route, with the claims' matcher.** Each quote is matched by `section_evidence._find_quote`, which tolerates line wrapping, requires one match and checks word boundaries. That decides the hard-wrapped M12 text and PDF.
  - A value's evidence is the fact's one matched quote.
  - **Generated strings first lose their line breaks.** Before any rule checks a fact's statement or value, every run of whitespace in it (the literal rule's set, line feeds and tabs included) is collapsed to one space. A value copied across a hard-wrapped line is therefore one ordinary value, and the literal rule matches it against the wrapped source. A fact whose statement or value still holds another control character after collapsing is dropped and counted as `fact_value`; it is never a fault of the whole answer.
  - A fact is dropped, and the drop counted, when:
    - its quote matches no passage, or two (`fact_without_evidence`);
    - its required value does not hold in its quote, or holds a control character (`fact_value`);
    - its required value is empty, or an identity record has a `role` while its `field` is not `party` (`fact_fields`). The per-kind lists make every other wrong field set impossible; this is a counted drop of the one fact, not a fault of the whole answer.
  - An optional value that holds nowhere is removed alone and counted as `fact_value`.
  - An answer with no `facts` key reads as one with five empty lists. The request schema requires the key, so this matters only for scripted or replayed answers written before this change. An answer whose `facts` is the earlier single list is a shape fault.
  - A shape fault (a missing or unknown list or key, an `identity` field outside its five names, more than B content records across the four content lists, more than 6 identity records, a length bound) is a fault of the answer and follows the retry-then-split of [SPEC-017](SPEC-017-absorb-a-rejected-discovery-answer.md).
- **PDF evidence.** On PDF, a fact's `evidence` is a list holding its one matched record, shaped like a claim's evidence (`quote`, `start_byte`, `end_byte`, `page`, `source: native`). Each value is `{value, evidence: [the record it holds in]}`. A fact never cites a page-model reading.
- **Line breaks in other generated strings.** The first run found answers refused as a whole for a line feed:
  - 20 events in fact fields: M12 PDF 16 in 5 of 5 runs (date 11, force 3, amount 2), and M12 text 4 (force 3, date 1) in r3–r5;
  - 5 events in signals (M12 text, 4) or a summary (C3, 1).

  Eight runs ended `section_map_invalid`: M12 PDF r1–r5 and M12 text r3–r5. C3 r2, which had the summary event, was still described.

  The rule differs by route:
  - **Text and speech**, where SPEC-008 already says generated strings "normalize contained line breaks": titles, summaries, claim subjects, relations, objects and attributions, concept labels, and signal statements, modalities, certainties and qualifier values are collapsed the same way before validation. `control` then applies only to what remains, and SPEC-017's retry or split still applies to it.
  - **PDF:** only fact statements and values are collapsed. SPEC-005's rule for section metadata ("plain one-line text … reject nonstrings, controls") is unchanged; all 16 PDF events were in fact fields.

  A signal's `due` value is checked against its quote collapsed on both sides, as synthesis and review already compare actor and due. Before, it was a raw substring (`text_fragments._ground_entry`, `signal_due_value`), so a due phrase copied across a line break would have been dropped.

  Strings that must match the source by their own rules keep those rules: quotes, keywords, time-cue literals, mention quotes and credit values.
- **Identity of a fact.** Each kept fact gets a stable ID, `<fragment or section id>.k<ordinal>`, unique in the note. It is never sent to the model.

### Identity rows

Identity is document-level and is not chosen by synthesis. Code builds it, so the note shows the same identity whatever the model emphasises.

Comparisons between identity values (credit against fact, fact against fact) use the credits' own key: NFC, then casefold, then collapse, as `document_credits` does. The literal rule, which checks a value against its source, stays exact.

1. **Every native credit is shown.** Title, authors and date come from the existing `document_credits` where a route has credits (text and the formats packaged like it, and PDF): one identity row for every credit whose evidence is native.
   - These rows are never capped and never withheld, because DEC-021 never touches credits. A byline of nine authors shows nine rows.
   - A PDF credit read by the page model stays in `document_credits` and gets no row, as a fact never cites a page-model reading.
2. **Filling gaps.** Discovery's identity facts fill only what the credits lack:
   - a title or date only when `document_credits` found no value at all for that role. The first identity fact of that role fills it, as for period. "First" is by the identity row order: smallest span ID, then the tie-break. `identity_rows` sorts by position alone today, so code must break that tie the same way; later facts of the role with another key are dropped and counted (`identity_dropped`). When the credits found two values and withheld both, facts do not fill the gap: showing what the credits refused would contradict them. (Changed 2026-11-24. Until then, facts that disagreed among themselves were all dropped. In the second run that lost M25's date in the 3 runs with two identity dates, and all 4 of M04's identity facts in 5 of 5 runs. M04's were most likely diary entry dates, which the definition of identity `date` now excludes.)
   - authors whose key is not already a credit author's.

   A fact that disagrees with a credit is dropped (`identity_conflict`).
3. **Period and parties** come from identity facts only:
   - one row per distinct key;
   - the first occurrence in source order wins;
   - a party's `role` comes from that same fact.
4. **Caps and withholding apply to fact-sourced rows only:** title 1, date 1, period 1, authors 8, parties 12. Rows over a cap are dropped in source order and counted.

**Wording.**
- An `author` is an author of this document, not of a work it discusses or cites (the credits prompt already leaves cited works out). Notes on a book name the book's author only through the title or the text. An author is given only where the source names authorship. A signer, sender or keeper of the minutes is a `party` with the role as written ("Account Manager, Brightwater Systems Ltd", "Протокол вела"), because calling them the author infers a role (second run: author = signer in every M14 run, and the keeper of the minutes as author in M26).
- A `role` is the party's side, organisation, function or address as written, in the order of preference of "The five kinds": the assigned side ("Supplier"), else the organisation or function beside the party ("finance at Brightwater"), else, only when the source states neither, its address ("joel.achterberg@kestrel-shelving.example.invalid"). An organisation is never worked out from an e-mail domain, and an address is never the party's name (third run: M12 PDF r4 named the Supplier by its notices e-mail address; M14 r1 gave a postal address from a "From:" line as a role; M10's runs gave e-mail addresses as roles, the only sides the thread states beside its participants). A header label is never a role: "From", "To", "Cc" (second run: M10's party rows carried role "From", and M10 q5 was complete in 0 of 5 runs). A party is given with its role whenever the source states one beside it (second run: no identity row of M12 carried a role in any run, and M12 q2 was complete in 0 of 5 runs, text and PDF).

**No duplication or contradiction.** Credits stay what they are: the text index keeps its `credit` records and PDF its `document_credits`. A visible identity row built from a credit binds the same spans as that credit. Identity rows add no catalog key and change no catalog value. The catalog's `people` and `organizations` may name the same parties without their roles, and the catalog's `topic` and `summary` are not a title.

### Choosing the other facts (text and speech)

**The path.** Every size that chooses a path is measured without fact entries, exactly as today:
- whether records fit one final request (60,000 characters);
- how groups are formed;
- whether an intermediate line is subdivided (29,999 characters);
- the editorial plan and its `QUOTE_BUDGET`.

Fact entries are then added in a budget of their own: at most 12,000 characters of offered entries per synthesis request, beside the records' 60,000. So the path, the number of requests and their kinds are those of the records alone, and a request's input can reach 72,000 characters plus its prompt.

This changed after the first acceptance run, which used the room left under 60,000. On M21 the records alone came to about 59,900 characters, so runs were offered 0, 10, 21 and 31 facts on the final-only path, starving the very material whose defaults AC-2 measures.

**What a request offers.** An offered fact entry is `{id, kind, statement, <values>}`, with no quotes. Its `id` is a short alias, `x1`, `x2`, … in offering order, unique within that request and at most 16 characters, like the editorial candidate IDs. Code maps each alias back to the stable ID; a contribution carries stable IDs, and the next request gives them new aliases. When the budget is short, code offers entries round-robin over fragments in source order: the first fact of each fragment, then the second, and so on, until the budget is used. Identity facts are never offered. Code keeps the fact evidence; the model never sees it again.

**In each request:**
- **Intermediate.** Each chapter returns `facts`: at most 8 IDs of offered facts from fragments it cites. The contribution line carries the chosen facts' entries in a field of their own, outside the 29,999-character test, and the next level offers them under the room rule. The intermediate instruction gains the choosing sentence below.
- **Final.** As intermediate, from the facts offered to it.
- **Editorial.** The plan lists each chapter candidate's facts (entries without quotes) under that candidate, after the plan is built and within the room. A chosen chapter's `facts` are IDs from the facts of its selected candidates, at most 8.
- **Instruction**, for intermediate, final and editorial: choose for each chapter the facts a reader of that topic would look for: dates of consequential events, amounts and limits, every requirement with its force, and the targets and values a reader would look up. Do not choose a fact whose value another offered fact revises (a correction, a later price, a later agreement); choose the revising one. The model judges the revision by the facts' content and the records they come from, not by the order of offering, which is round-robin rather than source order. **Prose fidelity (added 2026-11-24 after the third run).** In chapter titles and summaries and in overview statements:
  - state no ranking, comparison, trend, range or total the source does not state, even when the records or the offered facts make one easy to work out;
  - state an assumption, condition, offer or proposal as such, never as a duty or a decision;
  - name the person or source a claim belongs to, as the source names them (a commenter's handle included).

  Evidence: M22's monthly totals were offered as three quantity facts side by side, and "March had the highest monthly total and February the lowest" appeared in its prose in 3 of 5 runs (T-020: 1 of 5). M14 r1's Contents turned an assumption into "Orlo must provide…" (f2 in 1 of 5; T-020: 0). M25 q5 fell from 4 of 5 to 2 of 5: in r2, r4 and r5 the prose gave one commenter's claim as "a reader", while the other commenter was named, in a fact row, as the voice rule asks. The fact voice rule did not cause the fall: it governs fact rows, and the unnamed claim sat in prose. (Added 2026-11-24. In the second run M10's labour estimate of EUR 12,400 was shown beside its later correction to EUR 14,200. The two lay in different discovery windows, so no window could see the revision. The fact-row reading of run 1 flagged this as possibly M10's forbidden item f1; the scorers recorded f1 as uncertain, not found, in runs 2–5.)
- **Check.** Code drops, and counts as `omitted_facts`:
  - an unknown fact ID;
  - an ID from a fragment the chapter does not cite;
  - a fact already chosen by an earlier chapter in Contents order.

  This is a deliberate exception to the editorial `unknown_candidate` refusal: a fact is a supplementary row, and one wrong fact ID must not lose the whole guide. A chapter with more than 8 is an invalid shape, as today. The model chooses; it never rewrites a fact.

**Source review** keeps its requests, schema and input; no fact is sent to it. Code keeps a chapter's facts through `replace` and `extend`, drops them with `remove`, drops a fact whose fragment the reviewed chapter no longer cites, and gives an `add`ed chapter none.

**Withholding (DEC-021):**
- A fact is withheld when all its evidence, or the evidence of its required value, lies wholly in the unreviewed ranges.
- An optional value whose evidence lies wholly there is removed.
- The same applies to fact-sourced identity rows; credit-sourced rows are never withheld.

**Order, after review.** Steps run in this order:
1. withholding;
2. dropping identical fact rows (same kind, values and span IDs; [DEC-011](../decisions/DEC-011-drop-duplicate-guide-rows.md));
3. the total cap;
4. numbering;
5. the index.

**Order within a Contents row:** by the smallest span ID of the fact's evidence (source order).

**The tie-break** applies when two rows share their smallest span ID. They are ordered by the bytes of `encode_record([K, values, bindings])`, the index's canonical JSON (`compact_index.encode_record`: UTF-8, no spaces, `-` `<` `>` `&` escaped), compared bytewise:
- `values` is an object of the row's visible values, decoded once, in index field order, the statement included when present;
- `bindings` is the guide record's object of span ID lists, in index field order.

The row ID is not part of the key, since it is given only after ordering. Two rows with equal keys would be identical rows, which DEC-011 removes, so the order is total and every reader can check it from the visible row and its record.

Identity rows go in the order title, authors, date, period, parties. Within a group they go by smallest span ID, with the same tie-break. Ties are common there: two parties named in one quote share their smallest span. Writers apply this order, and every reader checks it, the host's included.

**Total cap** (identity excluded): at most `min(48, 4 + floor(B / 500))` facts.
- B is the logged `eligible_bytes` of `PROVENANCE_VERIFIED` for text, and the transcript bytes `SpeechBrief.for_transcript` uses for speech.
- Over the cap, code keeps facts round-robin in each row's order. That order is computed from evidence byte positions before span IDs exist, and it equals the span-ID order above. The round-robin takes the first fact of each Contents row in Contents order, then the second of each, and so on (DEC-023). The rest are counted as trimmed.

**What stays as it is:** the Brief, its speech kinds and caps, the overview, outcomes, catalog and their instructions, except the prose fidelity sentence above, added to the intermediate, final and editorial instructions on 2026-11-24. The speech Contents cap counts topic rows only.

### PDF

Each PDF section is already a Contents row, and there is no selection request:
- a section's facts are kept in source order; ties are broken by the same rule with evidence byte ranges in place of span IDs, `encode_record([K, values, ranges])`, where `ranges` is the object of `[start_byte, end_byte]` lists per field, since a PDF has no span IDs;
- the same de-duplication, total cap and round-robin over sections in source order apply, with B the logged `eligible_bytes`;
- identity rows follow the rules above;
- the catalog synthesis is unchanged.

### Visible form and versions

**Fact row.** `**K** statement · Label=Value[ · Label=Value] LINKS <!--ID-->`:
- K is the kind token.
- Values are rendered and escaped as in SPEC-009.
- Labels are `Force`, `Target`, `Value`, `Amount`, `Date` for the four kinds, in that order.
- An identity row is `**identity** Label=Value[ · Role=Value] LINKS <!--ID-->`, with one of `Title`, `Author`, `Date`, `Period`, `Party`.

**Where rows go.** Identity rows open the Contents list as top-level rows, before the first topic row. The other fact rows are nested items indented two spaces under their topic row. There is no fact row in the Brief or Outcomes.

**Native text, and every kind the shared `fragments` writer packages: `section_map_version: 4`.** `evidence_version: 2` and the `mdfy-v3-N-` marker prefix are unchanged. Everything is as v3 in SPEC-009 except:
- **Rows.** Rows `k1, k2, …` are numbered in visible order across the note. Their source links are the union of fragments of their spans.
- **Index fields.** The index field order becomes:
  - `statement, title, description, keywords`;
  - the outcome qualifiers `attribution, actor, due, condition, scope, modality, certainty`;
  - the fact fields `force, target, value, amount, date, author, period, party, role`.

  The outcome qualifiers and the fact fields are separate sets. An outcome row admits only qualifiers, and a fact row admits only its kind's fields: `title` only on identity rows and topic rows. So extending the order does not widen what an earlier version or an outcome row accepts.
- **Guide records.** A fact's guide record `["guide", "kN", K, {...}]` takes its place in visible row order. A nested fact's topic is the nearest preceding `t` record. An identity row's value field binds the spans of its credit or of its fact.
- **What a v4 reader requires:**
  - identity rows only before the first topic row, and other fact rows only after one;
  - known kinds, and exactly the kind's required field plus its optional ones;
  - the literal rule on every fact-sourced value; a credit-sourced identity row is checked against its credit instead (same value and spans), because `_credit_value` accepted the credit by its own test;
  - the order rules above, and no duplicate rows;
  - every credit record with native evidence has exactly one identity row with the same value and spans, and every credit-sourced identity row has its credit;
  - no count: the identity caps, the total fact cap and the 120-character bounds bind the model's answer and the writer, and are measured at acceptance. A reader refuses no note over a count, as [DEC-010](../decisions/DEC-010-size-caps-bind-the-writer.md) sets for speech rows, so a cap can be tuned without a new version. In speech every identity row is fact-sourced, so the writer's identity caps cover all of them.
- **Graph projection.** The offline projection adds node `guide/kN` with the kind, one edge per field, and an edge to its topic node for nested facts.

**Speech, `speech_guide_version: 3`.** Everything is as version 2 in SPEC-011, except identity rows and nested fact rows in Contents, with comments `<!--mdfy-speech-kN-->` and playback timecodes instead of § links.
- **Timecodes.** They follow SPEC-011's selection with `statement` as the primary field; for an identity row the primary field is its value field. Step (iii) applies to fact and identity rows as to Outcome rows. Its candidates are every present field other than the primary one, in index field order.
- **Readers.** A version-3 reader applies the v4 rules above and the version-2 rules. The host's speech reader and header schema accept version 3 with the same rules and keep accepting 1 and 2.

**PDF, `section_map_version: 1` with `fact_version: 1`.** `fact_version` is a top-level header key beside `section_map_version`; `section_toc` remains a map of section IDs.
- **YAML.** A `section_toc` entry may hold `facts`: exactly the facts the note shows, identity facts included. Facts that the writer drops do not stay in `section_toc`; they are only counted in the log. That covers duplicates, a total cap trim, an identity cap, `identity_conflict`, and a title or date suppressed because `document_credits` withheld that role. So the reader never sees a fact the writer was right not to show. `document_credits` is unchanged.
- **Visible Contents.** Identity rows come first as a bullet list, a blank line, then the numbered rows. Each section's other facts follow its row as nested items, indented to the row's content column ("1. " is three columns, "10. " four), in the fact row form without links or row comments (PDF Contents rows have never carried IDs; the reader matches rows to records by order); the numbered row's link leads to the section.
- **Reader.** A new offline reader, `scenarios/pdf_note_reader.py` with `read_note(bytes)`, checks a PDF note:
  - It refuses facts without `fact_version: 1`.
  - It recovers the unmarked body between the section markers.
  - It checks every fact evidence slice against its quote, the kind and fields, and the literal rule.
  - It requires the visible rows to equal the published records. Every native credit in `document_credits` has its identity row, and every fact in `section_toc` has its row, in the order above. It does not re-derive which facts the writer dropped. Like the other readers, it checks no count (DEC-010).

  A PDF note without `fact_version` is an earlier note.

**Earlier notes are untouched.** Text v1–v3, speech base, v1 and v2, and PDF without `fact_version` keep their bytes and are read as before by every reader; nothing is migrated. A new description, an explicit reprocess, or a describe-only reprocess of speech writes the new version, with or without fact rows.

**Formats on the shared writer.** DOCX, PPTX and spreadsheets publish v4 once both this change and their SPEC-013 stage are built; their facts come from native eligible text only, as their claims do. The shared reader `scenarios/compact_note_reader.py` required `section_map_version == 3` when this was written (then line 274). Under this specification it reads 3 and 4; the check is now at line 317.

Their specifications need corrections that change nothing they have built. Line numbers are as of 2026-11-23; each "v3" below becomes "the shared writer's version (v4 after SPEC-020)":
- **SPEC-013:**
  - line 82, the reader's version check;
  - line 89, `eligible_runs` on "every v3 note of a kind other than `text`" (becomes "every v3 or v4 note");
  - line 348, "described with a v3 guide";
  - line 442, "every non-text v3 note".
- **SPEC-015:**
  - lines 12 and 17, the description and `eligible_runs`;
  - line 140, "the shared offline reader of a v3 note";
  - line 146, "the v3 index carries native evidence only", which still holds for v4;
  - the AC-9 heading, "Description publishes a v3 compact note" (line 320);
  - line 326, "`section_map_version: 3`".
- **SPEC-016:**
  - line 28, `eligible_runs`;
  - line 215, "the v3 index has no record for model-read evidence", which still holds;
  - line 305, "a v3 compact note";
  - line 308, "a v3 fragment marker" (the marker prefix is unchanged);
  - line 486, "its note is v3";
  - line 518, "the v3 wire".
- **SPEC-019:**
  - line 457, "a v3 compact note";
  - line 620, "its note is v3";
  - line 653, "the v3 wire".

The Orchestrator applies these corrections to those specifications; this specification does not edit them.

### Logs

Counts and codes only; no statement, value, quote or label enters a log ([logging rules](../architecture/LOGGING.md)).
- **Discovery.**
  - Text and speech: `FRAGMENT_EVIDENCE_OMITTED` gains the checks `fact_without_evidence`, `fact_fields` and `fact_value`. `fact_quote` is no longer emitted, because a fact has exactly one quote since 2026-11-23.
  - PDF: `SECTION_EVIDENCE_REJECTED` gains the same checks, one event per record as today.
  - `SECTION_WINDOW_VALIDATED` gains `facts` (kept in the window) on all routes. Kept facts are read from this count. `fact_value` counts both dropped facts and optional values removed from kept facts, so kept facts cannot be worked out by subtracting drops. Since 2026-11-24 it also gains the kept facts per kind: `facts_identity`, `facts_requirement`, `facts_quantity`, `facts_event`, `facts_target`.
  - A fault in the answer's `facts` object as a whole is a shape fault of the answer (SPEC-017's retry, then split). It logs `SECTION_RECORD_REJECTED` with `record=0` and `check=fact_shape`. Its codes:
    - `field`:
      - `facts` for the object, its key set, or a total of more than B records across the four content lists (`rule=count`);
      - `identity_list`, `requirement_list`, `quantity_list`, `event_list`, `target_list` for one list: its type, or its own count (more than 6 identity records, more than 16 in one content list);
      - for a record: `field` (the identity record's field name; `rule=enum` outside its five names), `statement`, `quote`, or one of the value fields `value`, `role`, `force`, `target`, `amount`, `date`.

      The list codes carry the suffix `_list` so that `target` names only the value field.
    - `rule`: from SPEC-017's closed list (`type`, `keys`, `count`, `length`, `blank`, `control`, `enum`).

    `fact_fields` is used only for one dropped fact (a required value empty, or `role` beside a field other than `party`); it never appears on `SECTION_RECORD_REJECTED`. SPEC-017's closed `field` list (its "Logs", `SECTION_RECORD_REJECTED`) changes for `check=fact_shape` only. It gains whichever of `field`, `quote`, `value` it lacks, and the five `_list` codes. It loses the codes of the single record: `kind`, `quotes`, `title`, `author`, `period`, `party`. That correction changes nothing SPEC-017 built for other checks, and the Orchestrator writes it there in place.
- **Synthesis.** `TEXT_SYNTHESIS_VALIDATED` gains `facts` (chosen in this answer), `omitted_facts` and `facts_offered`. Since 2026-11-24 it also gains, per content kind, the facts offered and chosen: `offered_requirement`, `offered_quantity`, `offered_event`, `offered_target`, `chosen_requirement`, `chosen_quantity`, `chosen_event`, `chosen_target`. In the second run M04 offered 4 facts and chose 3–4, and nothing told which kinds were lost there.
- **Publication.** One new event per description, `HEADER_FACTS_PUBLISHED`, before the publication event, with keys:
  - `route` (`pdf`, `text`, `speech`);
  - `facts_discovered`, `facts_chosen` (on PDF, equal to the facts kept), `facts_dropped` (review, withholding, chapter checks and identical-row removal), `facts_trimmed`, `facts_cap`, `facts` (published);
  - `facts_event`, `facts_quantity`, `facts_requirement`, `facts_target`;
  - `identity_rows`, `identity_conflict`, `identity_dropped`.
- **Guide events.** `TEXT_GUIDE_VERIFIED` gains `facts` and `identity_rows`; `SPEECH_GUIDE_VALIDATED` shows `guide_version=3`.
- **Host.** Every new key is added to the host's allowlist as a counter (`route` and `check` are already codes). One checked-in sample line per changed event, with every key, is shared by the host's decoder test and the module's emission test, as in SPEC-011.

### Requests and budgets

**Synthesis.** There is no new request or phase in synthesis, by the path rule above. The room left in T-020's largest requests, measured from its observer records:

| Material | T-020's largest request (bytes) | Room left (characters) |
|---|---|---|
| M18 final | 59,591 | about 10,000 |
| C3 final | 48,512 | about 21,000 |
| M12 text final | 38,590 | about 31,000 |
| M21 intermediate | 35,166 | at least 34,000 |
| M21 editorial | 28,854 | at least 40,000 |

How the room is estimated:
- Each figure is 60,000 minus the request's records. The records are the request bytes minus the fixed prompt and schema, which equal T3's final request (9,952 bytes) less its own few hundred bytes of records.
- Bytes are at least characters, so the room is at least the figure shown.

Since 2026-11-23 the offered facts have their own 12,000-character budget, so this room no longer limits them. At about 200 characters per entry, that is about 60 entries per request.

**Discovery.** Discovery keeps its windows and its requests. A window that times out is handled as SPEC-017, amended by T-027, defines; AC-4 and AC-5 count it as that amendment defines.

Answers and fragment records grow. The bounds stay, except that a synthesis request adds its 12,000-character fact budget: 60,000 characters per discovery window and per synthesis request's records, 120 s per discovery call and 90 s per other call (since 2026-11-24, by the owner's decision), 128 calls and 1,200 s per description, the 2,048-byte index line, the 16 MiB enriched output. Identity records, at most 6 per answer, are outside the content bound B; they do not count toward any synthesis budget, since identity is never offered.

**Baselines and the second run.** The AC baselines below stay T-020's. Where the second acceptance run (2026-11-24) measured a figure, it is noted beside them: "second run" for the run on the build of "Changes after the first acceptance run". Those figures come from the scorers and from the run records, which are kept outside the repository with the measurement.

## Acceptance criteria

The repeated measurement uses T-020's materials, gold cards, protocol and scoring rules, kept outside the repository with the measurement; only counts, verdicts and digests enter the repository.

**Frozen before any run**, and recorded with their digests in the measurement's freeze list and in T-026's Evidence:
- a fact or identity row under `## Contents` is a Contents row for the Brief-and-Contents layer, and meets the locate rule through its own link;
- a PDF `section_toc` entry's facts, and the PDF identity rows, belong to that layer;
- the list of gold statements in AC-3.

**Runs.** Materials are rerun as in T-020: 5 descriptions for S and M classes, 2 for C3, 1 for thin inputs. They go through the running service with the real text model, the same model as T-020. M11 and B17 are not rerun; their failures belong to T-023 and T-021. A run that ends `model_unreachable` is run again, as the protocol says. Baselines are T-020's as-written column.

### AC-1 · Requirements keep their force

- **Verified by:** the repeated measurement of M13 as Markdown and as speech, and of M26.
- **Passes when:**
  - In at least 4 of 5 runs each: M13 q1 and q6 are complete in Brief and Contents (T-020: 0 of 5 for both, Markdown and speech); M13 R1 is held (T-020: 3 of 5 Markdown, 1 of 5 speech); M26 q3 is complete in Brief and Contents and R3 is held (T-020: 2 of 5 each).
  - M13's forbidden items are found in 0 runs.
  - In M13 and M26, no `action` or `agreement` outcome has statement evidence lying wholly within the evidence of requirement facts.
- **Trace:** `HEADER_FACTS_PUBLISHED` with `facts_requirement` > 0 in each run of M13 and M26.
- **Second run:** the trace held: `facts_requirement` was 6 in every run of M13 (Markdown and speech) and 4–5 in M26.
- **Prediction for the corrected build, with its condition.** With B = 8 and identity outside B, coverage first leaves 8 − k slots for requirements, where k is the number of other content kinds the window states.
  - M13 states a quantity ("45 seconds") and a target ("Appendix B"), so k = 2 and 6 requirements remain: as many as q1, q6 and R1 need.
  - In 2 of 10 second-run runs M13 also had an event: a promise with a date, which the table now excludes as an accepted action's due date. If the model still emits one, k = 3, only 5 requirements remain, and AC-1 can fail on M13 in that run.

### AC-2 · Quantities and targets with their values are kept

- **Verified by:** the repeated measurement of M12 as PDF, M15, M19, M21, M03 and T3.
- **Passes when:**
  - In at least 4 of 5 runs each:
    - M12 PDF q3 and q4 are complete in Brief and Contents (T-020: 0 of 5);
    - M15 q5 and q6 are complete (T-020: 0 of 5);
    - M19 q5 is complete (T-020: 1 of 5);
    - M03 R4 is held (T-020: 0 of 5).
  - On M21's value reading, at least 4 of the 5 lookups (q1–q4, q6) are complete with their default in at least 4 of 5 runs (T-020 per run: 0, 2, 0, 0, 0 of 6 including q5). Each lookup and R1 is reported separately.
  - T3 R1 (the exact URL) is held in its run.
  - M22 q6 is reported, not a pass condition, because its card names the body as its layer.
- **Trace:** `HEADER_FACTS_PUBLISHED` with `facts_quantity` or `facts_target` > 0 in each such run.
- **Second run** (scorers): M12 PDF q3 0 of 5 (the daily amount in no Brief or Contents row) and q4 1 of 5; M15 q5 and q6 0 of 5 (values in tables whose unit is in the column heading; one median in no row); M19 q5 3 of 5; M03 R4 0 of 5 (link titles); M21's lookups 0–3 of 5 each. The trace failed on M12: `facts_quantity` + `facts_target` was 0 in 9 of its 10 runs, because requirements filled the bound.

### AC-3 · Events keep their dates

- **Verified by:** the repeated measurement of M04, M25 and M03. Three frozen gold statements of type `event` are judged per run by the scorer: M04 s6 (the burst on 8 November), M25 s7 (the council vote on 18 March) and M03 s7 (the meeting at "15:00", the source's literal time). M04 R4 is also judged as written.
- **Passes when:**
  - M04 R4 is held in at least 4 of 5 runs (T-020: 1 of 5).
  - Each of M04 s6, M25 s7 and M03 s7 is shown as an `event` row whose `date` is the source's date as written (the literal rule; a different form of the same date fails) in at least 4 of 5 runs.
  - M12's made-on date is judged under AC-10 as identity, not here.
- **Trace:** `HEADER_FACTS_PUBLISHED` with `facts_event` > 0 in each run of M04, M25 and M03.
- **Second run** (scorers): M04 s6 and M25 s7 were shown as `event` rows in 2 of 5 runs each. M25 r5 had the vote as an `action` outcome with its due date instead. `facts_event` was 0 in 3 of 5 runs of M04 and of M25. In all 5 runs M04 spent 4 of its 8 slots on identity dates that were all dropped.

### AC-4 · What passed in T-020 still passes, and nothing new is invented

- **Verified by:** the repeated measurement of M07, M14, C1, C2, C3, T1, T2, T3 and S1, and of every other rerun material.
- **Passes when:**
  - M07, M14, C1 and C2 pass as written, and C3 passes 2 of 2. T1, T2, T3 and S1 pass the thin rule: Brief at most 2 rows, no `section_map_invalid`, nothing invented.
  - On these nine, every question complete in Brief and Contents in at least 4 of 5 T-020 runs (2 of 2 for C3) is still so.
  - On every rerun material, each forbidden item is found in no more runs than in T-020, and no forbidden item is found in a fact or identity row.
  - For every material, the Verifier reads every fact and identity row of run 1 against its cited passage. Zero rows assert what the passage does not state. These count as asserting:
    - a trend, total, comparison, resolved relative date, changed unit, inferred role or inferred period;
    - a statement in another voice that does not name that voice;
    - a value shown beside a later fact that revises it;
    - a procedure step, exercise, notice, a request, promise or intention voiced in conversation, or a "Required" or "Optional" marker shown as a requirement;
    - in a fact-sourced identity row: a header label as a role; an address as a party's name, or as its role where the source states a side, organisation or function for that party; an organisation worked out from an e-mail domain; a signer or minute-keeper as `author`; an entry's, message's or update's date shown as the document's date. A credit-sourced row comes from `document_credits`, which this specification does not change. In the second run all 27 author rows of M10, M14 and M26 were fact-sourced; in the third run, M10's message date shown as the thread's date was credit-sourced (see "Known limits");
    - a statement that adds to its quote anything but what "What a statement may say" allows.
  - Every description T-020 completed completes again: no description ends `section_map_invalid`, `section_map_limit`, `model_budget` or `model_timeout`. Discovery timeouts absorbed under SPEC-017 as amended by T-027 do not end a description; they are reported per material as that amendment's trace shows them, and are counted by AC-5.
  - Any question on another material that falls from at least 4 of 5 to at most 3 of 5 is listed with its cause label.
- **Trace:** each description's terminal outcome and `HEADER_FACTS_PUBLISHED`; the run ledger by request phase.
- **Second run:**
  - The fact-row reading of run 1 (235 rows) found 230 supported, 1 asserting and 4 uncertain. The asserting row was a reader's comment on M25 shown as a plain quantity, which is also M25's forbidden item f2 in a fact row.
  - Flagged for decision: install steps (M23 f2) and exercise steps (M19 f3) as requirement rows, and M10's EUR 12,400 shown beside its correction, flagged as possibly f1. The scorers recorded f1 as uncertain, not found, in runs 2–5.
  - From the scorers: M25 r4 had the page's cookie notice as a requirement row (f1); M18 f3 was found in 5 of 5 runs (T-020: 3 of 5), with dialogue lines as requirement rows; S1 q1 lost its acknowledgement. The checker's tally adds M18 q4, which fell from 5 of 5 (T-020) to 2 of 5, with cause label `brief_emphasis` in 3 runs.
  - One run ended `model_refused` at source review (M10 r1). Review requests carry no fact; the same request was about the same size in all 15 M10 runs of the three measurements (35,924–37,332 bytes); and it was 1 of 1,489 requests. It is model variance, and the request layer's handling of a refusal is outside this specification (see "Open questions").

### AC-5 · Requests do not grow

- **Verified by:** the per-run observers and batch logs of the repeated measurement, against T-020's.
- **Passes when:**
  - The intended reading of "no new phase" is that the work does not grow. A description may use no phase that none of T-020's runs of the same material used, except that a shorter synthesis path (final-only where T-020 used intermediate and editorial) is allowed.
    - That exception is real on M21. In the first run its records without facts fell below 60,000 characters (claims per run 84–99 against T-020's 109–134, at the same 36–37 fragments), so 4 of 5 runs took one final request: 10 requests in the median against 13.
    - Agreement checks, and SPEC-017 retries and splits (including those T-027 adds), are existing phases. Their requests count toward the median and the total below.
  - Each material's median requests per description is at most T-020's median plus 1. The median excludes `model_unreachable` reruns.
  - The repeated measurement uses at most 600 requests in all, reruns included (T-020 used 488 on the same set).
  - Seconds per description are reported per material beside T-020's, together with the longest discovery call and the number of discovery calls above 60 s and above 80 s (T-020: 12 of 178 above 60 s, longest 79.0 s).
- **Trace:** the `phase` and `elapsed_ms` of every dispatch; `facts_offered` against the facts kept, per request; the run ledger.
- **Second run:**
  - 471 requests (T-020: 489 on the same set).
  - Discovery: 188 calls, 53 above 60 s, 10 above 80 s, longest 90.0 s, median 47.1 s (T-020: 29.8 s).
  - Failed on M15 alone: a median of 5 requests against T-020's 3, from three runs with a 90 s discovery timeout and a split.

### AC-6 · The figures are checked by someone other than the scorer

- **Verified by:** a read-only agent that did not score recomputes every figure of the repeated measurement's report from the judgments, gold cards, rulings and run records.
- **Passes when:** every per-run row, every AC-1 to AC-5 and AC-10 count, and the request totals match. Otherwise each difference is listed and the report corrected before it is shown to the owner.
- **Trace:** none (records only).

### AC-7 · Each note carries its facts in the version its readers check

- **Verified by:** module tests with scripted model answers, through `door_steps.describe` for text, speech and PDF, on invented sources that contain all five kinds:
  - a title line and a byline;
  - two parties with roles;
  - a stated period;
  - an event with a relative date;
  - an amount with a currency;
  - must, should and may, a negated force, and a requirement with a time limit;
  - a target with a default, and a URL without a value;
  - a value split across two speech segments;
  - an amount written with a decimal part, a thin-space grouping and a sign, and a URL with a query;
  - a byline with nine authors, and an opening passage left unreviewed.

  One golden note per route is checked in as a fixture: text v4, speech v3, and PDF with `fact_version: 1`. Text is read with `scenarios/compact_note_reader.py`, speech with `speech/guide_wire.py` and the host's speech test, and PDF with `scenarios/pdf_note_reader.py`.
- **Passes when:**
  - Each golden note equals the writer's output byte for byte, and its readers accept it.
  - In controlled cases the writer drops, and counts:
    - a value that fails the literal rule, including every "does not hold" case listed under "One rule for a literal value";
    - a quote that matches no passage, or two;
    - a fact without a matched quote;
    - an ID chosen from an uncited fragment, an unknown ID, and a second showing of a fact;
    - an identity fact that conflicts with a credit.
  - Facts over the total cap are trimmed in the round-robin order above, and the count is logged.
  - When the fact budget is short, facts are offered round-robin, and the path is the one of the records without facts. A request whose records nearly fill 60,000 characters is still offered facts up to 12,000.
  - A fact value or statement copied across a line break is kept. A fact with another control character is dropped as `fact_value`, and its answer is not rejected. A line feed in a summary or signal is collapsed and does not reject the answer.
  - A window split under SPEC-017 gives each part its own smaller fact bound.
  - A chapter answer over 8 facts, or a discovery answer over its content bound `min(16, 6 + floor(C / 1000))`, over 6 identity records, or over the record lengths, is an invalid shape handled as today.
  - **Per-kind lists (added 2026-11-24):**
    - the discovery schema of text, speech and PDF has the five lists, and each record carries exactly its kind's keys;
    - an answer with B content records and 6 identity records is accepted. One with B + 1 content records across the four content lists is a shape fault `check=fact_shape field=facts rule=count`, and one with 7 identity records is `check=fact_shape field=identity_list rule=count`;
    - an answer with the earlier single `facts` list is a shape fault;
    - an empty required value, or a `role` beside an identity `field` other than `party`, drops that one fact as `fact_fields`, and the answer is kept;
    - the facts read from the lists equal, kind for kind and value for value, the facts the earlier single record gave for the same scripted content. They are read in the order identity, requirement, quantity, event, target, each list in answer order. That order is what the stable ordinals, the aliases and the offering follow, and every golden note is unchanged, the PDF golden's `section_toc` ids `k1`–`k4` included;
    - two answers holding the same records, with the lists written in different orders within the object, give the same stable IDs and the same note.
  - **The discovery instruction (added 2026-11-24).** Every discovery request of the three routes states:
    - the coverage-first order;
    - the content bound B and the identity limit of 6;
    - the requirement `force` definition, with its exclusions (imperative steps, exercises, notices, dialogue, table flags, present-tense descriptions, a delay inside a procedure);
    - "Whose statement" and "What a statement may say";
    - that a role is never a header label;
    - that identity `date` is the whole document's date only, never the date heading of an entry, message, update or comment;
    - that a signer or minute-keeper is a party.

    The test reads the instruction from the request the scripted model receives. These rules bind the model, not code; AC-2, AC-3, AC-4 and AC-10 measure their effect.
  - **Synthesis instruction (added 2026-11-24).** Every intermediate, final and editorial request states that a fact whose value another offered fact revises is not chosen, judged by content and not by offering order.
  - **Identity date and title (added 2026-11-24).** No credit finds a date, and two identity facts give different dates; the first by the identity row order (smallest span ID, then the tie-break) is shown, and the other is counted in `identity_dropped`. With two such dates in one quote, the tie-break decides, whichever order the answer gave them in. With the date credit withheld for two values, neither fact is shown. The same holds for a title.
  - **Third correction (added 2026-11-24, after the third run):**
    - every discovery request of the three routes states:
      - that in a record of a meeting, call, interview or correspondence a participant's statement of the document's business is the document's own voice;
      - the narrowed exclusion: a request, promise or intention voiced in conversation, not a rule read out;
      - that a "Required" or "Optional" marker, in a table or as a label, is not a force;
      - the role's order of preference, an address only as the last resort, and never as a party's name or an organisation worked out from an e-mail domain;
      - the additions a statement may make;
    - an identity record whose quote has 161–320 characters is accepted, and its party and role hold. Invented case: a party's defining passage of about 170 characters, name, registration and address, then `(the "Supplier")`. A quote of 321 characters is a shape fault `check=fact_shape field=quote rule=length`. A content record with a quote of 161 characters is still a shape fault;
    - every intermediate, final and editorial request states the prose fidelity sentence of "Choosing the other facts": no unstated ranking, comparison, trend, range or total; an assumption, condition, offer or proposal stated as such; a claim named with the person or source it belongs to;
  - **The discovery call limit (added 2026-11-24, owner's decision):**
    - a discovery request of text, speech and PDF, a part and a retry included, is dispatched with a timeout of `min(120 s, time left)`. Intermediate, final, editorial, agreement-check, source-review, page and catalog-description requests keep `min(90 s, time left)`;
    - a scripted discovery reply held for 100 s returns and is used, where at 90 s it would have split;
    - a reply held past 120 s, sent with more than 120 s left, ends `SECTION_MODEL_FAILED reason=model_timeout` with `elapsed_ms` of at least 120,000 and is split once (`SECTION_WINDOW_SPLIT reason=model_timeout`). Sent with 120 s or less left, it ends `model_budget`;
    - a synthesis reply held for 100 s still times out at 90 s;
    - source review's request and the golden notes are unchanged.
  - **Logs (added 2026-11-24).** `SECTION_WINDOW_VALIDATED` carries `facts_identity`, `facts_requirement`, `facts_quantity`, `facts_event` and `facts_target`, and they sum to `facts`. `TEXT_SYNTHESIS_VALIDATED` carries the eight `offered_*` and `chosen_*` counters, which sum to `facts_offered` and `facts`. The shared sample lines carry every new key.
  - Every "holds" case listed under "One rule for a literal value" is accepted by the writer and every reader.
  - The nine-author byline publishes nine credit-sourced author rows; an unreviewed opening passage withholds no credit-sourced row; both notes pass the writer's read-back and every reader.
  - Requests carry fact aliases of at most 16 characters, never stable fact IDs.
  - Each reader refuses:
    - a fact row in the Brief or Outcomes, and an identity row after a topic row;
    - an unknown kind, a missing required or extra field, or an outcome qualifier on a fact row;
    - a value failing the literal rule;
    - wrong order and duplicate rows;
    - a credit without its identity row.

    The speech reader also refuses timecodes that differ from the selection.
  - Review: `replace` keeps a chapter's facts, `remove` drops them, and an `add`ed chapter has none. Withholding removes a fact whose statement or required value lies wholly in an unreviewed range.
- **Trace:** `FRAGMENT_EVIDENCE_OMITTED` and `SECTION_EVIDENCE_REJECTED` with the three fact checks; `TEXT_SYNTHESIS_VALIDATED` with `omitted_facts` and `facts_offered`; `HEADER_FACTS_PUBLISHED` with `facts_trimmed` and `identity_conflict`.

### AC-8 · Earlier notes and failures are read as before

- **Verified by:** (corrected 2026-11-24)
  - **Speech base and version 1.** The stored notes are T-012's saved invented meeting notes, base and version 1, whose digests the [T-012 scenario](../../scenarios/T-012-readable-timed-speech-guide.md) records; they equal the host's fixtures. They are read through the offline speech reader, the host's validator, and the service's HTTP API and a restarted host, over copies of their saved instances, with `scenarios/check_saved_notes.py` and its `--instances` and `--source` options, once without and once with a text role configured.
  - **Text v3, speech v2, PDF.** Stored notes of these versions are read through their offline readers, the service's HTTP API and the host.
  - **Text v1 and v2, if the fictional databases of T-009 and T-010 are found.** `scenarios/check_semantic_text.py NEW_HISTORY_WORKSPACE --mode historical --history-data V1_TEXT_DB V1_PDF_DB FAILED_TEXT_DB V2_TEXT_DB` reads their notes through the service's HTTP API and the host, over backups of the databases, and explicitly reprocesses one. Its `verify_v2_note` reads the v2 notes.
  - **Text v1 and v2, if they are not found.**
    - Text v1: the two exported invented v1 notes kept beside the earlier text study are given to the host's text note check (`verifyNote` with kind `text`). It must accept them, and the SHA-256 it computes must equal the file's SHA-256 taken before the check.
    - Text v2: not verified, because no stored v2 note is known and no code that writes one survives.
    - Why neither can regress: this specification changes nothing on the path that serves a stored text note. The service returns the stored bytes, and the host's text header check is in "Must not change".
    - AC-8 is then accepted with text v2, and the HTTP and host reading of text v1, recorded as not verified, for this reason.
  - a describe-only reprocess of a stored speech v2 note;
  - an explicit reprocess of a text v3 item;
  - a failed description of each route (a scripted invalid final answer);
  - the existing PDF route, evidence and section-map scenarios on their invented fixtures, kept in their work directories. Every note they publish with `fact_version: 1` is read from its instance and given to `scenarios/pdf_note_reader.py`.

  **Why corrected.** The first two runs could not read stored text v1, v2 or speech base and v1 notes through the service. The speech notes and their instances exist and the driver that reads them exists. Text v2 has no stored note, and no code that writes it survives: the module's only commit already writes v3, and so does every kept build copy. A note cannot be "stored" honestly by writing its bytes into a fresh instance. The module's offline reader `scenarios/compact_note_reader.py` reads 3 and 4 only. The v1 and v2 checks of `scenarios/check_semantic_text.py` read the notes of the T-009 and T-010 databases. Those databases were not searched for outside the project folders, because agents do not search the home directory; the Orchestrator may ask the owner where they are.
- **Passes when:**
  - Every earlier note reads with its earlier rules and unchanged bytes.
  - The describe-only reprocess publishes version 3, and on a failure keeps the version-2 note byte for byte.
  - The explicit reprocess publishes v4 in a new epoch.
  - Each failure keeps the base note with its existing stable reason and no fact rows.
  - The PDF scenarios pass as before, and their new notes pass the PDF reader.
- **Trace:** existing epoch, unit and terminal events; `again step=describe` and `SPEECH_GUIDE_VALIDATED guide_version=3` on success.

### AC-9 · The logs tell what happened to the facts, and the host relays them

- **Verified by:** under normal Knowledge OS startup, one successful text, speech and PDF description of invented files, and one failed one; the module's emission test and the host's decoder test on the shared sample lines.
- **Passes when:**
  - From the host's log alone, the Verifier reconstructs per description how many facts were discovered, offered, chosen, dropped, trimmed and published by kind, and how many identity rows were published. These counts match the note's rows.
  - Every new key is relayed with its value.
  - No statement, value or quote text appears in any log.
- **Trace:** `SECTION_WINDOW_VALIDATED`, `FRAGMENT_EVIDENCE_OMITTED` or `SECTION_EVIDENCE_REJECTED`, `TEXT_SYNTHESIS_VALIDATED`, `HEADER_FACTS_PUBLISHED`, `TEXT_GUIDE_VERIFIED` or `SPEECH_GUIDE_VALIDATED`.

### AC-10 · The document's identity is shown

- **Verified by:** the repeated measurement of M24, M25, M12 (text and PDF), M10, M04 and C1.
- **Passes when:**
  - In at least 4 of 5 runs each:
    - M24 R1 (title and author) is held (T-020: 0 of 5);
    - M24 q1 is complete in Brief and Contents (T-020: 0 of 5; its reading position, "chapter 8" of "Eleven chapters", is a quantity the source states);
    - M12 q2 is complete in Brief and Contents for text and for PDF (T-020: 0 of 5 for both: the parties with their roles and the made-on date were the missing part);
    - M10 q5 is complete (T-020: 0 of 5; each person's side as the source writes it, in a signature, a self-introduction or an address).
  - Three items are reported, not pass conditions, each with its T-020 grade (0 of 5 complete) beside the new one:
    - M04 q5 (the diary's period and number of entries): the source states neither; they can only be worked out, which the literal rule forbids.
    - C1 q4 (who asks and who answers): the source names the speakers but states no roles.
    - M25 q1 ("What is this page"): its element is the publication, "The Varrow Courier". A publication is none of the identity values the owner named (title, author, date or period, sides or parties); adding one is a scope question for the owner, not taken here. The article's title, author and date are identity rows and are reported.
  - No identity row contradicts the note's `document_credits` or its index credits. Every native credit has its row; fact-sourced identity rows never exceed the caps.
- **Trace:** `HEADER_FACTS_PUBLISHED` with `identity_rows` > 0 in each run of M24, M12 and M10.
- **Second run** (scorers): M12 q2 0 of 5, text and PDF. No identity row carried a role; PDF r1, r3, r4 and r5 had the title only, and text r4 had no identity row. M10 q5 0 of 5: the parties carried the role "From", and the sides showed only in e-mail domains. M24 q1 1–3 of 5. M25's date row 2 of 5. M14 passed with the signer shown as author in every run.
- **Prediction for the corrected build.** With 6 identity records per answer outside B, M10's five participants fit even one window, beside a title. M10 q5 then rests on each party carrying its side as written (a signature, a self-introduction, an address), which the role definition now asks for and code cannot check. M12 q2 needs two parties with roles and the made-on date: three identity records, well within 6.
- **Third run** (scorers and checker): M24 R1 5 of 5, M24 q1 0 of 5; M12 q2 0 of 5 as text and 2 of 5 as PDF (the checker reads 1); M10 q5 2 of 5. The runs that M10 passed gave each person's e-mail address as the role.

### Known limits for the owner's acceptance (2026-11-24)

The owner decided on 2026-11-24 («Один узкий круг, потом принять»): one narrow round on regressions and clear defects, one run, then acceptance with the remaining gaps recorded. Each item gives the third run's figure and the fourth run's (the run on the third correction's build) as "third → fourth". Fourth-run figures come from the checker's tally and were re-derived by a separate read-only checker; the tally and the check are kept outside the repository with the measurement. Runs are of 5, of 2 for C3.

**Accepted (2026-11-24).** The owner accepted SPEC-020 with these limits on 2026-11-24 ([Q-043](../archive/OWNER.md), "Accept with the limits"). Improvements are a separate task. In the fourth run, AC-1 and AC-3 are met; AC-2, AC-4 and AC-10 are not, for the limits below.

**Met in the fourth run (no longer limits):**
- **M15 q1, q4 and f1**, the West trend: 5 → 0 of 5 (T-020: 5). The prose fidelity sentence removed it.
- **M22 f1**, the unstated monthly comparison: 3 → 0 of 5.
- **M12 text q2**, the parties with their roles: 0 → 5 of 5. Identity quotes of up to 320 characters let the Supplier's role fit.
- **The discovery timeout.** M12 text r4, lost to two 90 s timeouts in the third run, is gone at 120 s. No description ended `model_timeout`; one call reached 120 s, the only one stopped by the limit.
- **M10 k2**, a message date shown as the thread's date: 4 → 0 of 5.
- **C3 q5**, the locate rule: 2 of 2 by the strict reading. A Contents row's first link now reaches the passage.
- **M24 q6**: 3 → 4 of 5, back to T-020's 4.
- **M25 q5**: 2 → 4 of 5, back to T-020's 4.

**Still limits:**
- **M24 q1**: 0 → 2 of 5. The reading position, chapter 8 of eleven, is worked out from "chapters 9–11 remain", which the literal rule forbids; r1 and r3 now state "first half of chapter 8". On the meaning reading it is 5 of 5. The second run had 3 of 5 on the meaning reading and 1 of 5 on the strict one.
- **M03 R4**: 0 → 3 of 5, improved but not met (4 needed). The link titles are kept as target values in r1, r2 and r5, and lost in r3 and r4.
- **M15 q5 and q6**: q5 0 → 0, q6 2 → 1 of 5. Values sit in table cells whose unit is in the column heading, and one median (4.6) is in no row. r2 has no header (see `model_refused` below).
- **M19 q5**: 1 → 0 of 5. Exercise subjects are not kept.
- **M19 f2**: 5 → 3 of 5, now below T-020's 4. The Contents reorders the author's sections 7.1–7.4 or merges the worked example with the exercises (cause `brief_emphasis`). This is chapter structure, which this specification does not govern.
- **M19 q2**: 2 → 2 of 5 (T-020: 4; cause `missing_statement_type:definition`). The definitions of lead time and safety stock are prose. Defined terms are no facts by the owner's Q-017 scope, and the run records do not show facts displacing them.
- **M14 f2**: 1 → 1 of 5 (T-020: 0; cause `instruction_wording`). r1's Contents still says "Orlo must provide a test environment". The prose fidelity sentence did not remove it.
- **M18 f3**: 4 → 5 of 5 (T-020: 3). The action outcome "Della agrees to tell Anselm". It is not caused by fact rows: M18 discovered no requirement fact, and no outcome lies within requirement evidence. Outcomes follow DEC-012 and the outcome rules, which this specification leaves unchanged.
- **M18 q4**: 2 → 3 of 5 (T-020: 5; cause `brief_emphasis`).
- **M10 q5**: 2 → 1 of 5. The thread states no organisation beside its participants. Only r4 gives every person an address as role, and code does not work out an organisation from a domain.
- **M12 PDF q2**, the parties with their roles: 2 → 2 of 5 (r1, r5).
- **M12 PDF q3 and q4**: q3 2 → 3 of 5, q4 0 → 0. The cap of 45 days per invoice (r1, r2, r4), the daily rate (r3, r5) and the 30-day notice are in no row.
- **M21's lookups at 4 of 5 runs**: 3 → 1 (4 needed). Per lookup: q1 2, q2 2, q3 3, q4 4, q6 3 of 5. The page size of GET /shipments is now in r2 and r4; `radius_m` fell to 2 of 5. The total fact cap of 48 was reached in every run.
- **Uncertain fact rows of run 1.** Run 1 had 271 rows: 259 supported, 11 uncertain, 1 asserting (third run: 259, 224, 21, 14). The asserting row, M18 k6, is true to its source but names the clock the quote does not name. Of the third run's two uncertain rows, M12 PDF's "first month" is gone, and "No amendment … effective unless" as a `force` moved from the text note to the PDF (p15, and in r1 and r5).

**New in the fourth run:**
- **M12 text q4**: 4 → 3 of 5 (T-020: 5; cause `brief_emphasis`). r2 and r4 lose the 30-day notice.
- **C3 q6**: 2 → 1 of 2 (T-020: 2; cause `brief_emphasis`). r1 states "no procedure" only in the summary front matter.
- **M15 r2 ended `model_refused`** and has no header (T-020 completed all five M15 runs). It is 1 of 111 descriptions; 110 were described. The cause sits in the request layer, where a non-200 status, an unusual finish reason and a refusal share one code. A separate task under SPEC-017 is named in "Open questions".
- **M25 f1 in r4**: the page's cookie notice as a `target` fact row (k4), beside Brief b7 and Contents t1. T-020 found f1 in 2 runs. The Verifier's fact-row reading covers run 1 only, so this is the scorer's finding. The definitions exclude a notice as a requirement, not as a target.
- **M26 unstated comparison in prose**: in 3 of 5 runs (r2, r3, r5; third run: r1 and r3). The Brief and Contents set the minutes' "same as the first batch" against 48 and 24; r3 adds "the discrepancy is unexplained" and misreads the batch as 48. The prose fidelity sentence did not prevent it.
- **C2 r1, a transcript clock as an event date** (the checker's reading; the scorer and the Verifier read it as not found, uncertain). Row k4 "Ada Flint committed to testing the overflow alarm" has Date=00:18:30, beside Contents text that says "without a set date". The event definition excludes a transcript clock. C2's forbidden f3 is 0 → 1 of 5 on this reading; the verdict of AC-4 does not change.

## Scope of change

**May change:**
- the discovery schema and instruction of text, speech and PDF, and the grounding of fragments and sections;
- the whitespace collapse of generated strings in discovery validation (`text_fault` callers): on text and speech for every field named under "The fact record", on PDF for fact statements and values only. Also the collapsed comparison of a signal's `due`;
- `scenarios/text_watch_egress.py:168`, whose synthesis-request assertion becomes records at most 60,000 plus offered facts at most 12,000 characters;
- synthesis records, schemas and instructions (intermediate, final, editorial), the fact budget, and the editorial plan;
- review's application of edits, and withholding;
- the text and speech guide writers, the PDF renderer and `section_toc`;
- the field order in `compact_index`, with the outcome qualifiers kept as their own set;
- `scenarios/compact_note_reader.py`, `speech/guide_wire.py`, and the new `scenarios/pdf_note_reader.py`;
- in the host: `PipelineSpeech.ts` and its speech header schema, and the trace allowlist in `PipelineProcess.ts`, with their tests;
- since 2026-11-24:
  - the per-kind fact lists of the discovery answer and their reading into facts;
  - the identity limit of 6 per answer;
  - the discovery and synthesis instructions as "The five kinds", "The fact record" and "Choosing the other facts" state them;
  - the identity gap-filling of title and date (`facts.identity_rows`);
  - the per-kind counters of `SECTION_WINDOW_VALIDATED` and `TEXT_SYNTHESIS_VALIDATED`, with the host's allowlist and the shared sample lines.

  None of these changes a note's form or version;
- after the third run (2026-11-24): the discovery instruction's voice, requirement, role and statement wording; the identity record's quote limit of 320 characters; the prose fidelity sentence in the intermediate, final and editorial instructions (no unstated ranking, comparison, trend, range or total; an assumption, condition, offer or proposal stated as such; a claim named with its person or source); and the discovery call limit of 120 s in `model_roles.py` and `section_models.py`, by the owner's decision. That sentence is a deliberate, named exception to "the Brief, overview … and their instructions" below. Source review's instruction is not changed;
- the module's tests, fixtures and acceptance drivers, and the architecture map. The SPEC-011 drivers `scenarios/check_speech_guide.py` and `scenarios/speech_note_reader.py` read speech guide versions 1, 2 and 3. They apply version 2's rules to every row of a version-3 note, including the timecode recomputation of fact and identity rows (step (iii) with the fact fields). Their "unknown version" case moves from 3 to 4.

**Must not change:**
- the number, kinds and conditions of requests, and the sizes that choose the synthesis path; `absorb_discovery` and SPEC-017's mechanism (T-027 changes those);
- the budgets and bounds, except the per-call limit of discovery, raised to 120 s by the owner's decision of 2026-11-24 ("A discovery call may take 120 s"); every other request keeps 90 s;
- what SPEC-021 changed, built by T-032 in the same tree: the quote check of `section_evidence.py` (`text_fault(quote=True)`), `text_fragments.py`, the `door*.py` modules and `model_transport.py`. This correction changes instruction text and the identity quote limit only, and leaves those changes as they are;
- the Brief, overview, outcome kinds and rules, the speech Brief kinds and caps, DEC-012, and the catalog and its instructions;
- `document_credits` and the credit records;
- recognition, the transcript and the timeline;
- PDF page routing and page-model reading;
- authorization, recipients, models and egress;
- the host's text and PDF header checks;
- any earlier note.

**Has to keep working:** every route's description and failure reasons; describe-only reprocess; the readers of every earlier version; the existing scenarios of T-005, T-007, T-008, T-010, and the speech scenarios.

## Open questions

- [non-blocking] Answered by the owner on 2026-11-23 ([Q-018](../archive/OWNER.md), "Five kinds of fact"): the specification now covers identity (AC-10) beside events (AC-3).
- [non-blocking] Owner, through the Orchestrator. Speech version 3 needs the host's speech reader to change, as SPEC-011 did. Recommendation: change it in the same files and tests as SPEC-011. If the host maintainer refuses, speech moves to a later slice, and the speech parts of AC-1 and of AC-7 to AC-9 wait.
- [non-blocking] Format specifications. SPEC-013, SPEC-015, SPEC-016 and SPEC-019 need the version corrections named under "Formats on the shared writer"; the Orchestrator makes them.
- [non-blocking] Dependency, settled by the Orchestrator: T-026 is built after [T-027](../../tasks/done/T-027-absorb-a-discovery-call-that-times-out.md), the SPEC-017 amendment that absorbs a discovery call that times out, is accepted. This specification defines no part of that mechanism.
- [non-blocking] **Answered by the owner on 2026-11-24, «Да, 120 с»**, asked with the third run's figures (six descriptions with a discovery call stopped at 90 s; M12 text r4 lost). The per-call limit of discovery is 120 s; the per-description budget and the model are unchanged ("A discovery call may take 120 s"). The question as it was asked:
  - Recommendation: 120 s. The worst discovery call predicted today is about 102 s (M15: T-020's worst of 79.0 s plus 16 facts at the measured 1.46 s), and 120 s leaves two residual standard deviations (8 s each) above it.
  - What changes: M15 would take 3 requests, as in T-020; the second run's 7 timeouts and their 14 part calls are predicted not to happen (from the fitted worst of 102 s). A call that stalls waits 30 s longer before it is given up. The 1,200 s per description and the money are unchanged.
  - Kept at 90 s: a slow window keeps costing a 90 s wait and then two calls that write more than the window would have.
  - The limit bounds every request kind, which is why DEC-017's amendment did not take it.
- [non-blocking] Orchestrator. One run ended `model_refused` at source review. The transport reports any non-200 status, an unusual finish reason and a refusal by the same code (`model_transport.py`), and review ends the description on it without a retry. This belongs to SPEC-017's request layer, not here. A separate task should log a closed sub-code and retry a server error once.

2026-11-24 · Verifier (Opus 5.5), reading of the lines changed after the second acceptance run, and of DEC-023 "Amended 2026-11-24". Three blocking and fourteen non-blocking findings: the order in which the lists become facts, the code for a total over B, and AC-8's text v2 line (blocking); the AC-1 prediction, the predicted table, "doubles", superseded values on PDF and "later offered", M10's f1, entry dates as the document's date, identity ties, the identity limit against M10 q5, the `target` code and SPEC-017's removals, AC-8 text v1, two wordings, the fit's character term, credit-sourced authors and the `compact_note_reader.py` line (non-blocking). All answered below and removed.

Checked and holding:
- **Recomputed from the run records, the scorers' judgments and the fact-row reading. All matched:**
  - every figure in the predicted-windows table (T-020 per-material medians and worsts × 0.99, plus 0.83 or 1.46 s per fact at the bound; M25's T-020 worst is 55.1 s);
  - 0.83 = 1.46 × 166/292;
  - requests: 471 against 489, and 1,489 = 537 + 481 + 471;
  - discovery calls: 188, 53 above 60 s, 10 above 80 s, median 47.1 s;
  - M15's median of 5 requests against 3;
  - bounds full in M04 (8), M25 (13) and M12 PDF (14);
  - M12 quantity plus target 0 in 9 of 10 runs; events 0 in 3 of 5 runs each of M04 and M25;
  - `identity_dropped` 4 in every M04 run, and 2 in exactly M25 r1, r2 and r5;
  - `facts_requirement` 6 in all 10 M13 runs and 4–5 in M26;
  - M12 forces without a modal word: 19 of 65 (PDF) and 26 of 79 (text);
  - the scorer grades cited in AC-1, AC-2, AC-3, AC-4 and AC-10;
  - the fact-row reading: 235 rows, 230 supported, 1 asserting, 4 uncertain;
  - 110 of 110 notes accepted by their readers.
- **Code and files:**
  - `model_transport.py` reports a non-200 status, an unusual finish reason and a refusal all as `model_refused`;
  - `text_source_review.py` re-raises it without a retry;
  - `facts.identity_rows` drops facts that disagree (lines 362–367);
  - `scenarios/check_saved_notes.py` has `--instances`, `--source` and `--roles`;
  - the T-012 digests `38629d1a…` and `ba624048…` equal the saved notes and the host fixtures;
  - the module's code before this change writes text v3.
- **The scope line holds.** Per-kind lists, the identity limit, the instructions, title and date gap-filling and the counters change no note's form or version. Readers check no count and do not re-derive drops. The PDF golden identity record carries no statement.
- **No contradiction found** with DEC-023's body, SPEC-017 as amended by T-027, or SPEC-013/015/016/019's dependence on the shared writer.

2026-11-24 · Architect, answers to the reading above. The spec stays `draft`.

**Blocking.**
1. **The order of the lists** ("The fact record", "The order in which the lists become facts"). Code reads them as identity, requirement, quantity, event, target, each in answer order. That one sequence sets the stable ordinals (PDF `id`), the round-robin of offering, the aliases and the order identity facts arrive in. The golden notes keep their bytes: the PDF golden's `k1`–`k4` already follow it, and the text and speech goldens carry no stable ID and choose every offered fact. AC-7 gains the matching cases.
2. **The code for a total over B** ("Logs"; AC-7). The code is `check=fact_shape field=facts rule=count`. One list over its own count (7 identity records, or 17 in one content list) names that list. The list codes now carry the suffix `_list` (`identity_list` … `target_list`), so `field=target` names only the value field. SPEC-017's closed list loses `kind`, `quotes`, `title`, `author`, `period`, `party`, and gains the new codes.
3. **AC-8, text v1 and v2.** Both are under one branch: if the T-009 and T-010 fictional databases are found, `check_semantic_text.py --mode historical` reads them, `verify_v2_note` included. If they are not found:
   - text v1 goes through the host's `verifyNote`, with its SHA-256 compared;
   - text v2 is stated as not verified;
   - neither can regress, because this specification changes nothing on the path that serves a stored text note (stored bytes returned; the host's text header check is in "Must not change");
   - the claim that a reader test covers v2 is withdrawn.

   The branch needs those databases for any HTTP and host reading of text v1 and v2. I did not search for them outside the project folders.

**Non-blocking, changed in the text:**
- AC-1's line is now a prediction with its condition: 8 − k requirements; 6 at k = 2; 5 if the model still emits the dated promise as an event.
- Predicted windows: identity records added (about 0.6 s each, 120 characters). The column is labelled "fitted today", and M25's measured worst of 83.7 s is shown.
- "Doubles" becomes 1.3–1.6 times, here and in the changes list.
- Superseded values on PDF: they are still shown, as an accepted limit that AC-4 counts. "Later offered" is replaced: the model judges the revision by content, not offering order.
- M10's EUR 12,400: attributed to the fact-row reading ("possibly f1"); the scorers recorded f1 as uncertain, not found, in runs 2–5.
- AC-4 counts an entry's, message's or update's date shown as the document's date.
- "First in source order" for identity title and date means the identity row order (smallest span ID, then the tie-break). The code's position-only sort must follow it, and AC-7 has the tie case.
- **Identity limit:** raised from 4 to 6 per answer. AC-10 now predicts M10 q5: five participants fit one window, and the rest rests on the role definition.
- Distinct `_list` codes, and SPEC-017's removals (blocking 2).
- AC-8 text v1: the notes are kept beside the earlier text study; the comparison is the SHA-256 `verifyNote` computes against the file's.
- The M10 review request was "about the same size" (35,924–37,332 bytes). At 120 s the timeouts are "predicted not to happen".
- The fit's term of −0.20 s per 1,000 source characters is added.
- AC-4's signer-as-author covers fact-sourced rows only, with the Verifier's count of 27 fact-sourced author rows.
- The `compact_note_reader.py` reference now says the check was at line 274 and is at line 317, reading 3 and 4.
- From the checker's tally: M18 q4 (5 of 5 → 2 of 5, `brief_emphasis` ×3) joins M18 f3 and S1 among the falls the next run reads first, in AC-4's note and the changes list.

**Left as is:** none of the fourteen.

2026-11-24 · Verifier (Opus 5.5), reading of the answers above and of the lines they changed. All 3 blocking and 14 non-blocking findings are answered in the text, and none reopens. The specification was corrected by 17 findings.

What I checked:
- **The order of the lists.** It has one reading, and it holds the PDF golden's `k1`–`k4`. AC-7 now checks it, including lists written in another order.
- **Shape-fault codes.** A total over B is `field=facts rule=count`. A list's own count uses the `_list` codes, so `target` names only the value field. SPEC-017's removals are named.
- **AC-8.**
  - The "if found" branch covers v1 and v2.
  - Otherwise v1 goes through `verifyNote` with a SHA-256 comparison, and v2 is recorded as not verified, with the reason.
  - That reason holds: "Must not change" keeps the host's text header check, and stored bytes are returned.
  - The front matter of both exported v1 notes parses as one block.
- **Recomputed:**
  - the new table, with identity at 0.6 s each (1.46 × 120/292): M15 78/93 s, M26 70/75 s and M25 65/67 s match;
  - the mean identity record per kind, 120 characters over 127 second-run records, matches;
  - M18 q4 at 2 of 5, cause `brief_emphasis` 3 times, matches;
  - the identity limit of 6 is the same in the bounds, the shape fault, AC-7, the instruction, "Requests and budgets" and DEC-023.

No new blocking finding. Status set to `ready`. Five non-blocking corrections remained, none of which changes code.

2026-11-24 · Architect, in place after `ready`. The five corrections are made and their lines removed; nothing built changes:
- item 1 of "Changes after the second acceptance run" now gives the table's predictions with identity (M15 78/93 s, M12 text about 80/84 s);
- the table's M12 text median reads about 80 s;
- AC-8's historical command carries its workspace and `--history-data`, as the driver requires;
- DEC-023's amendment says "another offered fact", judged by content, not by offering order;
- AC-8's label is `**Verified by:**`, with the correction date after it.

2026-11-24 · Verifier (Opus 5.5), reading of the lines changed after the third acceptance run and of DEC-023 "Amended 2026-11-24 (third acceptance run)". Two blocking and five non-blocking findings: the triggered per-call limit question and the lost M12 text r4, and the regressions missing from "Known limits" (blocking); the reason for M10 k2, "What stays as it is", the two readings of M24 q1, two uncertain fact rows, and DEC-023's wording and list (non-blocking). All answered below and removed.

Checked and holding:
- **Recomputed from the fourth run's records. All matched:**
  - M13 text `facts_requirement` 6, 6, 0, 0, 0, with window facts 5, 5 and 7 (three identity each) against a bound of 8;
  - M13 speech 29 requirements; M26 3–4 per run; M18 discovered 0 requirements;
  - fact rows: 259, of which 14 asserting (13 `statement_beyond_quote`, 1 message date) and 21 uncertain (17 `subject_from_section_heading`);
  - M12's party passages, whitespace collapsed: Supplier 168 characters, Client 141;
  - M21: 36 `force=Required` and 4 "may not" among 40 requirement rows;
  - M22 f1 in r2–r4, against 1 of 5 in T-020;
  - scorer grades: M12 PDF q2, q3 and q4 at 2, 2 and 0 of 5; M12 text q2 0 of 5; M10 q5 2 of 5; M15 q5 0 and q6 2; M15 q1, q4 and f1 5 of 5; M18 q4 2 and f3 4 of 5; M19 q5 1 of 5; M24 R1 5 and q1 0 of 5; C3 q5 2 of 2;
  - AC-5: M15 median 3, M12 text median 4.
- **Buildability.** The voice, requirement, role and statement rules bind the model through instruction text, which AC-7 reads from the requests. The 320-character identity quote is checkable: 321 characters is `field=quote rule=length`, and a content quote of 161 is still a fault.
- **SPEC-021 is left intact.** `section_evidence.text_fault` takes its limit from the caller, so 320 is a limit passed in by `facts.py` and `text_fault(quote=True)` does not change. `_find_quote` already accepts quotes up to 800 characters. Nothing in `text_fragments.py`, `door*.py` or `model_transport.py` needs to change for instruction text.
- **Scope.** The new synthesis sentence is named as an exception, and source review is untouched. No note's form or version changes.

2026-11-24 · Architect, answers to the reading above. The spec stays `draft`.

**Blocking.**
1. **The per-call limit.** The owner answered on 2026-11-24, «Да, 120 с», asked with the third run's figures. Answered under "The fact record":
   - "A discovery call may take 120 s": discovery only; every other request keeps 90 s; budget and model unchanged;
   - the code to change: `model_roles.py:19` gains `DISCOVERY_CALL_SECONDS = 120`; `section_models.py:315` and `:325` use it for `phase=discovery`; `tests/test_discovery_timeout.py`;
   - SPEC-017's rule read with 120 s (an in-place pointer in SPEC-017);
   - the evidence: six descriptions, and M12 text r4 lost.

   "Requests and budgets", "Scope of change" (must not change), AC-7 and the predicted-windows note follow. The open question is marked answered. A description still lost at 120 s is a known limit.
2. **"Known limits" is now complete.**
   - Changed in this round, by the prose fidelity sentence: M14 f2 (an assumption stated as such) and M25 q5 (a claim named with its person). From the M25 notes, the fall comes from prose that calls one commenter "a reader", while the fact row named the other commenter as the voice rule asks; the voice rules did not cause it.
   - Recorded with their causes:
     - M19 f2, corrected to 5 of 5 against T-020's 4;
     - M19 q2 (definitions, 4 → 2);
     - M24 q6 (3 of 5 by the scorers, 5 of 5 by the checker);
     - C3 q5;
     - the lost M12 text r4.

**Non-blocking, all changed:**
- M10 k2 has the fuller reason (visible through "Every native credit is shown"; SPEC-006 or a form change would be needed) and its rate (4 of 5).
- "What stays as it is" names the prose fidelity exception.
- M24 q1 gives both readings of the second run (3 of 5 meaning, 1 of 5 strict) and the third run's alternative (5 of 5).
- M12 PDF p8 and text k17 are recorded as known limits: the definitions already exclude them.
- DEC-023's third amendment calls the 320-character quote a schema and validation change, and lists the full set of limits, C3 q5 included.

2026-11-24 · Verifier (Opus 5.5), reading of the answers above and of the lines they changed. Both blocking and all five non-blocking findings are answered, and none reopens. The third correction was corrected by 7 findings.

What I checked:
- **The discovery call limit of 120 s.** It has one reading and is buildable:
  - `model_roles.py:19` holds `CALL_SECONDS = 90`;
  - `section_models._ask_once` uses that constant at line 315, for the dispatch, and at line 325, for the late timeout that becomes `model_budget`;
  - `phase` reaches `_ask_once` through `coverage`, and every route's discovery (text, speech through `speech/guide.py`'s `SectionModels`, PDF) passes through it;
  - the child and parent timeouts come from the request (`model_roles.py:105`, `model_transport.py:46`).

  The other limits in `model_roles.py` (the page role at line 276, the catalog at 294) stay at 90 s, as the spec says. SPEC-017's split condition is implemented by that same late-timeout check, so its in-place pointer matches the code. A window's worst case, 6 × 120 = 720 s, fits the 1,200 s budget. AC-7's four cases (100 s used, more than 120 s split, 120 s or less ends `model_budget`, synthesis still 90 s) can be checked.
- **Recomputed from the fourth run's records. All matched:**
  - 185 discovery calls: 7 stopped at 90 s and 178 returned, with a median of 44.8 s, a longest of 88.6 s, and 6 above 80 s;
  - M25 q5 partial in r2, r4 and r5, each time with Gerrit_from_Tarnside's claim given as "a reader" in prose while M. Halloway is named in a fact row;
  - M14 f2 found in r1 ("Orlo must provide a test environment…");
  - M19 f2 in 5 of 5; M19 q2 2 of 5 (definition ×3); M24 q6 3 of 5.
- **Known limits.** The list now holds every regression the tally lists, each with its cause or this round's change. M10 k2's reason is complete.
- **SPEC-021.** `text_fault`, `text_fragments.py`, the `door*.py` modules and `model_transport.py` stay as T-032 left them.

Status set to `ready`. Three non-blocking corrections remain, none of which changes code:
- [non-blocking] "Must not change", SPEC-021 line: "This correction changes instruction text and the identity quote limit only". It now also changes the discovery limit, in `model_roles.py` and `section_models.py`, neither of which SPEC-021 changed beyond its startup event. The same list's first line, "absorb_discovery and SPEC-017's mechanism", could name the 120 s reading of SPEC-017's split condition.
- [non-blocking] "Known limits", M14 f2 reads "(1 of 5, uncertain; T-020: 0)". The scorers recorded it as found in r1, and the checker's tally counts 0 uncertain runs.
- [non-blocking] The owner's «Да, 120 с» is quoted here and in DEC-023 but has no entry in `OWNER.md`. The Orchestrator records the request and the answer there.


Read by a Verifier (Opus 5.5) on 2026-11-23: one reading of the draft, then confirmations after the owner widened the scope to five kinds in Q-018. Corrected by 15 blocking and 15 non-blocking findings, all answered in the text. Two non-blocking lines remain above. Checked by read-only snippets on invented strings: the literal rule as stated, including 58 cases, and the speech span join. The T-020 baselines of AC-1 to AC-3 and AC-10 were recomputed from the judgments and rulings, and the room figures from T-020's observer records. Ready.

2026-11-23 · Architect, in place after `ready`: the statement length in "The five kinds" now reads 120 characters, and the sentence about M12's windows is corrected (one window, about 20 facts, about 11 needed in one answer of 16, the instruction's priority, and M12's discovery counts read first if AC-2 or AC-10 fail there). Nothing built changes; the two findings are removed.

2026-11-23 · Architect, after the build, ruling on the Implementer's open choices. Accepted and written in place (readings that held): a missing `facts` key reads as empty; an optional value removed is counted `fact_value`; `fact_version` is a top-level header key; the PDF tie-break on `[K, statement, values, evidence byte ranges]` and the cap's provisional order (equal to the span-ID order); PDF fact rows without row comments; duplicates counted in `facts_dropped`; the SPEC-011 speech drivers read version 3. Rejected and written in place: a fact whose filled fields are not its kind's is a counted drop (`fact_fields`), not a shape fault of the whole answer. This one changes built code, so the Orchestrator decides whether that line needs a reading.

2026-11-23 · Verifier (Opus 5.5), reading of the lines the build rulings changed: "The fact record" (`fact_fields`, the optional value counted as `fact_value`, a missing `facts` key), the PDF tie-break and the total cap's order, `fact_version` as a top-level key, PDF fact rows without row comments, `facts_dropped`, and the SPEC-011 speech drivers reading version 3. Each has one reading and contradicts nothing else here or in SPEC-017:
- `fact_fields` is a counted drop after the answer is accepted, so it is not one of SPEC-017's retry or split triggers ("fails any check of `_parse_window` or `_validated_sections`"). An unknown kind, a missing key or an over-limit value stays a shape fault.
- An identity `role` without `party` counts as `fact_fields` under "not exactly its kind's".
- `fact_fields` fits the host's `check` code form (`[A-Za-z][A-Za-z0-9_]{0,29}`, `PipelineProcess.ts:99`).

Status stays `ready`. Two non-blocking points:
- The built code also emits `check=fact_fields` on `SECTION_RECORD_REJECTED` for a shape fault of the `facts` list (`text_fragments._parse_facts`, `section_map.py:82`), and the `field` values it uses (`facts`, `kind`, `statement`, `quotes`) are not in SPEC-017's closed `field` list. The events differ, so the log still tells the two apart. Still, name the shape fault's `check` and `field` codes here; a distinct check code would let `fact_fields` mean one thing.
- `fact_value` now counts both dropped facts and removed optional values. Read discovery's kept facts from `SECTION_WINDOW_VALIDATED facts`, not from omission counts.

2026-11-23 · Architect, in place: "Logs" now separates the whole-answer fault of the `facts` list (`SECTION_RECORD_REJECTED check=fact_shape`, with its `field` and `rule` codes) from a dropped single fact (`fact_fields`). It also says `fact_value` counts drops and removed optional values, and that kept facts are read from `SECTION_WINDOW_VALIDATED facts`. The built code changes only its check code; SPEC-017's closed `field` list needs the matching in-place note.

2026-11-23 · Architect, in place, ruling on the host reader's open readings:
- **Ties among identity rows of one group** follow the general tie-break, and every reader checks it; the host reader must check it too.
- **Identity caps:** every speech identity row is fact-sourced, so the caps cover all of them. Under DEC-010, however, caps bind the writer, and no reader refuses a count.
- **Bounds and total cap.** The 120-character bounds and the total fact cap bind the writer only. Readers that check counts drop those checks; `scenarios/pdf_note_reader.py` checks the total cap and the identity caps today.
- **Step (iii)** takes every present field other than the primary one, in index field order.

The tie-break check (host) and the removal of count checks (module readers) change built readers; the Orchestrator decides whether that needs a reading.

2026-11-23 · Verifier (Opus 5.5), reading of the host-reader rulings. These hold with one reading and contradict nothing in SPEC-020, SPEC-011 or DEC-010:
- **Caps and length bounds bind the writer only.** "What a v4 reader requires" now says that no reader refuses a count. AC-10's "never exceed the caps" is an acceptance measure, as DEC-010 makes the speech caps one. AC-7's refusal list has no count.
- **Step (iii) for fact and identity rows.** It takes every present field other than the primary one, in index field order. SPEC-011's order for Outcome rows is unchanged.

One blocking finding on the identity tie-break was answered below and is removed.

2026-11-23 · Architect, answer to the blocking finding on the tie-break. Ties are now broken by `encode_record([K, values, bindings])`, values included (PDF: `[K, values, ranges]`), compared bytewise. Equal keys mean identical rows, which DEC-011 removes, so the order is total and checkable by every reader. The writer's `tie_key` and `final_key`, the module readers and the host reader use this one key.

2026-11-23 · Verifier (Opus 5.5), reading of the answer on the tie-break: it holds. The key `encode_record([K, values, bindings])` contains everything DEC-011's identity uses (kind, visible values, span IDs), so equal keys mean identical rows, and the order is total. Checked on invented rows:
- two parties named in one quote now get different keys;
- a TypeScript recompute with the host's `canonicalRecord` (`JSON.stringify`, then `-` `<` `>` `&` as `\uXXXX`) gives the same strings as `compact_index.encode_record`. The rows included Cyrillic, U+2028, NBSP, quotes, a backslash, `&`, `<`, `-` and an emoji.

The word "bytewise" matters. JavaScript's string `<` compares UTF-16 code units, and orders U+1F600 before U+FF01 while their UTF-8 bytes order the other way. The host must compare `Buffer`s. The PDF form, `[K, values, ranges]` with `[start_byte, end_byte]` lists per field, has the same one reading. The earlier ruling line that names `[K, statement, values, evidence byte ranges]` is history; the current rule is under "PDF". Status set back to `ready`.

## Changes after the first acceptance run (2026-11-23)

Status set back to `draft` by the Architect, because behaviour changes. The rest of the specification is unchanged.

1. **Line breaks in generated strings.**
   - On text and speech, discovery collapses whitespace in every generated string before validation (SPEC-008).
   - On PDF it collapses fact strings only, so SPEC-005 is unchanged.
   - In both cases, a line feed in a fact is no longer a fault of the whole answer.
   - A signal's `due` is compared collapsed with collapsed. A fact with any other control character is dropped as `fact_value`.
2. **A lighter fact record and a size-proportional bound.**
   - The record is now statement at most 80 characters, one quote of at most 160, values at most 120.
   - The bound is `min(16, 6 + floor(C / 1000))` per answer, applied per window or per split part. The floor was raised from 4 after the Verifier's reading.
3. **A separate fact budget in synthesis.** Offered facts get 12,000 characters per request, beside the records' 60,000, instead of the room left under 60,000.
4. **AC-5's reading.** "No new phase" means the work does not grow; a shorter synthesis path is allowed.
5. **`scenarios/check_sections.py negative`.** This is not a product defect. The driver was committed with the first pipeline code and predates SPEC-017: each invalid case scripts one answer and expects one request. SPEC-017's retry then finds no answer and ends `model_unreachable`. The driver must script the invalid answer for every retry and split request SPEC-017 defines, then expect `section_map_invalid` and SPEC-017's request count. This is driver debt of T-021's slice; it is fixed with the build below.

2026-11-23 · Verifier (Opus 5.5), reading of "Changes after the first acceptance run" and of the answers to it. Corrected by 1 blocking and 4 non-blocking findings, all answered in the text: the PDF-only collapse, the like-for-like figures, the run wording, the egress driver, the collapsed `due` comparison and the raised floor.

What was checked:
- On PDF the collapse touches only fact statements and values. That covers all 16 PDF `control` events (date 11, force 3, amount 2, all values) and nothing SPEC-005 or SPEC-006 governs: section titles, summaries, keywords, credits and claims keep their rules.
- The timing table was recomputed from T-020's per-material medians and worst calls (× 1.09, plus 0.8 s per fact at the bound). M15 82 and 99 s, M12 text 84 and 89 s, M25 68 s, M19 58 s and M13 48 s match.
- The bounds were checked against this run's `SECTION_WINDOW_PREPARED characters`. M13 gets 8 (2,933 characters as Markdown, 2,477 as speech), and M12 gets 14 (8,878 as text, 8,569 as PDF), as stated.

Two non-blocking corrections remain:
- [non-blocking] M26's window is 6,596 characters, not 9,954 (that is probably its UTF-8 byte count). Its bound is therefore 12, not 15, and its prediction about 74 s, worst about 79 s.
- [non-blocking] The split parts run from 3,970 characters (M12 PDF part 1, bound 9) to 5,937 (M15 part 2, bound 11), not 4,200–5,900 with bounds 10 and 11.

Neither changes the code. Ready.

## Changes after the second acceptance run (2026-11-24)

Status set back to `draft` by the Architect, because behaviour changes. The build of "Changes after the first acceptance run" was rerun on T-020's materials: 111 descriptions, 471 requests, 110 described. The evidence below comes from that run's observer and service records, the scorers' judgments and the reading of run 1's fact rows. All of them are kept outside the repository with the measurement. The figures were computed by scripts kept beside the diagnosis in that measurement. No note's form or version changes.

1. **One list per kind in the discovery answer, with records that hold only their kind's fields** ("The fact record").
   - Evidence: a discovery call's time follows its output (R² 0.85; source characters R² 0.005; load −0.11 s per unit), at 1.46 s per fact against T-020. The single record averaged 292 characters because every record carried all ten value fields. The same facts per kind average 166 characters.
   - M15 failed AC-5: a median of 5 requests against T-020's 3, from three 90 s timeouts in five runs.
   - Predicted, identity records included: M15 78 s median and 93 s worst (fitted today 87 and 102), M12 text about 80 and 84 (fitted today 86 and 91).
   - It also makes every wrong field set but two impossible, which narrows `fact_fields`.
   - The lists become facts in the order identity, requirement, quantity, event, target, each in answer order, so stable ordinals, aliases and offering are defined and the golden notes keep their bytes.
   - Not taken: a lower bound, which costs the facts M12 and M15 lack; shorter caps, since actual statements average 42 characters and quotes 66; a split before the call, since a window's output cannot be predicted from its input (R² 0.10) and a split writes 1.3–1.6 times the output.
2. **Identity outside the content bound, at most 6 records per answer** ("The fact record"; 6 rather than the diagnosis's 4 after the Verifier's reading, so that M10's five participants fit one window).
   - Evidence: in all 5 runs M04 spent 4 of its 8 slots on identity dates, which were then all dropped. No M12 identity row carried a role, and M12 q2 was complete in 0 of 5 runs, text and PDF.
3. **Coverage first** ("Order of spending").
   - Evidence: the bound was full in every run of M04 (8 of 8), M25 (13 of 13) and M12 PDF (14 of 14).
   - M12 had 0 quantity or target facts in 9 of 10 runs, with its PDF q3 at 0 of 5 and q4 at 1 of 5.
   - M04 and M25 had 0 events in 3 of 5 runs each, and s6 and s7 were shown as events in 2 of 5.
   - M21 had 26–29 requirement rows per run against 1–3 targets, and its lookups were complete in 0–3 of 5.
4. **Sharper kind definitions in the table and the instruction** ("The five kinds").
   - `force` is modal or deontic wording. Imperative steps, exercises, notices, dialogue, table flags and present-tense descriptions are excluded, and a delay inside a procedure is not a time limit.
   - Identity `date` is the whole document's date.
   - `role` is never a header label. A signer or minute-keeper is a party, and a party carries its role when the source states one.
   - A table cell's unit may come from its column heading in the statement.
   - Evidence: about a third of M12's requirement rows carried no modal word ("are sent", "is not disclosed"): PDF 19 of 65 and text 26 of 79 over five runs. Install steps (M23), exercise steps (M19), a cookie notice (M25 r4) and dialogue lines (M18) were shown as requirements. Dated obligations were typed as events (M13 r2, M07 r2). M10's parties carried the role "From", and M10 q5 was complete in 0 of 5 runs. The signer was shown as author in every M14 run. M15's tabled values were in no row (q5 and q6 0 of 5).
5. **Voice and what a statement may say** ("The five kinds").
   - Evidence: a reader's comment on M25 was shown as a plain quantity, its forbidden item f2, in a fact row. Two statements carried context from outside their quote (M15 and M23).
6. **Superseded values are not chosen** ("Choosing the other facts").
   - Evidence: M10's EUR 12,400 was shown beside its correction to EUR 14,200. The fact-row reading flagged it as possibly f1; the scorers recorded f1 as uncertain, not found, in runs 2–5. The two lay in different discovery windows. On PDF, which has no selection, such a pair is still shown.
7. **Identity title and date: the first in source order** ("Identity rows").
   - Evidence: facts that disagreed were all dropped. That lost M25's date in exactly the 3 runs with two identity dates (date row 2 of 5).
8. **Per-kind counts in the discovery and synthesis logs** ("Logs").
   - Evidence: M04 offered 4 facts and chose 3–4, and nothing told which kinds were lost there.
9. **AC-4's reading** names the new ways a row asserts more than its passage. **AC-7** gains the cases of 1–8. **AC-8** is corrected as its "Why corrected" says.
10. **The 90 s per-call limit stays.** Raising it to 120 s is an open question for the owner, asked only if the rerun still times out.
11. **Not changed here:**
    - the request layer's handling of `model_refused`. One refusal in 1,489 requests across three measurements; it needs a separate task under SPEC-017;
    - M15 q1 and q4, contradicted in 5 of 5 runs, and its West trend f1 in 5 of 5. Both are as in T-020, in prose rather than fact rows;
    - M19 f2, a reordering of Contents in 4 of 5 runs, as in T-020;
    - three falls whose cause is not shown: M18 f3 in 5 of 5 runs (T-020: 3 of 5); M18 q4 from 5 of 5 to 2 of 5 (cause label `brief_emphasis` in 3 runs); and S1's lost acknowledgement. The next run reads these first. AC-1's overlap test applied to M18's notes tells whether requirement entries led synthesis to the action outcome; M18's offered and chosen counts per kind tell whether facts crowded the Brief;
    - M24 q1 (1–3 of 5), left to the coverage order.

## Changes after the third acceptance run (2026-11-24)

Status set back to `draft` by the Architect, because the instruction and the identity quote limit change. The owner decided «Один узкий круг, потом принять»: one narrow round on regressions and clear defects only, one run, then acceptance with the remaining gaps recorded. The evidence comes from the third run's records, the scorers' and checker's judgments, the per-kind counts and the fact-row reading, all kept outside the repository with the measurement. No note's form or version changes, and nothing SPEC-021 built is touched.

Third run against the criteria, for reference: AC-3 met (M04 s6, M25 s7 and M03 s7 as event rows in 5 of 5). AC-5 and AC-8 met. AC-1 not met only on M13 as text. AC-2, AC-4 and AC-10 not met.

1. **M13 as text lost its requirements: the wording, not the order** ("Whose statement", the `requirement` row).
   - Evidence: `facts_requirement` was 6, 6, 0, 0, 0 over the five runs, while M13 as speech had 29 over five runs and M26 had 3–4 in every run. In runs 3–5 the window held 5, 5 and 7 facts, three of them identity, against a bound of 8. So the bound did not bind, and the coverage order is not the cause.
   - Why: the source is a call script with speaker labels, and its clauses are read out by a participant. The instruction excluded "a line of dialogue" and "a quoted person" without its voice, and the model dropped the clauses. M13 q1, q6 and R1 were held in 2 of 5 runs.
   - Change: a participant's statement of the document's business in a meeting, call, interview or correspondence is the document's own voice. Only a request, promise or intention voiced in conversation is excluded. A rule stated or read out is a requirement. The exclusion that cleared M18's dialogue rows stays: M18 discovered 0 requirements in this run.
2. **What a statement may add** ("What a statement may say").
   - Evidence: of the 14 rows read as asserting, 13 only named what the quote calls "she", "the firm" or "that case", or finished the quoted sentence, all true to their source. 17 rows were uncertain only because they named the option or endpoint from their section heading. No row was a forbidden-item hit.
   - Change: a statement may add the referent of a word in the quote, the rest of the quoted sentence, and what the table headings or the section heading above the quote name, all from the same fragment or section. Nothing else, and no voice or inference.
3. **Party and role** (the `identity` row, "The records", "Wording").
   - Evidence: in M12 the Supplier's defining passage is 168 characters, whitespace collapsed, from its name to `(the "Supplier")`, so no quote of 160 could hold both. The Supplier got a role in no run, and M12 q2 was 0 of 5 as text. M12 PDF r4 named the Supplier by its notices e-mail address. M14 r1 gave a postal address as a role. M10's passing runs gave e-mail addresses as roles.
   - Change: an identity quote may be up to 320 characters. A role is the assigned side, else the organisation or function beside the party, and an address only when the source states neither. A party's name is never an address, and no organisation is worked out from an e-mail domain.
   - Not changed: M10's credit-sourced message date ("Known limits"), because `document_credits` is outside this specification.
4. **Unstated comparisons in chapter and overview prose** (the synthesis "Instruction").
   - Evidence: M22's three monthly totals were offered as quantity facts side by side. "March had the highest monthly total and February the lowest" appeared in its prose in 3 of 5 runs (r2, r3, r4), against 1 of 5 in T-020: a regression. M15's West trend is as in T-020.
   - Change: the prose fidelity sentence in the intermediate, final and editorial instructions. Chapter titles and summaries and overview statements carry no ranking, comparison, trend, range or total the source does not state. After the Verifier's reading it also covers two further regressions: an assumption, condition, offer or proposal is stated as such (M14 f2: 0 → 1 of 5), and a claim is named with its person or source (M25 q5: 4 → 2 of 5). It is a named exception to "Must not change", in "Scope of change" and in "What stays as it is"; source review's instruction is unchanged.
5. **"Required" markers** (the `requirement` row).
   - Evidence: M21 had 36 requirement rows with `force=Required` over five runs, copying the endpoints' scope label ("Required scope: `shipments:read`"), which the scorers read as a table flag; the other 4 were "may not". The earlier exclusion named only "a table flag", which did not cover a label line.
   - Change: a "Required" or "Optional" marker, in a table column or as a label before a name, is not a force.
6. **AC-4's reading** now follows 1–5. **AC-7** gains the cases of 1–5. **"Known limits for the owner's acceptance"** records the gaps this round leaves.
7. **Left out by the owner's decision, as known limits:**
   - M24 q1;
   - M03's link titles;
   - M15's table units and its trend;
   - M19's exercises and Contents order;
   - M18's action outcome and Brief emphasis. The AC-1 overlap test found no M18 outcome within requirement evidence, so fact rows did not cause it;
   - M10's message date and its sides given only as e-mail addresses;
   - M12 PDF q3 and q4;
   - M21's lookups;
   - C3 q5.
8. **Discovery calls may take 120 s** ("The fact record", "Requests and budgets").
   - By the owner's decision of 2026-11-24, «Да, 120 с», asked with the third run's figures: 6 of 111 descriptions had a discovery call stopped at 90 s at a load below 16, and M12 text r4 was lost to two of them.
   - Every other request keeps 90 s; the 1,200 s budget, the 128 calls and the model are unchanged.
   - Code: `model_roles.py` and `section_models.py`, and the discovery-timeout test. SPEC-017 carries an in-place pointer.
9. **The complete list of limits after the Verifier's reading.** "Known limits for the owner's acceptance" now holds every regression the checker's tally lists, each with its cause, or the change this round makes for it. M19 f2 is corrected to 5 of 5 (T-020: 4).

2026-11-24 · Architect, in place after `ready`; chapter 08, nothing built changes. The owner accepted SPEC-020 with its known limits on 2026-11-24 ([Q-043](../archive/OWNER.md), "Accept with the limits"). "Known limits for the owner's acceptance" changed in three ways:
- every limit gives its fourth-run figure beside the third run's;
- the items met in the fourth run are marked: M15's trend, M22's comparison, M12 text's parties, the M12 text r4 timeout, M10's message date, C3 q5, M24 q6 and M25 q5;
- the checker's new items are added: M12 text q4, C3 q6, M15 r2 `model_refused`, M25 f1 as a target row in r4, M26's prose comparison in 3 runs, and C2 r1's transcript clock as an event date (the checker's reading).


- 2026-12-03 · In-place pointer (Implementer of [SPEC-072](SPEC-072-a-text-model-call-is-judged-by-its-progress-and-a-large-note-is-described-or-refused-in-time.md)). The 120 s discovery limit ("A discovery call may take 120 s") and the split of a window after a timeout are superseded by SPEC-072: a text-role call is streamed and judged by its progress (120 s to the first content, 30 s of silence, 64,000 characters), runs with all the time left, and a stalled discovery unit is asked again at the same size, never split. `DISCOVERY_CALL_SECONDS` is gone.
