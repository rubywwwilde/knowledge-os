# Owner: mdfy-pipeline

## Grants

The standing rules on what agents may do on this module, gathered on 2026-12-14 from the records that set them; this
section adds no permission. A grant for one case (an example, a source, a consent) stays in its own entry below. Where
this copy and its source differ, the source holds; the repository's and this module's `AGENTS.md`, a later entry and the
assignment may narrow it.

- **Who and where:** the repository's instructions apply in this module (this module's `AGENTS.md`). All work goes to
  `main`; a finished task is committed on `main` and pushed to `local` and `origin` only after the human approves it; a
  release is made only when the human asks (the repository's "Version control"). One writer per record when two sessions
  work here (this module's `AGENTS.md`, "Project records").
- **Before a commit:** a review, by two reviewers on different models where two can run, and a check that runs the app
  as the person will use it, on a copy of their kind of data at their size, in a real browser, each by an agent that did
  not write the change; a change after either goes through both again; a change that alters nothing that runs needs the
  review alone (the repository's "Before a commit").
- **Dependencies:** agents install exactly what the committed lock records (`uv sync --locked`, `uv run --locked`, `pnpm
  install --frozen-lockfile`) and never change the set: a new or regenerated lock is a step the owner runs or allows
  ([Q-042](#q-042--decision--closed--may-agents-install-from-the-committed-lock)).
- **Data:** fictional fixtures for development and acceptance; credentials stay in the process environment (this
  module's `AGENTS.md`, "Trust") and never enter project records (`methodology/05-owner.md`, "Secrets"), logs or
  checked-in evidence; logs and evidence carry identifiers, counts and reason codes, never document contents, personal
  identities or machine paths (this module's `AGENTS.md`, "Trust"); the repository holds no machine, user, path or setup
  of any one machine (the repository's "What the repository holds").
- **The deployed instance:** its records and reports carry counts only, and an agent reads its content only on the
  owner's word (SPEC-081, amendment 11). A kept Harness diagnostics file is opened only on the owner's word for that
  named file, given in the conversation and recorded in the task (date, file, purpose) before it is read; what is read
  is copied into no record, repository or evidence
  ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md), amendment 12, part
  5).
- **Stop:** when authority for a step ends or is unclear, the affected work stops and the question comes here
  (`methodology/05-owner.md`).

## Q-001 · decision · closed · Adopt the project baseline for the first implementation

- **Created:** 2026-11-20
- **What is needed:** Review the [vision](VISION.md), [target architecture](../architecture/DESIGN.md) and [roadmap](ROADMAP.md) as one baseline for the module.
- **Options:** Adopt the draft and scope the first host-to-pipeline file conversion, or name the change to the boundary, contract or first outcome that should be made before implementation.
- **Recommendation:** Start with a real caller submitting a fictional PDF, following its events, reading the Markdown and restarting the same file. Use the host-owned original throughout the first integration, as settled in DEC-002.
- **Blocks:** The first implementation task.
- **Review feedback (2026-11-20):** The owner endorsed the pipeline flow with the source-handling correction recorded in DEC-002. The vision, target design and first integration now use path-only input and read the original in place.
- **Owner's answer:** 2026-11-20, in conversation (translated): “This part needs editing. The rest seems good.” After the correction was recorded: “Good, then let’s synchronize the project documents according to the methodology and decide specifically what we will do next, step by step.”
- **Done after the answer:** Recorded DEC-002 and adopted the corrected vision, target pipeline and roadmap as the planning baseline. The next deliverable is the first host-to-PDF round trip under R-01. Code delivery and publication are separate from this decision.

## Q-002 · decision · closed · Prioritize the watched TXT and Markdown route

- **Created:** 2026-11-20
- **What is needed:** Choose the next input-format slice and the place of MCP parity in the roadmap.
- **Owner's answer:** 2026-11-20, in conversation (translated): “Let’s take TXT and Markdown as the next slice, using synthetic examples and ones I’ll also provide, and leave MCP in the backlog for now. Synchronize the roadmap and prepare a galaxica-m specification for the entire route from the Knowledge OS folder to enriched Markdown.”
- **Done after the answer:** Updated the roadmap and scoped the text route. Synthetic fixtures can be prepared immediately. The owner will supply examples separately; their selection and the permitted processing are recorded outside the repository.

## Q-003 · access · closed · Supply text examples for the watched-folder check

- **Created:** 2026-11-20
- **What is needed:** When convenient, identify the TXT and Markdown examples privately and specify the permitted processing for each.
- **Options:** Provide the files outside the repository. A full enrichment run uses the model and recipient authorized for those files. A local conversion-only run can verify intake and text preservation.
- **Recommendation:** Choose ordinary examples you would actually put into the watched folder, so the results can be judged against your use case.
- **Blocks:** Only the corresponding private acceptance run. The specification, development and fictional acceptance can proceed.
- **Owner's answer:** 2026-11-20, in conversation (translated): The answer is recorded outside the repository.
- **Done after the answer:** Both privately authorized examples were processed and exported. The raw TXT was refused as invalid UTF-8 before any model request. Its one legacy-encoded copyright character was transcoded in a staging file outside the repository. Reverse conversion reproduced the original bytes. The exported TXT note identifies the staged UTF-8 version. See the [acceptance evidence](../../scenarios/T-008-watched-text-and-markdown.md).

## Q-004 · decision · closed · Prioritize meaningful navigation and synthesis for text

- **Created:** 2026-11-20
- **What is needed:** Select the next outcome after the private TXT and Markdown runs.
- **Owner's answer:** 2026-11-20, in conversation (translated): “Record this in the project documents and prepare the next slice specification under galaxica-m: fragments for chunking, thematic contents and a header that captures the meaning. Include different types of conversations and our transcript in acceptance.”
- **Done after the answer:** Recorded the direction in the vision and the [roadmap](ROADMAP.md). The [specification](../specs/SPEC-008-fragments-topics-and-synthesis.md) is checked on fictional conversations and on a real transcript outside version control. This decision commissions preparation of the slice. Source-specific model access for the transcript remains limited to its existing grant.

## Q-005 · decision · closed · Commission a compact single-note conversation slice

- **Created:** 2026-11-21
- **What is needed:** Decide how readers and downstream consumers receive the conversation guide and source evidence.
- **Owner's answer:** 2026-11-21, in conversation (translated): “Record this in the project documents and prepare the next slice specification under galaxica-m. The output is one compact Markdown without duplicate quotes. Include different types of conversations and our transcript with the same six questions in acceptance.”
- **Done after the answer:** Recorded the single-file direction and commissioned [the compact text specification](../specs/SPEC-009-compact-source-linked-markdown.md). The earlier source and provider scope (recorded outside the repository) and its frozen evaluation remain applicable. Development and integration are separate from this planning request.

## Q-006 · decision · closed · Specify speech from watched audio and video

- **Created:** 2026-11-21
- **What is needed:** Choose the next format slice and its end-to-end acceptance examples.
- **Owner's answer:** 2026-11-21, in conversation (translated): “Prepare the next slice specification under galaxica-m: audio and the audio track of video from the Knowledge OS folder to compact Markdown with timecodes. Include a WhatsApp voice note, a long call and video in acceptance. Leave frames for later.” The owner requested log-driven validation and isolated responsibilities in manageable files.
- **Done after the answer:** Commissioned the [watched speech specification](../specs/SPEC-010-watched-speech-to-timed-markdown.md). This is planning authorization. Implementation, private recording access and integration retain their respective gates.

## Q-007 · decision · closed · Develop and run the watched speech slice

- **Decision needed:** Proceed with the reviewed speech route and run the watched examples.
- **Owner's answer:** 2026-11-21, in conversation (translated): “Pass it to development. Run the whole route from the Knowledge OS folder on a WhatsApp voice message, a long call and a video. Show the resulting Markdown, check the timestamps, and use the logs to establish where processing resumed after the failure on the long call.” Consent for the recording is recorded outside the repository.
- **Done after the answer:** Started implementation and private local acceptance under [T-011](../../tasks/active/T-011-watched-speech-to-timed-markdown.md). The meeting and video fixtures contain fictional speech. Integration remains a separate owner decision.

## Q-008 · decision · closed · Adopt the roadmap to complete file-to-Markdown delivery

- **Created:** 2026-11-23
- **What is needed:** Agree on the remaining work for high-quality Markdown and transfer continuation to Claude Code.
- **Owner's answer:** 2026-11-23, in conversation (translated): “Yes, let's record this in the roadmap and hand the work over to Claude.”
- **Done after the answer:** Recorded the [completion roadmap](ROADMAP.md) and the [first task](../../tasks/active/T-012-improve-timed-note-reading.md). Improve speech guidance on fixed recognition output first. Coordinate version-specific result retrieval with the host maintainer in parallel. Select the exact format list before claiming first-release coverage. Use the note contract to establish downstream readiness.

## Q-009 · decision · closed · Choose what a visible timecode says

- **Created:** 2026-11-23
- **What is needed:** In the new speech guide each entry shows one to three playback timecodes in place of dozens of `§N` links. Choose what the reader sees on each one. The [draft specification](../specs/SPEC-011-readable-timed-speech-guide.md) is written for the first option.
- **Options:** (a) The playback range alone, such as `0:41:07–0:41:52`; the entry's own sentence says what is heard there. Code derives it from the evidence, any reader can recompute it, and no new model text is added. (b) The range and a fixed word chosen by code that says why this place is shown, such as the main passage, a later return, or where the deadline is named. Still no model text; one more rule for the reader to check. (c) The range and a short phrase written by the model. The most readable, and it adds text that needs its own evidence check and cannot be recomputed by a reader.
- **Recommendation:** (a) from the Architect: it keeps the guide exact and small. If two or three timecodes on one entry prove hard to tell apart in the comparison, (b) adds the distinction without a model.
- **Blocks:** The specification becoming ready, if the answer is (b) or (c): the rendering and the reader's check change.
- **Owner's answer:** 2026-11-23, in conversation, to the question "What should a timecode in the guide show: the time only, or the time and a caption?" (translated): "Only the time."
- **Done after the answer:** Option (a) stands: a visible timecode is the playback range alone, derived by code. The draft specification already says so; its open question on the label is closed by this answer at the next change of the draft.

## Q-010 · access · open · Describe a private multi-speaker recording again from its recognized text

- **Created:** 2026-11-23
- **What is needed:** The comparison of the new guide uses the recording already recognized: no new recognition, the same six questions. To build the new Brief and Contents the transcript text goes once more to the text model. A comparison on a real recording outside version control needs the owner's approval; only counts and verdicts enter the repository.
- **Options:** Approve one or more repeated descriptions of that recording with the same text model, or name another, or keep the comparison to invented recordings only.
- **Recommendation:** Approve with the same model.
- **Blocks:** Only the private comparison run. The specification, development and acceptance on invented recordings can proceed.
- **Owner's answer:**
- **Done after the answer:**

## Q-011 · decision · closed · Pass the readable speech guide to development

- **Created:** 2026-11-23
- **What is needed:** Your word to build from the [reviewed specification](../specs/SPEC-011-readable-timed-speech-guide.md), and your view of the pass mark it proposes for the comparison on the private multi-speaker recording.
- **Options:** (a) Build it as written, the guide first and the repeated description of a stored recording last; the invented recordings are accepted first, the private multi-speaker recording once Q-010 is answered. (b) Build only the guide now and leave the repeated description for later; the comparison on the private multi-speaker recording then waits with it. (c) Name what to change first.
- **The proposed pass mark for the private multi-speaker recording:** four of the six questions are answered completely from the Brief and Contents alone. The other two ask who said or owns something; without speaker labels they may stay incomplete only in that. Each entry shows a median of at most two timecodes, and the note is smaller than today's.
- **Recommendation:** (a). The repeated description is also what lets every recording already processed get the new guide without being recognized again.
- **Blocks:** Development of T-012.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Pass the specification to development — yes, or changes first?" (translated): "Yes, pass it on."
- **Done after the answer:** Development started under [T-012](../../tasks/active/T-012-improve-timed-note-reading.md) in the recommended order: the guide on invented recordings first, the repeated description of a stored recording last ([T-013](../../tasks/done/T-013-describe-a-stored-recording-again.md)). The owner named no change to the proposed pass mark for the private multi-speaker recording; the Orchestrator reads the answer as leaving it as proposed and will show the measured result against it. Integration and the commit remain the owner's separate word.


## Q-012 · decision · closed · Decide how the guide treats an instruction spoken in a recording

- **Created:** 2026-11-23
- **What is needed:** In the invented meeting a speaker tells the others what to do ("use the south pier", "read the marker aloud"). Nobody accepts it and nobody is named. The guide today lists each such instruction in Outcomes as a task, and in one of two descriptions three of the four Brief entries went to tasks, leaving no room for the conditional proposal. Choose how such an instruction is shown.
- **Options:** (a) Describe it in the Brief and Contents as an instruction; a task appears only when someone accepts the work or it is assigned to a named person or role as work after the moment. This is the rule notes made from text already follow. (b) Keep listing every spoken instruction as a task.
- **Recommendation:** (a) from the Architect: it leaves the Brief room for promises, proposals and open questions, and keeps "task" for work somebody actually owns.
- **Blocks:** Nothing now. The acceptance of the meeting does not forbid these tasks today; the answer changes the instruction given to the model and one expectation of the acceptance.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Show an instruction spoken in a recording as an instruction, not as a task?" (translated): "Yes, as an instruction."
- **Done after the answer:** Option (a) stands. The Architect writes it into the [speech guide specification](../specs/SPEC-011-readable-timed-speech-guide.md): a task is listed only for work someone accepts or that is assigned to a named person or role; an instruction spoken to others is described in the Brief and Contents. The instruction to the model and the meeting's expectation in the acceptance follow from that text.

## Q-013 · decision · closed · Choose the order of the next input formats

- **Created:** 2026-11-23
- **What is needed:** The owner wants format converters built in parallel by separate teams of agents, apart from the work on enrichment quality. To start them right after the current work is committed, the first formats have to be named.
- **Options:** (a) The order proposed in the roadmap: standalone images and scans, then DOCX and PPTX. (b) Another order.
- **Recommendation:** (a): images and scans reuse the page reading already built for PDF; DOCX and PPTX reuse the text description path.
- **Blocks:** The start of the format work.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Which formats first — images and scans plus DOCX and PPTX as the roadmap says, or another order?" (translated): "As in the roadmap: images and scans, then DOCX and PPTX."
- **Done after the answer:** Recorded in the [roadmap](ROADMAP.md) under the first-release formats. A read-only reconnaissance maps how a format is added today and which files every format touches; from it an Architect writes the contract a format converter must meet, so that each format is built in its own working copy. The start waits for the commit of the current work, which is the owner's separate word. Visual evidence from video, and whether CSV, HTML, calendar and chat exports are needed, stay undecided.

## Q-014 · decision · closed · Ask the host maintainer for one table of formats in the server

- **Created:** 2026-11-23
- **What is needed:** Today every new format edits five pipeline files of the server by hand: the folder watcher, the queue, the client, the result check and the log filter. The reviewed [converter contract](../specs/SPEC-013-one-registration-per-format.md) proposes to change those five files once so that each reads one table of formats; a later format then adds its own file and one line in that table and no longer edits the maintainer's files. The log filter keeps dropping unknown fields. Those files are the host maintainer's code, so the change needs his agreement. Please relay the question or say how you want it put to him.
- **Options:** (a) He agrees: the table is built as the last slice of the contract, after the module side. (b) He declines or wants it later: that slice is dropped, and each format edits his five files under his review; formats still build side by side on the module side, and their host edits are known merge points.
- **Recommendation:** (a) from the Architect: it is what lets formats be built at the same time without touching the same lines of the server.
- **Blocks:** Only the last slice of the contract. The first four slices change nothing in the server and can start once the current work is committed.
- **Owner's answer:** 2026-11-24, chosen option «Таблица, я согласую»: build the one table of formats in the server (option a); the owner obtains the host maintainer's agreement himself.
- **Done after the answer:** 2026-11-24, the owner, in conversation: «Даю согласие и слово на комит» — the agreement for the one table of formats in the server is given, so slice 5 of the contract is built (option a), after slices 1–4.

## Q-015 · decision · closed · Measure today's enrichment on kinds of content not yet measured

- **Created:** 2026-11-23
- **What is needed:** The study of how enrichment should adapt to content ([T-016](../../tasks/active/T-016-decide-how-enrichment-adapts-to-content.md)) ends with a recommendation to measure before building: run today's flow, unchanged, on about eighteen invented materials of kinds never measured — a contract, a specification, a report with figures, fiction, a reference manual, a chat, an email thread, a to-do list, a daily note and others — plus one book-length text, with questions and expected items fixed before any run. About 450 to 550 model requests on invented material, by estimate.
- **Options:** (a) Run the measurement now. (b) Read the study first.
- **Recommendation:** (a): it changes no code and tells which gaps are real before anything is built.
- **Blocks:** The choice of what to build for enrichment.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Start the measurement of today's flow on 18 invented materials?" (translated): "Yes, start it."
- **Done after the answer:** Started as [T-020](../../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md). The four principles the study proposes (faithfulness as a gate, one header skeleton for all sources, adaptation kept apart from formats, no router yet) were not put to the owner as a decision and are not decided by this answer.

## Q-017 · decision · closed · Choose which kinds of facts the header learns to keep first

- **Created:** 2026-11-23
- **What is needed:** The measurement of today's enrichment ([T-020](../../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md)) on 18 invented kinds of content: 2 pass as the protocol is written (a stand-up, a commercial proposal), 4 under the alternative reading (plus a to-do list and an email thread); 15 were needed for "the general flow is enough". Three controls and four very short inputs pass. Most failures are facts the header has no place for. Four kinds of fact are each missed on two to five different kinds of content: an event with its date ("the supplier corrected the invoice on 12 March"), a quantity ("EUR 14,200", "500 requests per minute"), the force of a requirement ("must", "should", "may") and a navigation target with its value ("the default timeout is 30 s, in section 4"). The protocol's rule for adding a fact type has two readings: counted per kind of content, no type qualifies; counted across kinds, these four qualify.
- **Options:** (a) Teach the general header these four kinds of fact in one change for all content, then repeat the same measurement on the same materials. (b) Add nothing yet; first fix the other causes the measurement found (which Brief rows are emphasised, instruction wording, cookie and site text taken as content). (c) As (a), plus the other gaps seen on one kind each: document identity (title, author, date, period), parties and defined terms of a contract, steps of a procedure.
- **Recommendation:** (a), from the Orchestrator: the four are general kinds of fact, not genres, so one change of the shared header serves every kind of content, which is the one-mechanism rule; the repeat measurement costs about 540 requests and shows whether the change helps without lowering what passes now. (c) widens the change before the first four are proven.
- **Blocks:** The specification of the next change to enrichment.
- **Owner's answer:** 2026-11-23, in conversation, to the question "What should the header learn first?" with the choices (a) four kinds of fact, (b) other causes first, (c) four kinds plus document identity, parties, terms and steps (translated): "Four kinds of fact."
- **Done after the answer:** Opened [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md): one change of the shared header for all content — an event with its date, a quantity, the force of a requirement, a navigation target with its value — specified by an Architect, then built, then the same measurement repeated on the same materials. Options (b) and (c) are not chosen; their gaps stay recorded in T-020's report.

## Q-018 · decision · closed · Keep "an event with its date" or take the document's identity instead

- **Created:** 2026-11-23
- **What is needed:** The choice in Q-017 rested on the Orchestrator's statement that events with their dates were lost on five kinds of content. A Verifier read every item the measurement had labelled "event" against its gold card: none of the 7 items (34 run-item pairs) is a dated event. Three ask for the document's identity or scope (a book's title and author; a diary's period and number of entries), one for the sides of an email thread, one for who asks and who answers, one for a contract's parties and the date it was made, one for a greeting. The label was wrong in the measurement's scoring and was not caught by the figure checks, which checked counts, not labels. Real dated events do appear in the materials (a council vote on 18 March, a meeting at 15:00, a contract's longstop date), but they were not what failed. Requirements, quantities and navigation targets are unaffected.
- **Options:** (a) Keep the four kinds as chosen; events are judged on the few dated events the materials hold. (b) Replace "event with its date" by the document's identity: title, author, date or period, and the sides or parties. (c) Five kinds: the four chosen plus the document's identity.
- **Recommendation:** (c), from the Orchestrator: identity is the gap the measurement actually shows on five kinds of content, and it is one general kind of fact, not a genre; dated events stay because they are real and cheap to keep once the mechanism exists. (b) if the header should stay smaller.
- **Blocks:** The scope of the header change ([T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md)); its specification is being corrected meanwhile on points that do not depend on this answer.
- **Owner's answer:** 2026-11-23, in conversation, to the question "What should the header keep instead of 'an event with its date'?" with the choices (a) the four kinds as chosen, (b) replace events by the document's identity, (c) five kinds: the four plus the document's identity (translated): "Five kinds of fact."
- **Done after the answer:** [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md) now covers five kinds of fact: an event with its date, a quantity, the force of a requirement, a navigation target with its value, and the document's identity (title, author, date or period, sides or parties). Its Architect specifies the identity kind in SPEC-020.

## Q-019 · decision · closed · Let the header facts change the host's reader of speech notes

- **Created:** 2026-11-23
- **What is needed:** The header change the owner chose ([Q-017](#q-017--decision--closed--choose-which-kinds-of-facts-the-header-learns-to-keep-first), [Q-018](#q-018--decision--closed--keep-an-event-with-its-date-or-take-the-documents-identity-instead); [SPEC-020](../specs/SPEC-020-the-header-keeps-five-kinds-of-fact.md)) shows the facts in recordings too, as a new version of the speech guide (3). The Knowledge OS server checks every speech note it receives against the versions it knows (1 and 2), so it must learn version 3 — a change in the server's speech reader and its tests, the same kind of change the speech guide version 2 made earlier today. The server is the host maintainer's code.
- **Options:** (a) Change the server's speech reader as for version 2; recordings get the facts with text and PDF. (b) Leave the server as it is for now; text and PDF get the facts, recordings later, after the host maintainer agrees.
- **Recommendation:** (a), from the Architect and the Orchestrator: it is the same files and tests as the version-2 change, and recordings are where requirements lose their force today.
- **Blocks:** Only the speech part of [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md); the module side and text and PDF are built meanwhile.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Change the server's check of speech notes so recordings get the facts too?" with the choices (a) yes, change it, (b) later, text and PDF first (translated): "Yes, change it."
- **Done after the answer:** The host's speech reader learns speech guide version 3 with fact rows as part of [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md), in the same files and tests as the version-2 change.

## Q-020 · decision · closed · Choose how HEIC photos are decoded

- **Created:** 2026-11-23
- **What is needed:** The [images specification](../specs/SPEC-014-standalone-pictures-and-scans.md) decodes pictures with Pillow. HEIC photos need pillow-heif, whose binary wheels are GPLv2 because they bundle the x265 codec; Knowledge OS names no licence yet.
- **Options:** (a) pillow-heif. (b) The decoder built into macOS through pyobjc, MIT-compatible, about 30 more lines, macOS only. (c) No HEIC for now, with a stable refusal.
- **Recommendation:** (a), unless Knowledge OS is to be distributed on terms that conflict with GPLv2; then (b).
- **Blocks:** Only the HEIC decoder of the images format.
- **Owner's answer:** 2026-11-23, in conversation, to the question "HEIC photos: decode them with pillow-heif (GPLv2), the macOS decoder, or not yet?" (translated): "pillow-heif."
- **Done after the answer:** The images specification keeps pillow-heif as its HEIC decoder. If a licence is later named for Knowledge OS that conflicts with GPLv2, the macOS decoder is the recorded fallback.

## Q-021 · decision · closed · Send speaker notes and hidden slides to the text model

- **Created:** 2026-11-23
- **What is needed:** The [PPTX specification](../specs/SPEC-016-read-pptx-slides-from-their-xml.md) keeps speaker notes and hidden slides in the note. Whether they also go to the text model for the Brief, Contents and keywords.
- **Options:** (a) Yes, together with the slide text. (b) Only visible slide text goes to the model; notes and hidden slides stay in the note only.
- **Recommendation:** (a): speaker notes often carry the meaning of a slide.
- **Blocks:** The eligibility rule of the PPTX note.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Presentations: give the text model the speaker notes and hidden slides together with the slide text?" (translated): "Yes, give them."
- **Done after the answer:** The PPTX specification marks speaker notes and hidden slides eligible for the text role.

## Q-022 · decision · closed · Leave Word comments, headers, footers and author names out of the note

- **Created:** 2026-11-23
- **What is needed:** The [DOCX specification](../specs/SPEC-015-docx-to-source-linked-markdown.md) proposes that reviewers' comments, headers and footers are not in the body and are only counted in the header, that author and last-editor names are never stored, and that tracked changes are shown as accepted text.
- **Options:** (a) As proposed. (b) Also keep comments, as a separate block.
- **Recommendation:** (a): the note holds the document's own text and no personal data from file properties.
- **Blocks:** The DOCX body rules.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Word: leave comments and headers/footers out of the body (counted only), store no author names, show changes as accepted — right?" (translated): "Yes, like that."
- **Done after the answer:** The DOCX specification stands as proposed on these points.

## Q-016 · decision · open · Decide what a recording near the two-hour maximum needs to convert

- **Created:** 2026-11-23
- **What is needed:** The pipeline accepts recordings up to 120 minutes and gives conversion 20 minutes. With the accelerator switched on, an invented recording of 113 minutes converts in about 7 minutes, also on a busy machine. On the processor alone it does not fit: it stopped at the 20-minute limit about three quarters of the way through (214 to 244 of 277 parts) and the file got no note. So the stated maximum is reachable only with the accelerator, and nothing in the log says whether the accelerator is in use. (Corrected on the day it was written: the first wording blamed a busy machine. That was wrong — the acceptance driver had removed the accelerator setting, and the slow runs were processor-only runs.)
- **Options:** (a) Let the conversion limit grow with the length of the recording, so that a long file also converts on the processor alone, more slowly. (b) Keep the limit and state the requirement: the accelerator for recordings over about 80 minutes. (c) Lower the accepted maximum to what converts on the processor alone.
- **Recommendation:** (b) for now, from the Orchestrator, together with a log field that says whether the accelerator is in use: where the deployment has the accelerator the limit is not what stops a long recording; (a) is the choice if recordings must also convert on machines without one. Either change touches an accepted specification, so an Architect writes it before any code.
- **Blocks:** Nothing now.
- **Owner's answer:**
- **Done after the answer:**

## Q-023 · access · closed · Try the new formats on owner-supplied examples

- **Created:** 2026-11-23
- **What is needed:** The picture, DOCX and PPTX converters were accepted on invented files only. Whether they hold on real material needs real examples.
- **Options:** (a) A local run without a model, counts only. (b) Also read the notes and use the cloud page model on a few examples.
- **Recommendation:** (b), with only counts and findings entering the repository.
- **Blocks:** The first real-file check of T-017, T-018 and T-019.
- **Owner's answer:** 2026-11-23, in conversation: option (b). The formats were tried on owner-supplied examples outside the repository.
- **Done after the answer:** The examples were converted through the stage-A reader scenarios, without a model and then with the page model `gpt-6.1-terra`, and the notes were compared with the originals. Examples, notes and outputs stay outside the repository; only counts, reasons and findings enter the tasks.

## Q-024 · decision · closed · Give each kind of picture its own form in the note

- **Created:** 2026-11-23
- **What is needed:** On the owner's real pictures one prose description fits badly: a box-and-arrow diagram reads better as a drawn graph, and a labelled illustration (numbered callouts with a legend) repeated its legend twice and began with a list of bare callout numbers. The owner proposed Mermaid for technical diagrams and noted that pictures without a structure still need a plain description.
- **Options:** (a) The page model first names the kind of picture and returns its content as structured data, which code checks against the transcription and renders: a diagram of boxes and arrows as Mermaid built by code, a labelled illustration as a table of number, part and whether the number is drawn, a chart with numbers as a table of values, a photo or drawing without structure as prose, a text scan as its transcription; whatever fails the check falls back to prose. (b) Keep one prose description for every picture.
- **Recommendation:** (a): one mechanism for all pictures, used by standalone images, DOCX, PPTX and later PDF.
- **Blocks:** The amendment of the shared picture reading in the images specification.
- **Owner's answer:** 2026-11-23, in conversation, to the proposal "a kind of picture and a form for each kind: diagram as Mermaid, callouts as a table" (translated): "Yes, hand it over."
- **Done after the answer:** An Architect amends SPEC-014's shared picture reading; a Verifier reads it before it is built. The owner's pictures are used only for real-file checks outside version control; tests and acceptance use invented pictures.

## Q-025 · decision · closed · Convert spreadsheets: XLSX and CSV

- **Created:** 2026-11-23
- **What is needed:** Spreadsheets are not converted today; a watched `.xlsx` or `.csv` is refused as an unsupported format. The roadmap left open whether CSV and similar exports are needed in the first release.
- **Options:** (a) Build XLSX and CSV together now, while the shared picture work is pending; refuse the old binary `.xls` with a stable reason for now. (b) Wait.
- **Recommendation:** (a): XLSX reuses the guarded package reading and the chart reading built for PPTX, and the shared picture input; CSV is the simplest case of the same table rendering. The rule for very large sheets is prepared as options for the owner.
- **Blocks:** The spreadsheet format work.
- **Owner's answer:** 2026-11-23, in conversation (translated): "So, while we wait for the shared picture work, it seems we can work through Excel and CSV now."
- **Done after the answer:** Started as T-025: an Architect (Opus) writes the specification for XLSX and CSV; the old `.xls` is refused for now. How very large sheets appear in the note is prepared as options with numbers for the owner's choice.

## Q-026 · decision · closed · Show large spreadsheet sheets and read Windows-1251 CSV

- **Created:** 2026-11-23
- **What is needed:** Two choices from the [spreadsheet specification](../specs/SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md). (1) How a large sheet appears (a sheet stays whole while it is at most about 250,000 bytes, about 1,600 rows of 10 columns): (A) always the whole table — description fails from about 50,000 rows and no note at about 100,000; (B) a summary only (shape, column profile, rows 1–50 and the last 5), about 10 KB; (C) the summary followed by every row, kept in the note but not sent to the text model, up to 12 MiB — nothing lost until about 80,000 rows. (2) CSV saved by Russian-locale Excel in Windows-1251: refuse, or read it as Windows-1251.
- **Options:** as above; for (2): read as Windows-1251 when the file is neither valid UTF-8 nor has a byte-order mark, as an instance setting on by default and marked in the note header; or refuse with a stable reason.
- **Recommendation:** (C) and reading Windows-1251.
- **Blocks:** The large-sheet rule of the specification.
- **Owner's answer:** 2026-11-23, in conversation, to the questions "Excel: how to show large sheets?" and "CSV from Russian Excel is often Windows-1251: what to do?" (translated): "Summary + all rows" and "Read as 1251".
- **Done after the answer:** The specification keeps option (C); its Architect specifies the Windows-1251 fallback for CSV (deterministic, an instance setting on by default, marked in the header) in place of the refusal.

## Q-027 · decision · closed · Show spreadsheet numbers as Excel displays them

- **Created:** 2026-11-23
- **What is needed:** On an example workbook a cell formatted `0.0%` showed `68.8188223748111%` in the note, because the [spreadsheet specification](../specs/SPEC-019-read-xlsx-and-csv-into-addressed-sheet-tables.md) writes the exact stored value (15 significant digits) rather than what Excel displays (`68.8%`).
- **Options:** (a) Show the value as the cell's number format displays it. (b) Keep the full stored precision.
- **Recommendation:** (a) for readability.
- **Blocks:** The value rule of the spreadsheet format.
- **Owner's answer:** 2026-11-23, in conversation, to the question "Show cell values as Excel displays them (68.8%) instead of full precision?": "Yes, as displayed."
- **Done after the answer:** The Architect amends SPEC-019 so a number is shown as its format displays it (decimals, percent, grouping, literal text), with locale-dependent separators fixed by a stated rule so the note stays deterministic; how dates are shown and where the exact value remains (if anywhere) are stated in the amendment.

## Q-028 · decision · closed · Commit the module's work now, with the header facts still in acceptance

- **Created:** 2026-11-24
- **What is needed:** The owner's word to commit was given. The header-facts code ([T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md)) is interleaved with accepted tasks (language hint, long-paragraph cuts, retry of a rejected answer) and cannot be committed apart from them.
- **Options:** (a) Commit everything now, the header facts marked as in acceptance. (b) Commit after T-026 is accepted. (c) Commit now without pushing.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Everything now."
- **Done after the answer:** Committed on `main`, rebased onto the shared remote. Their push is the subject of [Q-029](#q-029--decision--closed--review-and-check-before-the-push).

## Q-029 · decision · closed · Review and check before the push

- **Created:** 2026-11-24
- **What is needed:** The repository's rule "Before a commit" (two reviewers on different models and a check in the running app, each by an agent that did not write the change) arrived with the rebase, after the commit was approved.
- **Options:** (a) Review and check first, then push. (b) Push now. (c) Do not push yet.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Review and check first."
- **Done after the answer:** Two reviews (Opus, Sonnet) ran; their findings led to [Q-030](#q-030--decision--closed--what-to-fix-before-the-push).

## Q-030 · decision · closed · What to fix before the push

- **Created:** 2026-11-24
- **What is needed:** The reviews found that new files wait for conversions before they appear, that a version can be lost when the worker exits, waits too long or the host restarts, that one unexpected error stops the worker for good, and that the note is shown nowhere to a person (roadmap R-05).
- **Options:** (a) Fix everything that breaks before the push; the note's delivery, retries of provider errors and the host adapter's rewrite in Effect's style follow as separate tasks. (b) Only records and small items before the push. (c) Everything, including the note's delivery.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Everything that breaks."
- **Done after the answer:** [T-032](../../tasks/done/T-032-the-hand-off-loses-no-file-and-never-blocks-the-folder.md) with [SPEC-021](../specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md); the records were rewritten to the general version the repository rule requires.

## Q-031 · decision · closed · One narrow round on the header facts, then acceptance

- **Created:** 2026-11-24
- **What is needed:** After three runs, events keep their dates in 5 of 5 runs and requirements keep their force on speech and minutes, but several quantities, roles and positions stay at 0–2 of 5, and some items regressed; each round fixed some and broke others.
- **Options:** (a) One narrow round on the regressions and clear defects, one run, then acceptance with the remaining gaps recorded. (b) Accept as is. (c) Rounds until every criterion holds.
- **Owner's answer:** 2026-11-24, in conversation (translated): "One narrow round, then accept."
- **Done after the answer:** SPEC-020's third correction and its "Known limits for the owner's acceptance".

## Q-032 · decision · closed · Raise the per-call limit of discovery to 120 s

- **Created:** 2026-11-24
- **What is needed:** In the third run 6 of 111 descriptions had a discovery call stopped at 90 s at normal load; the split saved five and one was lost.
- **Options:** (a) 120 s for discovery calls; the per-description budget and the model unchanged. (b) Keep 90 s and record the losses as a known limit.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Yes, 120 s."
- **Done after the answer:** SPEC-020 sets discovery calls to `min(120 s, time left)`; every other request keeps 90 s.

## Q-033 · decision · closed · Take web pages, calendars and Telegram exports now?

- **Created:** 2026-11-24
- **What is needed:** The roadmap's release formats (R-06) leave open whether CSV, HTML, calendar and Telegram exports are required. CSV is built with the spreadsheets ([T-025](../../tasks/active/T-025-convert-spreadsheets.md)); nobody builds web pages, calendars or Telegram exports. The format work was waiting for the shared code to be published and could start them meanwhile.
- **Options:** (a) Start them now, beside the other formats. (b) Put them off.
- **Owner's answer:** 2026-11-24, in conversation: «Веб-страницы, календари и Telegram я бы, честно говоря, пока отложил, потому что это довольно нечастый кейс по сравнению с просто текстом, маркдаунами готовыми и прочим, что мы уже обработали.» (Translated: put web pages, calendars and Telegram off for now; they are rare next to plain text, ready Markdown and what is already handled.)
- **Done after the answer:** Not started. R-06's open question is answered for HTML, calendar and Telegram exports: not now; CSV stays in the spreadsheet task. The roadmap line is updated by its writer.

## Q-034 · decision · closed · Show whole numbers of 12 to 15 digits in full or as Excel shows them?

- **Created:** 2026-11-24
- **What is needed:** The spreadsheet route shows numbers as Excel displays them (Q-027). In Excel's General format a whole number of 12 or more digits is shown in scientific notation (`987654321098` → `9.87654E+11`), so identifiers stored as numbers, such as individual and business identification numbers, lose their digits in the note.
- **Options:** (a) Write whole numbers of up to 15 digits in full, a departure from Excel's display. (b) Keep Excel's display.
- **Recommendation:** (a), from the spreadsheet Architect and the Orchestrator: the digits of an identifier are the information.
- **Owner's answer:** 2026-11-24, chosen option «Все цифры»: whole numbers of up to 15 digits are written in full.
- **Done after the answer:** SPEC-019's `General` rule is amended to write whole numbers below 1E15 in full; other numbers follow Excel's General display.

## Q-035 · decision · closed · Connect the new formats to the watched folder directly, before the common order?

- **Created:** 2026-11-24
- **What is needed:** The owner's priority for the next day or two is the finished pipeline from file intake to enriched Markdown with its status, in an agreed set of formats. Pictures and scans, DOCX, PPTX and XLSX/CSV convert, but reach the watched folder only through the five slices of the converter contract (SPEC-013, Q-014), about four to five working days.
- **Options:** (a) Connect the four formats now the way PDF, text and speech are connected (the module's route registry and the host's pipeline files), and build the contract slices afterwards as a refactor: about one and a half to two days after acceptance; the host files are edited per format now and rewritten later; the byte-for-byte proof for PDF, text and speech comes with slice 1. (b) Contract first, as decided in Q-014.
- **Recommendation:** (a), for the owner's priority; the contract follows.
- **Owner's answer:** 2026-11-24, in conversation: «Directly first». The same day, asked «Подключать форматы к папке напрямую, а общий договор форматов строить после?», he answered «Да, напрямую».
- **Done after the answer:** A short specification connects the four formats directly; the contract slices (T-015) follow afterwards.

## Q-036 · decision · closed · Regenerate one dependency lock for the four new formats?

- **Created:** 2026-11-24
- **What is needed:** The picture, DOCX, PPTX and XLSX/CSV converters each recorded their own dependencies; built together they need one lock that holds all of them (mammoth for DOCX beside the picture and spreadsheet libraries). A new or regenerated lock is a step the owner runs or allows (Q-042).
- **Options:** (a) The agent regenerates it. (b) The owner runs it.
- **Owner's answer:** 2026-11-24, in conversation: «Yes, regenerate it».
- **Done after the answer:** The combined lock was regenerated from the existing set; it adds only `mammoth` and `cobble`.

## Q-037 · decision · closed · Connect DOCX, PPTX and XLSX/CSV converted-only first, their description next?

- **Created:** 2026-11-24
- **What is needed:** Connected directly (Q-035), DOCX, PPTX and XLSX/CSV reach the watched folder as converted notes: their text, tables and picture readings, without Brief, Contents and Outcomes. Describing them needs slice 3 of the converter contract (SPEC-013), which teaches the description's checks to work on these notes. Pictures get no description either way: they have no text of their own, and their readings are part of the conversion.
- **Options:** (a) Connect them converted-only now, and build slice 3 next so they gain the description. (b) Wait and connect them with the description.
- **Recommendation:** (a), for the owner's priority of the next days.
- **Owner's answer:** 2026-11-24, in conversation: «Yes, converted first».
- **Done after the answer:** the direct connection specifies describe `skipped / description_not_built` for them; slice 3 of SPEC-013 follows.

## Q-038 · decision · closed · A short text whose older encoding cannot be told: refuse it or read it as Windows-1251?

- **Created:** 2026-11-24
- **What is needed:** Reading older encodings (Q-047), a text that is not UTF-8 is read as Windows-1251 or Windows-1252 by where its letters stand. A short text such as «Rendez-vous à 5h» reads plausibly both ways.
- **Options:** (a) Refuse it with a readable reason; nothing is read wrongly. (b) Read it as Windows-1251; a Western text may silently become Cyrillic; the header says the encoding was guessed.
- **Recommendation:** (a).
- **Owner's answer:** 2026-11-24, in conversation, chosen option «Читать как 1251»: such a text is read as Windows-1251, and the header says the encoding was guessed.
- **Done after the answer:** The older-encodings specification reads an ambiguous text as Windows-1251 with its basis in the header; a text that reads plausibly in neither encoding is still refused.

## Q-039 · decision · closed · CSV on the same automatic choice between Windows-1251 and Windows-1252?

- **Created:** 2026-11-24
- **What is needed:** CSV that is not UTF-8 is read only as Windows-1251 (Q-026). The text reader now chooses between Windows-1251 and Windows-1252 by the text itself.
- **Options:** (a) One rule for text and CSV. (b) Keep CSV on Windows-1251 only.
- **Recommendation:** (a).
- **Owner's answer:** 2026-11-24, in conversation, chosen option «Да, одно правило».
- **Done after the answer:** CSV uses the same decoding function as text; accepted CSV notes stay unchanged.

## Q-040 · decision · closed · When to build the pipeline's contract for a status screen

- **Created:** 2026-11-24
- **What is needed:** The owner's direction (2026-11-24) is to provide the app's developer the pipeline's contracts, so a screen can show a folder's files, their stages, what is done and what waits. That needs [T-040](../../tasks/done/T-040-show-every-file-and-stage-of-the-pipeline-to-a-status-screen.md) and [T-041](../../tasks/done/T-041-give-other-server-code-a-pipeline-service.md).
- **Options:** (a) Right after the push of the current work (header facts and hand-off fixes); the formats continue in parallel; MCP (T-006) next. (b) Specification now, code after the push. (c) After the formats are connected to the folder.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Right after the push."
- **Done after the answer:** T-040 and T-041 start after the push.

## Q-041 · decision · closed · Push without waiting for the header facts' acceptance

- **Created:** 2026-11-24
- **What is needed:** The formats' contract slices and the status-screen contract ([Q-040](#q-040--decision--closed--when-to-build-the-pipelines-contract-for-a-status-screen)) start from the pushed tree; the header facts ([T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md)) are in their last run.
- **Options:** (a) Push now: the hand-off fixes and the header facts as built, marked as in acceptance, after the two reviewers re-read the change. (b) Push after the header facts are accepted.
- **Owner's answer:** 2026-11-24, first given ("Yes, push"), then confirmed in conversation to the question with the order "include T-032 and the current header facts marked in acceptance → re-review by two models → push" (translated): "Yes, that way."
- **Done after the answer:** The unpushed work is committed as one change, re-reviewed and pushed; the header facts' acceptance follows in a later commit.

## Q-042 · decision · closed · May agents install from the committed lock

- **Created:** 2026-11-24
- **What is needed:** The working rule forbids agents `uv sync`, `uv lock`, `uv add` and `pnpm install`; a new working copy cannot run its tests without installing its environment.
- **Options:** (a) Installing exactly what the committed lock records (`uv sync --locked`, `uv run --locked`) is allowed; changing the dependency set needs the owner. (b) Nothing is installed by agents; the owner creates each environment.
- **Owner's answer:** 2026-11-24, in conversation (translated): "From the lock file it is allowed."
- **Done after the answer:** The rule in `AGENTS.md` ("Project records") says so. Asked again on 2026-11-24 for the web part's libraries (`pnpm install --frozen-lockfile`) (translated): "Yes, from the file it is allowed."

## Q-043 · acceptance · closed · Accept the header facts with their known limits

- **Created:** 2026-11-24
- **What is needed:** After the narrow round ([Q-031](#q-031--decision--closed--one-narrow-round-on-the-header-facts-then-acceptance)) the fourth run was scored, re-scored and its figures re-derived by a separate checker. Met: requirements keep their force (text and speech 5 of 5), events keep their dates (5 of 5), the parties of a contract in text (5 of 5); no unstated trend or comparison remains; 259 of 271 run-1 fact rows are supported by their quotes. Not met, as known limits: some values (API defaults at 4 of 5 runs for 1 lookup of 5, M15's tables, the PDF contract's limits), parties in the PDF and the e-mail thread (1–2 of 5), a reading position (2 of 5), a story's spoken promise shown as an action (5 of 5), four questions below the first measurement, one model refusal in 111 descriptions.
- **Options:** (a) Accept with these limits recorded; improvements later as a separate task. (b) One more round.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Accept with the limits."
- **Done after the answer:** [T-026](../../tasks/done/T-026-the-header-keeps-events-quantities-requirements-and-targets.md) is closed with the limits and their figures in its Evidence and in SPEC-020's "Known limits for the owner's acceptance".

## Q-044 · decision · closed · Who reads the status "over an API"

- **Created:** 2026-11-24
- **What is needed:** The owner wants the pipeline's status and errors shown and given "over an API". Today two server routes serve the Knowledge OS screen (local only), and MCP tools for agents are planned ([T-006](../../tasks/backlog/T-006-scope-mcp-parity.md)); an HTTP API for another program would need network access and authentication.
- **Options:** (a) The screen through its routes plus MCP for agents; no third API. (b) A separate HTTP API for another program. (c) All three.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Screen plus MCP."
- **Done after the answer:** [SPEC-031](../specs/SPEC-031-a-status-screen-sees-every-item-queue-and-log.md) adds no new HTTP API; MCP follows as T-006.

## Q-060 · decision · closed · Commit the app side of the visible run

- **Created:** 2026-11-24
- **What is needed:** The owner's word to commit and push T-060 (the "Processing" column and the "Note" panel) after its two reviews and the check in the running app.
- **Options:** (a) Commit on `main` on top of the pipeline view's commit and push to `origin`. (b) Look at the running app first.
- **Recommendation:** (a): accepted live on 11 criteria, reviewed three times by two models, checked on the final code.
- **Blocks:** Nothing.
- **Owner's answer:** 2026-11-24, in conversation, to the question "Commit T-060 to main of knowledge-os and push it to origin?" (translated): "Yes, commit."
- **Done after the answer:** Committed as `29afeb0` and pushed to `origin` as `main`.

## Q-045 · decision · closed · Land the CI fix as its own commit

- **Created:** 2026-11-24
- **What is needed:** The repository's CI on `main` has been red since the pipeline's first push (a supervisor test measuring wall time, and every web e2e server starting the pipeline on a runner without `uv`). The fix touches the same files as the status contract (T-040), which is still in acceptance.
- **Options:** (a) A separate small commit now, built on `origin/main`, then T-040 on top of it. (b) Together with T-040.
- **Owner's answer:** 2026-11-24, in conversation (translated): "As a separate commit."
- **Done after the answer:** Task T-046 builds the fix on a clean copy of `origin/main`.

## Q-061 · decision · closed · Process files uploaded in the app

- **Created:** 2026-11-24
- **What is needed:** Files added with the app's "Upload file" button are in no watched folder, so the pipeline never sees them and the app shows them as not supported.
- **Options:** (a) Hand uploaded files of a kind the pipeline reads to it, with the same stages and note, picked up again after a restart. (b) Keep processing to watched folders only.
- **Owner's answer:** 2026-11-24, to the question "Make files uploaded with the button processed too?" (translated): "Yes, process them." The answer was given in the product-level conversation and relayed here.
- **Done after the answer:** The pipeline side is [T-047](../../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md); the app's upload path and labels are the app's own task.

## Q-046 · decision · closed · Build uploads before the format converters' hand-off rule

- **Created:** 2026-11-24
- **What is needed:** Uploads (T-047) and the format converters' change of the hand-off rule touch neighbouring code. Waiting for that change puts uploads at the weekend at the earliest.
- **Options:** (a) Build T-047 right after T-040 on the rule as it is today (text and media by suffix, PDF by its bytes); the converters' change rebases onto it and makes the new kinds readable for uploads too. (b) Build T-047 after the converters' change.
- **Owner's answer:** 2026-11-24, in conversation (translated): "Yes, right after T-040."
- **Done after the answer:** Order: the CI fix (T-046), then T-040, then T-047 with the app's part, then the converters' change rebased onto them. The app and formats sides are told.

## Q-047 · decision · closed · Read a text in an older encoding instead of refusing it

- **Created:** 2026-11-24
- **What is needed:** A text file with one byte outside UTF-8 is refused whole (`invalid_text_encoding`), so a single character costs the person the whole text.
- **Options:** (a) The text reader detects a non-UTF-8 encoding of a `.txt` or `.md`, reads it, names the encoding in the note's header, leaves the source untouched and keeps the note's evidence leading back to the exact source bytes; a file whose encoding cannot be told is still refused with a readable reason; one rule for text and CSV. (b) Keep refusing.
- **Owner's answer:** 2026-11-24, to the question "Teach the pipeline to read texts in older encodings rather than refuse them?" (translated): "Yes, teach it." Given in the product-level conversation, relayed here and confirmed in this conversation (translated): "Yes, I confirm."
- **Done after the answer:** The formats side, which already reads CSV in a single-byte Cyrillic encoding, takes it as a task of its own with one decoding rule shared by the text and CSV readers; acceptance planned for 2026-11-26.

## Q-048 · decision · closed · Bring the vision and roadmap in step with the owner's decisions

- **Created:** 2026-11-24
- **What is needed:** The approved vision and roadmap said Knowledge OS owns search and the graph, kept R-05 as if nothing were delivered, gave the formats an older order and kept MCP for later, against the owner's later answers (Q-033, Q-035, Q-037, Q-044, Q-046, Q-047, Q-061).
- **Options:** (a) Approve the corrected vision (Non-goals) and roadmap (R-05 delivered, in acceptance and remaining; R-06 in the owner's order of formats; R-02 MCP right after the status contract; search and the graph as separate pipelines). (b) Keep them.
- **Owner's answer:** 2026-11-24, in conversation. On search and the graph (translated): "Maybe I put it wrongly: these are rather separate pipelines like ours, but also integrated with KOS, or inside KOS — so how to do it still needs thought." On the text reworded to that: "Approve."
- **Done after the answer:** `docs/VISION.md` and `docs/ROADMAP.md` corrected and approved in this entry.

## Q-062 · decision · closed · A picture stored beside a local HTML page: read it, or say clearly that it is not read

- **Created:** 2026-12-14
- **What is needed:** A local HTML page that names its picture by a relative path (a separate file beside the page) is
  converted without that picture. Should the reader open such neighbouring files, or keep opening only the file it is
  given and say so?
- **Options:** (a) Not yet, say it clearly: the reader opens only the file it is given, names the reason exactly and
  counts such pictures in the file's status and the web app; small change, no new rules for what the reader may open.
  (b) Read files beside the page: needs rules for which files may be opened (inside the watched folder, kinds, size)
  and their checks.
- **Recommendation:** (a) now; (b) as its own decision when saved web pages matter.
- **Blocks:** [T-125](../../tasks/done/T-125-a-picture-beside-an-html-page-is-read-or-said.md).
- **Owner's answer:** 2026-12-14, to a structured question asked by the product session: "Not yet, say it clearly."
  Scope: the service keeps opening only the file it is given, names the reason, and counts unread pictures in the
  status and the web app. Source: the product session's decision record of the four parallel lines.
- **Done after the answer:** [SPEC-110](../specs/SPEC-110-a-picture-beside-a-local-html-page-is-named-and-counted.md)
  and [SPEC-111](../specs/SPEC-111-the-web-app-says-when-a-pictures-text-was-left-out-and-when-the-key-was-refused.md)
  written and read; built in T-125 and T-126.

## Q-065 · decision · closed · The graph in the answer: its spend cap, its default and its breadth

- **Created:** 2026-12-14
- **What is needed:** Two words on line 2 (the answer from the notes and the graph, T-118). The first: the line's spend cap,
  since the measurement needed more than the first cap. The second: what to do with the graph once the 40-question
  measurement showed it does not raise the answer's quality (pass rate 0.525 without it, 0.500 with it). It helped questions
  that go from object to object, and hurt questions about a value that changed over time.
- **Options:** for the cap, (a) raise it to USD 6.60, or keep it. For the graph, keep it on for every answer as it is; turn it
  off by default, narrow its block and measure again; or drop it.
- **Owner's answer:** 2026-12-14, given in the product-level conversation and relayed here: "(a) Raise to USD 6.60", then
  "Off by default, narrow, re-measure".
- **Done after the answer:** The measurement ran within the cap (T-118). T-119 (SPEC-106, DEC-093) makes the graph used only
  when asked and seeds it only from the objects the question names. It sends at most 12 facts with their dates, and measures
  the kinds that moved again.

## Q-066 · decision · closed · A model decides per question whether to use the graph

- **Created:** 2026-12-14
- **What is needed:** Whether to add a question router: per question, a model chooses search alone or search with the graph,
  and the facts sent are chosen by relevance; and with which models.
- **Options:** a router on an open-weight model with a swappable provider, local included; the OpenAI decision model; no
  router (the graph only when asked).
- **Owner's answer:** 2026-12-14, given in the product-level conversation and relayed here. Earlier that day: the decision
  models must be open-weight, not the OpenAI Decisions API. Then, to the proposal to add the router (translated): "Yes, add
  it and raise the cap to $8" (original: "Да, добавляй и поднимай потолок до $8").
- **Done after the answer:** SPEC-106's amendment adds the job `route_question`: DeepSeek V4.1 Flash through Go by default,
  any provider swappable, falling back to search alone on doubt. Facts are chosen by search's reranker, with code selection as
  the fallback. The line's cap is USD 8 at list price in total. The measurement runs in line 2's planning session.

## Q-067 · decision · closed · What removing a watched file erases

- **Created:** 2026-12-15
- **What is needed:** A file deleted from its watched folder is marked gone, and everything made of its bytes stays: the
  blob, the note, the search index's passages, words and vectors (a search over all versions still returns its text),
  and the graph's facts and drafts. The records ask for this (`docs/model.md`, "Nothing is deleted for good"; SPEC-063
  AC-6; SPEC-094 leaves out a permanent delete). Should removing a file erase its copies, and how?
- **Options:** (a) "Gone" stays history, and a separate, explicit, irreversible "Forget file" with confirmation erases
  what was made of the file's bytes that no one else holds, then cleans the stores; (b) erase on "gone": the folder
  watch can't tell a deletion from a move out of the folder or a folder restored from a backup, so a moved file would
  lose its copies.
- **Recommendation:** (a).
- **Blocks:** [T-130](../../tasks/active/T-130-forget-a-file.md).
- **Owner's answer:** 2026-12-15, to a structured question asked by the product session: "Add 'Forget file'." Scope as
  relayed: "gone" stays history; "Forget file" is explicit, irreversible, confirmed, and erases the blob, the note, the
  passages, the vectors, the words and the graph's facts and drafts that no one else holds, then cleans the stores. The
  Lake's version history, which syncs to devices, is not in scope and stays an open question in the specification. Over
  MCP it must not act without a person's explicit confirmation; the log names what was forgotten by identifier only; a
  test plants a marker word and finds it in no store afterwards, the SQLite files after cleaning included.
- **Done after the answer:** SPEC-112 (ready) and DEC-100 are written. The build is split into the server's plan and
  read paths (T-130), the steps (T-133), the pipeline (T-134), search (T-135), the graph (T-136), the sweep of every
  store (T-137) and the person's way in, the web app and MCP (T-138).

## Q-068 · decision · closed · What a forget leaves in the Lake, and who confirms it

- **Created:** 2026-12-15
- **What is needed:** Two choices SPEC-112 left to the owner (part of its open question 1, and question 2). First: after
  a forget, the Lake on this machine and on every device still holds the graph's objects made from the forgotten
  content, with their quotes. Should they stay, or go to the trash with the operations that exist? Second: a person
  confirms a forget in the web app, but the app has no sign-in yet, so an agent that has a shell on the machine (not one
  that reaches the app only through MCP) could press confirm itself. Build the confirmation now and say so, or wait for
  sign-in?
- **Options:** for the graph's objects: move them to the trash with existing operations, without a new sync event, or
  leave them. For the confirmation: build it now and name the limit on the request page, or wait for sign-in.
- **Recommendation:** move them to the trash; build the confirmation now and name the limit.
- **Blocks:** [T-138](../../tasks/backlog/T-138-a-person-forgets-a-file-in-the-web-app-and-answers-an-agents-request.md),
  the person's way in (the web action and the agent's request), for the confirmation; the trash step is a task of its
  own, [T-139](../../tasks/backlog/T-139-the-graphs-lake-objects-of-a-forgotten-content-go-to-the-trash.md).
- **Owner's answer:** 2026-12-15, to structured questions asked by the product session, relayed here. The graph's Lake
  objects made only from forgotten content: "Move to trash". The confirmation in the web app without sign-in: "Yes,
  name the limit".
- **Done after the answer:** the trash step is T-139, with a short specification of its own, once the erase on this
  machine is built (T-130, T-133 to T-137); it makes no new Lake event and rewrites no Lake history. Two Lake questions
  were not asked and stay open, as Q-067 left them: a Lake event that tells every device a file was forgotten, and
  erasing the version records and the graph's quote texts from the Lake's history (SPEC-112, open question 1 (a) and
  (b)); the trashed objects keep their quotes in that history. The person's way in (T-138) is built as SPEC-112 writes
  it, and the request page names the limit; the confirmation is tied to a person once the app has sign-in. SPEC-112's
  other open questions, 3 to 8, are taken by the product session at the recommended defaults (not owner decisions) and
  are recorded there as known limits.

## Q-069 · decision · closed · One more try when the answer comes back in another language

- **Created:** 2026-12-14
- **What is needed:** On the test stand, 3 of 10 answers to English questions over Russian notes came back wholly in
  Russian, and the page hid them as "in another language" (T-119). The prompt is being fixed first. The question was
  whether search should also try once more on its own when an answer still comes back in another script.
- **Options:** (a) one automatic retry, only for such answers, inside the same per-answer spend and time cap: up to one
  more model call, about USD 0.001–0.003 each; (b) no retry: the person sees the refusal and presses "Try again".
- **Recommendation:** (a), at most once.
- **Owner's answer:** 2026-12-14, in a structured question in the product-level conversation, relayed here
  (translated): "Yes, at most once".
- **Done after the answer:** SPEC-106 Amendment 2's retry is built in T-119. It runs only on `wrong_language`, inside
  the answer's cap and time, and is logged as `retried` or `retry_skipped` with no text. If it fails too, the page
  shows the refusal with "Try again".

## Q-070 · decision · closed · May a file's names go to the describing model with its text?

- **Created:** 2026-12-15
- **What is needed:** Whether the model that writes a note's summary may also see the names under which the person
  keeps the file (its path within the watched folder, or an upload's name), so that a table whose cells never name its
  subject, such as `invest/qadam/dataroom-metrics.csv`, gets a summary that says "Qadam" and "data room".
- **Options:**
  - (a) Yes, wherever the file's text already goes: a model allowed to read the file also sees its names. The summary
    may then quote a name, and the note marks such a summary with a line `summary_from: name` (shown as it is in the
    note panel for now; a friendlier label is a later change to the web app). Every other part of the description still
    needs the file's own text.
  - (b) No: nothing changes, and such tables keep summaries without their subject.
  - (c) Yes, but only where the models file has a separate switch for the names, so a cloud model can be allowed the
    text and not the names. Every models file would need that switch added.
  - Under (a) or (c) the model is told nothing about how to read, only given one more input, as the owner asked on 7
    and 9 December. One check widens: today the host keeps only quotes it finds in the file; then the summary's quote
    may also be found in the names.
- **Recommendation:** (a). A name is the person's own label for the file and usually names its subject, and the
  summary reaches search, the graph and the note. The cost: folder names, which may name a client, a person or a
  project the file never names, go to the describing model with the text; and a summary built from them goes wherever
  the note goes, to search's and the graph's models and to every copy of the file in another folder.
- **Blocks:** [T-144](../../tasks/active/T-144-the-describing-model-reads-the-files-names.md).
- **Owner's answer:** 2026-12-15, to a structured question asked by the product session, relayed here: "Yes, with the
  text" (option (a)).
- **Done after the answer:** the specification of this change (SPEC-113) was edited for option (a), its clauses for
  option (c) removed, and a Verifier marked it `ready` the same day. The names go wherever the file's text already
  goes, and `config check` says so. The task T-144 builds it.

## Q-063 · decision · closed · An assistant in a chat note made by Enrich format 1: accept one extra Task, or keep a list of assistant names in code?

- **Created:** 2026-12-14
- **What is needed:** On a fresh store, a chat note whose Enrich header is format 1 (the default today) does not mark the speaker of an assistant's turns as a product, so the graph can keep one extra Task to the owner from an assistant's turn. Format 2 marks it from the note's own typed mentions.
- **Options:** (A) Accept the gap and rely on format 2; no list of assistant names goes into code. (B) Keep a list of assistant names in code, with its upkeep and the risk of taking a person with such a name for an assistant.
- **Owner's answer:** 2026-12-14, in a structured question relayed by the product session: "A: accept, format 2".
- **Done after the answer:** Recorded in [DEC-089](../decisions/DEC-089-an-assistant-in-a-chat-is-known-by-the-note-not-by-a-list-of-names.md) and SPEC-103's Q3; built in [T-116](../../tasks/active/T-116-graph-objects-and-the-inbox-made-trustworthy.md).

## Q-064 · decision · closed · May the graph's Harness route read a recording the Harness described, when a transcripts rule allows it?

- **Created:** 2026-12-14
- **What is needed:** A note the Harness described from a recording was read by the graph as text. Read as a transcript, it would be refused on the Harness route before any request (SPEC-089: "the first profile sends text only"), so recordings would get a graph only on the direct route.
- **Options:** (A) Keep the refusal on the Harness route. (B) The Harness route asks the egress question with material `transcripts` and runs when a rule allows it, as Harness Enrich does.
- **Owner's answer:** 2026-12-14, in a structured question relayed by the orchestrating session: "B: yes, by the rule".
- **Done after the answer:** Recorded in [DEC-090](../decisions/DEC-090-a-recording-the-harness-described-goes-to-the-graph-by-the-transcripts-rule.md) as an amendment of SPEC-089's choice; built in [T-117](../../tasks/done/T-117-recordings-by-consent-publications-take-effect-and-a-pass-without-progress-stops.md) (SPEC-104 part A).

## Q-071 · decision · closed · A second pinned runtime for Granite Docling V2: its lock and its install

- **Created:** 2026-12-15
- **What is needed:** Leave to write and install a new hashed lock, `granite-runtime/requirements.txt`, for a second
  pinned runtime in which Granite Docling V2 500M reads scanned pages (SPEC-115 part 1, T-146). Agents never change the
  dependency set without it (Q-042).
- **Options:** (a) approve the new lock: mlx-vlm 0.8.4, docling-core 2.110, pillow and transformers 5.14 or later, from
  PyPI, installed into an environment of its own; (b) no second runtime, and scans keep the current OCR.
- **Recommendation:** (a). The current Docling runtime (`docling-runtime/requirements.txt`) and the pipeline's
  `uv.lock` are not touched.
- **Owner's answer:** 2026-12-15, in a structured question in the product-level conversation, relayed here
  (translated): "Yes, approve it".
- **Done after the answer:** the build of T-146 writes `granite-runtime/requirements.in` and the hashed
  `requirements.txt` and installs them as SPEC-115 part 1 says; nothing else in the dependency set changes.
