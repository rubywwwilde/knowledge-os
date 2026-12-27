# Lessons: mdfy-pipeline

## 2026-11-20 · A host file version has a hash for its filename

The host resolves a stored content ID with `BlobStore.pathOf`; the final path component is the digest. The donor's `detect_kind` selects PDF from the name extension. This appeared while checking the first integration against both source trees, before implementation. A fixture named `report.pdf` alone would hide the mismatch. Exercise the actual extensionless host path with known PDF bytes in the first acceptance run.

## 2026-11-20 · HTTP can report a worker exit before the child-process notification

In the [host acceptance run](../../scenarios/T-003-run-the-first-pdf-through-knowledge-os.md), stopping the Python worker broke an active HTTP request before Node received the child exit event. The first failure initially lacked the retry indication that queued callers received. The client now marks a transport failure as retryable and retains the content digest and any captured restart baseline. Exercise both an active request and a watch waiting for admission when checking shutdown or recovery.

## 2026-11-20 · Verify what survives both passes of a book description

During [section-map acceptance](../../scenarios/T-005-whole-book-section-map.md), literal keyword validation caught a model that moved a term into a neighboring section. Giving the model a small choice of quotations from each candidate helped it return grounded concepts. A later map passed byte recovery and navigation while synthesis changed the object of a causal claim. Check the source passage, its catalog entry and the resulting summary separately. A whole-book test needs a specific question whose answer occurs beyond the opening pages.

## 2026-11-20 · Check the meaning of a quoted field

In the [document evidence scenario](../../scenarios/T-007-grounded-document-evidence.md), an exact quote could still give a participant the wrong role. Check that a printed line credits the work before promoting a name or date to document metadata. In a story, inspect whose belief a statement records. In a technical procedure, retain the conditions under which the result holds. Verify that an empty page of substance can yield an empty evidence list.

## 2026-11-20 · Exact source matches can still make a poor reading guide

A private check outside the repository passed full byte recovery and quote checks, yet its flat contents split one question over many consecutive entries, some literal keywords were conversational filler, and an explicit follow-up visible in a fragment summary disappeared from the document summary. Check navigation and meaning separately from byte integrity. Before a rerun, record what a reader should be able to find and which source passages distinguish a commitment, a preference and an unresolved option. Keep private probes alongside their private baseline. [Next slice](../specs/SPEC-008-fragments-topics-and-synthesis.md)

## 2026-11-20 · Keep enough surrounding meaning when grounding repeated passages

In the long fictional watch case, several physical blocks repeated the same explanation. A bare quote could match more than once. Accepting only an incidental sentence with a unique record number preserved offsets while losing the explanation at synthesis. A numbered source candidate with an exact quote can identify one occurrence. A bounded excerpt around that occurrence preserves the adjacent explanation within the same eligible paragraph. Score both the final mechanism and its linked evidence across windows. [Recorded scenario](../../scenarios/T-009-fragments-topics-and-synthesis.md)

## 2026-11-21 · Measure the exported note as well as its reading guide

In a private check the v2 thematic export started its guide after a long front matter, and the complete file was much longer than the source, with evidence repeated in metadata far more often than there were distinct source ranges. The shorter reader export needed the full note for links. Measure total UTF-8 bytes, physical lines, where the reader reaches useful text, and independent offline recovery from the single delivered file. Keep the same six semantic questions across versions so a smaller file still has to preserve what matters. [Compact note specification](../specs/SPEC-009-compact-source-linked-markdown.md)

## 2026-11-23 · Fixtures written by the converter's author can share its mistake

The PPTX converter recognised a table by a schema address built from the wrong namespace, and the fixture writer, written by the same agent, wrote the same wrong address. Every fixture test passed while every table from PowerPoint or python-pptx was dropped without a trace; the OLE address had the same fault. The Verifier caught it only by converting a deck of its own made with python-pptx. For each new input format, include files written by an independent producer (a reference library or the real application) whose expectations come from the values given to that producer, and give unknown structures a visible "not read" line so a miss cannot be silent. [T-019](../../tasks/active/T-019-convert-pptx.md)

## 2026-11-23 · Check that a cause label means what it says, not only that it is counted right

The enrichment measurement labelled seven missed items "event". Two independent figure checks confirmed every count, and the owner chose what to build partly on "events are lost on five kinds of content". When the header specification was read against the gold cards, none of the seven was a dated event: they asked for a document's title or period, the sides of a thread, who asks and who answers, a contract's parties, a greeting. A figure check that recomputes counts from labels cannot see a wrong label. Before a cause count is put to the owner, have one reader take each labelled item back to the question it answers and say what it asks. [T-020](../../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md)

## 2026-11-23 · A test corpus written to pass the rule hides the rule's gap

The author of the language-hint corpus measured natural Kazakh below the fixed threshold and, to keep the corpus clean, withdrew those texts and wrote denser ones. The corpus then passed a rule that would have given ordinary Kazakh documents no hint. Keep every natural text whatever it measures; a text the rule gets wrong is a finding about the rule. The amended rule was checked by a second, independent implementation written from the specification alone. [T-022](../../tasks/done/T-022-tell-the-page-model-the-document-language.md)

## 2026-11-23 · A missing check code turns a recurring rejection into guesswork

A describe-only run lost its whole description because the source review rejected one single-passage batch twice. Twenty-two rejections fell on the same fragments, but the log carried no check code and the model's answers were not recorded, so the cause could not be named afterwards. Give every rejection a code from a closed list, and record the model's answers in a live acceptance (outside the repository) so a failing run can be replayed through the same code. [T-021](../../tasks/done/T-021-absorb-an-invalid-discovery-answer.md)

## 2026-11-23 · A state file that two sessions append to keeps describing work already closed

On one day two sessions closed six tasks and each added its own paragraph to `STATE.md` without rewriting the others. The drift audit found closed tasks still under "In progress", future tenses that were no longer true ("its specification is being written", "the fix is built and not yet accepted", "needs its short specification"), a fixed defect still listed as broken, and two "N of M criteria" counts that a later amendment of the specification had made wrong. The record check passed throughout: it checks that every active task is mentioned, not that what is said about it is current. Whoever closes a task or amends a specification that adds criteria rewrites that task's paragraph of `STATE.md` in the same turn, moving a closed task to "What works"; prefer naming the open criteria to a count that the next amendment silently falsifies.

## 2026-11-23 · An acceptance driver can change the conditions it measures

A recording of 113 minutes failed its `again` run three times on the 20-minute conversion limit, and the failure was first put down to load on the machine. The acceptance driver had removed `MEMORY_OS_WHISPER_GPU` from the service's environment, so the three runs recognised on the processor alone; with the setting kept, the same recording converted in about seven minutes. Before blaming the product or the machine for a slow or failed live run, compare the environment the driver gives the service with the one the instructions name, and record it with the evidence. A trace field that says which accelerator was used would have shown it at once ([T-028](../../tasks/backlog/T-028-say-in-the-trace-whether-recognition-uses-the-accelerator.md)). [T-014](../../tasks/done/T-014-recognize-speech-that-runs-past-a-window.md)

## 2026-11-24 · A push is not done until the repository's CI has passed on it

Two pushes to the shared repository left its CI red for a day, and another team noticed it first. Every local check had passed: the suites ran on a development machine with `uv` installed and the timing of a quiet laptop, while the CI runner has no `uv`, so each web test server started the pipeline child into a loop of failed environment syncs, and one supervisor test measured wall time on a slow machine. After every push, read the CI run of the pushed commit (`gh run list --branch main`, `gh run view <id> --log-failed`) before reporting the work as done, and run the suites locally once the way CI does (`CI=1`, without tools CI does not have) before a push.

## 2026-11-24 · An acceptance that enters only through a folder misses the other doors of the product

Every live acceptance of the pipeline and of the app's processing screen placed its files in a watched folder. The app also has an "Upload file" button, and an uploaded file is in no folder: reconciliation never walked it and the view answered `not_watched`, so the page read "Not supported". The owner found it within his first minutes on the stand. The screen had been accepted live four times on eleven criteria, all derived from the request's sentence that a folder is added in the app. Before writing an acceptance scenario, list every way the subject comes into being (a watched folder, an upload, a rename, another device, a version replaced) and give each a scenario or a sentence saying why it has none; and let someone who did not read the specification use the stand before the commit. [T-047](../../tasks/active/T-047-hand-uploaded-files-to-the-pipeline.md)

## 2026-11-24 · A refusal recorded as a boundary can be the defect the person meets first

A text file that was not valid UTF-8 had been refused before any model request since the text route was accepted; an earlier private file of that kind was transcoded by hand, and the refusal was written down as a boundary of the reader. On the stand the owner put in a 47,535-byte text with a single byte outside UTF-8 (a copyright sign in an older encoding) and lost the whole text to it. He decided it is to be read, not refused ([Q-047](OWNER.md)). When a limit is found on real material, ask how often a person will meet it and what it costs them; record a frequent, costly one as a defect with a task, not as a boundary in the state.

## 2026-11-26 · Check where a citation actually lands in the viewport

The PPTX guide put two distinct pieces of evidence in one physical fragment. In a wrapped source line, focusing the correct line could also leave the cited words offscreen. Check each citation's UTF-8 range and measure whether its first character becomes visible after pointer and keyboard activation. [T-035](../../tasks/done/T-035-enrich-pptx-through-the-app.md)

## 2026-11-27 · Count what a header revision restores and what it loses

A paired Luna review restored the green mark required to open the east desk
and the shift limit of 28 issued sets, excluding printing rejects, in the
catalog summary. The revised Contents lost
the explicit status of a comparison as a proposal. Both versions preserved
the source bytes. Freeze one draft for both review variants. Score each
section independently, and account for lost full answers as well as restored
ones. [Summary review](../../tasks/backlog/T-064-preserve-decisive-rules-in-note-summaries.md)

## 2026-11-30 · Find where the budget goes before asking for a larger one

A 1:53 recording ran out of its 1,200 s description limit on published `main`. The limit looked too small, but the log showed source review spending 672.8 s in 31 of 52 calls: it rejected 20 answers, 16 of them for a copied quote that was not found (12) or not unique (4), and each rejection costs another call. Citing evidence by row instead of copying it removed the rejections: review took 113 s and 153 s and the whole description 704 s and 732 s, inside the same limit. Count the rejections and repeats per stage before raising a limit or cutting the input. [T-080](../../tasks/done/T-080-describe-a-two-hour-recording-within-the-enrich-budget.md)

## 2026-11-30 · A separator can also occur inside escaped text

The speech guide writes each punctuation character of a Contents keyword as a decimal entity (`,` becomes `&#44;`) and joins keywords with `; `. Both readers split on every `; `, so a keyword such as "observations, not procedures" was cut at the `;` closing `&#44;`; the read-back failed and a valid description was lost, at any length. When a format escapes characters, test each separator against its own escaped form, in every reader of the format. [T-080](../../tasks/done/T-080-describe-a-two-hour-recording-within-the-enrich-budget.md)

## 2026-11-30 · On a shared machine a red test run can measure the machine, not the change

While an MCP change waited for its reviews, full runs of the test suite failed in timing tests of the pipeline's supervisor and hand-off and in about a third of the browser tests, none of them touched by the change ([T-079](../../tasks/done/T-079-agents-read-processing-and-the-note-over-mcp.md)). Other heavy work was running on the same machine and its load average stood far above normal; the same suites passed unchanged once the load fell (in the kept runs at a one-minute load of 22 to 43, and later at about 7). The supervisor's tests start real child processes under short real time limits, some of 50 ms, so the same failure can reach a slow CI runner. Read the load average and keep it beside the result before treating a timing failure as a defect of the change, and run the suite again at normal load before acceptance; a failure that stays at normal load is a defect, whatever its cause.

## 2026-12-03 · Classify a document from its own rows, not from a request that sees a rebuilt view

The document type was a field of the final synthesis answer. A record of a call came back `note` in some enrichments of the same file and `meeting_notes` in others. Two rule revisions inside that request did not fix it: the request sees discovery's rebuilt view of the document (fragment titles, summaries, and only the quotes discovery chose), not the document. In the captured final requests of two meeting files the title line that names the meeting was absent from that view 28 times of 28, and in those of a recorded call the line about the call 16 times of 16; the view is rebuilt on every enrichment, so the type flipped. A small request of its own over the source's numbered rows, with the model citing row IDs and code deciding from them, typed 400 of 400 meeting enrichments of the gold set `meeting_notes` and 0 of 860 other ones on a bench, and kept that on the stand (0 misses of 76, 0 false meetings of 116). Before you fix a model's classification with a new rule, check what text the request actually receives, and whether the deciding line is in it. [T-087](../../tasks/done/T-087-a-meeting-record-is-typed-meeting-notes.md)

## 2026-12-03 · A fixed limit per model call fails on answers that are long but healthy; a runaway answer needs a smaller request, not the same one again

A 47,536-byte text failed Enrich on the 120 s limit per call, although every call was making progress: the time of a text-model call follows the length of its answer, and a dense discovery window of Terra takes a median of 118 s. Judging a call by its progress (first content within 120 s, no silence of 30 s, an answer limit of 64,000 characters) and running independent windows six at once fixed it ([T-088](../../tasks/done/T-088-a-long-text-and-a-large-note-are-described-within-their-limits.md), SPEC-072). The stand then showed the other side: a source-review answer can run away to the answer limit (about one review request in 60–130), and asking the identical request again ran away again, ending the description. A runaway is now answered by a smaller request (the review window is split at once), never by the same one. Two related costs: a bench probe without the module's answer cap ran one GLM window to 131,072 tokens and overspent its budget; every probe now carries the module's cap in code and a cost estimate before it runs. And a model that reasons without writing content holds a call that counts reasoning as progress, so a guard ends a call with no answer content 300 s after sending.

## 2026-12-15 · A daemon thread blocked in a buffered read aborts Python at its exit

The pipeline service and the search service each watched their stdin in a daemon thread with `sys.stdin.buffer.read`, so that they stop when the server's pipe closes. A blocked read of a buffered stream holds that stream's lock, and at interpreter shutdown the close of stdin waits about a second for the lock and then aborts the process (status 134, a macOS crash report). Every orderly stop by the server (SIGTERM while the pipe is open) ended that way, after the pipeline had already logged `STOPPED status=0`, so the log read as a clean stop. A thread that only watches a pipe should read its descriptor with `os.read`, which holds no lock of Python's streams; and a clean last log line does not prove a clean exit: read the exit status. A live check must also stop the stand the way the defect needs: stopping it through the preview tools ends the server and the pipes together, the watch sees end of file, and the old code passed that check; an orderly SIGTERM to the server reproduced the abort at once. [T-153](../../tasks/done/T-153-the-service-stops-without-aborting-python.md)

## 2026-12-15 · A script that rewrites a specification can delete what it was not meant to touch; edit by exact replacement and compare with the last commit

An amendment to SPEC-115 was written by a script that cut the file from the first occurrence of a paragraph's bold lead to the next paragraph and pasted the new text in between. The same lead also opened a bullet in the Facts section, 238 lines earlier, so the cut took the rest of Facts, parts 1 and 2 and most of part 3 of a ready specification (239 lines). The file was not yet in git, nothing compared it with its earlier state, and only the next Verifier's reading noticed the missing parts; the ready text was recovered from an agent's transcript that had printed it ([T-146](../../tasks/done/T-146-granite-docling-reads-scans-in-a-second-pinned-runtime.md)). A specification, a task and their evidence are committed (on a branch of their own while in draft) as soon as they exist and again after each amendment. The Architect changes a specification by exact, unique replacements (an editor's replace, not a script that rewrites the file), and after each change compares the line count and the list of sections with the previous commit (`git diff --stat`, `grep -n '^##'`) before handing it on.

## 2026-12-16 · A reviewer that mutates code does it in its own copy, never in the tree another reviewer is testing

Two reviewers of T-157 worked in one working tree at once. One checked the tests by mutating the code (removing a router host, removing a branch) and restoring it; the other ran the test file meanwhile and saw 2 failures in 7 runs, each in a different test: exactly the tests the mutations were meant to break, one of them a test of a pure function that cannot fail on timing. With no one mutating, the same file passed 8 runs of 8, so the "flake" was the shared tree. The cost: a review round
reported false failures, and a fresh run of 8 was needed to rule them out. A reviewer that mutates code does so in a copy of its own (a throwaway worktree, or a temporary copy of the module on its own path), never in the tree another agent is reading or testing; and a test failure seen while another agent works in the same tree is first checked against what that agent was changing. [T-157](../../tasks/done/T-157-the-same-query-gives-the-same-candidates.md)

## 2026-12-16 · While a paid press runs, never rebase the working tree its stand runs from

During stage 1b's fourth press, records were committed in the working tree the stand ran from and rebased onto `main`, which had
gained another line's search change. The rebase rewrote source files under the running server and search children. Those had
loaded their code at start, but the search children are editable installs, so a restart would have loaded the new code in the
middle of a press. The recovery was to put the pre-rebase versions of the 7 changed source files back in the working tree, unstaged,
until the press ended, then restore them to `HEAD` and start the next press on the new build after its dated addendum and dry run
([T-167](../../tasks/done/T-167-a-stalled-pass-keeps-its-bound-and-its-cost-is-recorded.md)). While a press runs, commit records from a separate checkout, or wait for the press to end.

## 2026-12-16 · Agents that share a scratch folder name their scripts uniquely

While T-131 was built and reviewed, the Implementer and the reviewers worked in the same scratch folder. The Implementer's mutation script overwrote the Opus reviewer's script of the same name, and the reviewer once ran the Implementer's script by mistake (it ran pytest with the worktree as its working directory). The result was not used, and the reviewer's own run had to be redone. Each agent writes its scratch files under its own uniquely named folder, names a script for what it does, and reads a script from a shared folder before running it. [T-131](../../tasks/done/T-131-the-graph-reads-the-owners-type-change-back-into-its-store.md)

## 2026-12-16 · Measure failing-first in a full checkout of the old commit, not in a copy of the source folder

The closing records of T-131 said that none of the 33 new tests passes on the old code (29 fail, 4 error). The figure came from a copy of `apps/graph/src` alone: the graph refused its setup run there, so tests broke before their assertions, and two controls that hold on the old code by design were counted as failing. In a throwaway full checkout of the old commit with the new test module copied in, 31 of 33 fail and the two controls pass. The false figure cost one review round. Measure failing-first in a full checkout of the old commit, and count a test that errors in its setup as not run, never as failing. [T-131](../../tasks/done/T-131-the-graph-reads-the-owners-type-change-back-into-its-store.md)
