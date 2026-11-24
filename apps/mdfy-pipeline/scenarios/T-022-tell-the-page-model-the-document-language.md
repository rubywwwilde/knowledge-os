# Tell the page model the document language (T-022)

Acceptance record of AC-8 in [SPEC-013](../docs/specs/SPEC-013-one-registration-per-format.md) for [T-022](../tasks/done/T-022-tell-the-page-model-the-document-language.md). **RUN 2026-11-23 by the Verifier on the built tree (module source-tree digest `0617f64d…` at the start; see "Tree state"). First verdict: not accepted (D1). **Rerun the same day after the host fix and the amended AC-8: accepted (last section).** Fictional material only. The only real-model recipient is `gpt-6.1-terra` at `https://api.openai.com/v1`, reached through a counting loopback proxy; the key stays in the driver's environment and is given to nobody else.

## Tools (all under `scenarios/`)

| File | Use |
|---|---|
| `counting_proxy.py` | The SPEC-013 "Tooling" proxy: loopback, forwards to the real endpoint, inspects each request and response in memory. Keeps per request its mode (`mixed`, `scan`, `text`, `other`), counts of images and data parts and digests of the whole body, the system text, the user text, the user text without the language sentence, the data part and the body with the user text blanked; per `scan` response the digest of its normalized `text`. It keeps no body. It detects the appended sentence from the specification's wording, not from the product. |
| `t022_fixtures.py` | Builds the fictional PDFs by code: one wordless drawing (boxes, a diamond, a circle, arrows, rasterized from geometry; no text object, no glyph) under native text in a caller-supplied TrueType font embedded whole. Cases `ru`, `en`, `uk`, `mixed` (half Russian, half English), `scan` (drawing only) and the extra `ru_white` (Russian native text in white). |
| `check_t022_language.py` | The driver. One isolated Knowledge OS host per run (`pnpm start`, fresh store and watched folder), the fixture dropped in the folder, the page role pointed at the proxy. With `--reference-src` the service runs the reference copy of `src/` first on `PYTHONPATH`. `--standalone` repeats each case on the standalone service to show the module's own log. `--refusal` starts the service with `MEMORY_OS_VISUAL_LANGUAGE=xx`. Descriptions go to a separate `--private` file for the Verifier to read. |

## Scenario

From the module directory, with `pnpm` and `uv` on `PATH` and `OPENAI_API_KEY` in the environment:

```sh
W="$(mktemp -d)"
.venv/bin/python -B scenarios/check_t022_language.py "$W/cand" --font TTF_PATH --private "$W/cand.private.json" --refusal --standalone
.venv/bin/python -B scenarios/check_t022_language.py "$W/ref" --font TTF_PATH --private "$W/ref.private.json" \
  --variant reference --reference-src REFERENCE_COPY/src
```

The reference copy is the module's `src/` before T-022's first edit (43 files, digest `290a1f63…`). A user drops a PDF with a drawing in the watched folder; the host converts it; the page model reads the page; the note holds the description. The Verifier reads the description. Fixture digests were the same in both runs.

## Observed (counts and verdicts only)

| Condition | Observed |
|---|---|
| Russian ×5 | 5 of 5 requests carried the Russian sentence; 5 of 5 descriptions read by the Verifier were in Russian, none in another language. No `model_unreachable`. |
| English | the English sentence; the description was in English. |
| Ukrainian, mixed, scan-only | no sentence on any of the 3 requests. Whole-body digest equals the reference copy's request on the same file in all 3. Their `PAGE_MODEL_STARTED` lines (host and standalone) have no `language` key. Descriptions: Ukrainian, Russian (the page's first half is Russian), empty (a page with no text). |
| Hinted requests differ only by the sentence | for the 5 Russian runs and the English run: the user text without the sentence equals the reference request's user text; the system text, the data part and the rest of the request equal the reference's. |
| Corpus | `tests/test_language.py` 61 and `tests/test_language_route.py` 7 passed (68). Independent run over `manifest.json`: 56 texts, 0 wrong codes, 0 missed (8 `ru`, 12 `kk`, 6 `en`, 30 none); the 199-letter cut of `ru-01-technical.txt` gets no hint. Corpus digest recomputed: `8deb8b32…` (lines `sha256  name`, sorted). |
| `MEMORY_OS_VISUAL_LANGUAGE=xx` | with and without the page role, the service exits with code 2, prints nothing on stdout and names `invalid_model_config` on stderr. |
| Trace, standalone service | `PAGE_MODEL_STARTED page=1 language=ru`, `…language=en`; no `language` key for the other three. |
| Trace, through the host | **fails.** For every hinted run (6 of 6, plus 3 extra) the host's relayed log has no `PAGE_MODEL_STARTED` line at all; for every unhinted run it has one. See D1. |

Extra, not part of AC-8: with Russian native text set in white (eligible, invisible in the page picture) the reference answered in English 4 of 4 and the built code in Russian 3 of 3. With visible Russian text the unhinted reference also answers in Russian (5 of 5), so AC-8's Russian case alone does not show the hint's effect; the request comparison does.

## Findings

**D1 (blocks).** SPEC-013, Logs: "`language` is added to the host's code keys", and the host's `Pipeline.test.ts` relays `tests/fixtures/trace_samples/pdf.txt`. In `apps/server/src/PipelineProcess.ts` the set `codes` has no `language`, so `decodePipelineTrace` rejects the whole line and the host drops it without any event. No host test reads `trace_samples/pdf.txt`. Reproduce: the driver above, any hinted case, then read the host's `stderr` of the run: there is no `PAGE_MODEL_STARTED` block, while the same case on the standalone service logs `PAGE_MODEL_STARTED page=1 language=ru`. Expected: the line with `language=ru` in the host's relayed trace. First missing event: `PAGE_MODEL_STARTED` after `PAGE_RENDERED`. The repair is outside the module's `src/` and was not made here.

## Tree state

Module `src/` digest (`cd src; find memory_os -type f ! -path '*__pycache__*' | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256`) was `0617f64d…` (44 files) when the runs started and `195f585f…` (44 files) at the end. Only `text_source_review.py` and `text_fragments.py` changed, at one moment during the runs, by another session; neither is on the PDF page path. The full module suite gave 639 passed (the brief's 623 predates the other session's added tests); it ran in the window in which that change landed, so it is not tied to one digest.

## Rerun after the host fix (accepted)

`language` is now in the host's code keys and `Pipeline.test.ts` relays the sample (4 passed). Same commands, plus `--cases ru,en,uk,mixed,scan,ru_white` and, for the hidden-text page, `--cases ru_white --runs 5` on the built code and on the reference. Module `src/` digest unchanged (`195f585f…`).

| Condition | Observed |
|---|---|
| Trace through the host | `language=ru` in every Russian run (visible and hidden-text), `language=en` for English; no `language` key for Ukrainian, mixed, scan-only. Standalone agrees. D1 closed. |
| Hidden-text Russian page | built code 5 of 5 in Russian, none in another language; reference 5 of 5 non-empty, 0 in Russian (all English). |
| Everything else | as in the first pass: Russian ×5 5 of 5, English, 3 byte-identical unhinted cases, hinted requests differ only by the sentence, `xx` refused, corpus 56 texts 0 wrong 0 missed. |
