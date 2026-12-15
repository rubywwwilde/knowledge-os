---
id: T-146
title: Granite Docling V2 reads scanned and photographed pages locally, in a second pinned runtime
status: done
roadmap: R-03
spec: SPEC-115
created: 2026-12-15
updated: 2026-12-15
---

## Goal

A full-page scan that the page model did not read, and a picture in which the OCR found text, are read by Granite
Docling V2 (MLX) on the Mac's GPU instead of RapidOCR. The result: better tables and Latin words, positions kept, the
model's reading marked as such, and its uncertain words listed beside the OCR's. The OCR stays as cross-check and as the
fallback for every page Granite cannot read. A Kazakh-bearing page, mixed ones included, is classed before the reading and stays on the OCR: neither the 500M
nor the 2B reads Kazakh small print as well as the OCR (measured), so the model is the 500M. The current Docling runtime is not touched; Granite runs in a second
pinned runtime ([SPEC-115](../../docs/specs/SPEC-115-granite-docling-reads-scans-in-a-second-pinned-runtime.md)). This
follows the owner's decision of 2026-12-15, relayed by the product session: "Plan the switch now".

## Acceptance criteria

- [x] SPEC-115 is marked `ready` by a Verifier (2026-12-15, Opus, after readings 1 and 2).
- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5
- [x] AC-6
- [x] AC-7
- [x] AC-8
- [x] AC-9
- [x] AC-10
- [x] AC-11
- [x] AC-12
- [x] AC-13
- [x] AC-14
- [x] The measurement of SPEC-115 part 8, for the 500M on its realistic pages (with `kk-small` and `ru-kk-mix`), is run
  and recomputed by a separate Verifier. Its bars B1 to B10 (B5 and B9 reported as part 9 says) and the constants
  (route, threshold, `KK_MIN_WORDS`, `KK_MIN_SHARE`) are recorded under Evidence before any build step.
- [x] The owner's approval of the new lock `granite-runtime/requirements.txt` and of installing it is recorded in
  `OWNER.md` (date, scope) before the build step that writes and installs it (SPEC-115 part 1).
- [x] The build's file list (SPEC-115, "Scope of change") is sent to the product session before the build.

## Evidence

- 2026-12-15 · Recon by the orchestrator, verified. Kept in the orchestrator's notes outside the repository; the facts
  SPEC-115 uses are restated under its "Facts". It covers the DocLang import's root cause, Docling 2.159's presets and
  density router, the package constraints, and Metal under the worker's sandbox profile.
- 2026-12-15 · First measurement: `tests/measure/granite_scans/REPORT.md` (untracked in this tree), rechecked by a
  separate Sonnet Verifier.
- 2026-12-15 · Architect (Opus), in the measurement environment, on invented pages, with no install, download or
  network:
  - mlx-vlm 0.8.4's `stream_generate` returns per-token log-probabilities, and none on the speculative path.
  - On the seven pages, fine route: 626 words, 22 not in the reference; 17 words are under probability 0.70, of which
    9 are wrong.
  - On the coarse route, `подрядке` has a token at 0.50.
  - The sandboxed probe `import mlx.core` plus the Metal check took 0.05 s.
  - The eight weight digests and the manifest digest were computed from the downloaded folder.
  - In the current OCR's output, the Kazakh-only letters (without `і`) number 0 on every Russian page and on `mix`, 23 on
    `kk` and 19 on `dense`.
- 2026-12-15 · Reading 1 of SPEC-115 (Verifier, Opus): not ready, 7 blocking and 20 non-blocking findings. Its own
  probes confirmed:
  - the probability counts;
  - the eight digests, the manifest digest and the revision;
  - Metal in the sandbox.

  It corrected these claims:
  - Of the ten Kazakh marks Granite lost on the fine route, 4 have probability ≥ 0.88, not "mostly".
  - The OCR also wrote `сагат`.
  - The import takes 1.1 s without torch and docling.
  - The blank page on the fine route gives malformed DocLang.

  Kazakh word recall on the existing pages is 80.8 % for Granite against 96.2 % for the OCR. The findings are answered
  in SPEC-115 (its "Reading 1" section).
- 2026-12-15 · The 2B measured by the orchestrator: `tests/measure/granite_scans/REPORT.md`, "Second round: the 2B model
  and the Kazakh question", recomputed by a separate Sonnet Verifier. Kazakh words kept on `kk-small`: OCR 53/63, 500M
  29/63, 2B 43/63; on `dense`: 24/26, 13/26, 13/26. The 2B is 2.19 times slower than the 500M fine route and peaks at
  5.58 GB. By SPEC-115 part 9: `GRANITE_MODEL = "500m"`, `GRANITE_KAZAKH = false`. The Kazakh-word counts of its rule
  table (Russian pages 0; `kk` 19, `dense` 16, `kk-small` 43, `ru-kk-mix` 12) are separated by SPEC-115's rule (at least
  3 Kazakh words and at least 2 % of the Cyrillic words).
- 2026-12-15 · Reading 2 of SPEC-115 (Verifier, Opus): not ready on one blocking finding, the picture route's kill
  time could end at the attempt deadline and raise `comparison_image_timeout`; 13 non-blocking. It recomputed the
  Kazakh-rule counts from `runs/all-ocr-current.json` (equal to the report), ran the start probe under the sandbox
  (0.08 s, nothing imported), and loaded the model from a folder of links with byte-identical DocLang. Answered in
  SPEC-115 ("Reading 2"); the spec stays `draft` until a Verifier confirms the blocking fix.
- 2026-12-15 · The product session accepted: the 500M; Kazakh and mixed pages on the OCR; the rule on `ә ғ қ ң ө ұ ү һ`
  without `і`; bar B10.
- 2026-12-15 · The owner, relayed by the product session: "keep the weights". The 2B weights downloaded for the
  measurement stay in the resources folder outside the repository and are not deleted.
- 2026-12-15 · The Granite lock, compiled and installed by the Orchestrator outside the repository (SPEC-115 part 1):
  - `uv pip compile --python-platform aarch64-apple-darwin` without a deployment target failed with "mlx==0.32.5 has
    no wheels with a matching platform tag (e.g., macosx_13_0_arm64)", the wheels listed being `macosx_14_0_arm64`
    and later.
  - With `MACOSX_DEPLOYMENT_TARGET=14.0` it compiled: 81 packages, the five pins, no torch, no PDF library.
  - `du -sh` of the installed Granite environment gave 1.0G.
- 2026-12-15 · Sources of the figures Amendment 3 cites (finding A38 of its reading):
  - AC-13's direct run of the built worker on the photo (a separate Sonnet Verifier, outside the repository): 96 of 96
    words, scaled to 1219×1722, `/usr/bin/time -l` peak memory footprint 3,414,329,432 bytes (3.41 GB); the A4 set
    3,725,887,672 bytes. The 4.07 GB in REPORT.md is the earlier measurement harness at the raised limit, not the built
    worker.
  - The live check's diagnostic stand (Sonnet Verifier, tree 87c9e78, invented pictures scaled to 1,000–1,100 px wide,
    host log outside the repository): `DOCLING_COMPARISON_EXTRACTED duration_ms` 5,009, 5,081 and 5,095;
    `GRANITE_PAGE_READ outcome=read scaled=0 duration_ms` 1,879 and 1,900.
- 2026-12-15 · Part 8 measurement (Sonnet; every figure recomputed by a separate Sonnet Verifier), in
  `tests/measure/granite_scans/REPORT.md`, "Part 8", recorded there and in SPEC-115 Amendment 1 before the build. 500M
  on the fine route against the current OCR: B1 Russian word recall 99.10 % against 96.76 %; B2 table cells 56/56
  against 47/56; B3 Latin words wrong 2 against 9; B4 Kazakh-letter losses 5 in the set, 0 on the pages the route
  sends; B5 (reported) Kazakh word recall 57.1 % against 89.5 %; B6 wrong words caught by the list 80/86, 3.25 % noise;
  B7 the photo 96/96; B8 the controls pass (with `multi-p6`, see AC-14 below); B9 peak footprint 4.95 GB with the
  photo, 4.06 GB without; B10 passes. Constants: route `fine`, threshold 0.8, `KK_MIN_WORDS` 3, `KK_MIN_SHARE` 2 %.
- 2026-12-15 · Owner approval of the lock and its install: `OWNER.md` Q-071 (closed). The build's file list was sent to
  the product session before the build; the shared files waited for T-144 and T-145.
- 2026-12-15 · Code reviews, two reviewers on different models (Opus and Sonnet) in five rounds; every finding answered;
  both approve the code at `0fa3fe5` and the scenario driver at `bf6e4f2` (Sonnet, the driver read alone as not code
  the product runs). Round 3's live check found the root-cause bug no review had: the fault's log line passed `sha256`
  twice, so the fault became `granite_reply_invalid`; fixed, and the route tests now send every line with the door's
  unit identifiers (`UNIT_IDENTIFIERS`), which fail on that bug when it is put back (checked by the Opus reviewer).
- 2026-12-15 · Live checks (Sonnet Verifier who did not build; integrated server, invented corpus, scratch outside the
  repository; scenario `scenarios/SPEC-115-granite-reads-scans.md`):
  - Round 1 (`87c9e78`), stands A, B, C, D, E and a reference stand R without Granite. A, D, E and B passed on the
    spec as the Verifier judged them from the logs; the driver's own reports then listed problems that were its own
    errors (the held pictures, the Kazakh map), fixed later. C exposed the bug above. Stand B ran the page model on OpenCode Go (`deepseek-v4.1-flash`) under the product
    session's limit of USD 0.10: 4 `PAGE_MODEL_STARTED`, all for `multi.pdf`, about USD 0.004 estimated from the listed
    prices (the pipeline logs no per-request cost for `read_pages`, so no receipt figure exists); pages 3 to 5 read by the page model carry no Granite item and no
    Granite line; page 6, on which the model abstained, was read by Granite as `empty`. D: weights with one byte
    changed give `granite_weights_mismatch`, Granite off until restart, `multi.pdf`'s note without a Granite item; of
    the saved notes 8 of 9 are byte-identical to R's, and the ninth, `multi.pdf`, differs because R's copy was saved
    after `again`. AC-11 on R: restarted with the variables, 0 `GRANITE_READ_STARTED` (log saved; the Verifier
    reported the 9 notes unchanged, the notes before `again` were not kept); `again` reads with Granite and the
    earlier receipt is pruned. The browser (stand A): the note of `multi.pdf` shows the local-model label and the
    uncertain words; a Kazakh file shows neither.
  - Round 2 (`b2f9ebf`), A, C, E, passed on the spec (the driver's reports listed its own false problems); round 3
    (`606ff6d`), A and C: the driver exits 0 on both. A: `multi.pdf` pages 3–5
    read (15 items), page 6 `empty` `dropped=3`; `photo-1100.jpg` read, `scaled=0`; `photo.jpg`, `ru-plain.jpg` and
    `no-text.png` (1200×1600) held on the raster limit, each with the earlier route's note and no Granite line; the four
    Kazakh-bearing files with AC-8's trace; `ru-kk-names.pdf` read. C: `FAULT_FIRED step=granite`, the four pages
    `not_started`, `granite_metal_unavailable`, one later `runtime_unavailable`, and the 9 files converted after it
    send nothing. E (timeout 17 s, `photo-1100` Docling 5.05 s): `granite_no_time`, Docling `done`, no
    `comparison_image_timeout`. The start sweep: a stale `granite-stale1` folder gives `swept=1` and is removed; the
    next start `swept=0`.
  - Round 4 (`bf6e4f2`), the criteria not yet covered:
    - AC-1: the installed runtime's `pip freeze` equals the 81 pins; `pip check` clean; no docling, no torch; 1.0G;
      `docling-runtime/requirements.txt` unchanged since `45782b0`; the eight weight digests equal part 1's table.
      Deviation: the fresh install was not repeated as the criterion's method (a download needs the owner's word); one
      fresh install made before that ruling used only the local pip cache (81 cached, 0 downloaded) and its freeze
      equalled the pins; it was deleted.
    - AC-2: the new import works, the old raises `ModuleNotFoundError`, no reference to the old module and no new
      `sys.modules` assignment; the worker reads `ru-table` (`read`, 227 tokens); its note holds 28 cells.
    - AC-3 (rerun with its output saved): the six starts give `available`, `not_configured`, `interpreter_missing`,
      `weights_missing`, `docling_unavailable`, `interpreter_broken`, each ready in 0.19–0.40 s, no path in a line;
      the valid start (0.31–0.40 s, three starts) is about 0.12 s slower than one without Granite (0.21–0.23 s). The unit tests of `metal_unavailable`, `check_failed` and the work folder
      pass in the suite.
    - AC-5: `no-text` scaled to 1000 px wide goes through Docling `done` with no Granite line (round 1's
      diagnostic stand, log saved; round 4 repeated it at 1000×1333, its log not kept).
    - AC-6: judged on the pages Granite reads (`multi.pdf` pages 3–5 and `ru-kk-names.pdf`), not on `dense` as the
      criterion names it: `dense` is Kazakh-bearing and stays on the OCR under AC-8, so it cannot exercise AC-6. Every
      read page has the label and, where words are unsure, the list (1, 0, 3 and 3 words); the one disagreement,
      `Элжанов` with the OCR's `Әлжанов`, is listed and a body search finds the OCR's form. Of the measurement's wrong
      words on these pages (1, `Элжанов`), 1 is listed.
    - AC-9: `multi.pdf` with Granite 13,012 ms (the one run whose log was kept; the Granite read 5,698 ms,
      `peak_mib` 1828) against 7,337 ms warm and 7,194 ms cold without, a delta of 5.7 s against the allowance of 22 s
      (4 pages × 4 s + 6 s); no call near its budget. Deviation: the second, warm Granite run's log was not kept. Deviation: the tree was sampled by RSS every 100 ms (3,133 against 3,127 MiB),
      which does not show Metal memory; the worker's footprint from `/usr/bin/time -l` was 3,347,433,536 bytes.
    - AC-10: the worker runs `python -I -B granite_child.py` with only part 4's seven variables (no key, no
      `MEMORY_OS_*`); the sandbox profile is the one in `granite_route.py`, and under it a loopback connect fails with
      `PermissionError`. The wrapper's own `sandbox-exec` line was not caught by the sampler. No path, corpus word or
      key in the host logs, receipts or evidence. Deviation: no loopback proxy; no page job was configured, so nothing
      could leave.
    - AC-12, as the product session set it, on the branch rebased onto `main` `a6f4d5f` (logs saved): the whole module
      without the runtime variables, 3,832 passed, 43 skipped, 0 failed; the Granite and Docling tests (the five route
      files, the host vocabulary, the door) with both runtimes, 351 passed, 12 skipped and 1 error at the session's
      end, the host vocabulary's `UNIT_FAILED route=docling-comparison`, which the same files give on `main` with the
      Docling variables (185 passed, 1 error, the same value): it is the defect below. With the
      Docling variables set the whole module gave 3,837 passed, 4 failed, 1 error. On a clean copy of `main`
      `a6f4d5f` with only the Docling variables, `test_door_formats` (the four events), `test_door_models` (schema
      one) and `test_zz_trace_sample` fail the same way (3 failed, 1 error, log saved): the tests assume the Docling
      route is off and read its variables from the environment, so with them set the test PDFs go through the real
      Docling route. The fourth failure moves between tests of `test_status_routes` and `test_unit_failures` from run
      to run and passes alone on the branch and on `main` (3 of 3 each): the same cause. The product session filed the
      defect as line 5's task. `load_receipt`, `publication_map` and `_duplicate_readings` on the live receipts: every
      label and list item masked, no Granite item masked, Granite boxes top-left in points. The server suite 1,123 of
      1,123 (log saved). `gm.py check` 0 errors.
    - AC-13: the built worker on the photo, 96 of 96 words, scaled to 1219×1722, footprint 3.41 GB; the A4 set
      `scaled=0` on all 25 inputs, 3.73 GB. AC-14: `multi-p6` gives `empty` with 3 words dropped, live on stand A.
- 2026-12-15 · Deviations from the spec's text, recorded here rather than by a new reading under the freeze: the start
  sweep of stale `granite-*` work folders and its counter `swept` on `GRANITE_RUNTIME_CHECKED` (review round 4: a
  service killed mid-call left its folder); `granite_reason` takes the `reason_code` form of `docling_reason`.

## Work log

- 2026-12-15 · Architect (Opus): read the module's records, SPEC-090 with amendment 2, DEC-086, T-114, the Docling
  worker, the office and image routes and the measurement. Probed mlx-vlm for token probabilities and the sandboxed
  Metal check. Drafted SPEC-115 (`draft`).
- 2026-12-15 · Architect (Opus): answered reading 1:
  - every blocking finding;
  - the non-blocking ones, N9 taken in part, with the reason in the spec.

  Took in the product session's additions:
  - the runtime without docling is confirmed, with the reasons recorded;
  - the 2B is measured before the build, and the model is a measured constant;
  - a Kazakh-bearing page is classed from its OCR letters before the reading, with bar B10.

  Stopping point: SPEC-115 waits for a Verifier to read the changed parts; nothing is built.
- 2026-12-15 · Architect (Opus): recorded the 2B result as part 9's measured choice (500M, Kazakh on the OCR) and
  dropped the 2B weights path; replaced the letter rule with a word rule (at least 3 Kazakh words and at least 2 %),
  with the reason for not taking the report's 5 %; added `kk-small` and `ru-kk-mix` to part 8, B5, B10, the live check
  and AC-8; recorded the product session's acceptance and the owner's "keep the weights". Stopping point: SPEC-115
  waits for a Verifier to read the changed parts; nothing is built.
- 2026-12-15 · Architect (Opus): answered reading 2. Both routes now budget the deadline less 20 s, start no page
  under 15 s left, kill at the budget plus 10 s, and start no worker under 15 s; AC-5's stub is killed. Took
  non-blocking findings 1 to 10, 12 and 13; 11 needs no change. Stopping point: a Verifier checks the blocking fix
  before SPEC-115 is marked `ready`; nothing is built.
- 2026-12-15 · Orchestrator: the reading Verifier confirmed reading 2's fix and called SPEC-115 ready; status set to `ready`, the task names it and lists AC-1 to AC-12. Next: send the build file list to the product session; the build waits for the part 8 measurement and the owner's approval of the new lock.
- 2026-12-15 · Architect (Opus): wrote SPEC-115 Amendment 1 after the part 8 measurement, as approved by the product
  session; status back to `draft` per "Changing a ready specification". B4 now counts only the pages the route sends
  (it was 5 in the set, all on Kazakh-bearing pages and all listed; 0 on the 15 routed pages). Inputs over 2,005,644
  pixels are scaled in the worker, with boxes mapped by the same grid fraction (B9; new AC-13 re-measures the photo
  after the build: 96/96 and ≤ 4.5 GB). On a page whose OCR holds no word, Granite's words under 0.8 are dropped and
  only counted (B8 adds `multi-p6`; new AC-14). The measured constants are written in: fine, 0.8, 3, 2 %. Stopping
  point: a Verifier reads the amended parts; then this task's criteria gain AC-13 and AC-14; nothing is built.
- 2026-12-15 · Architect (Opus): answered the reading of Amendment 1 (A1 was restored by the Orchestrator). The size
  loop now fits every size; each probability word carries its place; point 4 defines "no word", the text left after
  a drop, captions and ids; part 8 states the build gate per amended bar. Took A5 to A16: the photo's image-route
  frame is 1448 × 2048; the AC-13 driver is `scripts/run_built_worker.py`. Part 1 records the lock compile (macOS
  14 floor, 81 packages, 1.0 GB). Edits by exact replacement only. Stopping point: SPEC-115 stays `draft` until a
  Verifier reads the changes; nothing is built.
- 2026-12-15 · Architect (Opus): answered the check of the corrections. A17 is fixed by the constant, as the
  Orchestrator chose: `GRANITE_MAX_PIXELS` = 2,100,000, so the set's A4 pages (1191 × 1685) and US Letter stay
  unscaled as measured. The examples are recomputed with the loop (photo and its frame → 1219 × 1722; A3 →
  1218 × 1723; Legal → 1129 × 1860). B9's gate says the 4.06 GB run scaled only the photo; AC-13 re-measures it at
  1219 × 1722 in both forms. Took A18 to A22, and recorded the lock's compile and install sources under Evidence.
  Edits by exact replacement only. Stopping point: SPEC-115 stays `draft` until a Verifier reads the changes.
- 2026-12-15 · Architect (Opus): wrote SPEC-115 Amendment 2 from the Orchestrator's rulings on the build's two code
  reviews; status back to `draft`. The changes: AC-6's look-alike example is now `Кnоwlеdgе`, and `п`/`n` is said to be
  unfolded; `read` without the stop string, as measured; at most 64 pages per worker call, with further calls in the
  file's budget; `unaligned` words dropped on a page without OCR words, otherwise listed only on disagreement;
  `granite_worker_failed` with `class`; a failing page is `invalid` and the call goes on (except `NoLogprobs`); only a
  missing or unrunnable interpreter and a missing module turn Granite off. Unit cases are added to AC-4, AC-6, AC-7 and
  AC-14. Edits by exact replacement only. Stopping point: a Verifier reads Amendment 2; then the code follows it.
- 2026-12-15 · Architect (Opus) · Answered the reading of Amendment 2 (A25 to A34, all taken, listed under
  "Corrected in the text"). The fallback keeps only the failed call's pages and those of calls not made on the OCR; the
  file's time is fixed once and each call takes what is left; a call that ran out of its budget ends the file's calls;
  the host finds a missing interpreter by a check before each call and by `sandbox-exec`'s `execvp()` failure; unaligned
  words carry their place and count in `dropped`; every candidate gets a `GRANITE_PAGE_READ`, with `class` for a page
  that raised; FINISHED sums counters over calls. Stopping point: a Verifier checks the corrections; SPEC-115 stays
  `draft`.
- 2026-12-15 · Architect (Opus) · Wrote SPEC-115 Amendment 3 on the product session's option A. The image route's
  raster guard is unchanged, and pictures over its limit (a frame over 1,733 px on its longer edge or about 1.78 Mpx,
  phone photos included) take the earlier route; this is recorded as a known limit in part 3 and "Out of scope".
  AC-5 and instances A and E read `photo-1100` (1100 × 1556, 1.71 Mpx, scale-3 raster 3300 × 4668 under
  `RASTER_AREA`), and the full-size photo stays on A as an expected `held` case. AC-13 is unchanged except to say it
  bypasses the route. Two code facts are added to parts 1 and 4 and to AC-3: `check_failed`, and the per-call work
  folder. Status back to `draft`. Stopping point: a Verifier reads Amendment 3; the scenario file and driver follow
  part 10.
- 2026-12-15 · Orchestrator: the build accepted on the reviews and the live checks; Evidence and criteria written. Stopping point: the records' figures checked by a separate Verifier, the branch rebased onto main, the module tests run, then the product session moves main.
- 2026-12-15 · Orchestrator: the records' figures corrected after a separate Verifier's check (AC-9, AC-3, AC-5, the rounds' wording, stand D, DEC-102's B1 to B3 and its time per page); rebased onto `main` `a6f4d5f`; the module tests run (AC-12). Task done; the product session moves `main`.
- 2026-12-15 · Orchestrator · Deviations: the start sweep of stale work folders and its `swept` counter, and `granite_reason` in the `reason_code` form, are not in SPEC-115's text; AC-6 judged on the pages Granite reads, not on `dense`; AC-1 without a fresh install; AC-9's tree sampled by RSS, one Granite run's log kept; AC-10 without a loopback proxy (all recorded under Evidence).
