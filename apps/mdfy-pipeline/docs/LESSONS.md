# Lessons: mdfy-pipeline

## 2026-11-20 · A host file version has a hash for its filename

The host resolves a stored content ID with `BlobStore.pathOf`; the final path component is the digest. The donor's `detect_kind` selects PDF from the name extension. This appeared while checking the first integration against both source trees, before implementation. A fixture named `report.pdf` alone would hide the mismatch. Exercise the actual extensionless host path with known PDF bytes in the first acceptance run.

## 2026-11-20 · HTTP can report a worker exit before the child-process notification

In the [host acceptance run](../scenarios/T-003-run-the-first-pdf-through-knowledge-os.md), stopping the Python worker broke an active HTTP request before Node received the child exit event. The first failure initially lacked the retry indication that queued callers received. The client now marks a transport failure as retryable and retains the content digest and any captured restart baseline. Exercise both an active request and a watch waiting for admission when checking shutdown or recovery.

## 2026-11-20 · Verify what survives both passes of a book description

During [section-map acceptance](../scenarios/T-005-whole-book-section-map.md), literal keyword validation caught a model that moved a term into a neighboring section. Giving the model a small choice of quotations from each candidate helped it return grounded concepts. A later map passed byte recovery and navigation while synthesis changed the object of a causal claim. Check the source passage, its catalog entry and the resulting summary separately. A whole-book test needs a specific question whose answer occurs beyond the opening pages.

## 2026-11-20 · Check the meaning of a quoted field

In the [document evidence scenario](../scenarios/T-007-grounded-document-evidence.md), an exact quote could still give a participant the wrong role. Check that a printed line credits the work before promoting a name or date to document metadata. In a story, inspect whose belief a statement records. In a technical procedure, retain the conditions under which the result holds. Verify that an empty page of substance can yield an empty evidence list.

## 2026-11-20 · Exact source matches can still make a poor reading guide

A private check outside the repository passed full byte recovery and quote checks, yet its flat contents split one question over many consecutive entries, some literal keywords were conversational filler, and an explicit follow-up visible in a fragment summary disappeared from the document summary. Check navigation and meaning separately from byte integrity. Before a rerun, record what a reader should be able to find and which source passages distinguish a commitment, a preference and an unresolved option. Keep private probes alongside their private baseline. [Next slice](specs/SPEC-008-fragments-topics-and-synthesis.md)

## 2026-11-20 · Keep enough surrounding meaning when grounding repeated passages

In the long fictional watch case, several physical blocks repeated the same explanation. A bare quote could match more than once. Accepting only an incidental sentence with a unique record number preserved offsets while losing the explanation at synthesis. A numbered source candidate with an exact quote can identify one occurrence. A bounded excerpt around that occurrence preserves the adjacent explanation within the same eligible paragraph. Score both the final mechanism and its linked evidence across windows. [Recorded scenario](../scenarios/T-009-fragments-topics-and-synthesis.md)

## 2026-11-21 · Measure the exported note as well as its reading guide

In a private check the v2 thematic export started its guide after a long front matter, and the complete file was much longer than the source, with evidence repeated in metadata far more often than there were distinct source ranges. The shorter reader export needed the full note for links. Measure total UTF-8 bytes, physical lines, where the reader reaches useful text, and independent offline recovery from the single delivered file. Keep the same six semantic questions across versions so a smaller file still has to preserve what matters. [Compact note specification](specs/SPEC-009-compact-source-linked-markdown.md)

## 2026-11-23 · Fixtures written by the converter's author can share its mistake

The PPTX converter recognised a table by a schema address built from the wrong namespace, and the fixture writer, written by the same agent, wrote the same wrong address. Every fixture test passed while every table from PowerPoint or python-pptx was dropped without a trace; the OLE address had the same fault. The Verifier caught it only by converting a deck of its own made with python-pptx. For each new input format, include files written by an independent producer (a reference library or the real application) whose expectations come from the values given to that producer, and give unknown structures a visible "not read" line so a miss cannot be silent. [T-019](../tasks/active/T-019-convert-pptx.md)

## 2026-11-23 · Check that a cause label means what it says, not only that it is counted right

The enrichment measurement labelled seven missed items "event". Two independent figure checks confirmed every count, and the owner chose what to build partly on "events are lost on five kinds of content". When the header specification was read against the gold cards, none of the seven was a dated event: they asked for a document's title or period, the sides of a thread, who asks and who answers, a contract's parties, a greeting. A figure check that recomputes counts from labels cannot see a wrong label. Before a cause count is put to the owner, have one reader take each labelled item back to the question it answers and say what it asks. [T-020](../tasks/active/T-020-measure-enrichment-across-kinds-of-content.md)

## 2026-11-23 · A test corpus written to pass the rule hides the rule's gap

The author of the language-hint corpus measured natural Kazakh below the fixed threshold and, to keep the corpus clean, withdrew those texts and wrote denser ones. The corpus then passed a rule that would have given ordinary Kazakh documents no hint. Keep every natural text whatever it measures; a text the rule gets wrong is a finding about the rule. The amended rule was checked by a second, independent implementation written from the specification alone. [T-022](../tasks/done/T-022-tell-the-page-model-the-document-language.md)

## 2026-11-23 · A missing check code turns a recurring rejection into guesswork

A describe-only run lost its whole description because the source review rejected one single-passage batch twice. Twenty-two rejections fell on the same fragments, but the log carried no check code and the model's answers were not recorded, so the cause could not be named afterwards. Give every rejection a code from a closed list, and record the model's answers in a live acceptance (outside the repository) so a failing run can be replayed through the same code. [T-021](../tasks/done/T-021-absorb-an-invalid-discovery-answer.md)

## 2026-11-23 · A state file that two sessions append to keeps describing work already closed

On one day two sessions closed six tasks and each added its own paragraph to `STATE.md` without rewriting the others. The drift audit found closed tasks still under "In progress", future tenses that were no longer true ("its specification is being written", "the fix is built and not yet accepted", "needs its short specification"), a fixed defect still listed as broken, and two "N of M criteria" counts that a later amendment of the specification had made wrong. The record check passed throughout: it checks that every active task is mentioned, not that what is said about it is current. Whoever closes a task or amends a specification that adds criteria rewrites that task's paragraph of `STATE.md` in the same turn, moving a closed task to "What works"; prefer naming the open criteria to a count that the next amendment silently falsifies.

## 2026-11-23 · An acceptance driver can change the conditions it measures

A recording of 113 minutes failed its `again` run three times on the 20-minute conversion limit, and the failure was first put down to load on the machine. The acceptance driver had removed `MEMORY_OS_WHISPER_GPU` from the service's environment, so the three runs recognised on the processor alone; with the setting kept, the same recording converted in about seven minutes. Before blaming the product or the machine for a slow or failed live run, compare the environment the driver gives the service with the one the instructions name, and record it with the evidence. A trace field that says which accelerator was used would have shown it at once ([T-028](../tasks/backlog/T-028-say-in-the-trace-whether-recognition-uses-the-accelerator.md)). [T-014](../tasks/done/T-014-recognize-speech-that-runs-past-a-window.md)
