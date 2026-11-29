---
id: T-071
title: Compare three Enrich source review routes on the same drafts
status: done
roadmap: R-04
created: 2026-11-28
updated: 2026-11-28
---

## Goal

Measure how much Enrich gains from shorter instructions and from separating source
reading from editing. Use Luna throughout. Select the next experiment from paired
evidence about quality, regressions, request counts and elapsed time.

## Acceptance criteria

- [x] Freeze the fictional sources, reference questions and accepted pre-review drafts.
  Compare A, the review in the working Enrich candidate, B, shorter instructions with the same inputs, schema
  and stages, and C, independent source reading followed by targeted correction with
  checked evidence. Replay the gateway at least twice using the same draft.
- [x] Grade Summary, Contents and indexed claims separately against the frozen source
  questions. Count restored and retained facts, omissions, unsupported statements
  and regressions of already correct material. Exercise an initially correct control.
- [x] Verify source recovery and evidence linkage with the existing compact reader.
  Report calls, retries, failures and elapsed time. State the boundaries of the
  comparison and the implications for the model, prompts and review design.

## Evidence

- Eight synthetic sources and their accepted drafts were frozen before a blind,
  source-quoted rubric was applied. A is the review in the working Enrich candidate. B changes the
  regular review instructions while keeping A's initial input, model, schema
  and stages; C adds source-only extraction before a targeted editor and permits
  a checked source span for an added claim. Gateway was run twice per route on
  the same frozen draft. This is a pipeline replay through the compact reader,
  not a browser or a production-environment check.
- The primary series attempted 24 reviews and produced 23 notes (A 8/8,
  B 8/8 and C 7/8). The three Gateway repeats produced three more notes.
  C's primary chat run failed with `section_map_invalid` after nine model
  requests and subdivision. It was not rerun or scored as a semantic success.
  All 26 notes from the primary series and repeats recovered the source
  byte-for-byte in the compact reader. The deliberately damaged draft runs
  were a separate diagnostic series. Blind grading checked Contents and
  claim evidence separately. Some citations had insufficient support even
  when the underlying source was intact.
- On the seven documents completed by every route, the frozen draft and A/B/C
  respectively scored Summary 34/35, 34/35, 34/35, 34/35 full; Contents
  20/20, 18/20, 20/20, 18/20 full; indexed claims 27/35, 24/35, 25/35,
  29/35 full. The one partial Summary item was unchanged. In indexed claims,
  A/B/C weakened four/two/one previously full items. C fully restored one
  distorted item and completed two partial items; B restored none. Chat and
  correspondence each supplied an initially correct 5/5 Summary control.
  Partial, omitted and distorted items were scored separately; a full score
  here means the frozen checkpoint was represented faithfully, not that every
  incidental detail was required.
- Gateway's second reading retained 7/7 Summary checkpoints for A and 6/7 for
  B and C. Its indexed claims were 3/7, 5/7 and 4/7 full for A, B and C.
  These repetitions show run-to-run variation, not statistical significance.
- A separate, deliberately damaged Gateway draft tested three known errors:
  missing audit-log destination in Summary, missing commitment to send the
  benchmark results and its deadline in Summary, and an incorrect `must`
  for a health endpoint in a claim. All three routes changed `must` back to
  `should`. A also restored the results commitment and deadline. None restored the audit destination in Summary. C's
  source-only extraction found both missing source facts, but its final Summary
  omitted both. The diagnostic is not part of the main 40-checkpoint aggregate.
- Actual main-run sends, including the failed C chat, were A 13, B 20 and C 26;
  successful-run median local wall times were 30.37, 27.60 and 31.88 seconds.
  These are observed under this run's concurrency, not latency guarantees. The
  three diagnostic runs sent 2, 3 and 5 requests and took 62.43, 83.93 and
  131.92 seconds respectively. Retries were validation retries, not transport
  retries. B's primary chat review withheld one passage after subdivision.
- The small synthetic set and already strong drafts leave little natural
  Summary recovery headroom. C improved indexed coverage on the matched seven
  but had a publication failure and did not reliably carry extracted facts into
  the final Summary. Shortening alone did not show a reliable quality gain and
  incurred more validation work in this run. Next investigate robust editing
  and validation, including passage retention and source-to-Summary propagation,
  before selecting a replacement review design or attributing the result to the
  model alone. Raw experimental traces were retained outside the repository for
  this run; these results do not establish performance on real or larger notes.

## Work log

- 2026-11-28 · Orchestrator. The owner approved autonomous execution of all three
  variants. This run measures the unpublished Enrich candidate and two temporary review variants.
  It starts on short fictional native sources. Product code stays out of the experiment.

- 2026-11-28 · Orchestrator. Recorded the completed comparison and the next targeted
  review check in R-04. The experimental archive is retained outside git. Its SHA-256
  is `94f98f150f68ffca1934063d5af56d8fea5682793371c1da507f600c5e9365a6`.
