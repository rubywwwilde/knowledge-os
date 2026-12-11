---
id: T-101
title: Tell uv's own failure from the models file's refusal at the check step
status: backlog
roadmap: R-06
created: 2026-12-04
updated: 2026-12-04
---

## Goal

When the server starts the pipeline, the step that reads the models file (`memory-os config check`, run by `uv run`) maps
exit 2 to `invalid_model_config` (`apps/server/src/PipelineProcess.ts`, the `CONFIG_CHECK` step's `byStatus`). uv itself
also exits 2 when it fails before the pipeline's code runs, for example when its cache cannot be created. The server drops
the check step's stderr, so the log then holds `CONFIG_CHECK_EXIT exit_code=2` and `invalid_model_config` with no reason,
and an operator looks at a models file that is fine. DEC-082 named this ambiguity and added one more way to reach it (the
run steps no longer get `UV_CACHE_DIR`); T-100's reviews measured it through the server on the real uv.

## Acceptance criteria

- [ ] A failure of uv itself at the check step no longer reads as `invalid_model_config`; the start reads a reason of
  its own, and the log says what uv reported, without any value of the models file or the environment.
- [ ] The models file's own refusal still reads `invalid_model_config`, with the check's relayed lines as today.
- [ ] Shown through the server on the real uv with an unwritable default cache (invented data), and by a test per case.
- [ ] `docs/development.md`'s step paragraph and DEC-082's consequence on the cache say the new behaviour.

## Evidence

None yet. The measurement it starts from: T-100's work log (third and fourth reviews) and DEC-082, "Consequences".

## Work log

- 2026-12-04: Created from T-100's third and fourth reviews; not started.
