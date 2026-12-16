---
id: T-166
title: The rerank job is held to one upstream
status: backlog
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

[T-157](../done/T-157-the-same-query-gives-the-same-candidates.md) held search's embed job to one upstream
([SPEC-120](../../docs/specs/SPEC-120-the-embed-job-is-held-to-one-upstream-and-the-index-says-which.md)), so the same
query now reaches the same candidates within that upstream's own variance. The rerank job is not held. Its order in the
install guide's models file names two upstreams, and a query's hedge rotates between them; the rerank job of
`docs/models.example.toml` has no `provider` table at all, so it is unpinned too. In T-157's page ask the rerank
went to Fireworks. So the order of the same candidates can differ with whichever upstream answers. After this task the
rerank job is held to one upstream, chosen by measurement as the embed job's was, and the module says when it is not.

## Acceptance criteria

- [ ] On the same candidates, the rerank order is measured per upstream, and the upstream is chosen from that
      measurement, with its price.
- [ ] The shipped models files hold the rerank job to that upstream, and an unpinned rerank job is named in the log and
      to agents, as SPEC-120 does for the embed job.

## Evidence

## Work log

- 2026-12-16, Orchestrator: created at the product session's word, when T-157 closed (its Finding 5). Why it can wait:
  the owner's freeze of new functions of 2026-12-15 holds, and no measured case yet shows the rerank order differing
  between upstreams on the same candidates. Return trigger: a measured case where the rerank order of the same
  candidates differs between upstreams, or the end of the freeze.
