# Read and enrich mixed PDFs

Independent verification on 2026-11-20 against [SPEC-004](../docs/specs/SPEC-004-mixed-pdf-routes.md). The test process drives production HTTP and Knowledge OS endpoints with fictional PDFs and an independent loopback model server. It reads SQLite and the trace separately from the caller's reply.

From the module directory, with the locked dependencies installed and the host's normal `pnpm` and `uv` on PATH:

```sh
work="$(mktemp -d)"
for check in routes host recovery migration timeout; do
  .venv/bin/python -B scenarios/check_pdf_recovery.py "$work/$check" "$check" || exit
done
```

The timeout check takes about 90 seconds. Each generated fixture, SQLite database and stderr capture remains under the supplied scratch directory.

| Criterion | Independent observation |
|---|---|
| AC-1 | The loopback service classified seven fixture pages as two text, two mixed, two scan and one blank. The compact-path figure crossed the vector union threshold. A separator stayed text-only. The four image requests matched the expected routes. A valid visual block was retained on the vector page. Repeated native prose, an oversized answer and malformed JSON yielded partial or unread outcomes. Hidden glyphs did not enter Markdown. The legacy text body was identical, a blank result returned `no_text`, and a scan without a result returned `visual_unread`. |
| AC-2 | Five isolated Knowledge OS processes exercised the normal watched-folder path with text alone, both roles, refusal, disabled models and scan-only input. The recorded description request included the visible native sentinel and excluded the hidden glyphs, filename and generated visual sentinels. Scan-only skipped description. The watcher returned verified Markdown after a description refusal. A text-only enrichment kept the same exact body as the disabled or refused case, with a validated YAML header. |
| AC-3 | The describe start was durably visible before killing the service. After reopening, SQLite recorded a fresh describe unit at the same epoch. Explicit restart used a new epoch and unit. The schema-1 fixture kept its existing note and event history through migration. A pending description reopened without a model finished as `skipped/model_not_configured`, preserving the base note. A malformed PDF made no model request. The trickling provider ended at 90.0 seconds, returning `model_timeout` while retaining the base note and allowing the following item to complete. The host client regressions additionally cover stale describe units and inconsistent final snapshots. |
| AC-4 | In the real provider run, the fictional figure returned the preselected number available only in its image pixels. A second isolated run used an explicit authorization for a private source. The verifier matched local output bytes and SHA-256 to the persisted note and host result, matched the two unit IDs to the ordered feed, and checked the exact body hash. Every native paragraph remained in order, and the six allowed figure pages accounted for all six visual model dispatches and all six accepted visual blocks. One description call used the bounded 16,000-character original-text input. Both real roles reported `gpt-6.1-terra`. Private identifiers, source text, page images, allowlist and output remain outside git. |

This historical run used the isolated host driver `check_mixed_pdf_host.py` (available in this directory at revision `eb873f8`, retired in `1ee59a0`) with the approved role configuration and a new private output path. For private inputs, run the driver with an explicit source digest and authorized page ordinals, restricted mode and the authorized model configuration. Inspect the run's host stderr, independently read the ordered SQLite events, and compare the output SHA-256 and body SHA-256 with the observer result. The driver checks the local classifier before launching the watched run.
